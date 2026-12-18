"""Page-top chapter banner, running magazine header, and framed menu/recipe board detector."""
from __future__ import annotations

import copy
import inspect
import re

import cv2
import numpy as np

from .sfx_engine import _load_rgb, _normalize_boxes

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


def _page_panel_lines(gray: np.ndarray) -> np.ndarray:
    """Detect long page/panel divider lines without harming compact badges or menu frames."""
    h, w = gray.shape
    dark = (gray < 135).astype(np.uint8)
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
    return lines


def _detect_dark_badges_in_band(gray_band: np.ndarray, bubble_band: np.ndarray) -> list[dict]:
    """Detect solid dark pill/box badges with light lettering inside (e.g. [MENU.115])."""
    bh, bw = gray_band.shape
    dark = ((gray_band < 85) & (bubble_band == 0)).astype(np.uint8)
    if not np.any(dark):
        return []
    contours, _ = cv2.findContours(dark, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    badges = []
    for cnt in contours:
        x, y, cw, ch = cv2.boundingRect(cnt)
        if cw < 32 or ch < 14 or cw > int(bw * 0.45) or ch > int(bh * 0.55):
            continue
        area = cv2.contourArea(cnt)
        rect_ratio = area / max(1.0, cw * ch)
        if rect_ratio < 0.72:
            continue
        roi = gray_band[y:y + ch, x:x + cw]
        light_frac = float(np.mean(roi > 175))
        dark_frac = float(np.mean(roi < 100))
        # Must look like a dark badge containing crisp white lettering (not a solid black art bar)
        if 0.06 <= light_frac <= 0.55 and dark_frac >= 0.35:
            badges.append({
                "bounds": [int(x), int(y), int(x + cw), int(y + ch)],
                "is_box_badge": True,
                "height": int(ch),
                "width": int(cw),
                "ink_area": int(area),
            })
    return badges


def _detect_top_band_headers(
    rgb: np.ndarray,
    gray: np.ndarray,
    bubble_mask: np.ndarray,
    panel_lines: np.ndarray,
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
    dark_badges = _detect_dark_badges_in_band(gray_band, bubble_band)
    badge_mask = np.zeros((top_band_y, w), np.uint8)
    for b in dark_badges:
        x0, y0, x1, y1 = b["bounds"]
        badge_mask[y0:y1, x0:x1] = 1

    # 2) Extract dark text ink in top band (excluding panels, bubbles, deep art, and dark badges)
    # Estimate local paper background in top band
    top_med = float(np.median(gray_band)) if gray_band.size else 255.0
    if top_med >= 150.0:
        ink = ((gray_band < min(170, int(top_med - 35))) & (panel_band == 0) & (bubble_band == 0) & (deep_art == 0) & (badge_mask == 0)).astype(np.uint8)
    else:
        ink = ((gray_band > max(185, int(top_med + 45))) & (panel_band == 0) & (bubble_band == 0) & (deep_art == 0) & (badge_mask == 0)).astype(np.uint8)

    # Filter out tiny halftone dust specks before line grouping
    cn, clabels, cstats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    glyph_comps = []
    clean_ink = np.zeros_like(ink)
    for idx in range(1, cn):
        gx, gy, gcw, gch, garea = map(int, cstats[idx])
        if (garea >= 10 or max(gcw, gch) >= 5) and garea <= int(0.15 * top_band_y * w):
            clean_ink[clabels == idx] = 1
            glyph_comps.append((gx, gy, gx + gcw, gy + gch, garea))

    # Height-adaptive horizontal line grouping (handles both small running headers and huge bold titles!)
    blocks: list[dict] = list(dark_badges)
    if glyph_comps:
        m = len(glyph_comps)
        parent = list(range(m))

        def _find(a: int) -> int:
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        for i in range(m):
            ix0, iy0, ix1, iy1, _ = glyph_comps[i]
            ih = iy1 - iy0
            for j in range(i + 1, m):
                jx0, jy0, jx1, jy1, _ = glyph_comps[j]
                jh = jy1 - jy0
                v_inter = min(iy1, jy1) - max(iy0, jy0)
                if v_inter <= 0:
                    continue
                min_h = max(1, min(ih, jh))
                max_h = max(ih, jh)
                if (v_inter / min_h) < 0.35 or max_h > min_h * 2.8:
                    continue
                h_gap = max(0, max(ix0, jx0) - min(ix1, jx1))
                max_word_gap = max(22, min(int(w * 0.12), int(round(max_h * 1.25))))
                if h_gap <= max_word_gap:
                    ri, rj = _find(i), _find(j)
                    if ri != rj:
                        parent[rj] = ri

        groups: dict[int, list[int]] = {}
        for i in range(m):
            groups.setdefault(_find(i), []).append(i)

        for members in groups.values():
            tx0 = min(glyph_comps[i][0] for i in members)
            ty0 = min(glyph_comps[i][1] for i in members)
            tx1 = max(glyph_comps[i][2] for i in members)
            ty1 = max(glyph_comps[i][3] for i in members)
            tw, th = tx1 - tx0, ty1 - ty0
            if tw < 22 or th < 10:
                continue
            if th > int(top_band_y * 0.78) and tw < th * 0.7:
                continue
            ink_area = sum(glyph_comps[i][4] for i in members)
            if ink_area < 45:
                continue
            if (ink_area / max(1, tw * th)) > 0.80:
                continue
            blocks.append({
                "bounds": [int(tx0), int(ty0), int(tx1), int(ty1)],
                "is_box_badge": False,
                "height": int(th),
                "width": int(tw),
                "ink_area": int(ink_area),
            })

    if not blocks:
        return []

    # Optional OCR pass on top-band blocks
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
            used[i] = True
            used[j] = True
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
                "confidence": 0.92 if a["is_episode_tag"] else 0.84,
            })

    # --- Pass 2: Standalone remaining blocks -> chapter_banner or running_header ---
    running_max_y = max(36, int(round(h * 0.10)))
    running_max_h = max(24, int(round(h * 0.032)))

    for i, blk in enumerate(blocks):
        if used[i]:
            continue
        x0, y0, x1, y1 = blk["bounds"]
        bw, bh = blk["width"], blk["height"]

        # Standalone small strip near top edge -> running_header
        if y1 <= running_max_y and bh <= running_max_h and not blk["is_box_badge"]:
            cx = (x0 + x1) * 0.5
            if cx < w * 0.36:
                align = "left"
            elif cx > w * 0.64:
                align = "right"
            else:
                align = "center"
            cb = _pad_bounds(blk["bounds"], 4, 3, w, h)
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
                "confidence": 0.80,
            })
            used[i] = True
            continue

        # Prominent wide or bold title banner in top 22% -> chapter_banner
        if bh >= max(22, int(round(h * 0.024))) and bw >= max(70, int(round(w * 0.12))):
            # Check if OCR reveals inline badge prefix + title in a single wide line
            keep_badge = None
            clean_b = _pad_bounds(blk["bounds"], 5, 4, w, h)
            ocr_txt = blk.get("ocr", "")
            m_tag = EPISODE_BADGE_RE.match(ocr_txt)
            if m_tag and len(ocr_txt) > m_tag.end() + 1:
                # Split at largest horizontal whitespace gap inside first 45% of banner width
                sub_ink = clean_ink[y0:y1, x0:x1]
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
                "confidence": 0.82,
            })
            used[i] = True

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
        if int(col_slice.sum()) < max(18, int(round(cw * ch * 0.05))):
            continue
        col_n_cc, _, _, _ = cv2.connectedComponentsWithStats(col_slice[cy0:cy1, :], connectivity=8)
        if col_n_cc - 1 < 2 and ch < cw * 3.0:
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

    # Reject panels dominated by a giant single artwork silhouette
    n_cc, _, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    if n_cc <= 2:
        return None
    max_cc_area = int(stats[1:, cv2.CC_STAT_AREA].max())
    if max_cc_area > int(0.16 * inner.size):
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

    # 1) Multi-column vertical menu / price board check
    raw_cols = _extract_vertical_columns(body_ink)
    if len(raw_cols) >= 2:
        col_widths = [c[2] - c[0] for c in raw_cols]
        # Verify consistent column widths and genuine vertical gutter spacing
        if max(col_widths) / max(1.0, min(col_widths)) <= 4.2:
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
        if not in_top_badge_zone and area_frac <= 0.16 and n_cc >= 5 and iw >= ih * 1.15 and max_cc_area <= int(0.11 * inner.size):
            text_span_h = int(ys_r.max() - ys_r.min() + 1)
            if 0.18 <= (text_span_h / max(1, ih)) <= 0.90:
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
    dark_borders = cv2.dilate((gray < 140).astype(np.uint8), np.ones((3, 3), np.uint8))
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
            c_area = cv2.contourArea(cnt)
            if (c_area / max(1.0, box_area)) < 0.80:
                continue
            peri = cv2.arcLength(cnt, True)
            approx = cv2.approxPolyDP(cnt, 0.025 * peri, True)
            if not (4 <= len(approx) <= 8):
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
        c_area = cv2.contourArea(cnt)
        if (c_area / max(1.0, box_area)) < 0.82:
            continue
        peri = cv2.arcLength(cnt, True)
        approx = cv2.approxPolyDP(cnt, 0.025 * peri, True)
        if not (4 <= len(approx) <= 8):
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

    return [item for idx, item in enumerate(found) if not merged_flags[idx]]


