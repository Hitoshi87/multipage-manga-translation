"""Verification and publication of editable chapter exports."""
from pathlib import Path
import os
import re
from tempfile import TemporaryDirectory
import unicodedata

from ..io import read_json, write_json
from ..runtime.resources import sha256_file
from . import service


def _check_render(request):
    render = request['render']
    if not isinstance(render, dict):
        raise ValueError('Cấu hình render không hợp lệ')
    if 'editable_only' in request and type(request['editable_only']) is not bool:
        raise ValueError('editable_only phải là boolean')
    formats = render.get('formats')
    if (not isinstance(formats, list) or not all(isinstance(fmt, str) for fmt in formats)
            or len(formats) != len(set(formats))
            or not set(formats) <= {'pdf', 'psd', 'jpg', 'png'}
            or not set(formats) & {'pdf', 'psd'}):
        raise ValueError('Định dạng đầu ra không hợp lệ')
    flat_pdf = 'pdf' in formats and render.get('pdfLayers') is not True
    if request.get('editable_only'):
        if type(render.get('version')) is not int or render['version'] != 1:
            raise ValueError('Phiên bản cấu hình render không hỗ trợ')
        if render.get('previewOnly') or flat_pdf:
            raise ValueError('Chế độ xuất để biên tập yêu cầu PDF giữ layer')
    return formats


def _paths(output, page_id, formats):
    if not isinstance(page_id, str) or not page_id or Path(page_id).name != page_id or '\\' in page_id:
        raise ValueError('Tên trang không hợp lệ')
    stem = re.sub(r'[/:\x00-\x1f]', '_', re.sub(r'\.[^.]+$', '', page_id))
    if stem in ('', '.', '..'):
        raise ValueError('Tên trang không hợp lệ')
    return {fmt: output / (stem + '.' + fmt) for fmt in formats}


def _sidecar(path):
    return path.with_name(path.name + '.lettering.json')


def _members(paths):
    return [*paths.values(), *(_sidecar(paths[fmt]) for fmt in ('pdf', 'psd') if fmt in paths)]


def _pending_dir(output, page_id):
    return output / ('.mmt-publish-' + service.digest(page_id)[:32])


def preflight(request):
    output = _chapter_dir(request)
    _check_render(request)
    if request.get('editable_only') and not Path(request['project']).is_file():
        raise ValueError('Không tìm thấy project cần xuất')
    page_ids = request['page_ids']
    if not isinstance(page_ids, list) or not page_ids:
        raise ValueError('Thiếu danh sách trang cần xuất')
    owners = {}
    recoverable = []
    for page_id in page_ids:
        name = _paths(output, page_id, ['psd'])['psd'].name
        key = unicodedata.normalize('NFC', name).casefold()
        if key in owners:
            raise ValueError(f'Trùng tên đầu ra giữa {owners[key]} và {page_id}')
        owners[key] = page_id
        pending = _pending_dir(output, page_id)
        if pending.is_symlink() or (pending / 'ready.json').is_file():
            recoverable.append(page_id)
    if not request['render'].get('previewOnly'):
        try:
            with TemporaryDirectory(dir=output, prefix='.mmt-probe-') as folder:
                source = Path(folder) / 'source'
                source.write_bytes(b'MMT')
                os.link(source, Path(folder) / 'link')
                _sync_directory(folder)
        except OSError as exc:
            raise ValueError(f'Ổ đích không ghi và tạo được hard link cho bản xuất. Kiểm tra quyền và dung lượng. {exc}') from exc
    return {'recoverable': recoverable}


def desktop_project(request):
    project = Path(request['project']).resolve(strict=True)
    state = service.load(project)
    return {
        'project': str(project),
        'pages': [
            {'page_id': page['page_id'], 'ordinal': page['ordinal'],
             'input': (page.get('source_jpeg') or page.get('source_snapshot') or {}).get('path'),
             'preview': str(Path(page['manifest']).parent / 'original.png')}
            for page in state['pages']
        ],
        'runs': [{'id': run['id']} for run in state['runs']],
    }


def bind(request):
    project = Path(request['project']).resolve(strict=True)
    root = Path(request['root']).resolve(strict=True)
    if not project.is_relative_to(root):
        raise ValueError('Project nằm ngoài thư mục sẽ di chuyển')
    state = service.load(project)
    for page in state['pages']:
        if not page.get('manifest'):
            raise ValueError(f"{page['page_id']}: thiếu manifest để di chuyển")
        for binding, key in service._export_path_bindings(page):
            asset = Path(binding[key]).resolve(strict=True)
            if not asset.is_file() or not asset.is_relative_to(root):
                raise ValueError(f"{page['page_id']}: đường dẫn nằm ngoài thư mục sẽ di chuyển")
            expected = page.get('image_digest') if key == 'manifest' else binding['sha256']
            if sha256_file(asset.parent / 'original.png' if key == 'manifest' else asset) != expected:
                raise ValueError(f"{page['page_id']}: ảnh khác nội dung đã index")
    state['portable_export_paths'] = True
    service.save(project, state)
    return {'project': str(project), 'pages': len(state['pages'])}


