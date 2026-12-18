"""Opt-in page evidence. All geometry here is in original image pixels."""
import atexit
import os
import shutil
import threading
import uuid
from pathlib import Path
import subprocess
import tempfile
import time

import cv2
import numpy as np

from .runtime.resources import sha256_file

REVISION = '68077eb09401a46e548190ff2786bd405113ea8b'
SHA256 = '03de2f77281974f5084cdd8652ace2b55dc15ac0378aed66654e62537cdda255'
HOME = Path(__file__).resolve().parents[1] / 'models' / 'koharu_highres'
PYTHON = HOME / 'runtime' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
WEIGHTS = HOME / 'model.safetensors'
CLASSES = ('text', 'sfx', 'balloon', 'panel')


_IDLE_SECONDS = 45
_lock = threading.RLock()
_session = None


def _canvas(rgb):
    h, w = rgb.shape[:2]
    scale = 1920 / max(w, h)
    width, height = max(1, round(w*scale)), max(1, round(h*scale))
    canvas = np.full((1920, 1920, 3), 255, np.uint8)
    cv2.resize(rgb, (width, height), dst=canvas[:height, :width],
               interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)
    return canvas


class _Worker:
    def __init__(self):
        self.timer = None
        self.home = tempfile.TemporaryDirectory(prefix='mmt_highres_')
        self.log = tempfile.TemporaryFile()
        try:
            self.proc = subprocess.Popen(
                [PYTHON, '-I', Path(__file__).with_name('koharu_worker.py'), WEIGHTS],
                stdin=subprocess.PIPE, stdout=self.log, stderr=self.log, cwd=self.home.name)
        except BaseException:
            self.log.close()
            self.home.cleanup()
            raise

    def close(self):
        if self.timer:
            self.timer.cancel()
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait()
        self.proc.stdin.close()
        self.log.close()
        self.home.cleanup()

    def run(self, rgb, cancel, started):
        from .engine import check_cancel
        job = uuid.uuid4().hex
        directory = Path(self.home.name) / job
        directory.mkdir()
        output = directory / 'detections.npz'
        np.save(directory / 'image.npy', _canvas(rgb), allow_pickle=False)
        self.proc.stdin.write((job+'\n').encode('ascii'))
        self.proc.stdin.flush()
        while not output.exists():
            check_cancel(cancel)
            if self.proc.poll() is not None:
                self.log.seek(0)
                raise RuntimeError('HighRes: ' + self.log.read().decode(errors='replace')[-680:])
            if time.monotonic() - started > 240:
                raise TimeoutError('HighRes vượt 240 giây')
            time.sleep(.05)
        check_cancel(cancel)
        with np.load(output, allow_pickle=False) as raw:
            page = decode(raw, rgb.shape[1], rgb.shape[0])
            page['forward_seconds'] = round(float(raw['forward']), 3)
        shutil.rmtree(directory)
        return page


def release_worker():
    global _session
    with _lock:
        if _session is None:
            return False
        worker, _session = _session, None
        worker.close()
        return True


def _expire():
    with _lock:
        # An old timer may have fired while the next page held the lock.
        if _session and _session.timer is threading.current_thread():
            release_worker()


atexit.register(release_worker)


def detect(rgb, cancel=None):
    """Reuse weights only. Page pixels and model outputs are never cached."""
    global _session
    from .engine import check_cancel
    started = time.monotonic()
    with _lock:
        check_cancel(cancel)
        if not PYTHON.is_file() or not WEIGHTS.is_file():
            release_worker()
            raise RuntimeError('Thiếu runtime hoặc sai model HighRes. Chạy scripts/setup_koharu_highres.py')
        if _session and _session.proc.poll() is not None:
            release_worker()
        warm = _session is not None
        if not warm:
            if sha256_file(WEIGHTS) != SHA256:
                raise RuntimeError('Thiếu runtime hoặc sai model HighRes. Chạy scripts/setup_koharu_highres.py')
            _session = _Worker()
        elif _session.timer:
            _session.timer.cancel()
        try:
            page = _session.run(rgb, cancel, started)
            page['warm_worker'] = warm
            page['seconds'] = round(time.monotonic() - started, 3)
            _session.timer = threading.Timer(_IDLE_SECONDS, _expire)
            _session.timer.daemon = True
            _session.timer.start()
            return page
        except BaseException:
            release_worker()
            raise


