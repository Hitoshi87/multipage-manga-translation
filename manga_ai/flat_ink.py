"""Local proof for completing ink masks on enclosed, flat Japanese balloons."""
import math

import cv2
import numpy as np

from .text_recovery import outline_interior


def flat_ink_mask(rgb, region, seed, heads=()):
    """Return full-resolution glyph pixels and paper colour, or no proof."""
    x, y, w, h = region['box']
    if (region.get('detector') != 'ai_balloon' or region.get('parent_box')
            or region.get('merged_suspect') or region.get('geometry_evidence')
            or (region.get('detector_confidence') or 0) < .88
            or min(w, h) < 24 or w*h > rgb.shape[0]*rgb.shape[1]*.08):
        return None
    outline = outline_interior(region)
    pad = 12
    if outline is None or x < pad or y < pad or x+w+pad > rgb.shape[1] or y+h+pad > rgb.shape[0]:
        return None
    crop = rgb[y-pad:y+h+pad, x-pad:x+w+pad]
    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
    safe = cv2.erode(outline, np.ones((11, 11), np.uint8),
                     borderType=cv2.BORDER_CONSTANT, borderValue=0) > 0
    if not safe.any():
        return None

    # A bright component must close independently of the learned polygon.
    # A small erosion disconnects JPEG/scan gaps in otherwise closed ink lines.
    core = cv2.erode((gray >= 235).astype(np.uint8), np.ones((7, 7), np.uint8),
                     borderType=cv2.BORDER_CONSTANT, borderValue=0)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(core, connectivity=8)
    overlap = np.bincount(labels[pad:pad+h, pad:pad+w][outline > 0], minlength=count)
    if count < 2:
        return None
    label = int(np.argmax(overlap[1:])) + 1
    left, top, width, height, area = map(int, stats[label])
    if (min(left, top, gray.shape[1]-left-width, gray.shape[0]-top-height) <= 3
            or overlap[label] < .88*area or overlap[label] < .7*np.count_nonzero(outline)):
        return None
    component = (labels == label).astype(np.uint8)
    contours, _ = cv2.findContours(component, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    enclosed = cv2.drawContours(np.zeros_like(component), contours, -1, 1, cv2.FILLED)
    safe &= enclosed[pad:pad+h, pad:pad+w] > 0
    deep = cv2.erode(safe.astype(np.uint8), np.ones((9, 9), np.uint8),
                     borderType=cv2.BORDER_CONSTANT, borderValue=0) > 0
    for hx, hy, hw, hh in heads:
        dx, dy = round(hw*.08), round(hh*.08)
        left, top = max(0, hx-dx-x), max(0, hy-dy-y)
        right, bottom = min(w, hx+hw+dx-x), min(h, hy+hh+dy-y)
        if left < right and top < bottom:
            safe[top:bottom, left:right] = False

    local = gray[pad:pad+h, pad:pad+w]
    if seed.shape != local.shape or not np.any(seed):
        return None
    # Nearby disconnected punctuation can extend either end of a text
    # column. A mark far from every known stroke is not a text candidate.
    reach = max(8, min(64, round(min(w, h)*.28)))
    nearby = cv2.distanceTransform((seed == 0).astype(np.uint8), cv2.DIST_L2, 5) <= reach
    # Label before clipping so a stroke linked to a border is rejected whole.
    _, labels, stats, _ = cv2.connectedComponentsWithStats((local < 235).astype(np.uint8), connectivity=8)
    mask = np.zeros((h, w), np.uint8)
    inside = safe.sum()
    for label, (left, top, width, height, area) in enumerate(stats[1:], 1):
        if area < 3:
            continue
        patch = np.s_[top:top+height, left:left+width]
        pixels = labels[patch] == label
        if not np.any(pixels & (local[patch] < 210) & safe[patch]):
            continue
        if (area > .06*inside or not np.all(safe[patch][pixels])
                or not np.any(nearby[patch][pixels])):
            # A stroke that touches the protected margin or head may be art.
            # If it reaches well into the bubble, leave this region for review.
            if np.count_nonzero(pixels & deep[patch] & (local[patch] < 210)) >= 8:
                return None
            continue
        mask[patch][pixels] = 1

    dark = (local < 210) & (mask > 0)
    if dark.sum() < 8 or dark.sum() > .20*inside or not np.any(dark & (seed > 0)):
        return None
    # Existing glyphs establish that the area holds text. An isolated speck
    # outside their neighbourhood is insufficient evidence for erasing art.
    if np.count_nonzero(dark & (seed > 0)) < .30*dark.sum():
        return None
    mask = cv2.dilate(mask, np.ones((3, 3), np.uint8))*safe
    patch = crop[pad:pad+h, pad:pad+w]
    free = safe & (mask == 0)
    paper = free & np.all(patch >= 235, axis=2)
    if paper.sum() < 200 or paper.sum() < .93*free.sum():
        return None
    # A strided sample bounds the colour check for high-resolution crops.
    colours = patch[::3, ::3][paper[::3, ::3]]
    if len(colours) < 20 or colours.std(axis=0).max() > 7:
        return None
    return mask > 0, np.median(colours, axis=0).astype(np.uint8)


def refine_clipped_ink(rgb, gray, region, seed, target, allowed, lost, clean_shape, heads):
    """Recover complete, seeded glyphs that cross the existing clean boundary."""
    from .shape_refine import refine_shape

    if (region.get('parent_box') or region.get('geometry_evidence') or region.get('merged_suspect')
            or (region.get('detector_confidence') or 0) < .93):
        return None
    x, y, w, h = region['box']
    if seed.shape != (h, w) or not np.any(seed) or min(w, h) < 24:
        return None
    outline = outline_interior(region)
    if outline is None:
        return None
    measured = refine_shape(gray, {**region, 'safe': None}, None, inset=2)
    if measured is None or measured['brightness'] != clean_shape['brightness']:
        return None
    # Recover only where the independent bright interior and detector agree.
    interior = np.zeros((h, w), bool)
    for yy, left, right in measured['rows']:
        if y <= yy < y + h and right > x and left < x + w:
            interior[yy - y, max(0, left - x):min(w, right - x)] = True
    interior &= outline > 0
    for hx, hy, hw, hh in heads:
        dx, dy = round(hw * .08), round(hh * .08)
        left, top = max(0, hx - dx - x), max(0, hy - dy - y)
        right, bottom = min(w, hx + hw + dx - x), min(h, hy + hh + dy - y)
        if left < right and top < bottom:
            interior[top:bottom, left:right] = False

    local = gray[y:y + h, x:x + w]
    dark = local < 210
    if np.any(lost & ~interior):
        return None
    # Label the uncut raster, including light edges that could join two strokes.
    _, labels, stats, _ = cv2.connectedComponentsWithStats((local < 235).astype(np.uint8), connectivity=8)
    distance = cv2.distanceTransform(np.pad(interior.astype(np.uint8), 1), cv2.DIST_L2, 5)[1:-1, 1:-1]
    patch = rgb[y:y + h, x:x + w]
    recovered = np.zeros((h, w), bool)
    colour_samples = []
    # Model-supported masks have separately revalidated text-box/mask proof.
    anchor_share = .08 if region.get('clean_method') == 'model_supported_text' else .25
    for label in np.unique(labels[lost]):
        left, top, cw, ch, _ = map(int, stats[label])
        if max(cw, ch) > min(w, h) * .30 or min(cw, ch) < 3:
            return None
        box = np.s_[top:top + ch, left:left + cw]
        pixels = labels[box] == label
        ink = pixels & dark[box]
        area = int(ink.sum())
        # A genuine crossing has a substantial part already proven by the
        # clean guard. A detached mark outside the guard remains for review.
        anchor = seed[box] & allowed[box] & (target[box][:, :, 3] == 255)
        if (area < 8 or np.count_nonzero(ink & seed[box]) < .90 * area
                or np.count_nonzero(ink & anchor) < max(4, anchor_share * area)):
            return None
        stroke = cv2.distanceTransform(np.pad(ink.astype(np.uint8), 1), cv2.DIST_L2, 5)
        radius = max(1, math.ceil(float(np.percentile(stroke[1:-1, 1:-1][ink], 75))))
        fringe_distance = cv2.distanceTransform((~ink).astype(np.uint8), cv2.DIST_L2, 5)
        if np.min(distance[box][pixels]) <= radius + 1 or np.max(fringe_distance[pixels]) > radius + 1:
            return None
        roi = np.s_[max(0, top - 2 * radius):min(h, top + ch + 2 * radius),
                    max(0, left - 2 * radius):min(w, left + cw + 2 * radius)]
        component = labels[roi] == label
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (4 * radius + 1, 4 * radius + 1))
        near = cv2.dilate(component.astype(np.uint8), kernel) > 0
        ring = near & ~component
        paper = ring & interior[roi] & np.all(patch[roi] >= 235, axis=2)
        if np.count_nonzero(paper) < max(12, .90 * np.count_nonzero(ring)):
            return None
        samples = patch[roi][paper]
        if samples.std(axis=0).max() > 7:
            return None
        colour_samples.append(np.median(samples, axis=0))
        recovered[box] |= pixels

    # Respect the original rendered mask for the rest of the region. Require
    # full coverage of this recovery, including any previously unmasked ink
    # in the same component, before returning a replacement for those pixels.
    paper = np.asarray(colour_samples)
    remaining = dark & allowed & ~recovered & (target[:, :, 3] != 255)
    if (not len(paper) or np.any(lost & ~recovered)
            or np.count_nonzero(remaining) >= 8 or np.ptp(paper, axis=0).max() > 7):
        return None
    return recovered, np.median(paper, axis=0).astype(np.uint8)


def detect_heads(rgb):
    """Use the same head protection as model-supported clean, when available."""
    from .head_protection import MODEL, detect
    if MODEL.is_file():
        try:
            return detect(rgb)
        except (OSError, RuntimeError, ValueError):
            pass
    return None