def _sync_directory(path):
    if os.name != 'nt':
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _discard_pending(pending, paths):
    allowed = {path.name for path in _members(paths)} | {'ready.json'}
    entries = list(pending.iterdir())
    # An interrupted atomic JSON write may have left its temporary file.
    if any(p.is_symlink() or not p.is_file() or
           (p.name not in allowed and not p.name.startswith('.json-')) for p in entries):
        raise ValueError('Thư mục xuất dở có nội dung không xác định')
    # Remove the ready marker first. If cleanup is interrupted, inspect can
    # still verify a complete set of final files without consulting it.
    (pending / 'ready.json').unlink(missing_ok=True)
    for file in entries:
        file.unlink(missing_ok=True)
    pending.rmdir()


def _finish_pending(pending, paths, revision, required):
    if pending.is_symlink() or not pending.is_dir():
        raise ValueError('Thư mục xuất dở không hợp lệ')
    ready = pending / 'ready.json'
    if (ready.is_symlink() or read_json(ready) !=
            {'version': 1, 'revision': revision, 'formats': sorted(paths)}):
        raise ValueError('Nguồn, mapping hoặc cấu hình của lượt xuất dở đã đổi')
    copies = {fmt: pending / path.name for fmt, path in paths.items()}
    _inspect_files(copies, revision, required)
    pairs = [(pending / target.name, target) for target in _members(paths)]
    missing = []
    for source, target in pairs:
        if not target.exists() and not target.is_symlink():
            missing.append((source, target))
        elif target.is_symlink() or not os.path.samestat(source.stat(), target.stat(follow_symlinks=False)):
            raise ValueError('Output đã tồn tại và không thuộc lượt xuất dở; giữ nguyên để đối soát')
    linked = []
    try:
        for source, target in missing:
            os.link(source, target)
            linked.append((source, target))
        files = _inspect_files(paths, revision, required)
        _sync_directory(pending.parent)
    except OSError:
        for source, target in reversed(linked):
            if target.exists() and os.path.samestat(source.stat(), target.stat(follow_symlinks=False)):
                target.unlink()
        raise
    # The public files have been verified. Failure while tidying private
    # copies must not turn a completed export into one requiring review.
    try:
        _discard_pending(pending, paths)
    except (OSError, ValueError):
        pass
    return files


def _chapter_dir(request):
    # The chapter project and its checkpoint/output are siblings.
    return Path(request['project']).resolve().parent


def _current(request):
    page_id = request['page_id']
    pages = service.export_mapping(
        request['project'], request['run_id'], draft=True, page_ids=[page_id]
    )['data']['pages']
    if len(pages) != 1:
        raise ValueError('Trang chưa được index')
    page = pages[0]
    if not page['integrity_revision']:
        raise ValueError('Hình học manifest khác project; cần đối soát trước khi xuất')
    source = Path(request['input'])
    if source.name != page_id or not source.is_file():
        raise ValueError('Không tìm thấy nguồn của trang')
    if page.get('source_jpeg') or page.get('source_snapshot'):
        from .. import volume_scan
        verify = volume_scan.verify_jpeg if page.get('source_jpeg') else volume_scan.verify_snapshot
        source_digest = verify(request['project'], page_id, source)
    else:
        source_digest = sha256_file(source)
    revision = service.digest({'page': page['integrity_revision'], 'source': source_digest,
                               'render': request['render']})
    return page, revision


def saved_draft(request):
    formats = _check_render(request)
    if request.get('editable_only') is not True or not set(formats) <= {'pdf', 'psd'}:
        raise ValueError('Bản nháp yêu cầu PSD hoặc Photoshop PDF giữ layer')
    _paths(_chapter_dir(request), request['page_id'], formats)
    page, revision = _current(request)
    return {'page': page, 'revision': revision}


def _complete_mapping(page):
    required = page['required_regions']
    rows = page['mapping']
    ids = [row['id'] for row in rows]
    return (len(required) == len(set(required)) and len(ids) == len(set(ids))
            and set(required) == set(ids)
            and all(isinstance(row['translation'], str) and row['translation'].strip()
                    and isinstance(row.get('display'), str) and row['display'].strip()
                    for row in rows))