def coverage(a, b):
    x, y, w, h = a
    u, v, p, q = b
    return (max(0, min(x+w, u+p)-max(x, u)) *
            max(0, min(y+h, v+q)-max(y, v))) / max(1, w*h)


def duplicate(a, b):
    small, large = sorted((coverage(a, b), coverage(b, a)))
    return small >= .70 and large >= .82


def _title_candidate(item, size):
    """Require a substantial line of distinct glyphs above the page body."""
    if not size or item['confidence'] < .18:
        return False
    width, height = size
    _, y, w, h = item['box']
    if not (y+h < .08*height and .012*height <= h <= .05*height
            and w >= .10*width and 3*h <= w <= 20*h):
        return False
    spans = []
    for polygon in item['polygons']:
        if len(polygon) < 3:
            continue
        xs, ys = zip(*polygon)
        if max(ys)-min(ys) >= .4*h:
            spans.append((min(xs), max(xs)))
    return (len(spans) >= 3 and
            max(end for _, end in spans) - min(start for start, _ in spans) >= .6*w)


def decode(raw, width, height):
    """Map the white-padded square back to page space. Keep non-rectangular contours."""
    side = max(width, height)
    page = dict(revision=REVISION, duplicates=0, **{k: [] for k in CLASSES})
    for label, score, coords, logits in zip(raw['labels'], raw['scores'], raw['boxes'], raw['masks']):
        kind = CLASSES[int(label)]
        cx, cy, bw, bh = (float(v) * side for v in coords)
        x, y = max(0, round(cx-bw/2)), max(0, round(cy-bh/2))
        w, h = min(width, round(cx+bw/2))-x, min(height, round(cy+bh/2))-y
        if min(w, h) < 4:
            continue
        box = [x, y, w, h]
        if any(duplicate(box, obj['box']) for obj in page[kind]):
            page['duplicates'] += 1
            continue
        # Resample only this ROI. Allocating 160 full-page masks is prohibitive.
        step = logits.shape[0] / side
        transform = np.float32([[step, 0, (x+.5)*step-.5], [0, step, (y+.5)*step-.5]])
        local = cv2.warpAffine(logits.astype(np.float32), transform, (w, h),
                               flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                               borderMode=cv2.BORDER_REPLICATE)
        contours, _ = cv2.findContours((local > 0).astype(np.uint8), cv2.RETR_EXTERNAL,
                                       cv2.CHAIN_APPROX_SIMPLE, offset=(x, y))
        polygons = []
        for c in sorted(contours, key=cv2.contourArea, reverse=True)[:128]:
            poly = cv2.approxPolyDP(c, 1., True).reshape(-1, 2)
            if len(poly) >= 3:
                polygons.append(poly.tolist())
        item = dict(box=box, confidence=round(float(score), 4), polygons=polygons)
        if kind == 'text' and score <= .25 and not _title_candidate(item, (width, height)):
            continue
        page[kind].append(item)
    for t in page['text']:
        t['ambiguous_sfx'] = any(coverage(t['box'], s['box']) > .65 for s in page['sfx'])
    return page


def extra_regions(page, regions, size=None):
    from .comic_text_ai import uncovered_regions
    proposed = []
    for item in page['text']:
        box = item['box']
        x, y, w, h = box
        if item['ambiguous_sfx'] or min(w,h) < 10:
            continue
        if size and w*h > .20*size[0]*size[1]:
            continue
        thin_margin = size and w > 6*h and (y+h < .08*size[1] or y > .92*size[1])
        if (thin_margin or item['confidence'] < .35) and not _title_candidate(item, size):
            continue
        if not item['polygons'] and item['confidence'] < .60:
            continue
        if any(coverage(r['box'], box) >= .8 for r in regions + proposed):
            continue
        inside = any(coverage(box, b['box']) >= .8 for b in page['balloon'])
        proposed.append(dict(box=box, confidence=item['confidence'],
                             kind='in_bubble' if inside else 'free_text'))
    added = uncovered_regions(proposed, regions)
    for r in added:
        r['proposal_model'] = 'koharu_highres'
        r['warnings'] = ['HighRes phát hiện thêm chữ, cần duyệt OCR và clean tay']
    page['added'] = len(added)
    return added


