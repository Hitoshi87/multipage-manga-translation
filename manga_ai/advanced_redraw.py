"""Advanced hard-region redraw with structural line-art guard, screentone patch synthesis, and LaMa/offline fallback."""
from __future__ import annotations

import math
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from .cover_redraw import _lettering_mask
from .engine import Cancelled, check_cancel, read_image, save_image
from .tone_screentone import _repeat_vectors, restore_flat, restore_gradient, restore_screentone

VALID_MODES = ("auto", "flat", "screentone", "lama", "ai", "patch", "inpaint")


def _validate_bounds(bounds, width: int, height: int) -> tuple[int, int, int, int]:
    if (
        not isinstance(bounds, (list, tuple))
        or len(bounds) != 4
        or any(type(value) is not int for value in bounds)
    ):
        raise ValueError("Vùng redraw phải có bốn tọa độ pixel nguyên [x0, y0, x1, y1]")
    x0, y0, x1, y1 = bounds
    if not (0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height):
        raise ValueError("Vùng redraw nằm ngoài tài liệu")
    if min(x1 - x0, y1 - y0) < 9 or (x1 - x0) * (y1 - y0) > 4_000_000:
        raise ValueError("Hãy khoanh vùng redraw hợp lệ (tối thiểu 9 × 9 px, tối đa 4 MP)")
    return x0, y0, x1, y1


def _load_input_rgb(input_path) -> np.ndarray:
    if isinstance(input_path, np.ndarray):
        arr = input_path
        if arr.ndim == 2:
            return cv2.cvtColor(arr.astype(np.uint8), cv2.COLOR_GRAY2RGB)
        return np.ascontiguousarray(arr[:, :, :3].astype(np.uint8))
    return read_image(input_path)


# ---------------------------------------------------------------------------
# Periodic Screentone Detection & Phase-Matched Synthesis
# ---------------------------------------------------------------------------

def _shift_ncc(gray_f: np.ndarray, valid: np.ndarray, rows: np.ndarray, cols: np.ndarray, dx: int, dy: int) -> tuple[float, float, int]:
    """Compute (sad, ncc, count) on mean-subtracted gray for shift (dx, dy) over valid pixels."""
    h, w = gray_f.shape
    yy = rows + dy
    xx = cols + dx
    ok = (yy < h) & (xx >= 0) & (xx < w)
    ok[ok] = valid[yy[ok], xx[ok]]
    cnt = int(ok.sum())
    if cnt < 64:
        return 999.0, -1.0, cnt
    a = gray_f[rows[ok], cols[ok]]
    b = gray_f[yy[ok], xx[ok]]
    sad = float(np.abs(a - b).mean())
    a0 = a - a.mean()
    b0 = b - b.mean()
    denom = math.sqrt(float(np.sum(a0 * a0)) * float(np.sum(b0 * b0)))
    if denom < 1e-3:
        return sad, 0.0, cnt
    ncc = float(np.sum(a0 * b0)) / denom
    return sad, ncc, cnt


def _find_periodic_basis(
    rgb: np.ndarray,
    valid: np.ndarray,
    *,
    max_shift: int = 22,
    max_sad: float = 16.0,
) -> tuple[tuple[int, int], tuple[int, int]] | None:
    """Discover two independent 2D lattice repeat vectors for periodic halftone screentone."""
    if int(valid.sum()) < 100:
        return None
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    vals = gray[valid]
    if float(np.std(vals)) < 11.5:
        return None
    # Require genuine high-frequency texture energy (rejects smooth linear gradients AND flat paper!)
    gray_f = gray.astype(np.float32)
    lowpass = cv2.boxFilter(gray_f, -1, (11, 11))
    highpass = gray_f - lowpass
    if float(np.std(highpass[valid])) < 10.0:
        return None
    med = float(np.median(vals))
    non_med_share = float(np.mean(np.abs(vals.astype(np.float32) - med) > 16.0))
    if non_med_share < 0.045:
        return None

    rows, cols = np.nonzero(valid)
    if len(rows) > 2048:
        idx = np.random.default_rng(0).choice(len(rows), 2048, replace=False)
        rows, cols = rows[idx], cols[idx]

    # First try the strict, fast repeat vector finder from tone_screentone, verified via high-pass NCC!
    strict = _repeat_vectors(rgb, valid)
    if strict:
        verified = []
        for dx, dy in strict:
            sad, _, _ = _shift_ncc(gray_f, valid, rows, cols, dx, dy)
            _, hp_ncc, _ = _shift_ncc(highpass, valid, rows, cols, dx, dy)
            if hp_ncc >= 0.70 and sad <= 12.0:
                verified.append((dx, dy))
        if verified:
            ax, ay = verified[0]
            for bx, by in verified[1:]:
                if abs(ax * by - ay * bx) >= 4:
                    return (ax, ay), (bx, by)

    # Relaxed SSD + high-pass NCC vectorized search for mild JPEG noise or larger halftone pitches.
    candidates = []
    for dy in range(0, max_shift + 1):
        for dx in range(-max_shift, max_shift + 1):
            if dx * dx + dy * dy < 9 or (dy == 0 and dx <= 0):
                continue
            sad, _, _ = _shift_ncc(gray_f, valid, rows, cols, dx, dy)
            if sad > max_sad:
                continue
            _, hp_ncc, _ = _shift_ncc(highpass, valid, rows, cols, dx, dy)
            if hp_ncc >= 0.70:
                candidates.append((sad, -hp_ncc, dx * dx + dy * dy, dx, dy))

    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0] > 6.0, item[2], item[0]))
    best_sad = min(c[0] for c in candidates)
    cutoff = max(6.0, best_sad * 1.65)
    good = [(dx, dy) for sad, _, _, dx, dy in candidates if sad <= cutoff]
    if not good:
        return None
    ax, ay = good[0]
    for bx, by in good[1:]:
        if abs(ax * by - ay * bx) >= 4:
            return (ax, ay), (bx, by)
    return None


