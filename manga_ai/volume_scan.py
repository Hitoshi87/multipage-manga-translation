"""Prepare a bounded JPEG window in isolation and publish it under the caller's project lock."""
from pathlib import Path
import shutil
import time
import unicodedata
import uuid

from PIL import Image

from .engine import analyse, check_cancel, Cancelled
from .io import read_json, write_json
from .runtime.resources import sha256_file
from .translation import service
from .translation.vision import MAX_PAGES

PAGES_ROOT = Path(__file__).resolve().parents[1] / 'work' / 'pages'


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
        previous = ordinal
        names.add(name)
    return entries


def _native_jpeg_size(path):
    # Photoshop converts gray and CMYK into its working RGB space for the
    # legacy scan. Direct decoding can change OCR on those pages.
    try:
        with Image.open(path) as image:
            if (image.format != 'JPEG' or image.mode != 'RGB'
                    or image.getexif().get(274, 1) != 1):
                return None
            return image.size
    except (OSError, Image.DecompressionBombError):
        return None


def can_scan(path):
    return _native_jpeg_size(path) is not None


def _source(path):
    source = Path(path).resolve(strict=True)
    size = _native_jpeg_size(source)
    if size is None:
        return None
    width, height = size
    if min(width, height) < 1:
        raise ValueError('Kích thước JPEG không hợp lệ')
    return {'path':str(source), 'sha256':sha256_file(source), 'size':[width, height]}


def _verify_source(source, path):
    actual = Path(path).resolve(strict=True)
    if str(actual) != source['path'] or sha256_file(actual) != source['sha256']:
        raise ValueError('JPEG nguồn đã thay đổi; đã giữ checkpoint')


def verify_jpeg(project, page_id, path):
    page = next((p for p in service.load(project)['pages'] if p['page_id'] == page_id), None)
    if not page or not page.get('source_jpeg'):
        raise ValueError('Không tìm thấy JPEG đã xác minh')
    _verify_source(page['source_jpeg'], path)


def stage(entries, settings, scratch, cancel):
    """Worker-only operation. It reads JPEGs and writes a private project, never the live project."""
    staged_project = scratch / 'project.json'
    replies = []
    for entry in entries:
        check_cancel(cancel)
        name, ordinal = entry['page_id'], entry['ordinal']
        reply = {'page_id':name, 'ordinal':ordinal, 'status':'fallback'}
        replies.append(reply)
        try:
            source = _source(entry['input'])
            if source is None:
                continue
            local = scratch / str(ordinal)
            local.mkdir()
            copied = local / 'input.jpg'
            shutil.copyfile(source['path'], copied)
            if sha256_file(copied) != source['sha256']:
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
            source = page['source_jpeg']
            if page['page_id'] in existing or page['ordinal'] in ordinals:
                raise ValueError('Trang đã được index hoặc thứ tự đã đổi trong khi chuẩn bị JPEG')
            manifest = Path(page['manifest'])
            _verify_source(source, source['path'])
            if sha256_file(manifest.parent / 'original.png') != page['image_digest']:
                raise ValueError('Ảnh JPEG đã chuẩn bị bị thay đổi')
            destination = pages_root / ('jpeg_' + uuid.uuid4().hex)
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
    """Check an existing JPEG without opening a Photoshop document or overwriting edits."""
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
                reply.update(status='ready', layout=read_json(manifest).get('layout_model', 'opencv'),
                             timings=page.get('jpeg_prepare_timings', {}))
        except (ValueError, OSError) as error:
            reply.update(status='failed', error=str(error))
    return replies


def public_replies(replies):
    return [{key:value for key,value in reply.items() if key != 'page'} for reply in replies]
