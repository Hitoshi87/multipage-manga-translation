"""Full-resolution glyph completion and bounded local reconstruction.

No generative inference on an entire downsampled manga page. White backgrounds
are deterministic; textured pixels are sent to the chosen inpainting backend.
"""
import cv2
import numpy as np


def text_window(box, width, height):
    x, y, w, h = box
    pad = max(3, round(min(w, h)*.06))
    return max(0, x-pad), max(0, y-pad), min(width, x+w+pad), min(height, y+h+pad)


def complete_glyphs(rgb, mask, detections, *, dilate=True):
    """Extend detected strokes to full connected glyphs, never long borders."""
    source = (mask > 0).astype(np.uint8)
    result = source.copy()
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    h, w = gray.shape
    for d in detections:
        if d['confidence'] < .85:
            continue
        x0, y0, x1, y1 = text_window(d['box'], w, h)
        local = gray[y0:y1, x0:x1]
        if not local.size:
            continue
        seed = result[y0:y1, x0:x1]
        evidence = source[y0:y1, x0:x1]
        bright = local[local >= 180]
        paper = float(np.median(bright)) if bright.size else float(np.median(local))
        thresh = min(235.0, max(140.0, paper - 20.0))
        n, labels, stats, _ = cv2.connectedComponentsWithStats((local < thresh).astype(np.uint8), 8)
        ids, hits = np.unique(labels[evidence > 0], return_counts=True)
        # In balloon text windows, discard broad model blobs and rebuild from
        # actual glyph components so a mask cannot shave off balloon outlines.
        rebuilt = np.zeros_like(seed)
        lh, lw = local.shape
        for label, count in zip(ids, hits):
            if label == 0:
                continue
            xx, yy, ww, hh, area = stats[label]
            if area < 2 or count/area < .12:
                continue
            touches = xx == 0 or yy == 0 or xx+ww == lw or yy+hh == lh
            elongated = max(ww, hh) > max(12, min(ww, hh) * 3.0)
            # Long/border-touching marks are usually balloon outlines or artwork;
            # keep compact single-glyph boxes that happen to fill a tight window.
            if area > local.size*.35 or ((ww > lw*.85 or hh > lh*.85) and (touches or elongated)):
                continue
            if touches and max(ww, hh) > min(local.shape)*.55:
                continue
            rebuilt[labels == label] = 1
        if d['kind'] == 'in_bubble' and np.mean(local >= max(160.0, thresh - 15.0)) > .65:
            seed[:] = rebuilt
        else:
            seed[:] |= rebuilt
    if not dilate:
        return result
    radius = max(1, min(5, round(max(h, w)/1440)))
    return cv2.dilate(result, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (radius*2+1, radius*2+1)))


def enclosed_text_support(rgb, detections):
    """Independent closed-white geometry limits overbroad head rectangles.

    Only text windows inside enclosed white components qualify. Open shapes,
    face interiors without a strong in-balloon text proposal, and page gutters
    remain protected. Return a mask, never permission for a rectangular fill.
    """
    from .bubble_refinement import white_core, closed_interior
    # Bounded geometry computation, project inward before restoring pixels.
    h, w = rgb.shape[:2]
    scale = min(1, 1440/max(h, w))
    image = cv2.resize(rgb, (round(w*scale), round(h*scale)), interpolation=cv2.INTER_AREA)
    ih, iw = image.shape[:2]
    _, labels, stats, _ = cv2.connectedComponentsWithStats(white_core(image), 8)
    support = np.zeros((ih, iw), np.uint8)
    for d in detections:
        if d['kind'] != 'in_bubble' or d['confidence'] < .9:
            continue
        x, y, bw, bh = [round(v*scale) for v in d['box']]
        if min(bw, bh) < 1:
            continue
        ids, counts = np.unique(labels[y:y+bh, x:x+bw], return_counts=True)
        for label in ids[np.argsort(-counts)]:
            if not label:
                continue
            xx, yy, ww, hh, area = map(int, stats[label])
            overlap = max(0, min(x+bw, xx+ww)-max(x, xx))*max(0, min(y+bh, yy+hh)-max(y, yy))
            if area > iw*ih*.12 or overlap/(bw*bh) < .9:
                continue
            interior = closed_interior(image, [xx, yy, ww, hh])
            if interior is None:
                continue
            region = np.zeros((ih, iw), np.uint8)
            region[yy:yy+hh, xx:xx+ww] = (interior > 0).astype(np.uint8)
            x0, y0, x1, y1 = text_window([x, y, bw, bh], iw, ih)
            support[y0:y1, x0:x1] |= region[y0:y1, x0:x1]
            break
    return cv2.resize(support, (w, h), interpolation=cv2.INTER_NEAREST)