def detect_header_menu_regions(
    image_or_path,
    bubble_boxes=(),
    *,
    ocr_fn=None,
) -> dict:
    """Detect page-top chapter banners, running headers, and framed menu/recipe boards.

    Scans the top 22% of the page (plus framed rectangular menu plaques across the page)
    and distinguishes number/badge zones (keep_badge_bounds) from cleanable title/menu zones
    (clean_bounds), returning structured ``header_regions`` with ``recommended_font_role: 'title_menu'``.
    """
    rgb = _load_rgb(image_or_path)
    h, w = rgb.shape[:2]
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    top_band_y = max(24, int(round(h * 0.22)))

    norm_bubbles = _normalize_boxes(bubble_boxes, w, h)
    bubble_mask = np.zeros((h, w), np.uint8)
    for bx, by, bw, bh in norm_bubbles:
        x0, y0 = max(0, bx - 2), max(0, by - 2)
        x1, y1 = min(w, bx + bw + 2), min(h, by + bh + 2)
        bubble_mask[y0:y1, x0:x1] = 1

    panel_lines = _page_panel_lines(gray)

    # First detect framed menu/price boards (so a framed menu plaque sitting in top 22%
    # isn't misclassified as an unframed chapter_banner).
    menu_boards = _detect_framed_menu_boards(rgb, gray, norm_bubbles, [], ocr_fn=ocr_fn)

    # Mask out detected framed menu boards before running top-band unframed header detection
    top_exclude = bubble_mask.copy()
    for mb in menu_boards:
        x, y, bw, bh = mb["box"]
        top_exclude[y:y + bh, x:x + bw] = 1

    top_headers = _detect_top_band_headers(
        rgb,
        gray,
        top_exclude,
        panel_lines,
        top_band_y,
        ocr_fn=ocr_fn,
    )

    combined = top_headers + menu_boards
    # Deterministic ordering: top-to-bottom, then left-to-right
    combined.sort(key=lambda r: (r["box"][1], r["box"][0]))

    header_regions: list[dict] = []
    for idx, item in enumerate(combined, 1):
        entry = {"id": f"HDR{idx:03d}"}
        entry.update(item)
        header_regions.append(entry)

    return {
        "header_regions": header_regions,
        "width": int(w),
        "height": int(h),
        "top_band_y": int(top_band_y),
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
