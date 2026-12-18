"""Prepare a bounded JPEG or Photoshop-snapshot window in isolation and publish it under the caller's project lock."""
import hashlib
import json
from pathlib import Path
import shutil
import time
import unicodedata
import uuid
import warnings

from PIL import Image

from .engine import analyse, check_cancel, Cancelled
from .io import read_json, write_json
from .runtime.resources import sha256_file
from .translation import service
from .translation.vision import MAX_PAGES

PAGES_ROOT = Path(__file__).resolve().parents[1] / 'work' / 'pages'
DEFAULT_SCAN_AHEAD_MAX_ITEMS = 1
DEFAULT_SCAN_AHEAD_BYTE_BUDGET = 128 * 1024 * 1024


def batch_entries(entries):
    if not isinstance(entries, list) or not 1 <= len(entries) <= MAX_PAGES:
        raise ValueError('Cần 1–4 trang JPEG để chuẩn bị')
    previous = 0
    names = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError('Trang JPEG không hợp lệ')
        path, name, ordinal = (entry.get(key) for key in ('input', 'page_id', 'ordinal'))
        if (not isinstance(path, str) or not isinstance(name, str) or not name or name in names
                or Path(path).suffix.lower() not in ('.jpg', '.jpeg')
                or unicodedata.normalize('NFC', Path(path).name) != unicodedata.normalize('NFC', name)
                or type(ordinal) is not int or ordinal <= previous):
            raise ValueError('Tên hoặc thứ tự trang JPEG không hợp lệ')
        input_kind = entry.get('input_kind', 'jpeg')
        if input_kind not in ('jpeg', 'snapshot'):
            raise ValueError('Loại đầu vào quét không được hỗ trợ')
        if input_kind == 'snapshot':
            snap = entry.get('snapshot')
            if not isinstance(snap, str) or not snap or Path(snap).suffix.lower() != '.png':
                raise ValueError('Đường dẫn snapshot PNG không hợp lệ')
            size = entry.get('size')
            if size is not None:
                if (not isinstance(size, (list, tuple)) or len(size) != 2
                        or any(type(v) is not int or v < 1 for v in size)):
                    raise ValueError('Kích thước snapshot không hợp lệ')
            orientation = entry.get('orientation')
            if orientation is not None and (type(orientation) is not int or not 1 <= orientation <= 8):
                raise ValueError('Định hướng snapshot không hợp lệ')
            for digest_key in ('source_sha256', 'snapshot_sha256'):
                val = entry.get(digest_key)
                if val is not None and (not isinstance(val, str) or not val):
                    raise ValueError('Digest snapshot không hợp lệ')
            for text_key in ('color_mode', 'color_profile'):
                val = entry.get(text_key)
                if val is not None and not isinstance(val, str):
                    raise ValueError('Metadata màu snapshot không hợp lệ')
        previous = ordinal
        names.add(name)
    return entries


def _png_bytes_per_channel(path):
    with Path(path).open('rb') as source:
        header = source.read(25)
    if len(header) < 25 or header[:8] != b'\x89PNG\r\n\x1a\n' or header[12:16] != b'IHDR':
        raise ValueError('PNG header không hợp lệ')
    bit_depth = header[24]
    if bit_depth not in (1, 2, 4, 8, 16):
        raise ValueError('Bit depth PNG không hợp lệ')
    return (bit_depth + 7) // 8


