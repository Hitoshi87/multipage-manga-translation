"""Offline cleanup of contrasting white or colored lettering inside a marquee."""

from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from .engine import check_cancel, read_image, save_image


def _lettering_mask(crop):
    height, width = crop.shape[:2]
    size = max(9, min(151, (min(height, width) // 3) | 1))
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (size, size))
    light, a, b = cv2.split(cv2.cvtColor(crop, cv2.COLOR_RGB2LAB))
    white = (crop.min(axis=2) >= 200) & (np.ptp(crop, axis=2) <= 32)
    white &= cv2.morphologyEx(light, cv2.MORPH_TOPHAT, kernel) >= 24

    # Opponent-color channels work for both warm and cool lettering. Require
    # saturation as well, so isolated bright highlights are not color seeds.
    colored = (np.ptp(crop, axis=2) >= 42)
    chroma_contrast = np.maximum.reduce([
        cv2.morphologyEx(channel, op, kernel)
        for channel in (a, b) for op in (cv2.MORPH_TOPHAT, cv2.MORPH_BLACKHAT)
    ])
    seeds = (white | (colored & (chroma_contrast >= 24))).astype(np.uint8)
    # A quiet border can establish the actual paper color. Recover the
    # solid interiors, outlines and shadows of thick glyphs from that contrast.
    border = np.concatenate([crop[0], crop[-1], crop[:, 0], crop[:, -1]])
    paper = np.median(border, axis=0).astype(np.int16)
    edge_error = np.quantile(np.abs(border - paper).max(axis=1), .99)
    foreground = seeds
    if edge_error <= 12:
        delta = np.abs(crop.astype(np.int16) - paper).max(axis=2)
        foreground = (delta >= max(12, edge_error + 5)).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(foreground, connectivity=8)
    confirmed = np.unique(labels[seeds != 0])
    accepted = np.zeros(count, np.uint8)
    accepted[confirmed] = 255
    accepted[0] = 0
    for i, (x, y, w, h, area) in enumerate(stats[1:], 1):
        # Clipped components may be artwork entering the marquee.
        if (area < 9 or min(w, h) < 2 or area > .18 * seeds.size
                or x < 2 or y < 2 or x + w > width - 2 or y + h > height - 2):
            accepted[i] = 0
    halo = max(5, min(9, (min(height, width) // 48) | 1))
    mask = cv2.dilate(accepted[labels], cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (halo, halo)))
    limit = .45 if edge_error <= 12 else .35
    return mask if np.count_nonzero(mask) <= mask.size * limit else np.zeros_like(mask)


def redraw_cover(
    input_path,
    bounds,
    out_dir,
    cancel=None,
    *,
    mode="legacy",
    protect_line_art=True,
    allow_ai_lama=True,
):
    """Render a page-sized transparent patch and a before/after marquee preview.

    When mode='legacy' (default), runs the classic conservative cover lettering cleanup.
    Pass mode='auto'/'screentone'/'lama'/'patch'/'flat' to use advanced_redraw.
    """
    if mode != "legacy":
        return redraw_cover_hard(
            input_path,
            bounds,
            out_dir,
            mode=mode,
            protect_line_art=protect_line_art,
            allow_ai_lama=allow_ai_lama,
            cancel=cancel,
        )
    check_cancel(cancel)
    rgb = read_image(input_path)
    height, width = rgb.shape[:2]
    if (not isinstance(bounds, (list, tuple)) or len(bounds) != 4
            or any(type(value) is not int for value in bounds)):
        raise ValueError("Vùng Marquee phải có bốn tọa độ pixel nguyên")
    x0, y0, x1, y1 = bounds
    if not (0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height):
        raise ValueError("Vùng Marquee nằm ngoài tài liệu")
    if min(x1 - x0, y1 - y0) < 9 or (x1 - x0) * (y1 - y0) > 4_000_000:
        raise ValueError("Hãy khoanh sát một cụm chữ (ít nhất 9 × 9 px)")

    roi = np.s_[y0:y1, x0:x1]
    mask = _lettering_mask(rgb[roi])
    if not np.any(mask):
        return {"changed_pixels": 0}

    pad = 8
    left, top = max(0, x0 - pad), max(0, y0 - pad)
    crop = rgb[top:min(height, y1 + pad), left:min(width, x1 + pad)]
    local_roi = np.s_[y0-top:y1-top, x0-left:x1-left]
    padded_mask = np.zeros(crop.shape[:2], np.uint8)
    padded_mask[local_roi] = mask
    check_cancel(cancel)
    cleaned = cv2.inpaint(crop, padded_mask, 3, cv2.INPAINT_TELEA)[local_roi]
    active = (mask > 0) & np.any(cleaned != rgb[roi], axis=2)
    if not np.any(active):
        return {"changed_pixels": 0}

    overlay = np.zeros((height, width, 4), np.uint8)
    patch = overlay[roi]
    patch[active, :3] = cleaned[active]
    patch[active, 3] = 255
    before, after = Image.fromarray(rgb[roi]), Image.fromarray(cleaned)
    before.thumbnail((390, 420))
    after.thumbnail((390, 420))
    preview = Image.new("RGB", (before.width * 2 + 8, before.height), (75, 75, 75))
    preview.paste(before, (0, 0))
    preview.paste(after, (before.width + 8, 0))

    check_cancel(cancel)
    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    save_image(out / "cover_overlay.png", overlay)
    preview.save(out / "cover_preview.png")
    return {"overlay": str(out / "cover_overlay.png"), "preview": str(out / "cover_preview.png"),
            "changed_pixels": int(active.sum())}


def redraw_cover_hard(
    input_path,
    bounds,
    out_dir,
    *,
    mode="auto",
    protect_line_art=True,
    allow_ai_lama=True,
    cancel=None,
):
    """Backward-compatible helper delegating hard/textured cover regions to advanced_redraw."""
    import shutil
    from .advanced_redraw import redraw_hard_region

    result = redraw_hard_region(
        input_path,
        bounds,
        out_dir,
        mode=mode,
        protect_line_art=protect_line_art,
        allow_ai_lama=allow_ai_lama,
        cancel=cancel,
    )
    if not result["changed_pixels"]:
        return {"changed_pixels": 0, "bg_type": result["bg_type"], "method_used": result["method_used"]}
    out = Path(out_dir).resolve()
    cover_overlay = out / "cover_overlay.png"
    cover_preview = out / "cover_preview.png"
    shutil.copyfile(result["overlay"], cover_overlay)
    shutil.copyfile(result["preview"], cover_preview)
    return {
        "overlay": str(cover_overlay),
        "preview": str(cover_preview),
        "changed_pixels": result["changed_pixels"],
        "bg_type": result["bg_type"],
        "method_used": result["method_used"],
        "quality_score": result["quality_score"],
    }
