"""Extract dark title shapes from a tightly selected, consistently light area."""
import cv2
import numpy as np

from .engine import check_cancel, read_image


def title_contours(input_path, bounds, cancel=None):
    """Return closed paths in document pixels, or an empty list for manual selection."""
    check_cancel(cancel)
    rgb = read_image(input_path)
    height, width = rgb.shape[:2]
    if (not isinstance(bounds, (list, tuple)) or len(bounds) != 4
            or any(type(value) is not int for value in bounds)):
        raise ValueError("Vùng chọn tiêu đề phải có bốn tọa độ pixel nguyên")
    x0, y0, x1, y1 = bounds
    if not (0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height):
        raise ValueError("Vùng chọn tiêu đề nằm ngoài tài liệu")
    w, h = x1 - x0, y1 - y0
    if min(w, h) < 12 or w * h > 4_000_000:
        return {"contours": [], "reason": "selection_size"}

    crop = rgb[y0:y1, x0:x1]
    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
    edge = np.concatenate((gray[0], gray[-1], gray[:, 0], gray[:, -1]))
    paper = int(np.median(edge))
    # A textured or clipped edge does not establish a reliable background.
    if paper < 210 or np.quantile(np.abs(edge.astype(np.int16) - paper), .96) > 16:
        return {"contours": [], "reason": "uncertain_background"}
    threshold = max(32, paper - 26)
    foreground = (gray < threshold).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(foreground, connectivity=8)
    letters = np.zeros(count, np.uint8)
    min_area = max(6, round(w * h * .00022))
    for index, (x, y, cw, ch, area) in enumerate(stats[1:], 1):
        clipped = x == 0 or y == 0 or x + cw == w or y + ch == h
        if clipped and area > w * h * .045:
            return {"contours": [], "reason": "clipped_glyph_or_art"}
        if (area >= min_area and min(cw, ch) >= 2 and area <= w * h * .47 and not clipped
                and np.count_nonzero((labels[y:y+ch, x:x+cw] == index)
                                     & (gray[y:y+ch, x:x+cw] < paper - 90)) >= area * .25):
            letters[index] = 255

    # Include JPEG and antialias halos, while Photoshop still clips to the
    # original selection's actual shape.
    radius = max(1, min(5, round(min(w, h) / 140)))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * radius + 1, 2 * radius + 1))
    mask = cv2.dilate(letters[labels], kernel)
    fraction = np.count_nonzero(mask) / mask.size
    if not .005 <= fraction <= .80:
        return {"contours": [], "reason": "uncertain_glyphs"}

    check_cancel(cancel)
    outlines, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    paths = []
    for outline in outlines:
        points = cv2.approxPolyDP(outline, .75, True).reshape(-1, 2)
        if len(points) >= 3:
            paths.append((points + [x0, y0]).tolist())
    if not paths or len(paths) > 160 or sum(map(len, paths)) > 10000:
        return {"contours": [], "reason": "uncertain_glyphs"}
    # Verify the paper along the actual glyphs. Nearby illustration at a
    # corner of the selection box need not affect an isolated title.
    ring = cv2.dilate(mask, np.ones((2 * radius + 9, 2 * radius + 9), np.uint8))
    nearby = (ring > 0) & (mask == 0)
    background = gray[nearby]
    result = {"contours": paths}
    if (background.size and np.quantile(np.abs(background.astype(np.int16) - paper), .96) <= 12
            and np.quantile(np.ptp(crop[nearby], axis=1), .96) <= 8):
        result["paper"] = paper
    return result


def title_contours_advanced(input_path, bounds, *, protect_line_art=True, cancel=None):
    """Extract title contours on clean paper first, falling back to hard-region mask extraction
    for screentone, dark-banner, or outlined chapter titles.
    """
    base = title_contours(input_path, bounds, cancel=cancel)
    if base.get("contours"):
        out = dict(base)
        out["mode"] = "clean_paper"
        return out

    if base.get("reason") == "selection_size":
        return base

    from .advanced_redraw import extract_hard_glyph_mask

    check_cancel(cancel)
    rgb = read_image(input_path)
    height, width = rgb.shape[:2]
    x0, y0, x1, y1 = bounds
    bw, bh = x1 - x0, y1 - y0
    pad = max(24, min(64, max(bw, bh) // 2))
    left, top = max(0, x0 - pad), max(0, y0 - pad)
    right, bottom = min(width, x1 + pad), min(height, y1 + pad)
    padded = rgb[top:bottom, left:right]
    local_roi = np.s_[y0 - top:y1 - top, x0 - left:x1 - left]

    mask, _, basis = extract_hard_glyph_mask(
        rgb[y0:y1, x0:x1],
        protect_line_art=protect_line_art,
        padded=padded,
        local_roi=local_roi,
    )
    if not np.any(mask):
        return {"contours": [], "reason": base.get("reason", "uncertain_glyphs"), "mode": "advanced"}

    check_cancel(cancel)
    outlines, _ = cv2.findContours((mask > 0).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    paths = []
    for outline in outlines:
        points = cv2.approxPolyDP(outline, 0.75, True).reshape(-1, 2)
        if len(points) >= 3:
            paths.append((points + [x0, y0]).tolist())
    if not paths or len(paths) > 200 or sum(map(len, paths)) > 14000:
        return {"contours": [], "reason": "uncertain_glyphs", "mode": "advanced"}
    return {
        "contours": paths,
        "mode": "screentone" if basis is not None else "advanced",
    }


def redraw_title_region(
    input_path,
    bounds,
    out_dir,
    *,
    mode="auto",
    protect_line_art=True,
    allow_ai_lama=True,
    cancel=None,
):
    """Redraw a chapter title or banner subtitle region via advanced_redraw."""
    from .advanced_redraw import redraw_hard_region

    return redraw_hard_region(
        input_path,
        bounds,
        out_dir,
        mode=mode,
        protect_line_art=protect_line_art,
        allow_ai_lama=allow_ai_lama,
        cancel=cancel,
    )