def flat_backgrounds(rgb, mask, detections):
    """Fill only masked glyphs in confidently detected flat white text areas."""
    result = rgb.copy()
    filled = np.zeros(mask.shape, np.uint8)
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    h, w = mask.shape
    for d in detections:
        if d['kind'] != 'in_bubble' or d['confidence'] < .9:
            continue
        x0, y0, x1, y1 = text_window(d['box'], w, h)
        local_mask = mask[y0:y1, x0:x1] > 0
        local_gray = gray[y0:y1, x0:x1]
        background = rgb[y0:y1, x0:x1][~local_mask]
        if len(background) < 30 or local_mask.mean() > .55:
            continue
        # Uniform near-white, not screentone, gradients or a face silhouette.
        white = background[np.min(background, axis=1) >= 235]
        if len(white)/len(background) < .9:
            continue
        color = np.median(white, axis=0)
        if np.max(np.std(white.astype(float), axis=0)) > 6:
            continue
        patch = result[y0:y1, x0:x1]
        # Interpolate the local paper shade, rather than imprinting bright
        # white letter shapes on a slightly gray scan. Only masked pixels move.
        valid = ((np.min(rgb[y0:y1, x0:x1], axis=2) >= 235) & ~local_mask).astype(np.float32)
        sigma = max(3, max(h, w)/1440*5)
        weight = cv2.GaussianBlur(valid, (0, 0), sigma)
        numerator = cv2.GaussianBlur(rgb[y0:y1, x0:x1].astype(np.float32)*valid[:, :, None], (0, 0), sigma)
        background_map = numerator/np.maximum(weight[:, :, None], 1e-6)
        background_map[weight < .01] = color
        patch[local_mask] = np.clip(np.rint(background_map[local_mask]), 0, 255).astype(np.uint8)
        filled[y0:y1, x0:x1][local_mask] = 1
    return result, filled


def recover_flat_bubble_text(rgb, raw_mask, protected_mask, detections, bubbles):
    """Experimental: recover blocked glyph pixels only with independent evidence.

    Bubble interiors constrain the already predicted text mask; they never become
    erase masks. Unverified candidates remain blocked for human review.
    """
    h, w = raw_mask.shape
    recovered = np.zeros((h, w), np.uint8)
    approved = []
    for d in detections:
        if d.get('kind') != 'in_bubble' or d.get('confidence', 0) < .8:
            continue
        x, y, bw, bh = map(int, d['box'])
        if bw <= 0 or bh <= 0 or x < 0 or y < 0 or x+bw > w or y+bh > h:
            continue
        blocked = (raw_mask[y:y+bh, x:x+bw] > 0) & (protected_mask[y:y+bh, x:x+bw] == 0)
        if blocked.sum() < 8:
            continue
        patch = rgb[y:y+bh, x:x+bw]
        unmasked = raw_mask[y:y+bh, x:x+bw] == 0
        if unmasked.sum() < 30 or np.mean(np.min(patch[unmasked], axis=1) >= 235) < .95:
            continue
        for b in bubbles:
            bx, by, bwidth, bheight = map(int, b['box'])
            left, top, right, bottom = max(x, bx), max(y, by), min(x+bw, bx+bwidth), min(y+bh, by+bheight)
            if right <= left or bottom <= top:
                continue
            inner = np.zeros((bh, bw), np.uint8)
            inner[top-y:bottom-y, left-x:right-x] = (b['interior'][top-by:bottom-by, left-bx:right-bx] > 0)
            if np.count_nonzero(blocked & (inner > 0)) / int(blocked.sum()) < .99:
                continue
            recovered[y:y+bh, x:x+bw] |= (blocked & (inner > 0)).astype(np.uint8)
            approved.append(dict(d, confidence=max(.9, d['confidence'])))
            break
    return recovered, approved


def split_unverified_mask(mask, detections, min_confidence=.85):
    """Separate text-mask evidence outside detector windows for manual review.

    Passing this check is not proof that pixels are safe to erase. This opt-in
    diagnostic gate does not alter the existing production clean workflow.
    """
    h, w = mask.shape
    support = np.zeros((h, w), np.uint8)
    for d in detections:
        if d.get('confidence', 0) < min_confidence:
            continue
        x0, y0, x1, y1 = text_window(d['box'], w, h)
        support[y0:y1, x0:x1] = 1
    source = (mask > 0).astype(np.uint8)
    return source * support, source * (1 - support)


