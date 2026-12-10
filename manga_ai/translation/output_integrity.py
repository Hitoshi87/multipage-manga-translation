"""Verification and publication of editable chapter exports."""
from pathlib import Path
import os
import re

from ..io import read_json, write_json
from ..runtime.resources import sha256_file
from . import service


def _formats(render):
    formats = render['formats']
    if (not isinstance(formats, list) or len(formats) != len(set(formats))
            or not set(formats) <= {'pdf', 'psd', 'jpg', 'png'}
            or not set(formats) & {'pdf', 'psd'}):
        raise ValueError('Định dạng đầu ra không hợp lệ')
    return formats


def _paths(output, page_id, formats):
    if not page_id or Path(page_id).name != page_id:
        raise ValueError('Tên trang không hợp lệ')
    stem = re.sub(r'[/:\x00-\x1f]', '_', re.sub(r'\.[^.]+$', '', page_id))
    return {fmt: output / (stem + '.' + fmt) for fmt in formats}


def _sidecar(path):
    return path.with_name(path.name + '.lettering.json')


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
        verify(request['project'], page_id, source)
    source_digest = sha256_file(source)
    revision = service.digest({'page': page['integrity_revision'], 'source': source_digest,
                               'render': request['render']})
    return page, revision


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


def _inspect_files(paths, revision, required):
    hashes = {}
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
    return {fmt: str(path) for fmt, path in paths.items()}


def inspect(request):
    paths = _paths(_chapter_dir(request), request['page_id'], _formats(request['render']))
    # Legacy/current outputs at other formats or paths are still protected.
    aliases = _paths(_chapter_dir(request), request['page_id'], ['pdf', 'psd', 'jpg', 'png'])
    present = any(path.exists() or path.is_symlink() or _sidecar(path).exists()
                  or _sidecar(path).is_symlink() for path in aliases.values())
    try:
        page, revision = _current(request)
        if not _complete_mapping(page):
            return {'state': 'attention' if present else 'incomplete', 'reason': 'mapping_incomplete'}
        if present:
            files = _inspect_files(paths, revision, page['required_regions'])
            return {'state': 'verified', 'revision': revision, 'files': files,
                    'required': len(page['required_regions']), 'manifest': page['manifest'],
                    'review': page.get('review', [])}
    except (OSError, ValueError, TypeError) as exc:
        return {'state': 'attention', 'reason': str(exc)}
    return {'state': 'ready', 'revision': revision, 'mapping_revision': page['integrity_revision']}


def publish(request):
    output = _chapter_dir(request)
    formats = _formats(request['render'])
    paths = _paths(output, request['page_id'], formats)
    stage = Path(request['stage']).resolve()
    if stage.parent != output or not stage.name.startswith('.mmt-export-') or not stage.is_dir():
        raise ValueError('Thư mục stage không thuộc lượt xuất')
    page, revision = _current(request)
    required = page['required_regions']
    if revision != request['revision'] or not _complete_mapping(page):
        raise ValueError('Nguồn hoặc mapping đổi trong khi xuất; output chưa được công nhận')
    if sorted(request['native_verified']) != sorted(set(formats) & {'pdf', 'psd'}):
        raise ValueError('Chưa xác minh tài liệu Photoshop đã mở lại')
    staged = {fmt: stage / path.name for fmt, path in paths.items()}
    hashes = {}
    for fmt, path in staged.items():
        if path.is_symlink() or not path.stat().st_size or not path.is_file():
            raise ValueError('File stage không hợp lệ: ' + fmt)
        hashes[fmt] = sha256_file(path)
    staged_pairs = list(zip(staged.values(), paths.values()))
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
        payload['integrity'] = {'version': 1, 'revision': revision, 'files': hashes,
                                'sidecar': service.digest(payload)}
        write_json(path, payload)
        staged_pairs.append((path, _sidecar(paths[fmt])))
    if any(target.exists() or target.is_symlink() for _, target in staged_pairs):
        raise ValueError('Output đã tồn tại; giữ nguyên để đối soát')
    # Publish without replacing any existing file, even if it appeared after
    # the precheck. A crash before the last receipt leaves a conflict to review.
    linked = []
    try:
        for source, destination in staged_pairs:
            os.link(source, destination)
            linked.append((source, destination))
    except OSError:
        for source, destination in reversed(linked):
            if destination.exists() and os.path.samestat(source.stat(), destination.stat(follow_symlinks=False)):
                destination.unlink()
        raise
    return {'state': 'verified', 'revision': revision,
            'files': _inspect_files(paths, revision, required)}


def checkpoint(request):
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
    return {'path': str(path)}
