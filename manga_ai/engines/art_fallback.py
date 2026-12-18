"""Selective review-only LaMa art-background fallback for regions 1107 and white_fallback left untouched.

When a reader-relevant title, newspaper headline, caption, or textured/art-background
bubble cannot be cleaned with flat white paper (e.g. ``MENU① 三位一体`` over screentone
or a newspaper headline over diagonal art), leaving it untouched hides or corrupts the
translation. This fallback reconstructs ONLY the CTD-supported text strokes using local
``lama_manga.onnx`` on a padded local crop, strictly protected by ``animeheadsv3.onnx``
head boxes and neighbouring region exclusions, and marks every touched region in
``art_inpaint_ids`` + ``review_ids`` for review.
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image

ART_FALLBACK_CODE = '1107_REVIEW_ART_LAMA_FALLBACK'
ALLOWED_DETECTORS = ('ai_balloon', 'hybrid_closed_balloon', 'opencv', 'comic_text_ai')


def _eligible(region, code, painted, page_area):
    if painted:
        return False
    if region.get('proposal_model') == 'koharu_highres':
        return False
    detector = region.get('detector')
    if detector not in ALLOWED_DETECTORS:
        return False
    code = str(code or '')
    # Never override banner/face role guards or HighRes SFX conflicts.
    if region.get('highres_conflict'):
        return False
    allowed = (code.startswith('1107_REVIEW_')
               or (detector == 'comic_text_ai' and code == '1107_ROLE_GUARD_FREE_TEXT'))
    if not allowed:
        return False
    _, _, w, h = region['box']
    if w * h > 0.22 * page_area or min(w, h) < 16:
        return False
    return True


def _build_text_mask(crop_rgb, ctd_crop, region, x0, y0, heads, other_boxes):
    """Return a clean binary text-stroke mask inside ``crop_rgb`` (excluding heads & other regions)."""
    ch, cw = crop_rgb.shape[:2]
    rx, ry, rw, rh = [int(v) for v in region['box']]
    # Region ROI inside padded crop
    roi = np.zeros((ch, cw), np.uint8)
    pts = np.asarray(region.get('outline') or [], np.int32)
    if len(pts) >= 3 and region.get('detector') != 'comic_text_ai':
        cv2.fillPoly(roi, [pts - np.array([x0, y0], np.int32)], 1)
    else:
        roi[max(0, ry - y0):min(ch, ry + rh - y0), max(0, rx - x0):min(cw, rx + rw - x0)] = 1

    seed = ((ctd_crop > 0) & (roi > 0)).astype(np.uint8)
    if np.count_nonzero(seed) < 24:
        return None

    # For large bold display titles (e.g. 'MENU① 三位一体'), CTD can miss a single simple
    # stroke like '一' between detected kanji. Bridge gaps inside the CTD band where
    # bold dark lettering sits inside a bright white display halo!
    if region.get('detector') == 'comic_text_ai' and max(rw, rh) >= 300:
        gray = cv2.cvtColor(crop_rgb, cv2.COLOR_RGB2GRAY)
        sy, sx = np.nonzero(seed)
        band = np.zeros_like(seed)
        band[int(sy.min()):int(sy.max()) + 1, int(sx.min()):int(sx.max()) + 1] = 1
        # Include thick dark display ink (gray < 70) enclosed inside bright white halo (gray > 235)
        white_halo = (gray > 235) & (roi > 0)
        if np.count_nonzero(white_halo) >= 0.08 * np.count_nonzero(roi):
            dark_display = ((gray < 70) & (band > 0) & (roi > 0)).astype(np.uint8)
            dcnt, dlbl, dstats, _ = cv2.connectedComponentsWithStats(dark_display, 8)
            for did in range(1, dcnt):
                dx, dy, dw, dh, darea = [int(v) for v in dstats[did]]
                if darea < 60 or dx <= 1 or dy <= 1 or dx + dw >= cw - 1 or dy + dh >= ch - 1:
                    continue
                comp = dlbl == did
                ring = (cv2.dilate(comp.astype(np.uint8), np.ones((15, 15), np.uint8)) > 0) & ~comp
                if ring.any() and float(np.mean(gray[ring] > 225)) >= 0.45:
                    seed[comp] = 1
                    seed[ring & (gray > 225)] = 1

    # Expand CTD stroke support slightly to cover bold outlined display glyphs & white halos.
    dil_r = max(6, min(14, round(0.014 * max(rw, rh))))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * dil_r + 1, 2 * dil_r + 1))
    # Allow small halo margin beyond tight comic_text_ai box so outlined letters aren't clipped.
    roi_allow = cv2.dilate(roi, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * min(10, dil_r) + 1,) * 2))
    mask = (cv2.dilate(seed, kernel) > 0) & (roi_allow > 0)

    # Strictly protect faces/heads (animeheadsv3) and neighbouring regions.
    for hx, hy, hw, hh in heads:
        fx0, fy0 = max(0, hx - 6 - x0), max(0, hy - 6 - y0)
        fx1, fy1 = min(cw, hx + hw + 6 - x0), min(ch, hy + hh + 6 - y0)
        if fx1 > fx0 and fy1 > fy0:
            mask[fy0:fy1, fx0:fx1] = False
    for ox, oy, ow, oh in other_boxes:
        fx0, fy0 = max(0, ox - x0), max(0, oy - y0)
        fx1, fy1 = min(cw, ox + ow - x0), min(ch, oy + oh - y0)
        if fx1 > fx0 and fy1 > fy0:
            mask[fy0:fy1, fx0:fx1] = False

    mask_px = int(np.count_nonzero(mask))
    if mask_px < 24 or mask_px > 0.85 * ch * cw:
        return None
    return mask


def apply(result, manifest_path, selected_ids, cancel=None):
    """Selectively inpaint remaining untouched art-background regions with LaMa; mutate ``result`` in place."""
    overlay_path = result.get('overlay')
    if not overlay_path or not Path(overlay_path).is_file():
        return result
    from ..io import read_json
    from ..runtime import paths as runtime_paths

    # Require local LaMa + CTD + head protection weights; fail closed if any is absent.
    root_repo = Path(__file__).resolve().parents[2]
    for rel in ('models/lama_manga.onnx', 'models/comic_ctd.onnx', 'models/face/animeheadsv3.onnx'):
        if not runtime_paths.resolve_asset(rel, root_repo).is_file():
            return result

    manifest = read_json(manifest_path)
    root = Path(manifest_path).resolve().parent
    page_area = int(manifest['width']) * int(manifest['height'])
    codes = result.setdefault('skip_reason_codes', {})
    painted_ids = set(result.get('painted_ids') or ())
    regions = manifest.get('regions', [])

    candidates = [
        r for r in regions
        if r['id'] in selected_ids and _eligible(r, codes.get(r['id']), r['id'] in painted_ids, page_area)
    ]
    if not candidates:
        return result

    try:
        from ..coordinates import analysis_image
        from ..head_protection import detect as detect_heads
        from ..model_preview import ctd_mask, lama_clean
    except Exception:
        return result

    with Image.open(root / 'original.png') as image:
        original = np.asarray(image.convert('RGB'))
    with Image.open(overlay_path) as image:
        overlay = np.asarray(image.convert('RGBA')).copy()
    H, W = original.shape[:2]
    if overlay.shape[:2] != (H, W):
        return result

    try:
        small = analysis_image(original, 'ai')
        ah, aw = small.shape[:2]
        raw_heads = detect_heads(small)
        heads = [
            [round(a * W / aw), round(b * H / ah), round(c * W / aw), round(e * H / ah)]
            for a, b, c, e in raw_heads
        ]
        ctd_small = ctd_mask(small)
        ctd_full = cv2.resize((ctd_small > 0).astype(np.uint8), (W, H), interpolation=cv2.INTER_NEAREST)
    except Exception:
        return result

    # Also honor HighRes protected pixels (SFX / unapproved text) if present.
    hr_protected = None
    if manifest.get('koharu_highres'):
        try:
            from ..koharu_highres import protected_pixels
            hr_protected = protected_pixels(manifest, selected_ids)
        except Exception:
            hr_protected = None

    done = []
    for region in candidates:
        rx, ry, rw, rh = [int(v) for v in region['box']]
        pad = max(96, min(320, round(0.28 * max(rw, rh))))
        x0, y0 = max(0, rx - pad), max(0, ry - pad)
        x1, y1 = min(W, rx + rw + pad), min(H, ry + rh + pad)
        crop_rgb = original[y0:y1, x0:x1]
        ctd_crop = ctd_full[y0:y1, x0:x1]
        other_boxes = [o['box'] for o in regions if o['id'] != region['id']]
        local_mask = _build_text_mask(crop_rgb, ctd_crop, region, x0, y0, heads, other_boxes)
        if local_mask is None:
            continue
        if hr_protected is not None:
            local_mask = local_mask & ~hr_protected[y0:y1, x0:x1]
            if int(np.count_nonzero(local_mask)) < 24:
                continue
        try:
            inpainted = lama_clean(crop_rgb, (local_mask.astype(np.uint8) * 255), cancel)
        except Exception:
            continue
        view = overlay[y0:y1, x0:x1]
        active = local_mask & (view[:, :, 3] == 0)
        if not np.any(active):
            continue
        view[active, :3] = inpainted[active]
        view[active, 3] = 255
        rid = region['id']
        codes[rid] = ART_FALLBACK_CODE
        result.setdefault('blocked', {})[rid] = (
            '1107 và nền trắng không xóa được vùng nền vẽ/screentone; '
            'đã phục hồi nền cục bộ bằng AI (LaMa) — cần duyệt clean'
        )
        painted_ids.add(rid)
        done.append(rid)

    if not done:
        return result

    Image.fromarray(overlay, 'RGBA').save(overlay_path, compress_level=3)
    result['painted_ids'] = sorted(painted_ids)
    review = list(result.get('review_ids') or [])
    art_ids = list(result.get('art_inpaint_ids') or [])
    for rid in done:
        if rid not in review:
            review.append(rid)
        if rid not in art_ids:
            art_ids.append(rid)
    result['review_ids'] = review
    result['art_inpaint_ids'] = art_ids
    result['art_fallback_ids'] = done
    if 'mask_pixels' in result:
        result['mask_pixels'] = int(np.count_nonzero(overlay[:, :, 3]))
    return result