def paint(items, box):
    x, y, w, h = box
    mask = np.zeros((h, w), np.uint8)
    for item in items:
        if coverage(box, item['box']):
            for p in item['polygons']:
                cv2.fillPoly(mask, [np.asarray(p, np.int32)], 255, offset=(-x, -y))
    return mask


def foreign_mask(page, region, *, ocr=False):
    box = region['box']
    own = [t for t in page['text'] if t.get('owner') == region['id']]
    if ocr and not own:
        return None
    if ocr:
        # Leave unowned/orphan text untouched in OCR crops so stray glyph boxes inside
        # a bubble are not blanked out; clean conflict checks (ocr=False) stay strict.
        others = [t for t in page['text'] if t.get('owner') and t['owner'] != region['id']]
    else:
        others = [t for t in page['text'] if t.get('owner') != region['id']]
    others.extend(page['sfx'])
    if not any(coverage(box, t['box']) for t in others):
        return None
    mask = paint(others, box)
    if ocr:
        for t in own:
            x, y, w, h = t['box']
            x -= box[0]
            y -= box[1]
            cv2.rectangle(mask, (x-2, y-2), (x+w+1, y+h+1), 0, -1)
    return mask > 0


def ocr_input(crop, manifest, region):
    page = manifest.get('koharu_highres')
    if not page:
        return crop
    mask = foreign_mask(page, region, ocr=True)
    if mask is None or mask.shape != crop.shape[:2] or not mask.any() or mask.mean() > .35:
        return crop
    result = crop.copy()
    mask_u8 = mask.astype(np.uint8)
    ring = (cv2.dilate(mask_u8, np.ones((9, 9), np.uint8)) > 0) & (~mask)
    if np.count_nonzero(ring) >= 16:
        result[mask] = np.median(crop[ring], axis=0)
    else:
        result[mask] = np.median(crop[~mask], axis=0)
    return result


def _style(rgb, t):
    x, y, w, h = t['box']
    crop = rgb[y:y+h, x:x+w]
    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
    support = paint([t], t['box']) > 0
    if not support.any():
        return
    light = np.median(gray) > 127
    _, ink = cv2.threshold(gray, 0, 255, cv2.THRESH_OTSU |
                           (cv2.THRESH_BINARY_INV if light else cv2.THRESH_BINARY))
    ink[~support] = 0
    points = cv2.findNonZero(ink)
    if points is None or len(points) < 12 or ink.all():
        return
    stats = cv2.connectedComponentsWithStats(ink)[2][1:]
    sizes = [max(int(a), int(b)) for _, _, a, b, area in stats if area >= 8 and min(a, b) >= 2]
    angle = cv2.minAreaRect(points)[2]
    t['style_hint'] = dict(ink_rgb=np.median(crop[ink > 0], axis=0).astype(int).tolist(),
                           paper_rgb=np.median(crop[ink == 0], axis=0).astype(int).tolist(),
                           component_px=round(float(np.percentile(sizes, 80)), 1) if sizes else None,
                           tilt_deg=round((angle+45) % 90-45, 1))


def split_rooms(balloon, pair):
    """Two text anchors and a genuine neck, otherwise keep the existing layout."""
    x, y, w, h = balloon['box']
    body = paint([balloon], balloon['box'])
    for axis in (1, 0):
        a, b = sorted(pair, key=lambda t: t['box'][axis])
        origin = (x, y)[axis]
        start = a['box'][axis] + a['box'][axis+2] - origin
        end = b['box'][axis] - origin
        if end-start < 3 or start < 10 or end > (w, h)[axis]-10:
            continue
        widths = np.count_nonzero(body, axis=axis)
        cut = start + int(np.argmin(widths[start:end]))
        peak = min(widths[:start].max(), widths[end:].max())
        if peak < 24 or not 0 < widths[cut] < .70 * peak:
            continue
        from .engine import safe_rectangle, bubble_shape
        rooms = {}
        for t, lo, hi in ((a, 0, cut), (b, cut+1, len(widths))):
            local = body.copy()
            view = local if axis else local.T
            view[:lo] = 0
            view[hi:] = 0
            u, v, p, q = t['box']
            cx, cy = u+p//2-x, v+q//2-y
            if not (0 <= cx < w and 0 <= cy < h and local[cy, cx]):
                break
            cv2.floodFill(local, None, (cx, cy), 128)
            local = cv2.inRange(local, 128, 128)
            rect = safe_rectangle(local)
            if not rect or min(rect[2:]) < 18:
                break
            safe = [x+rect[0], y+rect[1], *rect[2:]]
            _, shape = bubble_shape(dict(box=balloon['box'], safe=safe, interior=local))
            if not shape or len(shape['rows']) < 12:
                break
            rooms[t['owner']] = shape
        if len(rooms) == 2:
            return rooms
    return {}


