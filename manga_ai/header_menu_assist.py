"""Page-top chapter banner, running magazine header, and framed menu/recipe board detector."""
from __future__ import annotations

import copy
import inspect
import math
import re

import cv2
import numpy as np

from .sfx_engine import _load_rgb, _normalize_boxes

_HEADER_WORK_MAX_DIM = 1200
_HEADER_RESIZE_TRIGGER = 1280
_MAX_TOP_HEADER_REGIONS = 2
_MAX_MENU_BOARD_REGIONS = 4

# Episode / chapter / menu number badge regex (e.g. MENU.115, MENU 6, 第12話, CH.04)
EPISODE_BADGE_RE = re.compile(
    r"(?i)(?:MENU|CH(?:AP(?:TER)?)?|EP(?:ISODE)?|VOL(?:UME)?|ACT|NO\.?|FILE|RECIPE)\s*[.\-#:/]?\s*[0-9０-９]+"
    r"|第\s*[0-9０-９一二三四五六七八九十百千]+\s*[話章回幕編品皿]"
)


def is_episode_badge_text(text: str) -> bool:
    """Return True if OCR text looks like a chapter/episode/MENU number badge."""
    return bool(EPISODE_BADGE_RE.search(str(text or "").strip()))


def _invoke_ocr(ocr_fn, crop: np.ndarray, bounds: list[int]) -> str:
    if ocr_fn is None or crop.size == 0:
        return ""
    try:
        sig = inspect.signature(ocr_fn)
        params = [
            p for p in sig.parameters.values()
            if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        ]
        if len(params) >= 2:
            out = ocr_fn(crop, bounds)
        else:
            out = ocr_fn(crop)
    except (TypeError, ValueError):
        out = ocr_fn(crop)
    if isinstance(out, dict):
        out = out.get("text") or out.get("ocr") or ""
    return str(out or "").strip()


def _bounds_overlap_ratio(a: list[int], b: list[int]) -> float:
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    ix = max(0, min(ax1, bx1) - max(ax0, bx0))
    iy = max(0, min(ay1, by1) - max(ay0, by0))
    inter = ix * iy
    area_a = max(1, (ax1 - ax0) * (ay1 - ay0))
    return inter / area_a


def _bounds_to_box(bounds: list[int]) -> list[int]:
    x0, y0, x1, y1 = bounds
    return [int(x0), int(y0), int(max(1, x1 - x0)), int(max(1, y1 - y0))]


def _pad_bounds(bounds: list[int], pad_x: int, pad_y: int, w: int, h: int) -> list[int]:
    x0, y0, x1, y1 = bounds
    return [
        int(max(0, x0 - pad_x)),
        int(max(0, y0 - pad_y)),
        int(min(w, x1 + pad_x)),
        int(min(h, y1 + pad_y)),
    ]


def _scale_bounds_to_native(
    bounds: list[int],
    scale_x: float,
    scale_y: float,
    orig_w: int,
    orig_h: int,
) -> list[int]:
    if scale_x == 1.0 and scale_y == 1.0:
        return [int(bounds[0]), int(bounds[1]), int(bounds[2]), int(bounds[3])]
    nx0 = max(0, min(orig_w - 1, int(math.floor(bounds[0] / scale_x))))
    ny0 = max(0, min(orig_h - 1, int(math.floor(bounds[1] / scale_y))))
    nx1 = max(nx0 + 1, min(orig_w, int(math.ceil(bounds[2] / scale_x))))
    ny1 = max(ny0 + 1, min(orig_h, int(math.ceil(bounds[3] / scale_y))))
    return [nx0, ny0, nx1, ny1]