def _read_sidecar(path, required):
    payload = read_json(path)
    if not isinstance(payload, dict) or payload.get('schema') != 1:
        raise ValueError('Sidecar chưa có schema lettering hợp lệ')
    regions = payload.get('regions')
    if not isinstance(regions, dict) or set(regions) != {'$' + region for region in required}:
        raise ValueError('Sidecar không khớp vùng bắt buộc')
    for row in regions.values():
        if (not isinstance(row, dict) or not isinstance(row.get('renderedText'), str)
                or not row['renderedText'].strip() or not isinstance(row.get('text'), str)):
            raise ValueError('Sidecar thiếu chữ đã dàn')
    return payload


def _export_review(payload):
    saved = payload.get('export_review')
    if saved is None:
        return None
    fields = {'reading_order_review': (str, type(None)), 'clean_skipped': list, 'clean_applied': int,
              'clean_layers': int, 'clean_review': list, 'geometry_clipped': dict, 'art_inpaint_review': list,
              'contrast_review': list, 'layout_review': list, 'manual_text': list, 'layout_fallback': list}
    if not isinstance(saved, dict) or any(
            (type(saved[key]) is not int if fields[key] is int else not isinstance(saved[key], fields[key]))
            for key in fields if key in saved):
        raise ValueError('Cảnh báo biên tập không hợp lệ')
    for key in ('clean_skipped', 'clean_review', 'art_inpaint_review', 'contrast_review', 'manual_text'):
        if not all(isinstance(region, str) for region in saved.get(key, [])):
            raise ValueError('Mã vùng cần rà soát không hợp lệ')
    for item in saved.get('layout_fallback', []):
        if not isinstance(item, dict) or not isinstance(item.get('id'), str) or not isinstance(item.get('reason'), str):
            raise ValueError('Cảnh báo dàn chữ không hợp lệ')
    for item in saved.get('layout_review', []):
        if (not isinstance(item, dict) or not isinstance(item.get('id'), str)
                or not isinstance(item.get('flags'), list) or not all(isinstance(flag, str) for flag in item['flags'])):
            raise ValueError('Cảnh báo dàn chữ không hợp lệ')
    return {key: saved[key] for key in fields if key in saved}


def _native_check(proof, fmt, render, manifest, regions, size, *, allow_hidden=False):
    editable = fmt == 'psd' or render.get('pdfLayers', True)
    if not isinstance(proof, dict) or proof.get('editable') is not editable:
        raise ValueError(f'Sai chế độ kiểm layer Photoshop cho {fmt}')
    if proof.get('bytes') != size or any(proof.get(key) != manifest[key] for key in ('width', 'height')):
        raise ValueError(f'Kích thước file hoặc trang mở lại không khớp cho {fmt}')
    layers = proof.get('layers')
    expected = regions if editable else {}
    if not isinstance(layers, dict) or layers.keys() != expected.keys():
        raise ValueError(f'Layer mở lại không khớp vùng bắt buộc cho {fmt}')
    hidden = []
    for key, row in expected.items():
        layer = layers[key]
        rendered = re.sub(r'\r\n?', '\n', row['renderedText'])
        if not isinstance(layer, dict) or type(layer.get('visible')) is not bool or layer.get('text') != rendered:
            raise ValueError(f'Chữ mở lại bị ẩn hoặc khác nội dung đã dàn trong {fmt} {key}')
        if not layer['visible']:
            if not allow_hidden:
                raise ValueError(f'Chữ mở lại bị ẩn hoặc khác nội dung đã dàn trong {fmt} {key}')
            hidden.append(key[1:])
    result = {'mode': 'type_layers' if editable else 'dimensions_only', 'width': proof['width'],
              'height': proof['height'], 'bytes': size, 'verified_regions': sorted(key[1:] for key in layers)}
    if hidden:
        result['hidden_regions'] = sorted(hidden)
    return result