def local_inpaint(rgb, mask, infer, cancel=None):
    """Bound inference to 768px crops with context, preserve every source pixel
    outside mask. Adjacent cores share original context, not generated pixels.
    """
    from .engine import check_cancel
    result = rgb.copy()
    h, w = mask.shape
    # Cluster nearby glyphs into text blocks before choosing bounded crops.
    reach = 24
    left, top, width, height = cv2.boundingRect(mask)
    if not width or not height:
        return result
    ox, oy = max(0, left-reach), max(0, top-reach)
    right, bottom = min(w, left+width+reach), min(h, top+height+reach)
    cluster = cv2.dilate(mask[oy:bottom, ox:right], np.ones((2*reach+1, 2*reach+1), np.uint8))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(cluster, 8)
    def _tile_starts(start, length, tile=512, overlap=64):
        if length <= tile:
            return [start]
        step = tile - overlap
        starts = list(range(start, start + length - tile, step))
        starts.append(start + length - tile)
        return starts

    def _run_tile(cx, cy, ex, ey):
        x0, y0, x1, y1 = max(0, cx-96), max(0, cy-96), min(w, ex+96), min(h, ey+96)
        crop, local_mask = rgb[y0:y1, x0:x1], mask[y0:y1, x0:x1]
        # AOT reflection padding needs >=68 pixels in either axis.
        ph = max(0, 80-crop.shape[0]); pw = max(0, 80-crop.shape[1])
        ph += (-(crop.shape[0]+ph)) % 8; pw += (-(crop.shape[1]+pw)) % 8
        border = cv2.BORDER_REFLECT_101 if min(crop.shape[:2]) >= 2 else cv2.BORDER_REFLECT
        padded = cv2.copyMakeBorder(crop, 0, ph, 0, pw, border)
        padded_mask = cv2.copyMakeBorder(local_mask, 0, ph, 0, pw, border)
        reconstructed = infer(padded, padded_mask)
        return reconstructed[cy-y0:ey-y0, cx-x0:ex-x0]

    for label in range(1, count):
        x, y, bw, bh, _ = map(int, stats[label])
        x, y = x + ox, y + oy
        ys = _tile_starts(y, bh)
        xs = _tile_starts(x, bw)
        if len(ys) == 1 and len(xs) == 1:
            ey, ex = min(y+512, y+bh), min(x+512, x+bw)
            core = (mask[y:ey, x:ex] > 0) & (labels[y-oy:ey-oy, x-ox:ex-ox] == label)
            if not np.any(core):
                continue
            check_cancel(cancel)
            patch = _run_tile(x, y, ex, ey)
            result[y:ey, x:ex][core] = patch[core]
            continue
        accum = np.zeros((bh, bw, 3), dtype=np.float32)
        weights = np.zeros((bh, bw, 1), dtype=np.float32)
        for yi, cy in enumerate(ys):
            ey = min(cy+512, y+bh)
            wy = np.ones((ey - cy,), dtype=np.float32)
            if yi > 0:
                ramp = min(64, len(wy))
                wy[:ramp] *= np.linspace(1.0 / (ramp + 1), 1.0, ramp, dtype=np.float32)
            if yi + 1 < len(ys):
                ramp = min(64, len(wy))
                wy[-ramp:] *= np.linspace(1.0, 1.0 / (ramp + 1), ramp, dtype=np.float32)
            for xi, cx in enumerate(xs):
                ex = min(cx+512, x+bw)
                core = (mask[cy:ey, cx:ex] > 0) & (labels[cy-oy:ey-oy, cx-ox:ex-ox] == label)
                if not np.any(core):
                    continue
                check_cancel(cancel)
                patch = _run_tile(cx, cy, ex, ey).astype(np.float32)
                wx = np.ones((ex - cx,), dtype=np.float32)
                if xi > 0:
                    ramp = min(64, len(wx))
                    wx[:ramp] *= np.linspace(1.0 / (ramp + 1), 1.0, ramp, dtype=np.float32)
                if xi + 1 < len(xs):
                    ramp = min(64, len(wx))
                    wx[-ramp:] *= np.linspace(1.0, 1.0 / (ramp + 1), ramp, dtype=np.float32)
                w2d = (wy[:, None] * wx[None, :])[:, :, None]
                accum[cy-y:ey-y, cx-x:ex-x] += patch * w2d
                weights[cy-y:ey-y, cx-x:ex-x] += w2d
        cluster_core = (mask[y:y+bh, x:x+bw] > 0) & (labels[y-oy:y+bh-oy, x-ox:x+bw-ox] == label) & (weights[:, :, 0] > 0)
        if np.any(cluster_core):
            blended = np.clip(np.rint(accum[cluster_core] / weights[cluster_core]), 0, 255).astype(np.uint8)
            result[y:y+bh, x:x+bw][cluster_core] = blended
    return result


def coverage_report(original, cleaned, mask, detections):
    """Suspected residuals only, not an OCR accuracy score or clean guarantee."""
    before = cv2.cvtColor(original, cv2.COLOR_RGB2GRAY)
    after = cv2.cvtColor(cleaned, cv2.COLOR_RGB2GRAY)
    suspects = []
    for d in detections:
        x, y, w, h = d['box']
        dark = before[y:y+h, x:x+w] < 180
        if dark.sum() < 8:
            continue
        uncovered = dark & (mask[y:y+h, x:x+w] == 0)
        remaining = dark & (after[y:y+h, x:x+w] < 200)
        if uncovered.sum()/dark.sum() > .08 or remaining.sum()/dark.sum() > .12:
            suspects.append({'box': d['box'], 'uncovered_ink_fraction': round(float(uncovered.sum()/dark.sum()), 3),
                             'remaining_ink_fraction': round(float(remaining.sum()/dark.sum()), 3)})
    return {'suspect_count': len(suspects), 'suspects': suspects,
            'note': 'Kiểm tra pixel trong vùng AI tìm thấy; có thể là chữ còn sót hoặc nét tranh. Không đo được vùng AI bỏ sót.'}