def _page_panel_lines(gray: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Detect long page/panel divider lines without harming compact badges or menu frames.

    Returns (combined_lines, h_thin, v_thin).
    """
    h, w = gray.shape
    dark = (gray < 140).astype(np.uint8)
    h_len = max(120, int(round(w * 0.36)))
    v_len = max(120, int(round(h * 0.24)))
    # Strip thick filled regions BEFORE opening so dark gaps between white letters aren't marked
    thick_v = cv2.dilate(cv2.erode(dark, np.ones((17, 1), np.uint8)), np.ones((17, 1), np.uint8))
    thick_h = cv2.dilate(cv2.erode(dark, np.ones((1, 17), np.uint8)), np.ones((1, 17), np.uint8))
    lines = np.zeros((h, w), np.uint8)
    h_thin = cv2.morphologyEx(dark & (1 - thick_v), cv2.MORPH_OPEN, np.ones((1, h_len), np.uint8))
    v_thin = cv2.morphologyEx(dark & (1 - thick_h), cv2.MORPH_OPEN, np.ones((v_len, 1), np.uint8))
    if np.any(h_thin):
        lines |= cv2.dilate(h_thin, np.ones((5, 1), np.uint8))
    if np.any(v_thin):
        lines |= cv2.dilate(v_thin, np.ones((1, 5), np.uint8))
    return lines, h_thin, v_thin


def _validate_glyph_row_regularity(
    ink_crop: np.ndarray,
    *,
    vertical_ok: bool = True,
) -> tuple[bool, float, int]:
    """Verify aligned glyph-row regularity (3..35 character-sized units of comparable height/width).

    Rejects giant connected line-art blobs, cross-hatching webs, and scattered panel artwork.
    """
    bh, bw = ink_crop.shape[:2]
    if bh < 6 or bw < 12 or not np.any(ink_crop):
        return False, 0.0, 0

    ink_u8 = (ink_crop > 0).astype(np.uint8)
    is_horizontal = bw >= bh * 1.35
    is_vertical = vertical_ok and (bh >= bw * 1.8)
    if not is_horizontal and not is_vertical:
        return False, 0.0, 0

    ink_fill = float(ink_u8.mean())
    if not (0.055 <= ink_fill <= 0.78):
        return False, 0.0, 0

    n_cc, _, stats, _ = cv2.connectedComponentsWithStats(ink_u8, connectivity=8)
    raw_comps = []
    for idx in range(1, n_cc):
        x, y, cw, ch, area = map(int, stats[idx])
        if area >= 4 and max(cw, ch) >= 3:
            raw_comps.append((x, y, x + cw, y + ch, area))
    n_raw = len(raw_comps)
    if n_raw < 3 or n_raw > 95:
        return False, 0.0, n_raw

    # Reject cross-hatching webs with high internal hole density
    contours, hier = cv2.findContours(ink_u8, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    n_holes = 0
    if hier is not None:
        h0 = hier[0]
        for k, cnt in enumerate(contours):
            if int(h0[k][3]) >= 0 and cv2.contourArea(cnt) >= 3.0:
                n_holes += 1
    if n_holes > max(24, n_raw * 2):
        return False, 0.0, n_raw

    # Group strokes strictly overlapping along the reading axis into character-level units
    if is_horizontal:
        raw_comps.sort(key=lambda c: c[0])
        char_boxes: list[list[int]] = []
        for x0, y0, x1, y1, area in raw_comps:
            if char_boxes and x0 < char_boxes[-1][2]:
                cur = char_boxes[-1]
                cur[0] = min(cur[0], x0)
                cur[1] = min(cur[1], y0)
                cur[2] = max(cur[2], x1)
                cur[3] = max(cur[3], y1)
                cur[4] += area
            else:
                char_boxes.append([x0, y0, x1, y1, area])
        major_len, minor_len = float(bw), float(bh)
        spans = [float(c[2] - c[0]) for c in char_boxes]
        orths = [float(c[3] - c[1]) for c in char_boxes]
        centers = [0.5 * (c[1] + c[3]) for c in char_boxes]
    else:
        raw_comps.sort(key=lambda c: c[1])
        char_boxes = []
        for x0, y0, x1, y1, area in raw_comps:
            if char_boxes and y0 < char_boxes[-1][3]:
                cur = char_boxes[-1]
                cur[0] = min(cur[0], x0)
                cur[1] = min(cur[1], y0)
                cur[2] = max(cur[2], x1)
                cur[3] = max(cur[3], y1)
                cur[4] += area
            else:
                char_boxes.append([x0, y0, x1, y1, area])
        major_len, minor_len = float(bh), float(bw)
        spans = [float(c[3] - c[1]) for c in char_boxes]
        orths = [float(c[2] - c[0]) for c in char_boxes]
        centers = [0.5 * (c[0] + c[2]) for c in char_boxes]

    n_chars = len(char_boxes)
    if not (3 <= n_chars <= 35):
        return False, 0.0, n_chars

    max_span = max(spans)
    if max_span > major_len * 0.48 and max_span > minor_len * 2.2:
        return False, 0.0, n_chars

    # Main character-sized glyphs (ignoring punctuation like periods/dashes)
    main_idx = [i for i, o in enumerate(orths) if o >= minor_len * 0.35]
    if len(main_idx) < 3:
        return False, 0.0, n_chars

    main_orths = np.asarray([orths[i] for i in main_idx], dtype=np.float32)
    main_centers = np.asarray([centers[i] for i in main_idx], dtype=np.float32)
    med_orth = float(np.median(main_orths))
    if med_orth < minor_len * 0.48:
        return False, 0.0, n_chars

    orth_ratio = float(np.percentile(main_orths, 90)) / max(1.0, float(np.percentile(main_orths, 10)))
    if orth_ratio > 2.45:
        return False, 0.0, n_chars

    center_std = float(np.std(main_centers))
    if center_std > minor_len * 0.19:
        return False, 0.0, n_chars

    # Reject dense hairline parallel hatching stripes masquerading as a row
    if n_chars >= 12 and float(np.median(spans)) <= 2.6:
        dist = cv2.distanceTransform(ink_u8, cv2.DIST_L2, 3)
        nz = dist[ink_u8 > 0]
        if nz.size and float(np.percentile(nz, 80) * 2.0) <= 2.2:
            return False, 0.0, n_chars

    height_fit = min(1.0, med_orth / max(1.0, minor_len * 0.85))
    align_fit = max(0.0, 1.0 - center_std / max(1.0, minor_len * 0.25))
    uniform_fit = max(0.0, 1.0 - max(0.0, orth_ratio - 1.15) / 1.8)
    score = float(np.clip(0.40 * height_fit + 0.35 * align_fit + 0.25 * uniform_fit, 0.1, 0.99))
    return True, score, n_chars


def _validate_quiet_backdrop(
    gray: np.ndarray,
    bounds: list[int],
    panel_lines: np.ndarray,
    *,
    ink_mask: np.ndarray | None = None,
    exclude_mask: np.ndarray | None = None,
    is_dark_badge: bool = False,
    strict_margin: bool = False,
) -> tuple[bool, float]:
    """Verify a candidate sits on a quiet, uniform banner/margin backdrop (not panel art)."""
    h, w = gray.shape
    x0, y0, x1, y1 = bounds
    bw, bh = x1 - x0, y1 - y0
    if bw < 12 or bh < 6:
        return False, 0.0

    # Reject full-bleed panel artwork clipped directly against outer page edges
    if y0 <= 1 and float(np.mean(gray[0, x0:x1] < 145)) > 0.12:
        return False, 0.0
    if x0 <= 1 and float(np.mean(gray[y0:y1, 0] < 145)) > 0.25:
        return False, 0.0
    if x1 >= w - 1 and float(np.mean(gray[y0:y1, w - 1] < 145)) > 0.25:
        return False, 0.0

    # 1) Interior non-ink background uniformity (dilate ink by 3x3 so 1px AA fringes don't inflate bg_std)
    if not is_dark_badge:
        roi = gray[y0:y1, x0:x1]
        if ink_mask is not None and ink_mask.shape == roi.shape:
            aa_ink = cv2.dilate((ink_mask > 0).astype(np.uint8), np.ones((3, 3), np.uint8))
            bg_sel = aa_ink == 0
        else:
            rmed = float(np.median(roi))
            raw_ink = (roi <= rmed - 30) if rmed >= 150.0 else (roi >= rmed + 30)
            aa_ink = cv2.dilate(raw_ink.astype(np.uint8), np.ones((3, 3), np.uint8))
            bg_sel = aa_ink == 0
        bg_px = roi[bg_sel]
        if bg_px.size < 16:
            # Fallback to undilated non-ink if strokes are packed very tightly
            bg_px = roi[(ink_mask == 0)] if (ink_mask is not None and ink_mask.shape == roi.shape) else roi[roi > 180]
        if bg_px.size < 12:
            return False, 0.0
        bg_std = float(np.std(bg_px))
        if bg_std > (18.0 if strict_margin else 25.0):
            return False, 0.0

    # 2) Immediate exterior perimeter ring quietness (excluding straight panel borders & paired partner)
    pad_x = max(8, min(20, int(round(bw * 0.08))))
    pad_y = max(6, min(16, int(round(bh * 0.25))))
    rx0, ry0 = max(0, x0 - pad_x), max(0, y0 - pad_y)
    rx1, ry1 = min(w, x1 + pad_x), min(h, y1 + pad_y)

    ring_mask = np.ones((ry1 - ry0, rx1 - rx0), dtype=bool)
    ix0 = max(0, (x0 - 2) - rx0)
    iy0 = max(0, (y0 - 2) - ry0)
    ix1 = min(rx1 - rx0, (x1 + 2) - rx0)
    iy1 = min(ry1 - ry0, (y1 + 2) - ry0)
    ring_mask[iy0:iy1, ix0:ix1] = False

    if panel_lines is not None:
        ring_mask &= (panel_lines[ry0:ry1, rx0:rx1] == 0)
    if exclude_mask is not None:
        ring_mask &= (exclude_mask[ry0:ry1, rx0:rx1] == 0)

    ring_px = gray[ry0:ry1, rx0:rx1][ring_mask]
    if ring_px.size < 24:
        return False, 0.0

    ring_med = float(np.median(ring_px))
    ring_std = float(np.std(ring_px))
    outlier_frac = float(np.mean(np.abs(ring_px.astype(np.float32) - ring_med) > 35.0))

    if strict_margin:
        if not (ring_med >= 200.0 or ring_med <= 55.0):
            return False, 0.0
        if ring_std > 18.0 or outlier_frac > 0.06:
            return False, 0.0
    else:
        if not (ring_med >= 175.0 or ring_med <= 65.0):
            return False, 0.0
        if ring_std > 28.0 or outlier_frac > 0.14:
            return False, 0.0

    # 3) Downward art-bleed check: reject top-panel artwork continuing straight below y1
    below_y0 = min(h, y1 + 2)
    below_y1 = min(h, y1 + max(10, min(28, int(round(bh * 0.35)))))
    if below_y1 - below_y0 >= 4:
        b_mask = np.ones((below_y1 - below_y0, x1 - x0), dtype=bool)
        if panel_lines is not None:
            b_mask &= (panel_lines[below_y0:below_y1, x0:x1] == 0)
        if exclude_mask is not None:
            b_mask &= (exclude_mask[below_y0:below_y1, x0:x1] == 0)
        b_px = gray[below_y0:below_y1, x0:x1][b_mask]
        if b_px.size >= 24:
            below_outlier = float(np.mean(np.abs(b_px.astype(np.float32) - ring_med) > 35.0))
            if below_outlier > (0.12 if strict_margin else 0.28):
                return False, 0.0

    std_score = max(0.0, 1.0 - ring_std / 35.0)
    out_score = max(0.0, 1.0 - outlier_frac / 0.20)
    return True, float(np.clip(0.55 * std_score + 0.45 * out_score, 0.1, 0.99))


def _has_panel_border_above(h_thin: np.ndarray, x0: int, x1: int, y_bottom: int) -> bool:
    """Return True if a strong horizontal panel border lies above y_bottom spanning x0..x1 or page width."""
    h, w = h_thin.shape
    y_lim = min(h, max(0, y_bottom))
    if y_lim <= 2:
        return False
    band = h_thin[2:y_lim, :]
    if not np.any(band):
        return False
    row_full = band.sum(axis=1)
    if int(row_full.max()) >= int(round(w * 0.50)):
        return True
    sub = band[:, max(0, x0):min(w, x1)]
    if sub.shape[1] > 0:
        row_sub = sub.sum(axis=1)
        overlap_thresh = max(16, int(round(sub.shape[1] * 0.35)))
        if np.any((row_sub >= overlap_thresh) & (row_full >= int(round(w * 0.25)))):
            return True
    return False


def _detect_dark_badges_in_band(
    gray: np.ndarray,
    gray_band: np.ndarray,
    bubble_mask: np.ndarray,
    bubble_band: np.ndarray,
    panel_lines: np.ndarray,
) -> list[dict]:
    """Detect solid dark pill/box badges with aligned light lettering inside (e.g. [MENU.115])."""
    page_h, page_w = gray.shape
    bh, bw = gray_band.shape
    dark = ((gray_band < 85) & (bubble_band == 0)).astype(np.uint8)
    if not np.any(dark):
        return []
    contours, _ = cv2.findContours(dark, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    badges = []
    max_badge_h = min(int(bh * 0.48), max(40, int(round(page_h * 0.09))))
    for cnt in contours:
        x, y, cw, ch = cv2.boundingRect(cnt)
        if cw < 32 or ch < 14 or cw > int(bw * 0.45) or ch > max_badge_h:
            continue
        aspect = cw / max(1.0, float(ch))
        if not (1.35 <= aspect <= 11.0):
            continue
        area = cv2.contourArea(cnt)
        rect_ratio = area / max(1.0, cw * ch)
        if rect_ratio < 0.72:
            continue
        roi = gray_band[y:y + ch, x:x + cw]
        light_frac = float(np.mean(roi > 175))
        dark_frac = float(np.mean(roi < 100))
        # Must look like a dark badge containing crisp white lettering (not a solid black art bar)
        if not (0.05 <= light_frac <= 0.55 and dark_frac >= 0.35):
            continue
        # Validate aligned white glyph-row regularity inside the badge interior
        inset = min(3, max(1, min(cw, ch) // 10))
        inner_white = (roi[inset:ch - inset, inset:cw - inset] > 175).astype(np.uint8)
        if not np.any(inner_white):
            continue
        wys, wxs = np.nonzero(inner_white)
        tight_white = inner_white[int(wys.min()):int(wys.max()) + 1, int(wxs.min()):int(wxs.max()) + 1]
        reg_ok, reg_score, n_chars = _validate_glyph_row_regularity(tight_white, vertical_ok=False)
        if not reg_ok:
            continue
        quiet_ok, quiet_score = _validate_quiet_backdrop(
            gray,
            [int(x), int(y), int(x + cw), int(y + ch)],
            panel_lines,
            exclude_mask=bubble_mask,
            is_dark_badge=True,
            strict_margin=False,
        )
        if not quiet_ok:
            continue
        badges.append({
            "bounds": [int(x), int(y), int(x + cw), int(y + ch)],
            "is_box_badge": True,
            "height": int(ch),
            "width": int(cw),
            "ink_area": int(area),
            "n_chars": int(n_chars),
            "reg_score": reg_score,
            "quiet_score": quiet_score,
        })
    return badges


def _detect_top_band_headers(
    rgb: np.ndarray,
    gray: np.ndarray,
    bubble_mask: np.ndarray,
    panel_lines: np.ndarray,
    h_thin: np.ndarray,
    v_thin: np.ndarray,
    top_band_y: int,
    ocr_fn=None,
) -> list[dict]:
    """Scan top 22% of the page for chapter banners (badge + subtitle) and running headers."""
    h, w = gray.shape
    gray_band = gray[:top_band_y, :]
    bubble_band = bubble_mask[:top_band_y, :]
    panel_band = panel_lines[:top_band_y, :]

    # Reject artwork components that begin inside top_band_y and extend deep below 28% of page
    art_cutoff_y = min(h, int(round(h * 0.28)))
    full_dark = ((gray < 145) & (panel_lines == 0) & (bubble_mask == 0)).astype(np.uint8)
    fn, flabels, fstats, _ = cv2.connectedComponentsWithStats(full_dark, connectivity=8)
    deep_art = np.zeros((top_band_y, w), np.uint8)
    for idx in range(1, fn):
        fx, fy, fcw, fch, farea = map(int, fstats[idx])
        if fy < top_band_y and (fy + fch) > art_cutoff_y and farea > 200:
            deep_art |= (flabels[:top_band_y, :] == idx).astype(np.uint8)

    # 1) Detect dark solid badges (e.g. black rectangle [MENU.115] with white letters)
    dark_badges = _detect_dark_badges_in_band(gray, gray_band, bubble_mask, bubble_band, panel_lines)
    badge_mask = np.zeros((top_band_y, w), np.uint8)
    for b in dark_badges:
        x0, y0, x1, y1 = b["bounds"]
        badge_mask[y0:y1, x0:x1] = 1

    # 2) Extract text ink in top band using mutually-exclusive local backdrop polarity so a dark
    # art panel on one half of the top band never flips polarity, AND dark text never self-fuses!
    bg_k = max(21, min(41, (top_band_y // 7) | 1))
    bg_kern = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (bg_k, bg_k))
    bg_hi = cv2.morphologyEx(gray_band, cv2.MORPH_CLOSE, bg_kern)
    pol_k = max(45, min(95, (top_band_y // 3) | 1))
    local_mean = cv2.boxFilter(gray_band.astype(np.float32), -1, (pol_k, pol_k))
    local_dark_share = cv2.boxFilter((gray_band < 100).astype(np.float32), -1, (pol_k, pol_k))
    local_light_share = cv2.boxFilter((gray_band > 165).astype(np.float32), -1, (pol_k, pol_k))

    allowed_band = (panel_band == 0) & (bubble_band == 0) & (deep_art == 0) & (badge_mask == 0)
    dark_ink = (
        (local_light_share >= 0.42)
        & (bg_hi >= 165)
        & (gray_band < np.minimum(170, bg_hi.astype(np.int16) - 35))
        & allowed_band
    ).astype(np.uint8)
    # Also support clean solid dark banner bars carrying crisp white title text
    bright_ink = (
        (local_dark_share >= 0.58)
        & (local_mean < 115.0)
        & (gray_band > 190)
        & allowed_band
    ).astype(np.uint8)
    ink = np.maximum(dark_ink, bright_ink)

    # Filter out tiny halftone dust specks AND giant non-glyph illustration blobs before grouping
    cn, clabels, cstats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    glyph_comps = []
    clean_ink = np.zeros_like(ink)
    max_comp_w = int(round(w * 0.35))
    max_comp_h = max(40, int(round(min(top_band_y * 0.60, h * 0.11))))
    max_comp_area = int(0.05 * top_band_y * w)
    for idx in range(1, cn):
        gx, gy, gcw, gch, garea = map(int, cstats[idx])
        if garea < 10 and max(gcw, gch) < 5:
            continue
        if gcw > max_comp_w or gch > max_comp_h or garea > max_comp_area:
            continue
        # Reject full-bleed top-edge art shards clipped directly at y=0
        if gy == 0 and gch > int(round(top_band_y * 0.22)):
            continue
        clean_ink[clabels == idx] = 1
        glyph_comps.append((gx, gy, gx + gcw, gy + gch, garea))

    # Fast x-sorted height-adaptive horizontal line grouping
    blocks: list[dict] = list(dark_badges)
    if glyph_comps:
        glyph_comps.sort(key=lambda c: c[0])
        m = len(glyph_comps)
        parent = list(range(m))

        def _find(a: int) -> int:
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        global_max_gap = max(22, int(round(w * 0.12)))
        for i in range(m):
            ix0, iy0, ix1, iy1, _ = glyph_comps[i]
            ih = iy1 - iy0
            for j in range(i + 1, m):
                jx0, jy0, jx1, jy1, _ = glyph_comps[j]
                h_gap = jx0 - ix1
                if h_gap > global_max_gap:
                    break
                if _find(i) == _find(j):
                    continue
                jh = jy1 - jy0
                v_inter = min(iy1, jy1) - max(iy0, jy0)
                if v_inter <= 0:
                    continue
                min_h = max(1, min(ih, jh))
                max_h = max(ih, jh)
                if (v_inter / min_h) < 0.35 or max_h > min_h * 2.8:
                    continue
                max_word_gap = max(22, min(global_max_gap, int(round(max_h * 1.25))))
                if max(0, h_gap) <= max_word_gap:
                    ri, rj = _find(i), _find(j)
                    if ri != rj:
                        parent[rj] = ri

        groups: dict[int, list[int]] = {}
        for i in range(m):
            groups.setdefault(_find(i), []).append(i)

        max_line_h = max(44, int(round(min(top_band_y * 0.55, h * 0.11))))
        for members in groups.values():
            tx0 = min(glyph_comps[i][0] for i in members)
            ty0 = min(glyph_comps[i][1] for i in members)
            tx1 = max(glyph_comps[i][2] for i in members)
            ty1 = max(glyph_comps[i][3] for i in members)
            tw, th = tx1 - tx0, ty1 - ty0
            if tw < 22 or th < 10 or th > max_line_h:
                continue
            ink_area = sum(glyph_comps[i][4] for i in members)
            if ink_area < 45:
                continue
            if (ink_area / max(1, tw * th)) > 0.78:
                continue
            # Reject blocks bisected vertically by a panel divider line
            v_slice = v_thin[ty0:ty1, tx0:tx1]
            if v_slice.size and int(v_slice.sum(axis=0).max()) >= int(round(th * 0.75)):
                continue
            # Enforce aligned glyph-row regularity (3..35 aligned character-sized units)
            sub_ink = clean_ink[ty0:ty1, tx0:tx1]
            reg_ok, reg_score, n_chars = _validate_glyph_row_regularity(sub_ink, vertical_ok=True)
            if not reg_ok:
                continue
            blocks.append({
                "bounds": [int(tx0), int(ty0), int(tx1), int(ty1)],
                "is_box_badge": False,
                "height": int(th),
                "width": int(tw),
                "ink_area": int(ink_area),
                "n_chars": int(n_chars),
                "reg_score": reg_score,
                "quiet_score": 0.0,
            })

    if not blocks:
        return []

    # Pre-filter unframed blocks against noisy panel-interior backdrops before running OCR.
    # Exclude other surviving blocks and known speech bubbles from each block's exterior ring.
    ring_exclude = bubble_mask.copy()
    for blk in blocks:
        bx0, by0, bx1, by1 = blk["bounds"]
        ring_exclude[by0:by1, bx0:bx1] = 1

    quiet_blocks: list[dict] = []
    for blk in blocks:
        if blk["is_box_badge"]:
            quiet_blocks.append(blk)
            continue
        bx0, by0, bx1, by1 = blk["bounds"]
        sub_ink = clean_ink[by0:by1, bx0:bx1]
        quiet_ok, quiet_score = _validate_quiet_backdrop(
            gray,
            blk["bounds"],
            panel_lines,
            ink_mask=sub_ink,
            exclude_mask=ring_exclude,
            is_dark_badge=False,
            strict_margin=False,
        )
        if not quiet_ok:
            continue
        blk["quiet_score"] = quiet_score
        quiet_blocks.append(blk)

    blocks = quiet_blocks
    if not blocks:
        return []

    # Optional OCR pass on surviving quiet, glyph-regular top-band blocks
    for blk in blocks:
        x0, y0, x1, y1 = _pad_bounds(blk["bounds"], 4, 4, w, top_band_y)
        text = _invoke_ocr(ocr_fn, rgb[y0:y1, x0:x1], [x0, y0, x1, y1])
        blk["ocr"] = text
        blk["is_episode_tag"] = blk["is_box_badge"] or is_episode_badge_text(text)

    # Sort blocks top-to-bottom, then left-to-right
    blocks.sort(key=lambda b: (b["bounds"][1], b["bounds"][0]))

    used = [False] * len(blocks)
    regions: list[dict] = []

    # --- Pass 1: Pair Badge + Subtitle into 'chapter_banner' ---
    max_banner_h = max(80, int(round(h * 0.18)))
    for i, a in enumerate(blocks):
        if used[i]:
            continue
        ax0, ay0, ax1, ay1 = a["bounds"]
        ah, aw = a["height"], a["width"]

        best_pair = None
        for j, b in enumerate(blocks):
            if i == j or used[j]:
                continue
            bx0, by0, bx1, by1 = b["bounds"]
            bh, bw = b["height"], b["width"]

            # Case 1A: Vertically stacked (A above B) -> A is badge (MENU.115 / MENU 6), B is subtitle
            v_gap = by0 - ay1
            h_overlap = min(ax1, bx1) - max(ax0, bx0)
            left_aligned = abs(ax0 - bx0) <= max(45, int(w * 0.08))
            center_aligned = abs(((ax0 + ax1) * 0.5) - ((bx0 + bx1) * 0.5)) <= max(60, int(w * 0.12))
            if (
                -4 <= v_gap <= max(52, int(h * 0.055))
                and (max(ay1, by1) - min(ay0, by0)) <= max_banner_h
                and (h_overlap > 0 or left_aligned or center_aligned)
                and (a["is_episode_tag"] or (ah <= bh * 0.85 and bh >= 20) or (aw <= bw * 0.72 and bh >= 20))
                and not b["is_episode_tag"]
            ):
                score = (2.0 if a["is_episode_tag"] else 1.0) + (bh / max(1.0, ah)) * 0.3 - abs(v_gap) / 200.0
                if best_pair is None or score > best_pair[0]:
                    best_pair = (score, j, "stacked")

            # Case 1B: Horizontally adjacent (A is badge left/right of subtitle B on same row)
            v_inter = max(0, min(ay1, by1) - max(ay0, by0))
            v_iou = v_inter / max(1, min(ah, bh))
            h_gap = max(bx0 - ax1, ax0 - bx1)
            if (
                a["is_episode_tag"]
                and not b["is_episode_tag"]
                and v_iou >= 0.35
                and 0 <= h_gap <= max(70, int(w * 0.10))
                and bw >= max(45, int(aw * 0.65))
            ):
                score = 2.5 + v_iou - h_gap / 300.0
                if best_pair is None or score > best_pair[0]:
                    best_pair = (score, j, "inline")

        if best_pair is not None:
            _, j, pair_kind = best_pair
            b = blocks[j]
            badge_bounds = _pad_bounds(a["bounds"], 3, 3, w, h)
            clean_bounds = _pad_bounds(b["bounds"], 5, 4, w, h)
            # Guarantee clean_bounds never overlaps keep_badge_bounds
            if pair_kind == "stacked" and clean_bounds[1] < badge_bounds[3]:
                clean_bounds[1] = min(clean_bounds[3] - 1, badge_bounds[3])
            elif pair_kind == "inline":
                if badge_bounds[2] <= b["bounds"][0] and clean_bounds[0] < badge_bounds[2]:
                    clean_bounds[0] = min(clean_bounds[2] - 1, badge_bounds[2])
                elif badge_bounds[0] >= b["bounds"][2] and clean_bounds[2] > badge_bounds[0]:
                    clean_bounds[2] = max(clean_bounds[0] + 1, badge_bounds[0])

            union_bounds = [
                min(badge_bounds[0], clean_bounds[0]),
                min(badge_bounds[1], clean_bounds[1]),
                max(badge_bounds[2], clean_bounds[2]),
                max(badge_bounds[3], clean_bounds[3]),
            ]
            # Verify the combined banner union itself sits on a clean quiet backdrop
            u_ok, u_quiet = _validate_quiet_backdrop(
                gray,
                union_bounds,
                panel_lines,
                exclude_mask=bubble_mask,
                is_dark_badge=True,
                strict_margin=False,
            )
            if not u_ok and not a["is_episode_tag"]:
                continue

            used[i] = True
            used[j] = True
            base_conf = 0.92 if a["is_episode_tag"] else 0.84
            conf = round(float(np.clip(
                base_conf * 0.70 + 0.15 * b["reg_score"] + 0.15 * max(u_quiet, b["quiet_score"]),
                0.70,
                0.98,
            )), 4)
            regions.append({
                "kind": "chapter_banner",
                "box": _bounds_to_box(union_bounds),
                "clean_bounds": clean_bounds,
                "keep_badge_bounds": badge_bounds,
                "suggested_alignment": "center",
                "recommended_font_role": "title_menu",
                "columns": [],
                "ocr_badge": a.get("ocr", ""),
                "ocr_title": b.get("ocr", ""),
                "confidence": conf,
                "_priority": 3 if a["is_episode_tag"] else 2,
            })

    # --- Pass 2: Standalone remaining blocks -> running_header or chapter_banner ---
    running_max_y = max(28, int(round(h * 0.08)))
    running_max_h = max(24, int(round(h * 0.032)))

    for i, blk in enumerate(blocks):
        if used[i]:
            continue
        x0, y0, x1, y1 = blk["bounds"]
        bw, bh = blk["width"], blk["height"]

        # Standalone small strip in quiet top margin ABOVE uppermost panel border -> running_header
        if (
            y1 <= running_max_y
            and bh <= running_max_h
            and bw >= bh * 1.8
            and not blk["is_box_badge"]
            and not _has_panel_border_above(h_thin, x0, x1, y1)
        ):
            sub_ink = clean_ink[y0:y1, x0:x1]
            strict_ok, strict_quiet = _validate_quiet_backdrop(
                gray,
                blk["bounds"],
                panel_lines,
                ink_mask=sub_ink,
                exclude_mask=bubble_mask,
                is_dark_badge=False,
                strict_margin=True,
            )
            if strict_ok:
                cx = (x0 + x1) * 0.5
                if cx < w * 0.36:
                    align = "left"
                elif cx > w * 0.64:
                    align = "right"
                else:
                    align = "center"
                cb = _pad_bounds(blk["bounds"], 4, 3, w, h)
                conf = round(float(np.clip(0.65 + 0.18 * blk["reg_score"] + 0.17 * strict_quiet, 0.70, 0.94)), 4)
                regions.append({
                    "kind": "running_header",
                    "box": _bounds_to_box(cb),
                    "clean_bounds": cb,
                    "keep_badge_bounds": None,
                    "suggested_alignment": align,
                    "recommended_font_role": "title_menu",
                    "columns": [],
                    "ocr_badge": "",
                    "ocr_title": blk.get("ocr", ""),
                    "confidence": conf,
                    "_priority": 2,
                })
                used[i] = True
                continue

        # Prominent wide or bold title banner in top 22% on quiet uniform backdrop -> chapter_banner
        if (
            bh >= max(22, int(round(h * 0.024)))
            and bw >= max(70, int(round(w * 0.12)))
            and bw >= bh * 1.6
            and not blk["is_box_badge"]
        ):
            # Reject text sitting inside a top panel unless it explicitly carries an episode badge tag
            if _has_panel_border_above(h_thin, x0, x1, y0) and not blk["is_episode_tag"]:
                continue
            # Also require strict clean backdrop (no other blocks excluded) for unpaired standalone banners
            sub_ink = clean_ink[y0:y1, x0:x1]
            solo_ok, solo_quiet = _validate_quiet_backdrop(
                gray,
                blk["bounds"],
                panel_lines,
                ink_mask=sub_ink,
                exclude_mask=bubble_mask,
                is_dark_badge=False,
                strict_margin=False,
            )
            if not solo_ok:
                continue

            # Check if OCR reveals inline badge prefix + title in a single wide line
            keep_badge = None
            clean_b = _pad_bounds(blk["bounds"], 5, 4, w, h)
            ocr_txt = blk.get("ocr", "")
            m_tag = EPISODE_BADGE_RE.match(ocr_txt)
            if m_tag and len(ocr_txt) > m_tag.end() + 1:
                col_sum = sub_ink.sum(axis=0)
                split_start = max(10, int(bw * 0.12))
                split_end = max(split_start + 5, int(bw * 0.48))
                zero_runs = []
                in_run = False
                r0 = 0
                for cx_i in range(split_start, min(bw, split_end)):
                    if col_sum[cx_i] == 0:
                        if not in_run:
                            in_run, r0 = True, cx_i
                    elif in_run:
                        zero_runs.append((cx_i - r0, r0, cx_i))
                        in_run = False
                if zero_runs:
                    zero_runs.sort(reverse=True)
                    gap_w, g0, g1 = zero_runs[0]
                    if gap_w >= 6:
                        keep_badge = _pad_bounds([x0, y0, x0 + g0, y1], 3, 3, w, h)
                        clean_b = _pad_bounds([x0 + g1, y0, x1, y1], 3, 4, w, h)

            conf = round(float(np.clip(0.62 + 0.20 * blk["reg_score"] + 0.16 * solo_quiet, 0.68, 0.92)), 4)
            regions.append({
                "kind": "chapter_banner",
                "box": _bounds_to_box(_pad_bounds(blk["bounds"], 5, 4, w, h)),
                "clean_bounds": clean_b,
                "keep_badge_bounds": keep_badge,
                "suggested_alignment": "center",
                "recommended_font_role": "title_menu",
                "columns": [],
                "ocr_badge": m_tag.group(0).strip() if (m_tag and keep_badge) else "",
                "ocr_title": ocr_txt[m_tag.end():].strip() if (m_tag and keep_badge) else ocr_txt,
                "confidence": conf,
                "_priority": 2 if keep_badge else 1,
            })
            used[i] = True

    # Rank and cap to at most 2 chapter_banner / running_header regions total per page
    if len(regions) > _MAX_TOP_HEADER_REGIONS:
        regions.sort(key=lambda r: (-r.get("_priority", 1), -r["confidence"], r["box"][1]))
        regions = regions[:_MAX_TOP_HEADER_REGIONS]
    for r in regions:
        r.pop("_priority", None)
    return regions


# ---------------------------------------------------------------------------
# Framed Menu / Recipe Plaque & Multi-Column Vertical Menu Board Detector
# ---------------------------------------------------------------------------

def _extract_vertical_columns(ink: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Find distinct vertical text columns (x0, y0, x1, y1) inside a menu board interior."""
    ih, iw = ink.shape
    if ih < 24 or iw < 24:
        return []
    col_proj = ink.sum(axis=0)
    # Require a column slice to carry meaningful vertical ink
    active = col_proj >= max(2, int(round(ih * 0.03)))
    if not np.any(active):
        return []

    # Merge tiny intra-character horizontal gaps (<= max(2, iw * 0.015)) while preserving column gutters
    max_intra_gap = max(2, min(6, int(round(iw * 0.015))))
    runs: list[list[int]] = []
    in_run = False
    start = 0
    for x in range(iw):
        if active[x]:
            if not in_run:
                in_run = True
                start = x
        elif in_run:
            runs.append([start, x])
            in_run = False
    if in_run:
        runs.append([start, iw])

    merged: list[list[int]] = []
    for r0, r1 in runs:
        if merged and (r0 - merged[-1][1]) <= max_intra_gap:
            merged[-1][1] = r1
        else:
            merged.append([r0, r1])

    columns: list[tuple[int, int, int, int]] = []
    for c0, c1 in merged:
        cw = c1 - c0
        if cw < 4:
            continue
        col_slice = ink[:, c0:c1]
        ys = np.nonzero(col_slice.any(axis=1))[0]
        if len(ys) == 0:
            continue
        cy0, cy1 = int(ys.min()), int(ys.max()) + 1
        ch = cy1 - cy0
        # A real vertical menu column is genuinely vertical (tall aspect, >= 2 stacked glyph strokes),
        # preventing a single horizontal word like "MENU.42" from looking like 4 vertical columns!
        if ch < max(40, int(round(ih * 0.30)), int(round(cw * 1.85))):
            continue
        col_ink_area = int(col_slice.sum())
        if col_ink_area < max(18, int(round(cw * ch * 0.05))):
            continue
        col_n_cc, _, col_stats, _ = cv2.connectedComponentsWithStats(col_slice[cy0:cy1, :], connectivity=8)
        n_items = col_n_cc - 1
        if n_items < 2:
            continue
        # Reject single continuous vertical wall/door/curtain line posing as a text column
        max_cc_h = int(col_stats[1:, cv2.CC_STAT_HEIGHT].max())
        max_cc_area = int(col_stats[1:, cv2.CC_STAT_AREA].max())
        if max_cc_h > max(24, int(round(ch * 0.58))) or max_cc_area > int(0.65 * col_ink_area):
            continue
        # When only 2 components exist, reject widely separated non-text features (e.g. eye + mouth)
        if n_items == 2:
            sum_h = int(col_stats[1:, cv2.CC_STAT_HEIGHT].sum())
            if sum_h < int(round(ch * 0.45)):
                continue
        columns.append((c0, cy0, c1, cy1))

    return columns


def _find_top_header_split_in_board(ink: np.ndarray) -> int | None:
    """If a menu board has a horizontal header strip above vertical columns, return split y."""
    ih, iw = ink.shape
    if ih < 60:
        return None
    row_proj = ink.sum(axis=1)
    # Look for a strong horizontal divider line or clean horizontal gap in top 12%..34%
    y_min = max(14, int(round(ih * 0.12)))
    y_max = min(ih - 24, int(round(ih * 0.34)))
    for y in range(y_min, y_max):
        # Horizontal divider rule spanning > 75% of interior width
        if row_proj[y] >= int(round(iw * 0.75)):
            # Step just below the divider line
            split = y + 1
            while split < y_max and row_proj[split] >= int(round(iw * 0.50)):
                split += 1
            if int(ink[:y, :].sum()) >= 20 and int(ink[split:, :].sum()) >= 40:
                return split
    return None


def _analyze_menu_board_candidate(
    rgb: np.ndarray,
    gray: np.ndarray,
    outer_bounds: list[int],
    inner_bounds: list[int],
    *,
    is_dark_board: bool,
    ocr_fn=None,
) -> dict | None:
    """Validate whether a framed rectangular region is a menu/price board or recipe plaque."""
    h, w = gray.shape
    ix0, iy0, ix1, iy1 = inner_bounds
    iw, ih = ix1 - ix0, iy1 - iy0
    if iw < 40 or ih < 36:
        return None

    inner = gray[iy0:iy1, ix0:ix1]
    med = float(np.median(inner))
    if is_dark_board:
        if med > 115.0:
            return None
        ink = (inner > max(155.0, med + 55.0)).astype(np.uint8)
    else:
        if med < 145.0:
            return None
        ink = (inner < min(155.0, med - 42.0)).astype(np.uint8)

    ink_density = float(ink.mean())
    if not (0.015 <= ink_density <= 0.48):
        return None

    # Interior background outside ink strokes must be fairly uniform (rejects rich art panels!)
    bg_pixels = inner[ink == 0]
    if bg_pixels.size < 40 or float(np.std(bg_pixels)) > 30.0:
        return None

    # Reject panels dominated by a giant single artwork silhouette or tangled cross-hatching web
    n_cc, _, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    if n_cc <= 2:
        return None
    max_cc_area = int(stats[1:, cv2.CC_STAT_AREA].max())
    if max_cc_area > int(0.16 * inner.size):
        return None

    # Check internal hole count to reject dense cross-hatched illustration panels
    ink_cnts, ink_hier = cv2.findContours(ink, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    n_holes = 0
    if ink_hier is not None:
        h0 = ink_hier[0]
        for k, cnt in enumerate(ink_cnts):
            if int(h0[k][3]) >= 0 and cv2.contourArea(cnt) >= 4.0:
                n_holes += 1
    if n_holes > max(36, (n_cc - 1) * 3):
        return None

    # Check optional top header strip (e.g. "MENU" / "お品書き" above a horizontal divider)
    header_split = _find_top_header_split_in_board(ink)
    keep_badge_bounds = None
    body_offset_y = 0
    body_ink = ink
    if header_split is not None:
        hdr_ink = ink[:header_split, :]
        hys, hxs = np.nonzero(hdr_ink)
        if len(hys) >= 15:
            keep_badge_bounds = [
                int(ix0 + hxs.min()),
                int(iy0 + hys.min()),
                int(ix0 + hxs.max()) + 1,
                int(iy0 + hys.max()) + 1,
            ]
            body_offset_y = header_split
            body_ink = ink[header_split:, :]

    # Reject body panels containing a giant character/background outline spanning most of the panel
    bn_cc, _, b_stats, _ = cv2.connectedComponentsWithStats(body_ink, connectivity=8)
    bih, biw = body_ink.shape
    for bidx in range(1, bn_cc):
        bx, by, bcw, bch, _ = map(int, b_stats[bidx])
        if bcw > int(biw * 0.62) and bch > int(bih * 0.62):
            return None
        touches_opp_h = (bx <= 1) and (bx + bcw >= biw - 1) and bch > int(bih * 0.25)
        touches_opp_v = (by <= 1) and (by + bch >= bih - 1) and bcw > int(biw * 0.25)
        if touches_opp_h or touches_opp_v:
            return None

    # 1) Multi-column vertical menu / price board check
    raw_cols = _extract_vertical_columns(body_ink)
    if len(raw_cols) >= 2:
        col_widths = [c[2] - c[0] for c in raw_cols]
        col_span = max(c[2] for c in raw_cols) - min(c[0] for c in raw_cols)
        # Verify consistent column widths, meaningful span, and genuine vertical gutter spacing
        if max(col_widths) / max(1.0, min(col_widths)) <= 4.2 and col_span >= int(round(biw * 0.25)):
            # Order columns right-to-left (standard Japanese vertical menu order)
            raw_cols.sort(key=lambda c: -c[0])
            page_cols = [
                [int(ix0 + c0), int(iy0 + body_offset_y + cy0), int(ix0 + c1), int(iy0 + body_offset_y + cy1)]
                for (c0, cy0, c1, cy1) in raw_cols
            ]
            clean_bounds = [int(ix0), int(iy0 + body_offset_y), int(ix1), int(iy1)]
            ocr_badge = _invoke_ocr(ocr_fn, rgb[keep_badge_bounds[1]:keep_badge_bounds[3], keep_badge_bounds[0]:keep_badge_bounds[2]], keep_badge_bounds) if keep_badge_bounds else ""
            return {
                "kind": "menu_board",
                "box": _bounds_to_box(outer_bounds),
                "clean_bounds": clean_bounds,
                "keep_badge_bounds": keep_badge_bounds,
                "suggested_alignment": "vertical_columns",
                "recommended_font_role": "title_menu",
                "columns": page_cols,
                "ocr_badge": ocr_badge,
                "ocr_title": "",
                "confidence": min(0.95, 0.78 + 0.04 * min(len(page_cols), 4)),
            }

    # 2) Framed horizontal recipe / dish title plaque check
    row_proj = ink.sum(axis=1)
    active_rows = row_proj >= max(2, int(round(iw * 0.04)))
    if np.any(active_rows):
        ys_r = np.nonzero(active_rows)[0]
        # Compact framed plaque with clean horizontal lines of text (not a tall illustration panel
        # and not a small single-line chapter badge pill in the top 22%!)
        top_band_y = max(24, int(round(h * 0.22)))
        outer_h = outer_bounds[3] - outer_bounds[1]
        in_top_badge_zone = outer_bounds[3] <= top_band_y and outer_h < max(68, int(round(h * 0.06)))
        area_frac = (iw * ih) / max(1, w * h)
        if (
            not in_top_badge_zone
            and area_frac <= 0.12
            and float(np.std(bg_pixels)) <= 22.0
            and n_cc >= 5
            and iw >= ih * 1.15
            and max_cc_area <= int(0.11 * inner.size)
        ):
            text_span_h = int(ys_r.max() - ys_r.min() + 1)
            if 0.18 <= (text_span_h / max(1, ih)) <= 0.90:
                # Verify horizontal text row regularity inside the plaque (rejects framed art panels)
                xs_c = np.nonzero(ink.any(axis=0))[0]
                if len(xs_c) == 0:
                    return None
                tight_plaque = ink[int(ys_r.min()):int(ys_r.max()) + 1, int(xs_c.min()):int(xs_c.max()) + 1]
                # Split into 1..3 horizontal text bands if stacked lines exist inside the plaque
                row_has = tight_plaque.any(axis=1)
                bands: list[tuple[int, int]] = []
                in_b, b0 = False, 0
                for ry_i, flag in enumerate(row_has):
                    if flag and not in_b:
                        in_b, b0 = True, ry_i
                    elif not flag and in_b:
                        if ry_i - b0 >= 6:
                            bands.append((b0, ry_i))
                        in_b = False
                if in_b and len(row_has) - b0 >= 6:
                    bands.append((b0, len(row_has)))
                if not (1 <= len(bands) <= 3):
                    return None
                valid_bands = 0
                for by0, by1 in bands:
                    b_slice = tight_plaque[by0:by1, :]
                    bxs = np.nonzero(b_slice.any(axis=0))[0]
                    if len(bxs) == 0:
                        continue
                    b_tight = b_slice[:, int(bxs.min()):int(bxs.max()) + 1]
                    ok_row, _, _ = _validate_glyph_row_regularity(b_tight, vertical_ok=False)
                    if ok_row:
                        valid_bands += 1
                if valid_bands == 0:
                    return None

                clean_bounds = [int(ix0), int(iy0), int(ix1), int(iy1)]
                ocr_title = _invoke_ocr(ocr_fn, rgb[iy0:iy1, ix0:ix1], clean_bounds)
                if is_episode_badge_text(ocr_title) and outer_bounds[3] <= top_band_y:
                    return None
                return {
                    "kind": "menu_board",
                    "box": _bounds_to_box(outer_bounds),
                    "clean_bounds": clean_bounds,
                    "keep_badge_bounds": None,
                    "suggested_alignment": "center",
                    "recommended_font_role": "title_menu",
                    "columns": [],
                    "ocr_badge": "",
                    "ocr_title": ocr_title,
                    "confidence": 0.76,
                }

    return None


def _is_rectangular_contour(cnt: np.ndarray, ix: int, iy: int, iw: int, ih: int) -> bool:
    """Confirm a contour is genuinely rectangular (rejects ovals, heads, bubbles, barrels)."""
    box_area = max(1.0, float(iw * ih))
    c_area = float(cv2.contourArea(cnt))
    if (c_area / box_area) < 0.88:
        return False
    peri = cv2.arcLength(cnt, True)
    approx = cv2.approxPolyDP(cnt, 0.03 * peri, True)
    if not (4 <= len(approx) <= 6):
        return False
    # Verify all 4 corners of the bounding rectangle are genuinely populated
    local = np.zeros((ih, iw), np.uint8)
    cv2.drawContours(local, [cnt - [ix, iy]], -1, 1, -1)
    c = max(5, min(20, min(iw, ih) // 10))
    corner_fills = (
        float(local[:c, :c].mean()),
        float(local[:c, -c:].mean()),
        float(local[-c:, :c].mean()),
        float(local[-c:, -c:].mean()),
    )
    return min(corner_fills) >= 0.60


def _detect_framed_menu_boards(
    rgb: np.ndarray,
    gray: np.ndarray,
    bubble_boxes: list[list[int]],
    existing_regions: list[dict],
    ocr_fn=None,
) -> list[dict]:
    """Scan page for framed rectangular menu/recipe plaques and multi-column vertical boards."""
    h, w = gray.shape
    page_area = w * h
    min_box_area = max(2000, int(round(page_area * 0.008)))
    max_box_area = int(round(page_area * 0.42))

    candidates: list[tuple[list[int], list[int], bool]] = []

    # 1) Light-interior boards enclosed by a dark rectangular border (found via RETR_TREE holes)
    dark_borders = cv2.dilate((gray < 145).astype(np.uint8), np.ones((3, 3), np.uint8))
    contours, hierarchy = cv2.findContours(dark_borders, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
    if hierarchy is not None:
        hier = hierarchy[0]
        for idx, cnt in enumerate(contours):
            parent_idx = int(hier[idx][3])
            if parent_idx < 0:
                continue  # We want enclosed hole contours inside dark borders
            ix, iy, iw, ih = cv2.boundingRect(cnt)
            if iw < 44 or ih < 40:
                continue
            box_area = iw * ih
            if not (min_box_area <= box_area <= max_box_area):
                continue
            if not _is_rectangular_contour(cnt, ix, iy, iw, ih):
                continue
            # Inset slightly from dilated border edge so frame ink never leaks into interior
            pad_in = 3
            inner_b = [ix + pad_in, iy + pad_in, ix + iw - pad_in, iy + ih - pad_in]
            if inner_b[2] - inner_b[0] < 36 or inner_b[3] - inner_b[1] < 32:
                continue
            px, py, pw, ph = cv2.boundingRect(contours[parent_idx])
            outer_b = [
                max(0, min(ix - 4, px)),
                max(0, min(iy - 4, py)),
                min(w, max(ix + iw + 4, px + pw)),
                min(h, max(iy + ih + 4, py + ph)),
            ]
            # If parent is a huge full-page grid, clamp outer_b tightly around the hole + border
            if (outer_b[2] - outer_b[0]) * (outer_b[3] - outer_b[1]) > box_area * 1.8:
                outer_b = [max(0, ix - 6), max(0, iy - 6), min(w, ix + iw + 6), min(h, iy + ih + 6)]
            candidates.append((outer_b, inner_b, False))

    # 2) Solid dark chalkboard / wooden menu plaques on lighter background
    dark_boards = (gray < 105).astype(np.uint8)
    d_cnts, _ = cv2.findContours(dark_boards, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for cnt in d_cnts:
        x, y, bw, bh = cv2.boundingRect(cnt)
        if bw < 56 or bh < 48:
            continue
        box_area = bw * bh
        if not (min_box_area <= box_area <= max_box_area):
            continue
        if not _is_rectangular_contour(cnt, x, y, bw, bh):
            continue
        inset = max(4, min(12, int(round(min(bw, bh) * 0.05))))
        inner_b = [x + inset, y + inset, x + bw - inset, y + bh - inset]
        outer_b = [x, y, x + bw, y + bh]
        candidates.append((outer_b, inner_b, True))

    bubble_bounds = [[bx, by, bx + bw, by + bh] for bx, by, bw, bh in bubble_boxes]
    existing_bounds = [
        [r["box"][0], r["box"][1], r["box"][0] + r["box"][2], r["box"][1] + r["box"][3]]
        for r in existing_regions
    ]

    found: list[dict] = []
    # Prefer tighter inner candidates when nested (e.g. double border frame)
    candidates.sort(key=lambda item: (item[1][2] - item[1][0]) * (item[1][3] - item[1][1]))

    for outer_b, inner_b, is_dark in candidates:
        if any(_bounds_overlap_ratio(inner_b, bb) >= 0.35 for bb in bubble_bounds):
            continue
        if any(_bounds_overlap_ratio(inner_b, eb) >= 0.50 for eb in existing_bounds):
            continue
        if any(_bounds_overlap_ratio(inner_b, f["clean_bounds"]) >= 0.50 or _bounds_overlap_ratio(f["clean_bounds"], inner_b) >= 0.50 for f in found):
            continue
        result = _analyze_menu_board_candidate(
            rgb,
            gray,
            outer_b,
            inner_b,
            is_dark_board=is_dark,
            ocr_fn=ocr_fn,
        )
        if result is not None:
            found.append(result)

    # Merge split-frame top header cells into the multi-column vertical menu board directly below them
    merged_flags = [False] * len(found)
    for i, top_item in enumerate(found):
        if merged_flags[i] or top_item["suggested_alignment"] != "center":
            continue
        tx0, ty0, tx1, ty1 = top_item["clean_bounds"]
        th = ty1 - ty0
        for j, body in enumerate(found):
            if i == j or merged_flags[j] or body["suggested_alignment"] != "vertical_columns":
                continue
            bx0, by0, bx1, by1 = body["clean_bounds"]
            bh = by1 - by0
            same_width = abs(tx0 - bx0) <= 18 and abs(tx1 - bx1) <= 18
            v_gap = by0 - ty1
            if same_width and -4 <= v_gap <= 28 and th <= bh * 0.45:
                body["keep_badge_bounds"] = list(top_item["clean_bounds"])
                if not body.get("ocr_badge") and top_item.get("ocr_title"):
                    body["ocr_badge"] = top_item["ocr_title"]
                # Expand outer box to encompass both the header cell and column body
                ux0 = min(top_item["box"][0], body["box"][0])
                uy0 = min(top_item["box"][1], body["box"][1])
                ux1 = max(top_item["box"][0] + top_item["box"][2], body["box"][0] + body["box"][2])
                uy1 = max(top_item["box"][1] + top_item["box"][3], body["box"][1] + body["box"][3])
                body["box"] = [int(ux0), int(uy0), int(ux1 - ux0), int(uy1 - uy0)]
                merged_flags[i] = True
                break

    surviving = [item for idx, item in enumerate(found) if not merged_flags[idx]]
    if len(surviving) > _MAX_MENU_BOARD_REGIONS:
        surviving.sort(key=lambda item: (-(1 if item["columns"] else 0), -item["confidence"], item["box"][1]))
        surviving = surviving[:_MAX_MENU_BOARD_REGIONS]
    return surviving


def _project_region_to_native(
    item: dict,
    scale_x: float,
    scale_y: float,
    orig_w: int,
    orig_h: int,
) -> dict:
    """Scale all region geometry from normalized work grid back to native (orig_w, orig_h)."""
    if scale_x == 1.0 and scale_y == 1.0:
        return item
    out = dict(item)
    bx, by, bw, bh = item["box"]
    native_box_b = _scale_bounds_to_native([bx, by, bx + bw, by + bh], scale_x, scale_y, orig_w, orig_h)
    clean_b = _scale_bounds_to_native(item["clean_bounds"], scale_x, scale_y, orig_w, orig_h)
    keep_b = (
        _scale_bounds_to_native(item["keep_badge_bounds"], scale_x, scale_y, orig_w, orig_h)
        if item.get("keep_badge_bounds") is not None
        else None
    )
    # Preserve strict non-overlap between keep_badge_bounds and clean_bounds after ceil/floor scaling
    if keep_b is not None:
        orig_kb = item["keep_badge_bounds"]
        orig_cb = item["clean_bounds"]
        if orig_kb[3] <= orig_cb[1] and clean_b[1] < keep_b[3]:
            clean_b[1] = min(clean_b[3] - 1, keep_b[3])
        elif orig_kb[2] <= orig_cb[0] and clean_b[0] < keep_b[2]:
            clean_b[0] = min(clean_b[2] - 1, keep_b[2])
        elif orig_kb[0] >= orig_cb[2] and clean_b[2] > keep_b[0]:
            clean_b[2] = max(clean_b[0] + 1, keep_b[0])
        if item["kind"] == "chapter_banner":
            native_box_b = [
                min(keep_b[0], clean_b[0]),
                min(keep_b[1], clean_b[1]),
                max(keep_b[2], clean_b[2]),
                max(keep_b[3], clean_b[3]),
            ]
    out["box"] = _bounds_to_box(native_box_b)
    out["clean_bounds"] = clean_b
    out["keep_badge_bounds"] = keep_b
    out["columns"] = [
        _scale_bounds_to_native(col, scale_x, scale_y, orig_w, orig_h)
        for col in (item.get("columns") or ())
    ]
    return out


_MANIFEST_BANNER_HEAD_RE = re.compile(
    r"(?is)^\s*(MENU[\s.@0-9０-９OGSIl#:-]*|メニュー[\s.0-9０-９#:-]*|"
    r"(?:CHAPTER|EPISODE|ACT)[\s.0-9０-９#:-]+|第\s*[0-9０-９一二三四五六七八九十百]+\s*[話章回])\s*(.*)$"
)


def _extract_manifest_episode_banners(rgb: np.ndarray, manifest_regions) -> tuple[list[dict], set[tuple[int, int, int, int]]]:
    """Recognize top-of-page MENU/chapter banners already OCR'd in manifest['regions']
    (even over complex splash-page artwork) and split keep_badge_bounds vs clean_bounds."""
    if not manifest_regions:
        return [], set()
    orig_h, orig_w = rgb.shape[:2]
    banners: list[dict] = []
    exempt_boxes: set[tuple[int, int, int, int]] = set()
    for reg in manifest_regions:
        if not isinstance(reg, dict):
            continue
        box = reg.get("box")
        if not isinstance(box, (list, tuple)) or len(box) != 4:
            continue
        try:
            x, y, bw, bh = [int(round(v)) for v in box]
        except (TypeError, ValueError):
            continue
        if bw < 32 or bh < 24 or x < 0 or y < 0 or x + bw > orig_w or y + bh > orig_h:
            continue
        if y > orig_h * 0.25:
            continue
        raw_text = str(reg.get("jp") or reg.get("source") or reg.get("raw_ocr") or "").strip()
        if not raw_text:
            continue
        m = _MANIFEST_BANNER_HEAD_RE.match(raw_text)
        if not m:
            continue
        badge_txt = m.group(1).strip()
        title_txt = re.sub(r"^[\s\n:：・\-]+", "", m.group(2) or "").strip()
        exempt_boxes.add((x, y, bw, bh))
        if not title_txt:
            continue
        crop_gray = cv2.cvtColor(rgb[y:y + bh, x:x + bw], cv2.COLOR_RGB2GRAY)
        # Locate horizontal valley separating stacked upper badge from lower subtitle
        lo_r = max(4, int(round(bh * 0.28)))
        hi_r = min(bh - 4, max(lo_r + 2, int(round(bh * 0.58))))
        row_edges = np.abs(np.diff(crop_gray.astype(np.int16), axis=1)).mean(axis=1)
        valley_rel = lo_r + int(np.argmin(row_edges[lo_r:hi_r]))
        split_y = max(y + 4, min(y + bh - 4, y + valley_rel))
        banners.append({
            "kind": "chapter_banner",
            "box": [x, y, bw, bh],
            "keep_badge_bounds": [x, y, x + bw, split_y],
            "clean_bounds": [x, split_y, x + bw, y + bh],
            "suggested_alignment": "center",
            "recommended_font_role": "title_menu",
            "columns": [],
            "ocr_badge": badge_txt,
            "ocr_title": title_txt,
            "confidence": 0.96,
        })
    return banners[:2], exempt_boxes


def detect_header_menu_regions(
    image_or_path,
    bubble_boxes=(),
    *,
    ocr_fn=None,
    manifest_regions=None,
) -> dict:
    """Detect page-top chapter banners, running headers, and framed menu/recipe boards.

    Resolution-normalizes pages with max(H, W) > 1280 to a 1200px working grid
    for scale-invariant detection and <250ms latency, projecting all surviving
    region coordinates back accurately to native (W, H).
    """
    rgb = _load_rgb(image_or_path)
    orig_h, orig_w = rgb.shape[:2]
    orig_top_band_y = max(24, int(round(orig_h * 0.22)))

    if max(orig_h, orig_w) > _HEADER_RESIZE_TRIGGER:
        scale = float(_HEADER_WORK_MAX_DIM) / float(max(orig_h, orig_w))
        work_w = max(1, int(round(orig_w * scale)))
        work_h = max(1, int(round(orig_h * scale)))
        work_rgb = cv2.resize(rgb, (work_w, work_h), interpolation=cv2.INTER_AREA)
    else:
        work_w, work_h = orig_w, orig_h
        work_rgb = rgb

    scale_x = work_w / float(orig_w)
    scale_y = work_h / float(orig_h)
    work_gray = cv2.cvtColor(work_rgb, cv2.COLOR_RGB2GRAY)
    work_top_band_y = max(24, int(round(work_h * 0.22)))

    manifest_banners, exempt_boxes = _extract_manifest_episode_banners(rgb, manifest_regions)
    norm_bubbles = [
        b for b in _normalize_boxes(bubble_boxes, orig_w, orig_h)
        if tuple(b) not in exempt_boxes
    ]
    work_bubbles: list[list[int]] = []
    work_bubble_mask = np.zeros((work_h, work_w), np.uint8)
    for bx, by, bw, bh in norm_bubbles:
        wx0 = max(0, int(math.floor(bx * scale_x)))
        wy0 = max(0, int(math.floor(by * scale_y)))
        wx1 = min(work_w, int(math.ceil((bx + bw) * scale_x)))
        wy1 = min(work_h, int(math.ceil((by + bh) * scale_y)))
        if wx1 > wx0 and wy1 > wy0:
            work_bubbles.append([wx0, wy0, wx1 - wx0, wy1 - wy0])
            work_bubble_mask[max(0, wy0 - 2):min(work_h, wy1 + 2), max(0, wx0 - 2):min(work_w, wx1 + 2)] = 1

    # Always pass native-resolution crops & native bounds to external ocr_fn
    if ocr_fn is None or (scale_x == 1.0 and scale_y == 1.0):
        effective_ocr = ocr_fn
    else:
        def effective_ocr(_work_crop: np.ndarray, work_bounds: list[int]) -> str:
            nb = _scale_bounds_to_native(work_bounds, scale_x, scale_y, orig_w, orig_h)
            return _invoke_ocr(ocr_fn, rgb[nb[1]:nb[3], nb[0]:nb[2]], nb)

    panel_lines, h_thin, v_thin = _page_panel_lines(work_gray)

    # First detect framed menu/price boards (so a framed menu plaque sitting in top 22%
    # isn't misclassified as an unframed chapter_banner).
    menu_boards = _detect_framed_menu_boards(work_rgb, work_gray, work_bubbles, [], ocr_fn=effective_ocr)

    # Mask out detected framed menu boards before running top-band unframed header detection
    top_exclude = work_bubble_mask.copy()
    for mb in menu_boards:
        x, y, bw, bh = mb["box"]
        top_exclude[y:y + bh, x:x + bw] = 1

    top_headers = _detect_top_band_headers(
        work_rgb,
        work_gray,
        top_exclude,
        panel_lines,
        h_thin,
        v_thin,
        work_top_band_y,
        ocr_fn=effective_ocr,
    )

    combined = [
        _project_region_to_native(item, scale_x, scale_y, orig_w, orig_h)
        for item in (top_headers + menu_boards)
    ]
    for mb in manifest_banners:
        mx, my, mw, mh = mb["box"]
        overlaps = False
        for ex in combined:
            ex_x, ex_y, ex_w, ex_h = ex["box"]
            ix = max(0, min(mx + mw, ex_x + ex_w) - max(mx, ex_x))
            iy = max(0, min(my + mh, ex_y + ex_h) - max(my, ex_y))
            if ix * iy >= 0.25 * min(mw * mh, max(1, ex_w * ex_h)):
                if not ex.get("ocr_title") and mb.get("ocr_title"):
                    ex["ocr_title"] = mb["ocr_title"]
                if not ex.get("ocr_badge") and mb.get("ocr_badge"):
                    ex["ocr_badge"] = mb["ocr_badge"]
                overlaps = True
                break
        if not overlaps:
            combined.append(mb)
    # Deterministic ordering: top-to-bottom, then left-to-right
    combined.sort(key=lambda r: (r["box"][1], r["box"][0]))

    header_regions: list[dict] = []
    for idx, item in enumerate(combined, 1):
        entry = {"id": f"HDR{idx:03d}"}
        entry.update(item)
        header_regions.append(entry)

    return {
        "header_regions": header_regions,
        "width": int(orig_w),
        "height": int(orig_h),
        "top_band_y": int(orig_top_band_y),
    }


def upsert_header_regions(manifest: dict, header_regions: list[dict]) -> list[dict]:
    """Store detected header/menu regions under manifest['header_regions'] without touching manifest['regions']."""
    if not isinstance(manifest, dict):
        raise ValueError("manifest phải là dict")
    if isinstance(header_regions, dict) and "header_regions" in header_regions:
        header_regions = header_regions["header_regions"]
    if not isinstance(header_regions, list):
        raise ValueError("header_regions phải là danh sách")
    stored = copy.deepcopy(header_regions)
    manifest["header_regions"] = stored
    return stored
