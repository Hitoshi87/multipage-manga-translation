"""Review-only white fallback and art-safe floating-residual sweeper for 1107.

Handles two real failure modes observed across full manga volumes:
1. Plain white balloons (and clear-paper free text) that 1107 left completely untouched
   (``1107_HIGHRES_PROTECTED``, ``1107_REVIEW_*``, or ``comic_text_ai`` free text on white
   paper). Paints enclosed paper + ink holes with the balloon's paper colour while
   preserving dark balloon borders and artwork connected to the border.
2. Already-painted white balloons where 1107 left isolated kanji/kana/ellipsis/emphasis
   dots floating inside pure flat white paper (e.g. Vol 33 p.039 B003 ``留``, p.078 B009
   ``わ``, p.012 B004 ``……``, p.032 B009 ``・・・・``). Sweeps ONLY small enclosed holes
   strictly inside the eroded balloon polygon, outside ``animeheadsv3`` head boxes,
   surrounded by flat white paper, and adjacent to already-painted text (or dot columns).
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from .. import engine_learning

FALLBACK_CODE = '1107_REVIEW_WHITE_FALLBACK'
BALLOON_DETECTORS = ('ai_balloon', 'hybrid_closed_balloon', 'opencv')
PAPER_LEVEL = 200          # default gray level counted as balloon paper
MIN_FILL = 232             # region paper colour must be near white
MAX_HOLE_SHARE = .50       # text/art holes may not dominate the enclosed area
MIN_PAPER_SHARE = .30      # bright paper must dominate the balloon polygon


def _eligible(region, code, painted, page_area):
    if region.get('proposal_model') == 'koharu_highres':
        return False
    if painted:
        return False
    detector = region.get('detector')
    code = str(code or '')
    # Free text (titles, notes, side speech) is role-guarded by 1107; it may only use the
    # stricter paper test below. Every other role-guard decision (faces, art, banners) is final.
    allowed = (code == '1107_HIGHRES_PROTECTED' or code.startswith('1107_REVIEW_')
               or (detector == 'comic_text_ai' and code == '1107_ROLE_GUARD_FREE_TEXT'))
    if not allowed:
        return False
    fill = region.get('fill') or [0, 0, 0]
    if min(int(c) for c in fill[:3]) < MIN_FILL:
        return False
    _, _, w, h = region['box']
    if w * h > .08 * page_area or min(w, h) < 12:
        return False
    return detector in BALLOON_DETECTORS or detector == 'comic_text_ai'


def enclosed_text_mask(gray, region, margin=None, *, paper_level=None):
    """Return (x0, y0, paint_mask) for ink enclosed by the region's bright paper, or None."""
    height, width = gray.shape
    x, y, w, h = [int(v) for v in region['box']]
    free_text = region.get('detector') == 'comic_text_ai'
    level = PAPER_LEVEL if paper_level is None else int(paper_level)
    # Give tight free-text crops a wider search margin so edge-adjacent glyphs
    # sitting on white paper (e.g. leading digits) remain fully enclosed rather
    # than falsely touching the crop boundary; still clip painted pixels tightly.
    clip_m = margin if margin is not None else max(6, round(.04 * min(w, h)))
    search_m = max(clip_m, round(.14 * min(w, h)), 20) if (free_text and margin is None) else clip_m
    x0, y0 = max(0, x - search_m), max(0, y - search_m)
    x1, y1 = min(width, x + w + search_m), min(height, y + h + search_m)
    crop = gray[y0:y1, x0:x1]
    if crop.size == 0:
        return None
    poly = np.zeros(crop.shape, np.uint8)
    points = np.asarray(region.get('outline') or [], np.int32)
    if len(points) >= 3:
        shifted = points - np.array([x0, y0], np.int32)
        cv2.fillPoly(poly, [shifted], 1)
    else:
        poly[y - y0:y - y0 + h, x - x0:x - x0 + w] = 1
    clip_poly = cv2.dilate(poly, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * clip_m + 1, 2 * clip_m + 1)))
    grown = cv2.dilate(poly, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * search_m + 1, 2 * search_m + 1)))
    bright = ((crop >= level) & (grown > 0)).astype(np.uint8)
    count, labels = cv2.connectedComponents(bright, connectivity=4)
    if count <= 1:
        return None
    inside = labels[poly > 0]
    inside = inside[inside > 0]
    if inside.size == 0:
        return None
    paper_label = int(np.bincount(inside).argmax())
    paper = labels == paper_label
    min_paper = .55 if free_text else MIN_PAPER_SHARE   # text on art needs clear paper
    if np.count_nonzero(paper & (poly > 0)) < min_paper * max(1, np.count_nonzero(poly)):
        return None
    # Holes = non-paper pixels not connected to the crop border through non-paper.
    other = (~paper).astype(np.uint8)
    count, labels = cv2.connectedComponents(other, connectivity=8)
    border = set(np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]])).tolist())
    holes = (labels > 0) & ~np.isin(labels, list(border))
    if free_text:
        holes = holes & (clip_poly > 0)
        paper_clip = paper & (clip_poly > 0)
    else:
        paper_clip = paper
    hole_px = int(np.count_nonzero(holes))
    if hole_px == 0:
        return None
    if hole_px > (.35 if free_text else MAX_HOLE_SHARE) * (hole_px + np.count_nonzero(paper_clip)):
        return None
    # Repaint enclosed paper plus holes with the paper colour so faint/antialiased
    # strokes (gray 200-250) do not leave ghost glyphs. Dark balloon borders are
    # connected to the outside border and are never touched.
    paint = paper_clip | holes
    return x0, y0, paint