def annotate(page, regions, rgb):
    by_id = {r['id']: r for r in regions}
    for t in page['text']:
        if t['ambiguous_sfx'] or not t['polygons']:
            continue
        candidates = [r for r in regions if coverage(t['box'], r['box']) >= .82]
        if not candidates:
            continue
        candidates.sort(key=lambda r: r['box'][2]*r['box'][3])
        if len(candidates) > 1 and duplicate(candidates[0]['box'], candidates[1]['box']):
            continue
        t['owner'] = candidates[0]['id']
        _style(rgb, t)
    page['rooms'] = 0
    for balloon in page['balloon']:
        texts = [t for t in page['text'] if coverage(t['box'], balloon['box']) >= .88]
        if len(texts) != 2 or not all(t.get('owner') for t in texts):
            continue
        if texts[0]['owner'] == texts[1]['owner']:
            continue
        rooms = split_rooms(balloon, texts)
        if rooms and all((coverage(shape['box'], by_id[rid]['box']) >= .95
                          or coverage(by_id[rid]['box'], shape['box']) >= .90)
                         and not by_id[rid].get('room_shape') for rid, shape in rooms.items()):
            for rid, shape in rooms.items():
                by_id[rid]['room_shape'] = shape
            page['rooms'] += len(rooms)
    for r in regions:
        foreign = foreign_mask(page, r)
        if foreign is not None and np.any(foreign & (r['_mask'] > 0)):
            r['highres_conflict'] = True
            r['auto_clean'] = False
            r['warnings'].append('HighRes phát hiện mask chạm SFX hoặc chữ vùng khác')


def protected_pixels(manifest, selected):
    """Final veto on experimental clean, including inpaint halos outside boxes."""
    page = manifest['koharu_highres']
    denied = {r['id'] for r in manifest['regions']
              if r.get('proposal_model') == 'koharu_highres' or r.get('highres_conflict')}
    items = list(page['sfx'])
    items.extend(t for t in page['text'] if t.get('owner') not in set(selected) - denied)
    mask = paint(items, (0, 0, manifest['width'], manifest['height']))
    for r in manifest['regions']:
        if r['id'] in denied:
            x, y, w, h = r['box']
            mask[y:y+h, x:x+w] = 255
    return mask > 0


def panel_inpaint(rgb, mask, page, infer, cancel):
    """Give LaMa original context from a single panel for fully contained components."""
    result = rgb.copy()
    remaining = mask.copy()
    panels = sorted(page['panel'], key=lambda p: p['box'][2] * p['box'][3])
    for panel in panels:
        x, y, w, h = panel['box']
        if min(w, h) < 80:
            continue
        sl = np.s_[y:y+h, x:x+w]
        local = remaining[sl]
        if not local.any():
            continue
        interior = cv2.erode(paint([panel], panel['box']), np.ones((5, 5), np.uint8),
                             borderType=cv2.BORDER_CONSTANT, borderValue=0)
        count, labels = cv2.connectedComponents((local > 0).astype(np.uint8))
        keep = np.ones(count, dtype=bool)
        keep[0] = False
        keep[labels[interior == 0]] = False
        active = keep[labels]
        if active.any():
            patch = infer(rgb[sl], np.where(active, local, 0), cancel)
            result[sl][active] = patch[active]
            local[active] = 0
    if remaining.any():
        other = infer(rgb, remaining, cancel)
        result[remaining > 0] = other[remaining > 0]
    return result