def _inspect_files(paths, revision, required):
    hashes = {}
    checks = {}
    review = None
    for fmt, path in paths.items():
        if path.is_symlink() or not path.is_file():
            raise ValueError('Thiếu output ' + fmt)
        hashes[fmt] = sha256_file(path)
    for fmt in ('pdf', 'psd'):
        if fmt not in paths:
            continue
        path = _sidecar(paths[fmt])
        if path.is_symlink():
            raise ValueError('Sidecar là symlink')
        try:
            payload = _read_sidecar(path, required)
        except (OSError, TypeError, ValueError) as exc:
            raise ValueError('Thiếu sidecar hợp lệ cho ' + fmt) from exc
        receipt = payload.pop('integrity', None)
        if not isinstance(receipt, dict) or receipt.get('version') != 1:
            raise ValueError('Output cũ chưa có bằng chứng xác minh')
        if receipt.get('revision') != revision:
            raise ValueError('Source, mapping hoặc cấu hình render đã thay đổi')
        if receipt.get('files') != hashes or receipt.get('sidecar') != service.digest(payload):
            raise ValueError('Output hoặc sidecar đã thay đổi; giữ lại để đối soát')
        saved_review = _export_review(payload)
        if checks and saved_review != review:
            raise ValueError('Cảnh báo biên tập giữa các định dạng không khớp')
        review = saved_review
        checks[fmt] = payload.get('native_check', {'mode': 'legacy'})
        if not isinstance(checks[fmt], dict):
            raise ValueError('Biên nhận layer không hợp lệ')
    return {'files': {fmt: str(path) for fmt, path in paths.items()},
            'native_checks': checks, 'export_review': review}


def inspect(request):
    output = _chapter_dir(request)
    paths = _paths(output, request['page_id'], _check_render(request))
    pending = _pending_dir(output, request['page_id'])
    # Legacy/current outputs at other formats or paths are still protected.
    aliases = _paths(output, request['page_id'], ['pdf', 'psd', 'jpg', 'png'])
    present = any(path.exists() or path.is_symlink() or _sidecar(path).exists()
                  or _sidecar(path).is_symlink() for path in aliases.values())
    try:
        page, revision = _current(request)
        if not _complete_mapping(page):
            return {'state': 'attention' if present else 'incomplete', 'reason': 'mapping_incomplete'}
        required = page['required_regions']
        if present:
            try:
                files = _inspect_files(paths, revision, required)
            except (OSError, ValueError):
                if not (pending / 'ready.json').is_file():
                    raise
                files = _finish_pending(pending, paths, revision, required)
            else:
                if not pending.is_symlink() and pending.is_dir():
                    try:
                        if (pending / 'ready.json').is_file():
                            _finish_pending(pending, paths, revision, required)
                        else:
                            _discard_pending(pending, paths)
                    except (OSError, ValueError):
                        pass
        elif pending.is_symlink():
            raise ValueError('Thư mục xuất dở không hợp lệ')
        elif (pending / 'ready.json').is_file():
            files = _finish_pending(pending, paths, revision, required)
        else:
            files = None
            if pending.exists():
                _discard_pending(pending, paths)
        if files is not None:
            if request.get('editable_only') and any(check.get('mode') != 'type_layers'
                                                    for check in files['native_checks'].values()):
                return {'state': 'attention', 'reason': 'Cần mở kiểm lại layer của bản xuất cũ'}
            return {'state': 'verified', 'revision': revision, **files,
                    'required': len(required), 'manifest': page['manifest'],
                    'review': page.get('review', [])}
    except (OSError, ValueError, TypeError) as exc:
        return {'state': 'attention', 'reason': str(exc)}
    result = {'state': 'ready', 'revision': revision, 'mapping_revision': page['integrity_revision']}
    if request.get('include_mapping'):
        result['page'] = page
    return result