def estimate_decoded_bytes(path, *, channels=4):
    """Estimate decoded bitmap bytes from image header without decoding pixels."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(path) as image:
                width, height = image.size
                if min(width, height) < 1:
                    return None
                mode = image.mode
                fmt = image.format
                ch = max(len(image.getbands()), int(channels), 1)
                bpc = 4 if mode in ('I', 'F') else (2 if '16' in mode else 1)
                if fmt == 'PNG':
                    bpc = max(bpc, _png_bytes_per_channel(path))
                return {
                    'width': int(width),
                    'height': int(height),
                    'mode': mode,
                    'format': fmt,
                    'channels': ch,
                    'bytes_per_channel': bpc,
                    'decoded_bytes': int(width) * int(height) * ch * bpc,
                }
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        return None


def _native_jpeg_size(path):
    # Direct Pillow decoding supports RGB and Grayscale ('L') JPEGs without EXIF
    # rotation (engine.read_image promotes 'L' to 3-channel RGB without Photoshop's
    # working-space gamma transform). CMYK and rotated JPEGs still route via Photoshop.
    try:
        with Image.open(path) as image:
            if (image.format != 'JPEG' or image.mode not in ('RGB', 'L')
                    or image.getexif().get(274, 1) != 1):
                return None
            return image.size
    except (OSError, Image.DecompressionBombError):
        return None


def _jpeg_header(path):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(path) as image:
                if image.format != 'JPEG':
                    return None
                width, height = image.size
                if min(width, height) < 1:
                    return None
                orientation = int(image.getexif().get(274, 1) or 1)
                return {'size': [int(width), int(height)], 'mode': image.mode, 'orientation': orientation}
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        return None


def _native_snapshot_size(path):
    info = estimate_decoded_bytes(path, channels=3)
    if not info or info['format'] != 'PNG' or info['mode'] not in ('RGB', 'L') or info['bytes_per_channel'] != 1:
        return None
    return (info['width'], info['height'])


def can_scan(path):
    return _native_jpeg_size(path) is not None


def can_scan_entry(entry):
    if not isinstance(entry, dict):
        return False
    input_kind = entry.get('input_kind', 'jpeg')
    if input_kind == 'snapshot':
        return (_jpeg_header(entry.get('input')) is not None
                and _native_snapshot_size(entry.get('snapshot')) is not None)
    return can_scan(entry.get('input'))


def _settings_digest(settings):
    canonical = {
        'lang': settings.get('lang'),
        'rtl': bool(settings.get('rtl')),
        'psm': settings.get('psm'),
        'detector': settings.get('detector'),
        'layout': settings.get('layout'),
        'detail': settings.get('detail'),
    }
    raw = json.dumps(canonical, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(raw).hexdigest()


def _copy_and_sha256(src, dst, chunk_size=1024 * 1024, label='Tệp nguồn'):
    """Stream-copy src to dst while computing SHA-256 in a single disk read pass,
    with fstat/lstat TOCTOU guard against concurrent modification or replacement."""
    import os
    import stat as stat_mod
    src_path = Path(src)
    digest = hashlib.sha256()
    copied_bytes = 0
    with src_path.open('rb') as source:
        st_before = os.fstat(source.fileno())
        before_sig = (st_before.st_dev, st_before.st_ino, st_before.st_size, st_before.st_mtime_ns)
        with Path(dst).open('wb') as target:
            while True:
                chunk = source.read(chunk_size)
                if not chunk:
                    break
                copied_bytes += len(chunk)
                digest.update(chunk)
                target.write(chunk)
        st_fd_after = os.fstat(source.fileno())
    st_path_after = os.lstat(src_path)
    if (stat_mod.S_ISLNK(st_path_after.st_mode)
            or copied_bytes != st_before.st_size
            or (st_fd_after.st_dev, st_fd_after.st_ino, st_fd_after.st_size, st_fd_after.st_mtime_ns) != before_sig
            or (st_path_after.st_dev, st_path_after.st_ino, st_path_after.st_size, st_path_after.st_mtime_ns) != before_sig):
        raise ValueError(f'{label} đổi trong khi sao chép')
    return digest.hexdigest()


def _source(path, *, compute_sha256=True):
    source = Path(path).resolve(strict=True)
    size = _native_jpeg_size(source)
    if size is None:
        return None
    width, height = size
    if min(width, height) < 1:
        raise ValueError('Kích thước JPEG không hợp lệ')
    digest = sha256_file(source) if compute_sha256 else None
    return {'path':str(source), 'sha256':digest, 'size':[width, height]}


def _snapshot_provenance(entry, settings, *, hash_snapshot=True):
    source_path = Path(entry['input']).resolve(strict=True)
    jpeg = _jpeg_header(source_path)
    if jpeg is None:
        raise ValueError('JPEG nguồn của snapshot không hợp lệ')
    source_sha256 = sha256_file(source_path)
    if entry.get('source_sha256') and entry['source_sha256'] != source_sha256:
        raise ValueError('JPEG nguồn đã thay đổi trước khi nhận snapshot')

    snapshot_path = Path(entry['snapshot']).resolve(strict=True)
    snap_size = _native_snapshot_size(snapshot_path)
    if snap_size is None:
        raise ValueError('Snapshot phải là ảnh PNG RGB hoặc Grayscale 8-bit hợp lệ')
    snap_w, snap_h = snap_size
    if entry.get('size') is not None and list(entry['size']) != [snap_w, snap_h]:
        raise ValueError('Kích thước snapshot không khớp metadata')

    exif_orientation = jpeg['orientation']
    expected_size = [jpeg['size'][1], jpeg['size'][0]] if exif_orientation in (5, 6, 7, 8) else jpeg['size']
    if [snap_w, snap_h] != expected_size:
        raise ValueError('Kích thước snapshot không khớp JPEG nguồn theo định hướng EXIF')

    snapshot_sha256 = sha256_file(snapshot_path) if hash_snapshot else entry.get('snapshot_sha256')
    if hash_snapshot and entry.get('snapshot_sha256') and entry['snapshot_sha256'] != snapshot_sha256:
        raise ValueError('Snapshot đã thay đổi trước khi xử lý')

    return {
        'kind': 'photoshop_snapshot',
        'path': str(source_path),
        'sha256': source_sha256,
        'snapshot_sha256': snapshot_sha256,
        'size': [snap_w, snap_h],
        'source_size': jpeg['size'],
        'orientation': int(exif_orientation),
        'color_mode': str(entry.get('color_mode') or jpeg['mode']),
        'color_profile': str(entry.get('color_profile') or ''),
        'settings_digest': _settings_digest(settings),
        'ordinal': int(entry['ordinal']),
    }


def _verify_source(source, path):
    actual = Path(path).resolve(strict=True)
    if str(actual) != source['path'] or sha256_file(actual) != source['sha256']:
        raise ValueError('JPEG nguồn đã thay đổi; đã giữ checkpoint')
    return source['sha256']


def verify_jpeg(project, page_id, path):
    page = next((p for p in service.load(project)['pages'] if p['page_id'] == page_id), None)
    if not page or not page.get('source_jpeg'):
        raise ValueError('Không tìm thấy JPEG đã xác minh')
    return _verify_source(page['source_jpeg'], path)


def verify_snapshot(project, page_id, path):
    page = next((p for p in service.load(project)['pages'] if p['page_id'] == page_id), None)
    if not page or not page.get('source_snapshot'):
        raise ValueError('Không tìm thấy snapshot đã xác minh')
    source_digest = _verify_source(page['source_snapshot'], path)
    manifest = Path(page['manifest'])
    if sha256_file(manifest.parent / 'original.png') != page['image_digest']:
        raise ValueError('Ảnh snapshot đã OCR thay đổi; đã giữ checkpoint')
    return source_digest


def stage(entries, settings, scratch, cancel):
    """Worker-only operation. It reads JPEGs or Photoshop snapshots and writes a private project, never the live project."""
    staged_project = scratch / 'project.json'
    replies = []
    for entry in entries:
        check_cancel(cancel)
        name, ordinal = entry['page_id'], entry['ordinal']
        input_kind = entry.get('input_kind', 'jpeg')
        reply = {'page_id':name, 'ordinal':ordinal, 'status':'fallback'}
        if input_kind == 'snapshot':
            reply['input_kind'] = 'snapshot'
        replies.append(reply)
        try:
            if input_kind == 'snapshot':
                provenance = _snapshot_provenance(entry, settings, hash_snapshot=False)
                local = scratch / str(ordinal)
                local.mkdir()
                copied = local / 'input.png'
                copied_sha256 = _copy_and_sha256(entry['snapshot'], copied, label='Snapshot')
                if provenance['snapshot_sha256'] and copied_sha256 != provenance['snapshot_sha256']:
                    raise ValueError('Snapshot đổi trong khi sao chép')
                provenance['snapshot_sha256'] = copied_sha256
                try:
                    with Image.open(copied) as decoded:
                        if list(decoded.size) != provenance['size']:
                            raise ValueError('Kích thước snapshot đổi trong khi sao chép')
                        decoded.load()
                except (OSError, ValueError, SyntaxError) as decode_err:
                    raise ValueError(f'Snapshot PNG bị hỏng: {decode_err}') from decode_err
                start = time.monotonic()
                scan = analyse(copied, local, settings['lang'], settings['rtl'], settings['psm'], cancel,
                               settings['detector'], settings['layout'], settings['detail'], skip_tesseract=True)
                check_cancel(cancel)
                manifest_path = Path(scan['manifest'])
                manifest = read_json(manifest_path)
                if [manifest['width'], manifest['height']] != provenance['size']:
                    raise ValueError('Kích thước manifest khác snapshot Photoshop')
                manifest.update(
                    input=provenance['path'],
                    input_kind='photoshop_snapshot',
                    engine_selection=settings.get('engine'),
                    ui_version=settings.get('ui_version'),
                )
                write_json(manifest_path, manifest)
                service.index_page(staged_project, manifest_path, name, ordinal)
                scan_seconds = time.monotonic() - start
                start = time.monotonic()
                service.auto_ocr_page(staged_project, name, cancel)
                timing = {'scan':scan_seconds, 'baberu':time.monotonic() - start}
                check_cancel(cancel)
                page = next(p for p in service.load(staged_project)['pages'] if p['page_id'] == name)
                page.pop('source_jpeg', None)
                page.update(source_snapshot=provenance, snapshot_prepare_timings=timing)
                copied.unlink()
                reply.update(status='ready', input_kind='snapshot', page=page,
                             layout=manifest.get('layout_model', 'opencv'), timings=timing)
                continue

            source = _source(entry['input'], compute_sha256=False)
            if source is None:
                continue
            local = scratch / str(ordinal)
            local.mkdir()
            copied = local / 'input.jpg'
            source['sha256'] = _copy_and_sha256(source['path'], copied, label='JPEG nguồn')
            copied_size = _native_jpeg_size(copied)
            if copied_size is None or list(copied_size) != source['size']:
                raise ValueError('JPEG nguồn đổi trong khi sao chép')
            start = time.monotonic()
            scan = analyse(copied, local, settings['lang'], settings['rtl'], settings['psm'], cancel,
                           settings['detector'], settings['layout'], settings['detail'], skip_tesseract=True)
            check_cancel(cancel)
            manifest_path = Path(scan['manifest'])
            manifest = read_json(manifest_path)
            if [manifest['width'], manifest['height']] != source['size']:
                raise ValueError('Kích thước manifest khác JPEG nguồn')
            manifest.update(input=source['path'], engine_selection=settings.get('engine'), ui_version=settings.get('ui_version'))
            write_json(manifest_path, manifest)
            service.index_page(staged_project, manifest_path, name, ordinal)
            scan_seconds = time.monotonic() - start
            start = time.monotonic()
            service.auto_ocr_page(staged_project, name, cancel)
            timing = {'scan':scan_seconds, 'baberu':time.monotonic() - start}
            check_cancel(cancel)
            page = next(p for p in service.load(staged_project)['pages'] if p['page_id'] == name)
            page.update(source_jpeg=source, jpeg_prepare_timings=timing)
            copied.unlink()
            reply.update(status='ready', page=page, layout=manifest.get('layout_model', 'opencv'), timings=timing)
        except Cancelled:
            raise
        except (OSError, ValueError, RuntimeError) as error:
            check_cancel(cancel)
            reply.update(status='failed', error=str(error))
    return replies


def publish(project, replies, cancel, *, pages_root=None):
    """Foreground operation. The bridge must hold the live project lock."""
    pages_root = PAGES_ROOT if pages_root is None else pages_root
    check_cancel(cancel)
    state = service.load(project)
    existing = {p['page_id']:p for p in state['pages']}
    ordinals = {p['ordinal']:p['page_id'] for p in state['pages']}
    moved = []
    try:
        for reply in replies:
            if reply['status'] != 'ready':
                continue
            page = reply['page']
            has_jpeg = bool(page.get('source_jpeg'))
            has_snap = bool(page.get('source_snapshot'))
            if has_jpeg == has_snap:
                raise ValueError('Provenance nguồn trang không hợp lệ (phải là JPEG hoặc snapshot)')
            source = page['source_snapshot'] if has_snap else page['source_jpeg']
            if page['page_id'] in existing or page['ordinal'] in ordinals:
                raise ValueError('Trang đã được index hoặc thứ tự đã đổi trong khi chuẩn bị JPEG')
            if has_snap and page['ordinal'] != source.get('ordinal'):
                raise ValueError('Thứ tự trang snapshot không khớp provenance')
            manifest = Path(page['manifest'])
            _verify_source(source, source['path'])
            if sha256_file(manifest.parent / 'original.png') != page['image_digest']:
                raise ValueError('Ảnh đã chuẩn bị bị thay đổi')
            prefix = 'snap_' if has_snap else 'jpeg_'
            destination = pages_root / (prefix + uuid.uuid4().hex)
            manifest.parent.rename(destination)
            moved.append(destination)
            page['manifest'] = str(destination / manifest.name)
            state['pages'].append(page)
            ordinals[page['ordinal']] = page['page_id']
        check_cancel(cancel)
        if moved:
            state['pages'].sort(key=lambda page: page['ordinal'])
            service.save(project, state)
    except BaseException:
        for folder in moved:
            shutil.rmtree(folder, ignore_errors=True)
        raise


def existing_replies(project, entries):
    """Check an existing JPEG or Photoshop-snapshot page without opening Photoshop or overwriting edits."""
    existing = {p['page_id']:p for p in service.load(project)['pages']}
    replies = {}
    for entry in entries:
        name, ordinal = entry['page_id'], entry['ordinal']
        if name not in existing:
            continue
        page = existing[name]
        reply = {'page_id':name, 'ordinal':ordinal, 'status':'fallback'}
        replies[name] = reply
        try:
            if page['ordinal'] != ordinal:
                raise ValueError('Thứ tự trang JPEG đã thay đổi')
            if page.get('source_jpeg'):
                _verify_source(page['source_jpeg'], entry['input'])
                manifest = Path(page['manifest'])
                if sha256_file(manifest.parent / 'original.png') != page['image_digest']:
                    raise ValueError('Ảnh đã OCR thay đổi; đã giữ checkpoint')
                stored = read_json(manifest)
                reply.update(status='ready', layout=stored.get('layout_model', 'opencv'),
                             checkpoint_detail=stored.get('detection_detail', 'standard'),
                             timings=page.get('jpeg_prepare_timings', {}))
            elif page.get('source_snapshot'):
                _verify_source(page['source_snapshot'], entry['input'])
                manifest = Path(page['manifest'])
                if sha256_file(manifest.parent / 'original.png') != page['image_digest']:
                    raise ValueError('Ảnh snapshot đã OCR thay đổi; đã giữ checkpoint')
                stored = read_json(manifest)
                reply.update(status='ready', input_kind='snapshot',
                             layout=stored.get('layout_model', 'opencv'),
                             checkpoint_detail=stored.get('detection_detail', 'standard'),
                             timings=page.get('snapshot_prepare_timings', {}))
        except (ValueError, OSError) as error:
            reply.update(status='failed', error=str(error))
    return replies


def public_replies(replies):
    return [{key:value for key,value in reply.items() if key != 'page'} for reply in replies]