def _predict_screentone_background(
    rgb: np.ndarray,
    valid: np.ndarray,
    basis: tuple[tuple[int, int], tuple[int, int]],
) -> tuple[np.ndarray, float] | None:
    """Predict phase-locked screentone RGB across the whole crop and measure border fit error."""
    (ax, ay), (bx, by) = basis
    period = abs(ax * by - ay * bx)
    if period < 2 or period > 900:
        return None

    h, w = rgb.shape[:2]
    yy, xx = np.indices((h, w))
    phase_map = ((by * xx - bx * yy) % period) * period + ((ax * yy - ay * xx) % period)

    train_phases = phase_map[valid]
    train_colors = rgb[valid]
    keys, inv, counts = np.unique(train_phases, return_inverse=True, return_counts=True)
    if len(keys) < period * 0.90 or counts.min() < 1:
        return None

    # Median/mean closest observed RGB for every observed phase
    sums = np.column_stack([np.bincount(inv, train_colors[:, c]) for c in range(3)])
    means = sums / counts[:, None]
    errors = np.abs(train_colors.astype(np.float32) - means[inv]).max(axis=1)
    order = np.lexsort((errors, inv))
    palette = train_colors[order[np.r_[0, np.cumsum(counts)[:-1]]]]
    fit_err = float(np.median(errors))

    # Build lookup table for all grid pixels
    if len(keys) == period:
        flat_idx = np.searchsorted(keys, phase_map.ravel())
        predicted = palette[flat_idx].reshape(h, w, 3)
    else:
        # Fill any rare missing phase with nearest observed phase key
        predicted = rgb.copy()
        flat_phases = phase_map.ravel()
        pos = np.searchsorted(keys, flat_phases)
        matched = (pos < len(keys)) & (keys[np.minimum(pos, len(keys) - 1)] == flat_phases)
        out_flat = predicted.reshape(-1, 3)
        out_flat[matched] = palette[pos[matched]]
        predicted = out_flat.reshape(h, w, 3)

    return predicted, fit_err


def _reconstruct_screentone_patches(
    padded: np.ndarray,
    padded_mask: np.ndarray,
    basis: tuple[tuple[int, int], tuple[int, int]] | None = None,
) -> tuple[np.ndarray, str]:
    """Reconstruct halftone screentone inside padded_mask using lattice tiling + exemplar patch search."""
    # 1) Try exact conservative lattice restorer from tone_screentone first
    exact = restore_screentone(padded, padded_mask)
    if exact is not None:
        return exact, "screentone_lattice"

    valid = padded_mask == 0
    if basis is None:
        basis = _find_periodic_basis(padded, valid)

    result = padded.copy()
    hole = padded_mask > 0
    remaining = hole.copy()

    # 2) Nearest-offset phase-aligned lattice tile copy (handles both uniform & shaded screentone!)
    if basis is not None:
        (ax, ay), (bx, by) = basis
        h, w = padded.shape[:2]
        # Generate integer lattice shifts sorted by Euclidean length
        max_steps_a = max(2, min(28, int(math.hypot(h, w) / max(1.0, math.hypot(ax, ay))) + 1))
        max_steps_b = max(2, min(28, int(math.hypot(h, w) / max(1.0, math.hypot(bx, by))) + 1))
        limit = min(14, max(max_steps_a, max_steps_b))
        shifts = []
        for u in range(-limit, limit + 1):
            for v in range(-limit, limit + 1):
                if u == 0 and v == 0:
                    continue
                sx = u * ax + v * bx
                sy = u * ay + v * by
                d2 = sx * sx + sy * sy
                if 0 < d2 <= (h * h + w * w):
                    shifts.append((d2, sx, sy))
        shifts.sort(key=lambda t: t[0])

        # Vectorized nearest unmasked lattice-equivalent pixel copy
        for _, sx, sy in shifts:
            if not np.any(remaining):
                break
            ry, rx = np.nonzero(remaining)
            ny = ry + sy
            nx = rx + sx
            ok = (ny >= 0) & (ny < h) & (nx >= 0) & (nx < w)
            if not np.any(ok):
                continue
            ok_idx = np.flatnonzero(ok)
            valid_hit = valid[ny[ok_idx], nx[ok_idx]]
            if not np.any(valid_hit):
                continue
            hit_idx = ok_idx[valid_hit]
            result[ry[hit_idx], rx[hit_idx]] = padded[ny[hit_idx], nx[hit_idx]]
            remaining[ry[hit_idx], rx[hit_idx]] = False

        # Phase palette backup for any deep interior pixels not reached by bounded shifts
        if np.any(remaining):
            pred = _predict_screentone_background(padded, valid, basis)
            if pred is not None:
                expected_bg, _ = pred
                result[remaining] = expected_bg[remaining]
                remaining[:] = False

    # 3) Exemplar patch-tiling via SSD/NCC template matching for 1D/irregular screentone
    if np.any(remaining):
        result = _exemplar_patch_fill(result, remaining, valid)

    return result, "screentone_patch_tile"