def publish(request):
    output = _chapter_dir(request)
    formats = _check_render(request)
    paths = _paths(output, request['page_id'], formats)
    stage = Path(request['stage']).resolve()
    if stage.parent != output or not stage.name.startswith('.mmt-export-') or not stage.is_dir():
        raise ValueError('Thư mục stage không thuộc lượt xuất')
    page, revision = _current(request)
    required = page['required_regions']
    if revision != request['revision'] or not _complete_mapping(page):
        raise ValueError('Nguồn hoặc mapping đổi trong khi xuất; output chưa được công nhận')
    proofs = request['native_verified']
    if request.get('editable_only') and not isinstance(proofs, dict):
        raise ValueError('Cần biên nhận layer riêng cho từng định dạng')
    if not isinstance(proofs, (dict, list)) or sorted(proofs) != sorted(set(formats) & {'pdf', 'psd'}):
        raise ValueError('Chưa xác minh tài liệu Photoshop đã mở lại')
    allow_hidden = request.get('allow_hidden_layers') is True
    if allow_hidden and not ('psd' in formats or request['render'].get('pdfLayers', True) is True):
        raise ValueError('Chữ ẩn cần sửa tay yêu cầu PSD hoặc PDF giữ layer')
    if 'pdf' in formats and 'psd' not in formats and required and request['render'].get('pdfLayers') is False:
        raise ValueError('PDF phẳng cần kèm PSD có layer chữ')
    manifest = read_json(page['manifest']) if isinstance(proofs, dict) else None
    staged = {fmt: stage / path.name for fmt, path in paths.items()}
    hashes = {}
    for fmt, path in staged.items():
        if not path.is_symlink() and not path.exists():
            raise FileNotFoundError(str(path))
        if path.is_symlink() or not path.is_file() or not path.stat().st_size:
            raise ValueError('File stage không hợp lệ: ' + fmt)
        hashes[fmt] = sha256_file(path)
    sidecars = {}
    expected_lettering = None
    for fmt in ('pdf', 'psd'):
        if fmt not in paths:
            continue
        path = _sidecar(staged[fmt])
        if path.is_symlink():
            raise ValueError('Sidecar stage là symlink')
        payload = _read_sidecar(path, required)
        for row in page['mapping']:
            if payload['regions']['$' + row['id']]['text'] != row['display']:
                raise ValueError('Sidecar chứa nội dung khác mapping')
        payload.pop('integrity', None)
        payload.pop('native_check', None)
        lettering = (_export_review(payload), payload['regions'])
        if expected_lettering is not None and lettering != expected_lettering:
            raise ValueError('Cảnh báo hoặc chữ đã dàn giữa các định dạng không khớp')
        expected_lettering = lettering
        if isinstance(proofs, dict):
            payload['native_check'] = _native_check(proofs[fmt], fmt, request['render'], manifest,
                                                    payload['regions'], staged[fmt].stat().st_size,
                                                    allow_hidden=allow_hidden)
        payload['integrity'] = {'version': 1, 'revision': revision, 'files': hashes,
                                'sidecar': service.digest(payload)}
        sidecars[fmt] = payload
    if any(target.exists() or target.is_symlink() for target in _members(paths)):
        raise ValueError('Output đã tồn tại; giữ nguyên để đối soát')
    for fmt, payload in sidecars.items():
        write_json(_sidecar(staged[fmt]), payload)
    pending = _pending_dir(output, request['page_id'])
    if pending.is_symlink():
        raise ValueError('Thư mục xuất dở không hợp lệ')
    if not (pending / 'ready.json').is_file():
        # The Photoshop stage may be deleted as soon as its RPC fails.
        # Keep independent hard links until every public artifact is durable.
        if pending.exists():
            _discard_pending(pending, paths)
        pending.mkdir()
        sync_mode = 'rb+' if os.name == 'nt' else 'rb'
        for source in _members(staged):
            with source.open(sync_mode) as stream:
                os.fsync(stream.fileno())
            os.link(source, pending / source.name)
        write_json(pending / 'ready.json', {'version': 1, 'revision': revision, 'formats': sorted(paths)})
        _sync_directory(pending)
        _sync_directory(output)
    return {'state': 'verified', 'revision': revision, **_finish_pending(pending, paths, revision, required)}


def checkpoint(request):
    if request.get('editable_only'):
        _check_render(request)
        receipt = inspect(request)
        if receipt['state'] != 'verified' or receipt['revision'] != request.get('revision'):
            raise ValueError('Checkpoint cần biên nhận xuất editable đã xác minh')
        # Desktop checkpoints are derived from the publisher, never from
        # a client-supplied list of successful files.
        run_id = request['run_id']
        if not re.fullmatch(r'run_[0-9a-f]+', run_id):
            raise ValueError('Run ID không hợp lệ cho checkpoint')
        path = _chapter_dir(request) / ('desktop_' + run_id + '.json')
        data = read_json(path) if path.is_file() else {'schema': 1, 'run_id': run_id, 'pages': {}}
        data['pages'][request['page_id']] = {
            'revision': receipt['revision'], 'files': {
                fmt: Path(file).name for fmt, file in receipt['files'].items()},
        }
        write_json(path, data)
        _sync_directory(path.parent)
        return {'path': str(path), 'state': 'verified'}
    data = request['value']
    run_id = data.get('run_id')
    if run_id is not None and not re.fullmatch(r'run_[0-9a-f]+', run_id):
        raise ValueError('Run ID không hợp lệ cho checkpoint')
    if Path(data['project']).resolve() != Path(request['project']).resolve():
        raise ValueError('Checkpoint thuộc project khác')
    path = _chapter_dir(request) / ('draft_' + (run_id or 'scan_pending') + '.json')
    if path.is_file() and not path.is_symlink():
        try:
            previous = read_json(path)
        except (OSError, ValueError):
            pass  # Preserve the last known-good backup.
        else:
            if isinstance(previous, dict) and previous.get('project') == data['project']:
                write_json(path.with_name(path.name + '.bak'), previous)
    write_json(path, data)
    _sync_directory(path.parent)
    return {'path': str(path)}