def _detect_heads_safe(original_rgb):
    """Best-effort animeheadsv3 head detection; returns list of [x, y, w, h] or None on failure."""
    try:
        from ..coordinates import analysis_image
        from ..head_protection import detect as detect_heads
        small = analysis_image(original_rgb, 'ai')
        ah, aw = small.shape[:2]
        H, W = original_rgb.shape[:2]
        raw = detect_heads(small)
        return [
            [round(a * W / aw), round(b * H / ah), round(c * W / aw), round(e * H / ah)]
            for a, b, c, e in raw
        ]
    except Exception:
        return None


def _detect_ctd_safe(original_rgb):
    """Best-effort comic_ctd.onnx text mask at original page resolution, or None on failure."""
    try:
        from ..coordinates import analysis_image
        from ..model_preview import ctd_mask
        small = analysis_image(original_rgb, 'ai')
        H, W = original_rgb.shape[:2]
        ctd_s = ctd_mask(small)
        return cv2.resize((ctd_s > 0).astype(np.uint8), (W, H), interpolation=cv2.INTER_NEAREST) > 0
    except Exception:
        return None


def _sweep_region_residuals(
    comp_gray, orig_overlay_alpha, region, other_boxes, head_boxes,
    *, paper_level=PAPER_LEVEL, get_ctd=None,
):
    """Find art-safe floating residual glyphs/dots still sitting inside an already-painted white balloon.

    Returns ``(x0, y0, sweep_mask)`` or ``None``.
    """
    H, W = comp_gray.shape
    x, y, w, h = [int(v) for v in region['box']]
    if min(w, h) < 28 or len(region.get('outline') or []) < 3:
        return None
    pad = max(12, round(0.08 * min(w, h)))
    x0, y0 = max(0, x - pad), max(0, y - pad)
    x1, y1 = min(W, x + w + pad), min(H, y + h + pad)
    crop = comp_gray[y0:y1, x0:x1]
    alpha_crop = orig_overlay_alpha[y0:y1, x0:x1]
    if crop.size == 0 or not alpha_crop.any():
        return None

    poly = np.zeros(crop.shape, np.uint8)
    pts = np.asarray(region['outline'], np.int32) - np.array([x0, y0], np.int32)
    cv2.fillPoly(poly, [pts], 1)
    poly_px = int(np.count_nonzero(poly))
    if poly_px < 200:
        return None

    inset = max(7, round(0.05 * min(w, h)) | 1)
    eroded = cv2.erode(poly, np.ones((inset, inset), np.uint8), borderType=cv2.BORDER_CONSTANT, borderValue=0) > 0
    if not eroded.any():
        return None

    # Test true balloon closure WITHOUT clipping bright paper to `poly`/`grown`, so open
    # balloons that merge into a character's face/hair/background (e.g. Vol 33 p.104 B006)
    # are accurately classified as OPEN (`paper_closed == False`).
    bright_full = (crop >= paper_level).astype(np.uint8)
    fcnt, flbl = cv2.connectedComponents(bright_full, connectivity=4)
    if fcnt <= 1:
        return None
    f_inside = flbl[eroded]
    f_inside = f_inside[f_inside > 0]
    if not f_inside.size:
        return None
    paper_full = flbl == int(np.bincount(f_inside).argmax())
    paper_closed = not bool(
        paper_full[0, :].any() or paper_full[-1, :].any() or paper_full[:, 0].any() or paper_full[:, -1].any()
    )

    # Local paper component bounded by grown polygon for hole extraction.
    grown = cv2.dilate(poly, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * min(pad, 14) + 1,) * 2))
    bright = ((crop >= paper_level) & (grown > 0)).astype(np.uint8)
    cnt, lbl = cv2.connectedComponents(bright, connectivity=4)
    if cnt <= 1:
        return None
    inside = lbl[eroded]
    inside = inside[inside > 0]
    if not inside.size:
        return None
    paper = lbl == int(np.bincount(inside).argmax())
    paper_px = int(np.count_nonzero(paper))
    if paper_px < 0.35 * poly_px:
        return None

    # Enclosed holes in the current composite (not connected to the crop border).
    other = (~paper).astype(np.uint8)
    ocnt, olbl, ostats, _ = cv2.connectedComponentsWithStats(other, connectivity=8)
    border = set(np.unique(np.concatenate([olbl[0], olbl[-1], olbl[:, 0], olbl[:, -1]])).tolist())
    if ocnt <= 1:
        return None

    # Build forbidden masks: head boxes (padded by 10px) and other regions' boxes.
    head_mask = np.zeros(crop.shape, bool)
    for hx, hy, hw, hh in head_boxes:
        fx0, fy0 = max(0, hx - 10 - x0), max(0, hy - 10 - y0)
        fx1, fy1 = min(crop.shape[1], hx + hw + 10 - x0), min(crop.shape[0], hy + hh + 10 - y0)
        if fx1 > fx0 and fy1 > fy0:
            head_mask[fy0:fy1, fx0:fx1] = True
    other_mask = np.zeros(crop.shape, bool)
    for ox, oy, ow, oh in other_boxes:
        fx0, fy0 = max(0, ox - x0), max(0, oy - y0)
        fx1, fy1 = min(crop.shape[1], ox + ow - x0), min(crop.shape[0], oy + oh - y0)
        if fx1 > fx0 and fy1 > fy0:
            other_mask[fy0:fy1, fx0:fx1] = True

    # Distance to already-painted text pixels inside THIS balloon.
    own_painted = alpha_crop & (poly > 0) & ~other_mask
    if not own_painted.any():
        return None
    dist_to_painted = cv2.distanceTransform((~own_painted).astype(np.uint8), cv2.DIST_L2, 5)
    max_glyph_side = max(95, int(0.36 * min(w, h)))
    max_glyph_area = max(3600, int(0.11 * paper_px))
    max_dist = max(64.0, 0.34 * max(w, h))

    ctd_crop = None
    sweep = np.zeros(crop.shape, bool)
    for cid in range(1, ocnt):
        if cid in border:
            continue
        cx, cy, cw, ch, area = [int(v) for v in ostats[cid]]
        if area < 5 or cw > max_glyph_side or ch > max_glyph_side or area > max_glyph_area:
            continue
        comp = olbl == cid
        dark_comp = comp & (crop < 175)
        dark_px = int(np.count_nonzero(dark_comp))
        if dark_px < 4:
            continue
        # Must sit strictly inside the eroded balloon polygon and away from other regions.
        if np.any(comp & ~eroded):
            continue
        if np.any(comp & other_mask):
            continue
        # Must be close to already-painted text inside this balloon.
        if float(dist_to_painted[comp].min()) > max_dist:
            continue
        # Surrounding ring must be flat bright white paper (rejects screentone / hair / art).
        comp_u8 = comp.astype(np.uint8)
        ring = (cv2.dilate(comp_u8, np.ones((13, 13), np.uint8)) > 0) & ~(cv2.dilate(comp_u8, np.ones((5, 5), np.uint8)) > 0)
        ring_vals = crop[ring]
        if ring_vals.size < 16:
            continue
        ring_bright = float(np.mean(ring_vals >= 228))
        ring_std = float(np.std(ring_vals.astype(np.float32)))
        if ring_bright < 0.88 or ring_std > 22.0:
            continue
        in_head = bool(np.any(comp & head_mask))
        # Open balloons NEVER touch anything inside head_mask, and even outside head_mask
        # require CTD confirmation or small ellipsis-dot shape so artwork/spikes stay intact.
        if in_head:
            if not (paper_closed and ring_bright >= 0.96 and ring_std <= 8.0 and area <= 3000):
                continue
            if ctd_crop is None and get_ctd is not None:
                ctd_full = get_ctd()
                ctd_crop = ctd_full[y0:y1, x0:x1] if ctd_full is not None else False
            if ctd_crop is False or ctd_crop is None:
                continue
            if np.count_nonzero(dark_comp & ctd_crop) < dark_px * 0.40:
                continue
        elif not paper_closed:
            is_small_dot = max(cw, ch) <= 18 and area <= 180
            if not is_small_dot:
                if ctd_crop is None and get_ctd is not None:
                    ctd_full = get_ctd()
                    ctd_crop = ctd_full[y0:y1, x0:x1] if ctd_full is not None else False
                if ctd_crop is False or ctd_crop is None or np.count_nonzero(dark_comp & ctd_crop) < dark_px * 0.40:
                    continue
        sweep |= comp

    if not sweep.any():
        return None
    # Dilate accepted floating glyphs by 2px into bright surrounding paper to erase antialiased edges.
    dil = (cv2.dilate(sweep.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0) & (paper | sweep) & eroded & ~other_mask
    if not paper_closed:
        dil &= ~head_mask
    if not dil.any():
        return None
    return x0, y0, dil


def apply(result, manifest_path, selected_ids):
    """Paint eligible untouched white balloons and sweep floating residuals; mutate ``result`` in place."""
    overlay_path = result.get('overlay')
    if not overlay_path or not Path(overlay_path).is_file():
        return result
    from ..io import read_json
    manifest = read_json(manifest_path)
    root = Path(manifest_path).resolve().parent
    page_area = int(manifest['width']) * int(manifest['height'])
    codes = result.setdefault('skip_reason_codes', {})
    painted_ids = set(result.get('painted_ids') or ())
    paper_level = engine_learning.get_clean_paper_level()

    regions = manifest.get('regions', [])
    candidates = []
    sweep_candidates = []
    for region in regions:
        rid = region['id']
        if rid not in selected_ids:
            continue
        code = str(codes.get(rid) or '')
        if _eligible(region, code, rid in painted_ids, page_area):
            candidates.append(region)
        elif (rid in painted_ids
              and region.get('detector') in BALLOON_DETECTORS
              and region.get('proposal_model') != 'koharu_highres'
              and not code.startswith('1107_ROLE_GUARD')
              and code != '1107_HIGHRES_PROTECTED'
              and min(int(c) for c in (region.get('fill') or [0, 0, 0])[:3]) >= MIN_FILL
              and len(region.get('outline') or []) >= 3):
            sweep_candidates.append(region)

    if not candidates and not sweep_candidates:
        return result

    with Image.open(root / 'original.png') as image:
        orig_rgb = np.asarray(image.convert('RGB'))
    gray = cv2.cvtColor(orig_rgb, cv2.COLOR_RGB2GRAY)
    with Image.open(overlay_path) as image:
        overlay = np.asarray(image.convert('RGBA')).copy()
    if overlay.shape[:2] != gray.shape:
        return result

    done = []
    for region in candidates:
        found = enclosed_text_mask(gray, region, paper_level=paper_level)
        if found is None:
            continue
        x0, y0, paint = found
        view = overlay[y0:y0 + paint.shape[0], x0:x0 + paint.shape[1]]
        fill = [int(c) for c in (region.get('fill') or [255, 255, 255])[:3]]
        view[paint, :3] = fill
        view[paint, 3] = 255
        rid = region['id']
        codes[rid] = FALLBACK_CODE
        result.setdefault('blocked', {})[rid] = ('1107 không chứng minh được chữ; đã phủ trắng phần chữ nằm trong '
                                                 'bong bóng nền trắng — cần duyệt clean')
        painted_ids.add(rid)
        done.append(rid)

    swept = []
    if sweep_candidates:
        alpha_before = overlay[:, :, 3] > 0
        comp_rgb = orig_rgb.copy()
        comp_rgb[alpha_before] = overlay[alpha_before, :3]
        comp_gray = cv2.cvtColor(comp_rgb, cv2.COLOR_RGB2GRAY)
        heads = None
        heads_checked = False
        ctd_cache = {'checked': False, 'mask': None}
        def _get_ctd():
            if not ctd_cache['checked']:
                ctd_cache['mask'] = _detect_ctd_safe(orig_rgb)
                ctd_cache['checked'] = True
            return ctd_cache['mask']
        for region in sweep_candidates:
            # Quick pre-check: any dark pixel remaining inside eroded box before loading head detector?
            rx, ry, rw, rh = [int(v) for v in region['box']]
            if not np.any(comp_gray[max(0, ry):ry + rh, max(0, rx):rx + rw] < 175):
                continue
            if not heads_checked:
                heads = _detect_heads_safe(orig_rgb)
                heads_checked = True
            if heads is None:
                # Fail closed if head protection model is unavailable!
                break
            other_boxes = [o['box'] for o in regions if o['id'] != region['id']]
            found = _sweep_region_residuals(
                comp_gray, alpha_before, region, other_boxes, heads,
                paper_level=paper_level, get_ctd=_get_ctd,
            )
            if found is None:
                continue
            x0, y0, smask = found
            view = overlay[y0:y0 + smask.shape[0], x0:x0 + smask.shape[1]]
            fill = [int(c) for c in (region.get('fill') or [255, 255, 255])[:3]]
            view[smask, :3] = fill
            view[smask, 3] = 255
            swept.append(region['id'])

    if not done and not swept:
        return result

    Image.fromarray(overlay, 'RGBA').save(overlay_path, compress_level=3)
    result['painted_ids'] = sorted(painted_ids)
    review = list(result.get('review_ids') or [])
    for rid in done + swept:
        if rid not in review:
            review.append(rid)
    result['review_ids'] = review
    if done:
        result['white_fallback_ids'] = done
    if swept:
        result['residual_swept_ids'] = swept
    if 'mask_pixels' in result:
        result['mask_pixels'] = int(np.count_nonzero(overlay[:, :, 3]))
    return result