def _exemplar_patch_fill(
    image: np.ndarray,
    hole_mask: np.ndarray,
    original_valid: np.ndarray,
    *,
    patch_radius: int = 6,
) -> np.ndarray:
    """Onion-peel SSD/NCC exemplar patch tiling for non-lattice periodic textures."""
    out = image.copy()
    rem = hole_mask.astype(np.uint8).copy()
    filled_valid = original_valid.copy()
    h, w = rem.shape
    p = max(3, min(patch_radius, min(h, w) // 6))
    psz = 2 * p + 1

    # Pre-find regions where full psz x psz source patches are 100% original unmasked pixels
    src_ok = cv2.erode(original_valid.astype(np.uint8), np.ones((psz, psz), np.uint8), borderType=cv2.BORDER_CONSTANT, borderValue=0) > 0
    if not np.any(src_ok):
        # Not enough unmasked patch room: Navier-Stokes fallback
        return cv2.inpaint(out, rem * 255, 3, cv2.INPAINT_NS)

    src_gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY).astype(np.float32)
    step = max(2, p)
    max_iters = 160
    for _ in range(max_iters):
        if not np.any(rem):
            break
        # Boundary pixels of remaining hole that touch already-known pixels
        eroded = cv2.erode(rem, np.ones((3, 3), np.uint8))
        boundary = (rem > 0) & (eroded == 0)
        by, bx = np.nonzero(boundary)
        if len(by) == 0:
            break
        # Process a stride subset per ring for speed while guaranteeing full coverage
        picked = list(range(0, len(by), max(1, step)))
        out_gray = cv2.cvtColor(out, cv2.COLOR_RGB2GRAY).astype(np.float32)
        for idx in picked:
            cy, cx = int(by[idx]), int(bx[idx])
            if rem[cy, cx] == 0:
                continue
            y0, y1 = max(0, cy - p), min(h, cy + p + 1)
            x0, x1 = max(0, cx - p), min(w, cx + p + 1)
            th, tw = y1 - y0, x1 - x0
            if th < 5 or tw < 5:
                continue
            templ = out_gray[y0:y1, x0:x1]
            tmask = filled_valid[y0:y1, x0:x1].astype(np.float32)
            if tmask.sum() < 6:
                continue
            # Restrict template search to a local neighborhood for speed & local tone consistency
            s_rad = min(max(h, w), 64)
            sy0, sy1 = max(0, cy - s_rad), min(h, cy + s_rad + 1)
            sx0, sx1 = max(0, cx - s_rad), min(w, cx + s_rad + 1)
            search = src_gray[sy0:sy1, sx0:sx1]
            if search.shape[0] < th or search.shape[1] < tw:
                continue
            res = cv2.matchTemplate(search, templ, cv2.TM_SQDIFF, mask=tmask)
            # Only allow fully valid original source patches
            valid_top = cv2.erode(
                original_valid[sy0:sy1, sx0:sx1].astype(np.uint8),
                np.ones((th, tw), np.uint8),
                anchor=(0, 0),
                borderType=cv2.BORDER_CONSTANT,
                borderValue=0,
            )[:res.shape[0], :res.shape[1]] > 0
            if not np.any(valid_top):
                continue
            res_masked = np.where(valid_top, res, np.inf)
            best_flat = int(np.argmin(res_masked))
            if not math.isfinite(float(res_masked.ravel()[best_flat])):
                continue
            my, mx = divmod(best_flat, res.shape[1])
            src_patch = image[sy0 + my:sy0 + my + th, sx0 + mx:sx0 + mx + tw]
            target_hole = rem[y0:y1, x0:x1] > 0
            out[y0:y1, x0:x1][target_hole] = src_patch[target_hole]
            rem[y0:y1, x0:x1][target_hole] = 0
            filled_valid[y0:y1, x0:x1][target_hole] = True
        if int(rem.sum()) == int(hole_mask.sum()):
            break

    if np.any(rem):
        ns = cv2.inpaint(out, rem * 255, 3, cv2.INPAINT_NS)
        out[rem > 0] = ns[rem > 0]
    return out


# ---------------------------------------------------------------------------
# Multi-Polarity & Outlined Glyph Extraction + Structural Line-Art Guard
# ---------------------------------------------------------------------------

def _apply_structural_line_art_guard(
    raw_fg: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Preserve thin continuous line-art entering & exiting bounds; separate overlaid thick glyphs.

    Returns (filtered_glyph_mask, protected_line_mask).
    """
    h, w = raw_fg.shape
    mask = (raw_fg > 0).astype(np.uint8)
    protected = np.zeros((h, w), np.uint8)
    if not np.any(mask):
        return mask, protected

    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    edge_tol = 2
    band_w = max(4, min(14, min(h, w) // 6))

    for idx in range(1, n):
        x, y, cw, ch, area = map(int, stats[idx])
        if area < 4:
            continue
        touches_left = x <= edge_tol
        touches_right = (x + cw) >= (w - edge_tol)
        touches_top = y <= edge_tol
        touches_bottom = (y + ch) >= (h - edge_tol)
        edges_touched = int(touches_left) + int(touches_right) + int(touches_top) + int(touches_bottom)

        # Also catch thin lines touching 1 edge that span almost across the full box
        spans_wide_thin = (
            edges_touched == 1
            and (cw >= int(w * 0.80) or ch >= int(h * 0.80))
            and (area / max(1, cw * ch) <= 0.12)
        )
        if edges_touched < 2 and not spans_wide_thin:
            # Protect clipped non-text solid artwork chunks touching 1 edge
            if edges_touched == 1 and area > int(0.18 * h * w):
                comp_hit = labels == idx
                mask[comp_hit] = 0
                protected[comp_hit] = 1
            continue

        comp = (labels == idx).astype(np.uint8)
        dist = cv2.distanceTransform(comp, cv2.DIST_L2, 5)

        # Measure stroke half-width tightly at the touched edges of the marquee
        edge_zone = np.zeros((h, w), bool)
        tight_band = min(5, band_w)
        if touches_left:
            edge_zone[:, :tight_band] = True
        if touches_right:
            edge_zone[:, max(0, w - tight_band):] = True
        if touches_top:
            edge_zone[:tight_band, :] = True
        if touches_bottom:
            edge_zone[max(0, h - tight_band):, :] = True

        edge_dists = dist[(comp > 0) & edge_zone]
        if edge_dists.size == 0:
            edge_r = float(np.median(dist[comp > 0]))
        else:
            edge_r = float(np.percentile(edge_dists, 65))
        edge_r = max(1.0, edge_r)

        # A continuous thin line (panel border, speedline, architecture) has half-width <= 4.5px
        if edge_r <= 4.5:
            # Separate thicker overlaid text strokes from the thin continuous line via morphological opening
            open_d = max(5, int(math.floor(edge_r * 2.0)) + 2)
            if open_d % 2 == 0:
                open_d += 1
            open_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (open_d, open_d))
            thick_cores = cv2.morphologyEx(comp, cv2.MORPH_OPEN, open_kernel)

            # Discard tiny specks or border-hugging thickenings from thick_cores
            if np.any(thick_cores):
                tn, tlabels, tstats, _ = cv2.connectedComponentsWithStats(thick_cores, connectivity=8)
                kept_cores = np.zeros_like(thick_cores)
                for tid in range(1, tn):
                    tx, ty, tcw, tch, tarea = map(int, tstats[tid])
                    t_touches = (tx <= 1) or (ty <= 1) or (tx + tcw >= w - 1) or (ty + tch >= h - 1)
                    if tarea >= 16 and not t_touches:
                        kept_cores[tlabels == tid] = 1
                thick_cores = kept_cores

            if np.any(thick_cores):
                # Recover full stroke width of overlaid thick text glyphs, while keeping the
                # thin continuous line strictly outside the text strokes protected!
                recover_d = open_d + 4
                if recover_d % 2 == 0:
                    recover_d += 1
                glyph_zone = cv2.dilate(
                    thick_cores,
                    cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (recover_d, recover_d)),
                )
                # Never claim pixels within 2px of edges where the line enters/exits
                glyph_zone[:2, :] = 0
                glyph_zone[-2:, :] = 0
                glyph_zone[:, :2] = 0
                glyph_zone[:, -2:] = 0

                line_only = (comp > 0) & (glyph_zone == 0)
                mask[line_only] = 0
                protected[line_only] = 1
            else:
                # Pure continuous structural line-art across bounds: protect 100% of it!
                mask[comp > 0] = 0
                protected[comp > 0] = 1
        elif area > int(0.25 * h * w):
            # Massive clipped dark shape entering & exiting bounds: preserve artwork
            mask[comp > 0] = 0
            protected[comp > 0] = 1

    return mask, protected


def extract_hard_glyph_mask(
    crop: np.ndarray,
    *,
    protect_line_art: bool = True,
    padded: np.ndarray | None = None,
    local_roi=None,
) -> tuple[np.ndarray, np.ndarray, tuple[tuple[int, int], tuple[int, int]] | None]:
    """Extract dark, white, colored, and halo-outlined glyphs inside crop.

    Returns (mask_u8, protected_line_mask_u8, detected_screentone_basis_or_None).
    """
    h, w = crop.shape[:2]
    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)

    # 1) Inspect outer context / border to check for periodic screentone or uniform paper
    basis: tuple[tuple[int, int], tuple[int, int]] | None = None
    screentone_fg = np.zeros((h, w), np.uint8)
    if padded is not None and local_roi is not None:
        outer_valid = np.ones(padded.shape[:2], bool)
        outer_valid[local_roi] = False
        if int(outer_valid.sum()) >= 120:
            basis = _find_periodic_basis(padded, outer_valid)
            if basis is not None:
                pred = _predict_screentone_background(padded, outer_valid, basis)
                if pred is not None:
                    expected_padded, fit_err = pred
                    if fit_err <= 16.0:
                        expected_crop = expected_padded[local_roi]
                        diff = np.abs(crop.astype(np.int16) - expected_crop.astype(np.int16)).max(axis=2)
                        # Foreground glyphs diverge strongly from expected halftone phase
                        raw_diff = (diff >= max(36, int(fit_err * 2.5 + 24))).astype(np.uint8)
                        # Close tiny dot-overlap gaps inside glyph strokes (only small 3x3 close)
                        closed = cv2.morphologyEx(raw_diff, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
                        # Filter isolated noise specks
                        nc, lbl, st, _ = cv2.connectedComponentsWithStats(closed, connectivity=8)
                        for cid in range(1, nc):
                            cx, cy, cw, ch, carea = map(int, st[cid])
                            if carea >= 12 and max(cw, ch) >= 4:
                                screentone_fg[lbl == cid] = 1

    # 2) Border statistics for flat vs textured background detection
    border_rgb = np.concatenate([crop[0], crop[-1], crop[:, 0], crop[:, -1]])
    border_gray = np.concatenate([gray[0], gray[-1], gray[:, 0], gray[:, -1]])
    bg_rgb_med = np.median(border_rgb, axis=0).astype(np.int16)
    bg_gray_med = float(np.median(border_gray))
    border_err = float(np.quantile(np.abs(border_rgb.astype(np.int16) - bg_rgb_med).max(axis=1), 0.94))

    raw_fg = np.zeros((h, w), np.uint8)

    if basis is not None and np.any(screentone_fg):
        # Screentone phase diff already cleanly isolated dark, white, and outlined glyphs!
        raw_fg |= screentone_fg
    elif border_err <= 16.0:
        # Clean/mostly-uniform background (flat paper, flat gray, or flat dark panel)
        delta = np.abs(crop.astype(np.int16) - bg_rgb_med).max(axis=2)
        thresh = max(24.0, border_err + 12.0)
        raw_fg |= (delta >= thresh).astype(np.uint8)
    else:
        # Textured, gradient, or complex artwork background: multi-polarity local contrast
        k = max(15, min(55, (min(h, w) // 3) | 1))
        kern = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
        local_hi = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, kern)
        local_lo = cv2.morphologyEx(gray, cv2.MORPH_OPEN, kern)

        # (a) Dark-on-light strokes
        dark_raw = ((gray < 145) & ((local_hi.astype(np.int16) - gray.astype(np.int16)) >= 34)).astype(np.uint8)
        # Filter tiny isolated halftone dots
        dn, dlabels, dstats, _ = cv2.connectedComponentsWithStats(dark_raw, connectivity=4)
        for idx in range(1, dn):
            _, _, cw, ch, area = map(int, dstats[idx])
            if area >= 18 or max(cw, ch) >= 7:
                raw_fg[dlabels == idx] = 1

        # (b) White-on-dark strokes
        bright_raw = ((gray > 205) & ((gray.astype(np.int16) - local_lo.astype(np.int16)) >= 45)).astype(np.uint8)
        bn, blabels, bstats, _ = cv2.connectedComponentsWithStats(bright_raw, connectivity=8)
        for idx in range(1, bn):
            bx, by, cw, ch, area = map(int, bstats[idx])
            if area < 12 or max(cw, ch) < 4 or area > int(0.30 * h * w):
                continue
            clipped = bx == 0 or by == 0 or bx + cw == w or by + ch == h
            if clipped and area > int(0.12 * h * w):
                continue
            raw_fg[blabels == idx] = 1

        # (c) Cover-style white & colored lettering (with dark outlines)
        cover_m = _lettering_mask(crop)
        if np.any(cover_m):
            raw_fg |= (cover_m > 0).astype(np.uint8)

    # 3) Explicitly capture outlined glyph halos (both white-with-dark-outline & dark-with-white-halo)
    # 3a) Bright white interior surrounded by dark outline -> include both interior and outline
    white_cand = ((gray > 212) & (np.ptp(crop, axis=2) <= 38)).astype(np.uint8)
    wn, wlabels, wstats, _ = cv2.connectedComponentsWithStats(white_cand, connectivity=8)
    for idx in range(1, wn):
        wx, wy, cw, ch, area = map(int, wstats[idx])
        if area < 10 or area > int(0.22 * h * w):
            continue
        if wx == 0 or wy == 0 or wx + cw == w or wy + ch == h:
            continue
        sub_x0, sub_y0 = max(0, wx - 4), max(0, wy - 4)
        sub_x1, sub_y1 = min(w, wx + cw + 4), min(h, wy + ch + 4)
        comp = (wlabels[sub_y0:sub_y1, sub_x0:sub_x1] == idx).astype(np.uint8)
        ring = (cv2.dilate(comp, np.ones((5, 5), np.uint8)) > 0) & (comp == 0)
        sub_g = gray[sub_y0:sub_y1, sub_x0:sub_x1]
        if ring.any() and float(np.mean(sub_g[ring] < 115)) >= 0.50:
            raw_fg[sub_y0:sub_y1, sub_x0:sub_x1][comp > 0] = 1
            outline = (cv2.dilate(comp, np.ones((9, 9), np.uint8)) > 0) & (sub_g < 140)
            raw_fg[sub_y0:sub_y1, sub_x0:sub_x1][outline] = 1

    # 3b) Dark glyph core surrounded by bright white halo on darker background -> include white halo
    if bg_gray_med < 215.0 or basis is not None:
        dark_core = ((raw_fg > 0) & (gray < 110)).astype(np.uint8)
        if np.any(dark_core):
            halo_ring = (cv2.dilate(dark_core, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))) > 0) & (dark_core == 0)
            bright_halo = halo_ring & (gray > 218) & (np.ptp(crop, axis=2) <= 32)
            # Confirm it's genuinely a white halo (bright pixels hug dark core)
            near_ring = (cv2.dilate(dark_core, np.ones((5, 5), np.uint8)) > 0) & (dark_core == 0)
            if near_ring.any() and float(np.mean(gray[near_ring] > 215)) >= 0.35:
                raw_fg[bright_halo] = 1

    # 4) Structural Line-Art Guard
    if protect_line_art:
        glyph_fg, protected = _apply_structural_line_art_guard(raw_fg)
    else:
        glyph_fg = (raw_fg > 0).astype(np.uint8)
        protected = np.zeros((h, w), np.uint8)

    if not np.any(glyph_fg):
        return np.zeros((h, w), np.uint8), protected, basis

    # Remove residual 1-5px isolated dust
    fn, flabels, fstats, _ = cv2.connectedComponentsWithStats(glyph_fg, connectivity=8)
    clean_fg = np.zeros((h, w), np.uint8)
    for idx in range(1, fn):
        if int(fstats[idx, cv2.CC_STAT_AREA]) >= 6:
            clean_fg[flabels == idx] = 1

    if not np.any(clean_fg):
        return np.zeros((h, w), np.uint8), protected, basis

    # Subtle antialiasing halo dilation, strictly clipped away from protected line-art
    halo_d = 3 if min(h, w) < 120 else 5
    mask = cv2.dilate(clean_fg, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (halo_d, halo_d)))
    if protect_line_art and np.any(protected):
        # Keep a 1px buffer around protected continuous line-art so halos never chew into it
        mask[protected > 0] = 0

    # Safety bound: avoid erasing > 75% of a textured crop
    max_frac = 0.85 if border_err <= 16.0 else 0.72
    if float(np.mean(mask > 0)) > max_frac:
        mask = clean_fg
        if protect_line_art and np.any(protected):
            mask[protected > 0] = 0

    return (mask > 0).astype(np.uint8) * 255, protected, basis


# ---------------------------------------------------------------------------
# Background Classification & Reconstruction Backends
# ---------------------------------------------------------------------------

def _classify_region_background(
    padded: np.ndarray,
    padded_mask: np.ndarray,
    detected_basis: tuple[tuple[int, int], tuple[int, int]] | None,
    padded_protected: np.ndarray | None = None,
) -> tuple[str, tuple[tuple[int, int], tuple[int, int]] | None]:
    """Classify local background around padded_mask as 'flat', 'screentone', or 'gradient_or_art'."""
    valid = padded_mask == 0
    if padded_protected is not None and np.any(padded_protected):
        valid = valid & (cv2.dilate((padded_protected > 0).astype(np.uint8), np.ones((5, 5), np.uint8)) == 0)
    if int(valid.sum()) < 30:
        return "gradient_or_art", None

    ring = (cv2.dilate(padded_mask, np.ones((25, 25), np.uint8)) > 0) & valid
    sample_mask = ring if int(ring.sum()) >= 60 else valid
    samples = padded[sample_mask].astype(np.float32)
    med = np.median(samples, axis=0)
    dev = np.abs(samples - med).max(axis=1)
    std_max = float(np.max(np.std(samples, axis=0)))
    q98_dev = float(np.quantile(dev, 0.98))
    if std_max <= 6.5 and q98_dev <= 13.0:
        return "flat", None

    basis = detected_basis or _find_periodic_basis(padded, valid)
    if basis is not None:
        return "screentone", basis

    return "gradient_or_art", None


def _reconstruct_flat_paper(padded: np.ndarray, padded_mask: np.ndarray) -> np.ndarray:
    """Crisp flat paper reconstruction with matched median RGB and subtle natural grain."""
    exact = restore_flat(padded, padded_mask)
    if exact is not None:
        return exact

    valid = padded_mask == 0
    ring = (cv2.dilate(padded_mask, np.ones((21, 21), np.uint8)) > 0) & valid
    samples = padded[ring] if int(ring.sum()) >= 32 else padded[valid]
    if len(samples) == 0:
        return padded.copy()

    med = np.median(samples, axis=0)
    dev = np.abs(samples.astype(np.float32) - med).max(axis=1)
    inliers = samples[dev <= max(14.0, float(np.quantile(dev, 0.85)))]
    if len(inliers) < 12:
        inliers = samples
    paper_rgb = np.median(inliers, axis=0)
    grain_std = float(np.mean(np.std(inliers.astype(np.float32), axis=0)))

    out = padded.copy()
    hole = padded_mask > 0
    fill = np.broadcast_to(paper_rgb, (int(hole.sum()), 3)).astype(np.float32).copy()
    # Preserve natural subtle paper grain without adding noise to digitally clean paper
    if 1.2 <= grain_std <= 5.5:
        rng = np.random.default_rng(int(hole.sum()) + int(paper_rgb.sum()))
        noise = rng.normal(0.0, grain_std * 0.65, size=(fill.shape[0], 1)).astype(np.float32)
        fill = fill + noise
    out[hole] = np.clip(np.rint(fill), 0, 255).astype(np.uint8)
    return out


def _bridge_interrupted_straight_lines(
    reconstructed: np.ndarray,
    padded: np.ndarray,
    padded_mask: np.ndarray,
    padded_protected: np.ndarray,
) -> np.ndarray:
    """Reconnect collinear thin protected line-art segments interrupted by an erased glyph."""
    if not np.any(padded_protected):
        return reconstructed

    # Find connected segments of protected line-art that touch the erased mask boundary
    touch_band = cv2.dilate(padded_mask, np.ones((5, 5), np.uint8)) > 0
    n, labels, stats, _ = cv2.connectedComponentsWithStats(padded_protected, connectivity=8)
    touching_lines = []
    for idx in range(1, n):
        comp = labels == idx
        if not np.any(comp & touch_band) or int(stats[idx, cv2.CC_STAT_AREA]) < 15:
            continue
        ys, xs = np.nonzero(comp)
        pts = np.column_stack((xs.astype(np.float64), ys.astype(np.float64)))
        mean = pts.mean(axis=0)
        centered = pts - mean
        cov = np.cov(centered, rowvar=False)
        evals, evecs = np.linalg.eigh(cov)
        order = np.argsort(evals)[::-1]
        if evals[order[0]] < 25.0 or (evals[order[1]] / max(evals[order[0]], 1e-6)) > 0.04:
            continue  # Not a straight line segment
        direction = evecs[:, order[0]]
        normal = np.array([-direction[1], direction[0]])
        # Estimate stroke thickness & median ink color
        dist = cv2.distanceTransform(comp.astype(np.uint8), cv2.DIST_L2, 5)
        thickness = max(1, int(round(float(np.percentile(dist[comp], 85)) * 2.0)))
        ink_color = np.median(padded[comp], axis=0).astype(np.uint8)
        # Find endpoint closest to the mask
        t_ys, t_xs = np.nonzero(comp & touch_band)
        end_pt = np.array([float(np.mean(t_xs)), float(np.mean(t_ys))])
        touching_lines.append((mean, direction, normal, thickness, ink_color, end_pt, comp))

    if len(touching_lines) < 2:
        return reconstructed

    out = reconstructed.copy()
    mask_bool = padded_mask > 0
    for i in range(len(touching_lines)):
        m1, d1, n1, th1, col1, e1, _ = touching_lines[i]
        for j in range(i + 1, len(touching_lines)):
            m2, d2, _, th2, col2, e2, _ = touching_lines[j]
            # Check nearly parallel & collinear
            if abs(float(np.dot(d1, d2))) < 0.985:
                continue
            perp_dist = abs(float(np.dot(m2 - m1, n1)))
            if perp_dist > max(3.5, (th1 + th2) * 0.75):
                continue
            # Draw the collinear bridge strictly inside the erased mask pixels
            bridge = np.zeros(padded_mask.shape, np.uint8)
            p1 = (int(round(e1[0])), int(round(e1[1])))
            p2 = (int(round(e2[0])), int(round(e2[1])))
            cv2.line(bridge, p1, p2, 255, max(1, int(round((th1 + th2) * 0.5))), cv2.LINE_AA)
            draw_here = (bridge > 0) & mask_bool
            if np.any(draw_here):
                avg_col = np.rint((col1.astype(np.float32) + col2.astype(np.float32)) * 0.5).astype(np.uint8)
                alpha = (bridge[draw_here].astype(np.float32) / 255.0)[:, None]
                blended = out[draw_here].astype(np.float32) * (1.0 - alpha) + avg_col.astype(np.float32) * alpha
                out[draw_here] = np.clip(np.rint(blended), 0, 255).astype(np.uint8)
    return out


def _reconstruct_ns_directional_patch(
    padded: np.ndarray,
    padded_mask: np.ndarray,
    padded_protected: np.ndarray,
) -> np.ndarray:
    """Multi-pass Navier-Stokes + Telea + directional structure-guided patch blend (100% offline)."""
    mask_u8 = ((padded_mask > 0).astype(np.uint8)) * 255
    ns = cv2.inpaint(padded, mask_u8, 5, cv2.INPAINT_NS)
    telea = cv2.inpaint(padded, mask_u8, 3, cv2.INPAINT_TELEA)
    base = np.clip(np.rint(ns.astype(np.float32) * 0.62 + telea.astype(np.float32) * 0.38), 0, 255).astype(np.uint8)

    # Estimate dominant directional structure around the mask ring
    valid = padded_mask == 0
    ring = (cv2.dilate(mask_u8, np.ones((19, 19), np.uint8)) > 0) & valid
    gray = cv2.cvtColor(padded, cv2.COLOR_RGB2GRAY).astype(np.float32)
    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)

    if int(ring.sum()) >= 40:
        jxx = float(np.mean(gx[ring] ** 2))
        jyy = float(np.mean(gy[ring] ** 2))
        jxy = float(np.mean(gx[ring] * gy[ring]))
        trace = jxx + jyy
        diff = jxx - jyy
        coherency = math.hypot(diff, 2.0 * jxy) / max(trace, 1e-6)
        # If strong directional structure (speedlines, gradient stripes, architecture) exists,
        # blend with directional tangent sampling from unmasked pixels along the isophote!
        if coherency >= 0.45 and trace >= 80.0:
            # Principal gradient angle -> tangent (isophote) is perpendicular
            grad_ang = 0.5 * math.atan2(2.0 * jxy, diff)
            tx, ty = -math.sin(grad_ang), math.cos(grad_ang)
            h, w = padded.shape[:2]
            ry, rx = np.nonzero(padded_mask > 0)
            dir_accum = np.zeros((len(ry), 3), dtype=np.float32)
            dir_w = np.zeros((len(ry), 1), dtype=np.float32)
            max_step = max(12, min(48, max(h, w) // 3))
            for sign in (-1.0, 1.0):
                found = np.zeros(len(ry), dtype=bool)
                for step in range(2, max_step + 1, 2):
                    if np.all(found):
                        break
                    todo = np.flatnonzero(~found)
                    ny = np.rint(ry[todo] + sign * ty * step).astype(int)
                    nx = np.rint(rx[todo] + sign * tx * step).astype(int)
                    ok = (ny >= 0) & (ny < h) & (nx >= 0) & (nx < w)
                    if not np.any(ok):
                        break
                    ok_i = todo[ok]
                    hit = valid[ny[ok], nx[ok]]
                    if np.any(hit):
                        hi = ok_i[hit]
                        hy = ny[ok][hit]
                        hx = nx[ok][hit]
                        w_val = 1.0 / (1.0 + 0.08 * step)
                        dir_accum[hi] += padded[hy, hx].astype(np.float32) * w_val
                        dir_w[hi] += w_val
                        found[hi] = True
            has_dir = dir_w[:, 0] > 0
            if np.any(has_dir):
                dir_rgb = dir_accum[has_dir] / dir_w[has_dir]
                blend_alpha = min(0.55, 0.30 + 0.35 * coherency)
                cur = base[ry[has_dir], rx[has_dir]].astype(np.float32)
                base[ry[has_dir], rx[has_dir]] = np.clip(
                    np.rint(cur * (1.0 - blend_alpha) + dir_rgb * blend_alpha), 0, 255
                ).astype(np.uint8)

    # Reconnect any straight protected lines cleanly across erased text gaps
    base = _bridge_interrupted_straight_lines(base, padded, padded_mask, padded_protected)
    return base


def _try_lama_inpaint(padded: np.ndarray, padded_mask: np.ndarray, cancel=None) -> np.ndarray | None:
    """Attempt local LaMa ONNX reconstruction if model_path('lama') is available."""
    try:
        from .model_preview import lama_clean, model_path
        model_path("lama")
    except Cancelled:
        raise
    except Exception:
        return None
    try:
        return lama_clean(padded, (padded_mask > 0).astype(np.uint8), cancel=cancel)
    except Cancelled:
        raise
    except Exception:
        return None


def _estimate_quality_score(
    crop: np.ndarray,
    cleaned: np.ndarray,
    mask: np.ndarray,
    bg_type: str,
) -> float:
    """Estimate seam continuity and tonal coherence of the redraw in [0.0, 1.0]."""
    mask_b = mask > 0
    if not np.any(mask_b):
        return 1.0
    valid = ~mask_b
    outer = (cv2.dilate(mask_b.astype(np.uint8), np.ones((7, 7), np.uint8)) > 0) & valid
    inner = mask_b & (cv2.erode(mask_b.astype(np.uint8), np.ones((5, 5), np.uint8)) == 0)
    if not np.any(outer) or not np.any(inner):
        return 0.85

    outer_rgb = crop[outer].astype(np.float32)
    inner_rgb = cleaned[inner].astype(np.float32)
    mean_gap = float(np.abs(np.median(outer_rgb, axis=0) - np.median(inner_rgb, axis=0)).mean())

    outer_std = float(np.std(cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)[outer]))
    inner_std = float(np.std(cv2.cvtColor(cleaned, cv2.COLOR_RGB2GRAY)[mask_b]))
    std_gap = abs(outer_std - inner_std)

    mean_score = max(0.0, 1.0 - mean_gap / 55.0)
    if bg_type == "screentone":
        # Reward preserving halftone texture contrast rather than blurring it out!
        std_score = max(0.0, 1.0 - std_gap / max(18.0, outer_std * 0.85))
    else:
        std_score = max(0.0, 1.0 - std_gap / 45.0)

    return float(np.clip(0.60 * mean_score + 0.40 * std_score, 0.0, 1.0))


def _save_fast_png(path: Path, image_or_array) -> None:
    """Save RGBA/RGB PNG using fast zlib compress_level=1 (<150ms even on 13MP overlays)."""
    img = image_or_array if isinstance(image_or_array, Image.Image) else Image.fromarray(image_or_array)
    img.save(path, format="PNG", compress_level=1)


def _make_side_by_side_preview(before_rgb: np.ndarray, after_rgb: np.ndarray) -> Image.Image:
    before, after = Image.fromarray(before_rgb), Image.fromarray(after_rgb)
    before.thumbnail((390, 420))
    after.thumbnail((390, 420))
    preview = Image.new("RGB", (before.width * 2 + 8, max(before.height, after.height)), (75, 75, 75))
    preview.paste(before, (0, 0))
    preview.paste(after, (before.width + 8, 0))
    return preview


def redraw_hard_region(
    input_path,
    bounds,
    out_dir,
    *,
    mode: str = "auto",
    protect_line_art: bool = True,
    allow_ai_lama: bool = True,
    cancel=None,
) -> dict:
    """Advanced hard-region redraw supporting dark/white/outlined glyphs, line-art guard,
    screentone patch tiling, and local LaMa ONNX with offline fallback.

    Writes redraw_overlay.png and redraw_preview.png into out_dir.
    """
    if mode not in VALID_MODES:
        raise ValueError(f"Chế độ redraw không hợp lệ: {mode}")

    check_cancel(cancel)
    rgb = _load_input_rgb(input_path)
    height, width = rgb.shape[:2]
    x0, y0, x1, y1 = _validate_bounds(bounds, width, height)
    bw, bh = x1 - x0, y1 - y0
    roi = np.s_[y0:y1, x0:x1]
    crop = rgb[roi]

    # Generous padded neighborhood for halftone phase & gradient context
    pad = max(32, min(96, max(bw, bh) // 2))
    left, top = max(0, x0 - pad), max(0, y0 - pad)
    right, bottom = min(width, x1 + pad), min(height, y1 + pad)
    padded = rgb[top:bottom, left:right]
    local_roi = np.s_[y0 - top:y1 - top, x0 - left:x1 - left]

    check_cancel(cancel)
    mask, protected, detected_basis = extract_hard_glyph_mask(
        crop,
        protect_line_art=protect_line_art,
        padded=padded,
        local_roi=local_roi,
    )
    if not np.any(mask):
        return {
            "overlay": None,
            "preview": None,
            "changed_pixels": 0,
            "bg_type": "flat",
            "method_used": "noop",
            "quality_score": 1.0,
        }

    padded_mask = np.zeros(padded.shape[:2], np.uint8)
    padded_mask[local_roi] = (mask > 0).astype(np.uint8) * 255
    padded_protected = np.zeros(padded.shape[:2], np.uint8)
    padded_protected[local_roi] = (protected > 0).astype(np.uint8)

    bg_type, basis = _classify_region_background(padded, padded_mask, detected_basis, padded_protected)
    check_cancel(cancel)

    # Dispatch reconstruction based on mode & classified background
    effective_mode = mode
    if effective_mode == "auto":
        effective_mode = bg_type

    method_used = ""
    reconstructed = None

    if effective_mode == "flat":
        reconstructed = _reconstruct_flat_paper(padded, padded_mask)
        reconstructed = _bridge_interrupted_straight_lines(reconstructed, padded, padded_mask, padded_protected)
        method_used = "flat_paper"
    elif effective_mode == "screentone":
        reconstructed, method_used = _reconstruct_screentone_patches(padded, padded_mask, basis=basis)
        reconstructed = _bridge_interrupted_straight_lines(reconstructed, padded, padded_mask, padded_protected)
    elif effective_mode in ("lama", "ai"):
        if allow_ai_lama:
            reconstructed = _try_lama_inpaint(padded, padded_mask, cancel=cancel)
            if reconstructed is not None:
                method_used = "lama_onnx"
        if reconstructed is None:
            reconstructed = _reconstruct_ns_directional_patch(padded, padded_mask, padded_protected)
            method_used = "ns_directional_patch"
    elif effective_mode in ("patch", "inpaint"):
        reconstructed = _reconstruct_ns_directional_patch(padded, padded_mask, padded_protected)
        method_used = "ns_directional_patch"
    else:  # 'gradient_or_art'
        grad = restore_gradient(padded, padded_mask)
        if grad is not None:
            reconstructed = _bridge_interrupted_straight_lines(grad, padded, padded_mask, padded_protected)
            method_used = "affine_gradient"
        else:
            if allow_ai_lama:
                reconstructed = _try_lama_inpaint(padded, padded_mask, cancel=cancel)
                if reconstructed is not None:
                    method_used = "lama_onnx"
            if reconstructed is None:
                reconstructed = _reconstruct_ns_directional_patch(padded, padded_mask, padded_protected)
                method_used = "ns_directional_patch"

    check_cancel(cancel)
    cleaned = reconstructed[local_roi]
    # Enforce protection strictly: never touch pixels outside mask or on protected line-art
    active = (mask > 0) & np.any(cleaned != crop, axis=2)
    if protect_line_art and np.any(protected):
        active &= (protected == 0)

    if not np.any(active):
        return {
            "overlay": None,
            "preview": None,
            "changed_pixels": 0,
            "bg_type": bg_type,
            "method_used": method_used or "noop",
            "quality_score": 1.0,
        }

    # Build page-sized RGBA overlay with alpha=255 ONLY on changed pixels inside bounds
    overlay = np.zeros((height, width, 4), np.uint8)
    patch = overlay[roi]
    patch[active, :3] = cleaned[active]
    patch[active, 3] = 255

    # Build side-by-side preview reflecting exact applied pixels
    applied_crop = crop.copy()
    applied_crop[active] = cleaned[active]
    preview = _make_side_by_side_preview(crop, applied_crop)
    quality_score = _estimate_quality_score(crop, applied_crop, active, bg_type)

    check_cancel(cancel)
    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    overlay_path = out / "redraw_overlay.png"
    preview_path = out / "redraw_preview.png"
    _save_fast_png(overlay_path, overlay)
    _save_fast_png(preview_path, preview)

    return {
        "overlay": str(overlay_path),
        "preview": str(preview_path),
        "changed_pixels": int(active.sum()),
        "bg_type": bg_type,
        "method_used": method_used,
        "quality_score": round(quality_score, 4),
    }
