"""Geometry/AI balloon detection and conservative glyph-only cleaning.

No model downloads during inference, GPU or full-page background inpainting.
Unclosed, dark, textured and unrecognised regions are deliberately left alone.
"""
from __future__ import annotations

import os
os.environ.setdefault("OMP_THREAD_LIMIT", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import hashlib
import math
import re
import shutil
import time
from collections import OrderedDict
from copy import deepcopy
from functools import partial
from pathlib import Path

import cv2
import numpy as np
import pytesseract
from PIL import Image, ImageOps

from .io import checked_mapping, read_json, write_json, validate_manifest
from .coordinates import analysis_image, project_regions, project_box, project_mask

cv2.setNumThreads(1)
LANGUAGES = ("eng", "jpn", "jpn_vert", "chi_sim", "chi_tra", "kor")
_OCR_EVIDENCE = OrderedDict()
_OCR_EVIDENCE_LIMIT = 512
_TESS_LANG_CACHE = {}
EVIDENCE_VERSION = 2
CLEAN_POLICY_VERSION = 2


def _has_japanese(lang):
    return any(part in ("jpn", "jpn_vert") or part.startswith("jpn") for part in str(lang or "").split("+"))


def _available_tesseract_languages(executable):
    fn = pytesseract.get_languages
    if getattr(fn, "__module__", "").startswith("pytesseract"):
        key = (executable, os.environ.get("TESSDATA_PREFIX", ""))
        cached = _TESS_LANG_CACHE.get(key)
        if cached is not None:
            return cached
        langs = tuple(fn(config=""))
        _TESS_LANG_CACHE[key] = langs
        return langs
    return fn(config="")


def bubble_font_style(region):
    """Conservative shape hint; OCR-only rectangles are not balloon outlines."""
    if region.get('detector') == 'comic_text_ai':
        return 'dialogue'
    points = region.get('outline') or []
    if len(points) < 4:
        return 'dialogue'
    contour = np.asarray(points, np.int32).reshape(-1, 1, 2)
    _, _, w, h = cv2.boundingRect(contour)
    if min(w, h) < 20:
        return 'dialogue'
    area = abs(cv2.contourArea(contour))
    corners = cv2.approxPolyDP(contour, cv2.arcLength(contour, True) * .01, True)
    if area / (w * h) >= .89 and len(corners) <= 5:
        return 'box'
    try:
        simplified = cv2.approxPolyDP(contour, max(1.0, min(w, h) * .008), True)
        hull = cv2.convexHull(simplified, returnPoints=False)
        if hull is not None and len(hull) >= 3 and len(simplified) >= 5:
            defects = cv2.convexityDefects(simplified, hull)
            if defects is not None:
                deep = sum(1 for d in defects[:, 0, 3] if d / 256 >= min(w, h) * .045)
                sharp=0
                orientation=cv2.contourArea(simplified,oriented=True)
                for i in range(len(simplified)):
                    tip=simplified[i,0].astype(float)
                    a=simplified[(i-1)%len(simplified),0]-tip;b=simplified[(i+1)%len(simplified),0]-tip
                    cosine=np.dot(a,b)/max(1e-8,np.linalg.norm(a)*np.linalg.norm(b))
                    cross=float(a[0]*b[1]-a[1]*b[0])
                    if cosine>.4 and cross*orientation<0:sharp+=1
                if deep >= 4 and sharp >= 4:
                    return 'shout'
    except cv2.error:
        pass
    return 'dialogue'


class Cancelled(RuntimeError):
    pass


def check_cancel(path):
    if path and (path() if callable(path) else Path(path).exists()):
        raise Cancelled("Đã hủy tác vụ")


def tesseract_path():
    from .ocr_runtime import find_tesseract
    executable = find_tesseract()
    if not executable:
        raise RuntimeError("Thiếu Tesseract. Xem docs/runtime/installation.md; có thể đặt TESSERACT_CMD tới tesseract.exe.")
    pytesseract.pytesseract.tesseract_cmd = executable
    return executable


def read_image(path):
    with Image.open(path) as image:
        image = ImageOps.exif_transpose(image)
        if "A" in image.getbands() or "transparency" in image.info:
            rgba = image.convert("RGBA")
            base = Image.new("RGBA", rgba.size, "white")
            image = Image.alpha_composite(base, rgba)
        return np.array(image.convert("RGB"))


def save_image(path, array):
    p = Path(path)
    img = Image.fromarray(array)
    if p.suffix.lower() == ".png":
        img.save(p, compress_level=3)
    else:
        img.save(p)


def safe_rectangle(interior, margin=5):
    """Find an inscribed rectangle, not merely the OCR bounding box.

    Search aspect ratios around the distance-transform peak and centroid; integral
    sums verify that every pixel is inside an eroded bubble. Work on local crops.
    """
    safe = cv2.erode(interior, np.ones((margin * 2 + 1,) * 2, np.uint8),
                     borderType=cv2.BORDER_CONSTANT, borderValue=0)
    if not np.any(safe):
        return None
    dist = cv2.distanceTransform(safe, cv2.DIST_L2, 3)
    _, _, _, peak = cv2.minMaxLoc(dist)
    ys, xs = np.nonzero(safe)
    centers = [peak, (int(xs.mean()), int(ys.mean()))]
    integral = cv2.integral((safe > 0).astype(np.uint8))
    height, width = safe.shape
    best = None
    for cx, cy in centers:
        for ratio in np.linspace(.3, 3.5, 22):
            low, high = 1, max(width, height)
            while low <= high:
                half_h = (low + high) // 2
                half_w = max(1, round(half_h * ratio))
                x, y, r, b = cx - half_w, cy - half_h, cx + half_w + 1, cy + half_h + 1
                valid = x >= 0 and y >= 0 and r <= width and b <= height
                area = (r - x) * (b - y)
                if valid:
                    total = integral[b, r] - integral[y, r] - integral[b, x] + integral[y, x]
                    valid = total == area
                if valid:
                    if best is None or area > best[2] * best[3]:
                        best = [x, y, r - x, b - y]
                    low = half_h + 1
                else:
                    high = half_h - 1
    return best


def bubble_candidates(gray):
    """Connected white interiors retain closed outlines; OCR cannot invent regions."""
    white = (gray >= 220).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(white, 8)
    height, width = gray.shape
    result = []
    for label in range(1, count):
        x, y, w, h, area = map(int, stats[label])
        if min(w, h) < 30 or area < 850 or w * h > width * height * .65:
            continue
        if x <= 1 or y <= 1 or x + w >= width - 1 or y + h >= height - 1:
            continue
        if area / (w * h) < .40 or max(w / h, h / w) > 12:
            continue
        component = (labels[y:y+h, x:x+w] == label).astype(np.uint8) * 255
        contours, _ = cv2.findContours(component, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            continue
        contour = max(contours, key=cv2.contourArea)
        filled = np.zeros_like(component)
        cv2.drawContours(filled, [contour], -1, 255, -1)
        rect = safe_rectangle(filled, margin=max(4, min(10, round(min(w, h) * .035))))
        if not rect or min(rect[2:]) < 20:
            continue
        result.append({"box": [x, y, w, h], "interior": filled,
                       "safe": [x + rect[0], y + rect[1], rect[2], rect[3]]})
    return result


def panel_rectangles(gray):
    """High rectangularity panel borders; reject nested caption/balloon boxes."""
    contours,_ = cv2.findContours((gray < 150).astype(np.uint8)*255, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    boxes=[]
    for c in contours:
        x,y,w,h=cv2.boundingRect(c); area=cv2.contourArea(c)
        # Narrow full-height panels are common in manga. Absolute width150
        # dropped them after high-resolution pages were normalized for OCR.
        if area > gray.size*.03 and w>=max(30,gray.shape[1]*.06) and h>=max(30,gray.shape[0]*.06) and area/(w*h)>.965:
            boxes.append([x,y,w,h])
    def contains(a,b):
        return b[0]>=a[0]-2 and b[1]>=a[1]-2 and b[0]+b[2]<=a[0]+a[2]+2 and b[1]+b[3]<=a[1]+a[3]+2
    # Remove a page/container only when children cover most of it.
    containers=[]
    for a in boxes:
        children=[b for b in boxes if b!=a and b[2]*b[3]<a[2]*a[3]*.9 and contains(a,b)]
        if len(children)>=2 and sum(b[2]*b[3] for b in children)>a[2]*a[3]*.75:
            containers.append(a)
    boxes=[a for a in boxes if a not in containers]
    return [a for a in boxes if not any(b!=a and b[2]*b[3]>a[2]*a[3] and contains(b,a) for b in boxes)]


def _is_spread(page_size):
    return bool(page_size and len(page_size) >= 2 and page_size[0] > page_size[1] * 1.1)


def _sub_page_size(group, axis, page_size):
    if not _is_spread(page_size) or len(group) < 2:
        return None
    mid = page_size[0] / 2.0
    left = min(b[0] for b in group)
    right = max(b[0] + b[2] for b in group)
    # After a horizontal cut on a spread (e.g. below a full-width top banner),
    # keep spread spine splitting for any band that still straddles both pages.
    if left < mid - 4 and right > mid + 4:
        if axis == 1 or (right - left) > page_size[1] * 1.1:
            return page_size
    return None


def panel_order(boxes, rtl, *, page_size=None):
    """Recursive gutter cuts handle a tall panel beside multiple stacked panels and spreads."""
    if len(boxes)<2:
        return boxes
    spread = _is_spread(page_size)
    axes = (0, 1) if spread else (1, 0)
    for axis in axes:
        ordered=sorted(boxes,key=lambda b:b[axis]); end=ordered[0][axis]+ordered[0][axis+2]
        groups=[];group=[ordered[0]]
        for b in ordered[1:]:
            if b[axis]-end>=3:
                groups.append(group);group=[]
            group.append(b);end=max(end,b[axis]+b[axis+2])
        groups.append(group)
        if axis == 0 and spread:
            mid = page_size[0] / 2.0
            if len(groups) > 1:
                # On a double-page spread, only split along the center spine gutter so
                # internal vertical gutters (e.g. a 2x2 grid on one half-page) stay grouped
                # and recurse with page_size=None using standard row-first (1, 0) order.
                tol_gutter = max(6.0, page_size[0] * 0.03)
                best_idx = None
                best_dist = float('inf')
                for idx in range(1, len(groups)):
                    g_left = max(b[0] + b[2] for b in groups[idx - 1])
                    g_right = min(b[0] for b in groups[idx])
                    if g_left <= mid <= g_right:
                        dist = 0.0
                    else:
                        dist = min(abs(mid - g_left), abs(mid - g_right))
                    if dist <= tol_gutter and dist < best_dist:
                        best_dist = dist
                        best_idx = idx
                if best_idx is not None:
                    left_half = [b for grp in groups[:best_idx] for b in grp]
                    right_half = [b for grp in groups[best_idx:] for b in grp]
                    halves = (right_half, left_half) if rtl else (left_half, right_half)
                    return [b for half in halves for b in panel_order(half, rtl)]
            # Handle tight/zero-gap spine bindings where adjacent half-page borders touch.
            tol = max(6.0, page_size[0] * 0.008)
            left = [b for b in boxes if b[0] + b[2] <= mid + tol and (b[0] + b[2] / 2.0) < mid]
            right = [b for b in boxes if b[0] >= mid - tol and (b[0] + b[2] / 2.0) >= mid]
            if left and right and len(left) + len(right) == len(boxes):
                halves = (right, left) if rtl else (left, right)
                return [b for half in halves for b in panel_order(half, rtl)]
            continue
        if len(groups) > 1 and axis == 1 and spread:
            # Keep consecutive non-spanning rows together so the recursive call
            # splits right-page and left-page along the spine instead of interleaving rows.
            mid = page_size[0] / 2.0
            tol = max(6.0, page_size[0] * 0.008)
            merged = []
            prev_spans = None
            for grp in groups:
                spans = any(b[0] < mid - tol and b[0] + b[2] > mid + tol for b in grp)
                if merged and not spans and not prev_spans:
                    merged[-1].extend(grp)
                else:
                    merged.append(list(grp))
                    prev_spans = spans
            groups = merged
        if len(groups)>1:
            if axis==0 and rtl:groups.reverse()
            return [b for grp in groups for b in panel_order(grp, rtl, page_size=_sub_page_size(grp, axis, page_size))]
    if spread:
        mid = page_size[0] / 2.0
        span = [b for b in boxes if b[2] > page_size[0] * 0.60]
        if not span:
            left = [b for b in boxes if (b[0] + b[2] / 2.0) < mid]
            right = [b for b in boxes if (b[0] + b[2] / 2.0) >= mid]
            if left and right:
                halves = (right, left) if rtl else (left, right)
                return [b for half in halves for b in panel_order(half, rtl)]
    return sorted(boxes,key=lambda b:(b[1],-(b[0]+b[2]) if rtl else b[0]))


def _panel_overlap(box, panel):
    x, y, w, h = box
    px, py, pw, ph = panel
    inter = max(0, min(x+w, px+pw) - max(x, px)) * max(0, min(y+h, py+ph) - max(y, py))
    return inter / max(1, w * h)


def reading_order(regions, rtl, panels=None, panels_sorted=False, *, page_size=None):
    if panels:
        ordered_panels=panels if panels_sorted else panel_order(panels,rtl,page_size=page_size)
        buckets=[[] for _ in ordered_panels];outside=[]
        for r in regions:
            x,y,w,h=r['box'];cx=x+w/2;cy=y+h/2
            owners=[i for i,b in enumerate(ordered_panels) if b[0]-3<=cx<=b[0]+b[2]+3 and b[1]-3<=cy<=b[1]+b[3]+3]
            if owners:
                buckets[min(owners,key=lambda i:ordered_panels[i][2]*ordered_panels[i][3])].append(r)
            else:
                overlaps=[(i, _panel_overlap(r['box'], b)) for i, b in enumerate(ordered_panels)]
                best_i, best_ov = max(overlaps, key=lambda item: item[1])
                if best_ov >= .25:
                    buckets[best_i].append(r)
                else:
                    outside.append(r)
        if outside and not panels_sorted:
            # Order populated panels alongside non-overlapping outside bubbles so
            # one missed panel neither dumps dialogue to the end nor discards all panels.
            nodes = []
            for idx, b in enumerate(ordered_panels):
                if buckets[idx]:
                    nodes.append((b, reading_order(buckets[idx], rtl)))
            for r in outside:
                nodes.append((r['box'], [r]))
            box_to_items = {}
            boxes = []
            for b, items in nodes:
                key = tuple(b)
                if key not in box_to_items:
                    box_to_items[key] = []
                    boxes.append(list(b))
                box_to_items[key].extend(items)
            ordered_boxes = panel_order(boxes, rtl, page_size=page_size)
            out = []
            for b in ordered_boxes:
                out.extend(box_to_items.pop(tuple(b), []))
            return out
        if outside and panels_sorted:
            # Attach non-overlapping stray bubbles to the spatially nearest panel.
            for r in outside:
                rx, ry, rw, rh = r['box']
                rcx, rcy = rx + rw / 2, ry + rh / 2
                def _dist(b):
                    px, py, pw, ph = b
                    dx = max(px - rcx, 0.0, rcx - (px + pw))
                    dy = max(py - rcy, 0.0, rcy - (py + ph))
                    return (dx * dx + dy * dy, pw * ph)
                buckets[min(range(len(ordered_panels)), key=lambda i: _dist(ordered_panels[i]))].append(r)
        return [r for group in buckets for r in reading_order(group,rtl)]
    if _is_spread(page_size) and len(regions) >= 2:
        # Without panels on a double-page spread, split along the center spine
        # so rows do not interleave right-page and left-page dialogue.
        mid = page_size[0] / 2.0
        tol = max(10.0, page_size[0] * 0.01)
        crossing = any(r['box'][0] < mid - tol and r['box'][0] + r['box'][2] > mid + tol for r in regions)
        if not crossing:
            left = [r for r in regions if (r['box'][0] + r['box'][2] / 2.0) < mid]
            right = [r for r in regions if (r['box'][0] + r['box'][2] / 2.0) >= mid]
            if left and right:
                halves = (right, left) if rtl else (left, right)
                return [r for half in halves for r in reading_order(half, rtl)]
    """Group vertically overlapping bubbles into rows, then sort within each row."""
    rows = []
    for region in sorted(regions, key=lambda r: (r["box"][1], -(r["box"][0] + r["box"][2]) if rtl else r["box"][0])):
        x, y, w, h = region["box"]
        target = None
        for row in rows:
            overlap = min(row["bottom"], y + h) - max(row["top"], y)
            if overlap >= .4 * min(row["bottom"] - row["top"], h):
                target = row
                break
        if target is None:
            rows.append({"top": y, "bottom": y+h, "items": [region]})
        else:
            target["items"].append(region)
            # Common overlap prevents a tall bubble merging separate rows.
            target["top"], target["bottom"] = max(target["top"], y), min(target["bottom"], y+h)
    ordered = []
    for row in sorted(rows, key=lambda r: r["top"]):
        ordered.extend(sorted(row["items"], key=lambda r: r["box"][0] + (r["box"][2] if rtl else 0), reverse=rtl))
    return ordered


def ocr_words(rgb, lang, psm, timeout):
    data = pytesseract.image_to_data(Image.fromarray(rgb), lang=lang,
                                    config=f"--psm {int(psm)}", timeout=timeout,
                                    output_type=pytesseract.Output.DICT)
    words = []
    for i, text in enumerate(data["text"]):
        text = text.strip()
        conf = float(data["conf"][i])
        if text and conf >= 15:
            words.append({"text": text, "confidence": conf,
                          "box": [int(data[k][i]) for k in ("left", "top", "width", "height")]})
    return words


def _cached_ocr_reader(executable, lang):
    """Reuse word geometry only for identical pixels, settings and traineddata."""
    tessdata = os.environ.get('TESSDATA_PREFIX')
    if not tessdata:
        return ocr_words
    def identity(path):
        stat = path.stat()
        return (path.resolve(), stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino)

    try:
        executable_id = identity(Path(executable))
    except OSError:
        return ocr_words
    signatures = {}
    # Regional recovery may retry a vertical crop as horizontal Japanese.
    for language in {lang, 'jpn', 'jpn_vert'}:
        try:
            signatures[language] = tuple(identity(Path(tessdata)/(name+'.traineddata')) for name in language.split('+'))
        except OSError:
            continue

    def read(rgb, language, psm, timeout):
        if language not in signatures:
            return ocr_words(rgb, language, psm, timeout)
        key = (executable_id, signatures[language], language, psm, timeout, rgb.shape,
               hashlib.sha256(np.ascontiguousarray(rgb)).digest())
        if key in _OCR_EVIDENCE:
            _OCR_EVIDENCE.move_to_end(key)
            return deepcopy(_OCR_EVIDENCE[key])
        words = ocr_words(rgb, language, psm, timeout)
        _OCR_EVIDENCE[key] = deepcopy(words)
        if len(_OCR_EVIDENCE) > _OCR_EVIDENCE_LIMIT:
            _OCR_EVIDENCE.popitem(last=False)
        return words

    return read


def _paper_fill(rgb_crop, mask=None):
    gray = cv2.cvtColor(rgb_crop, cv2.COLOR_RGB2GRAY) if rgb_crop.ndim == 3 else rgb_crop
    sel = gray >= 220
    if mask is not None:
        sel = sel & (mask > 0)
    if np.any(sel):
        med = np.median(rgb_crop[sel], axis=0)
        return [int(round(v)) for v in med] if np.ndim(med) else [int(round(float(med)))] * 3
    return [255, 255, 255]


def _masks_match_boundary(mask, expected, radius=1, min_iou=0.99):
    """Accept exact equality or 1-analysis-pixel fringe drift (>=0.99 IoU); reject any stray pixel."""
    if expected is None or mask.shape != expected.shape:
        return False
    if np.array_equal(mask, expected):
        return True
    a = mask > 0
    b = expected > 0
    union = int(np.count_nonzero(a | b))
    if union == 0:
        return True
    if int(np.count_nonzero(a & b)) / union < min_iou:
        return False
    kernel = np.ones((2 * radius + 1, 2 * radius + 1), np.uint8)
    if np.any(a & ~(cv2.dilate(b.astype(np.uint8), kernel) > 0)):
        return False
    if np.any(b & ~(cv2.dilate(a.astype(np.uint8), kernel) > 0)):
        return False
    return True


def region_ocr(rgb, candidate, lang, cancel=None, *, word_reader=None):
    """OCR a geometry-defined interior at 2x; never expand the cleaning region."""
    x, y, w, h = candidate["box"]
    crop = rgb[y:y+h, x:x+w].copy()
    crop[candidate["interior"] == 0] = 255
    scale = min(2.0, 1600 / max(w, h))
    crop = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    crop = cv2.copyMakeBorder(crop, 12, 12, 12, 12, cv2.BORDER_CONSTANT, value=(255,255,255))
    read = word_reader or ocr_words
    local = read(crop, lang, 5 if "vert" in lang else 6, 8)
    for word in local:
        wx, wy, ww, wh = word["box"]
        word["box"] = [x + round((wx-12)/scale), y + round((wy-12)/scale),
                       max(1, round(ww/scale)), max(1, round(wh/scale))]
    if _has_japanese(lang) and candidate.get('detector')=='ai_balloon':
        from .text_recovery import recover_words
        local=recover_words(rgb,candidate,local,read,lambda:check_cancel(cancel))
    return local


def japanese_bubble_ink(gray, interior):
    """Pick complete dark components inside an inset, including OCR-missed dashes.

    Components touching the protected perimeter are excluded in their entirety.
    This is gated by Japanese OCR + a closed flat-white bubble by the caller.
    """
    inner = cv2.erode(interior, np.ones((3, 3), np.uint8),
                      borderType=cv2.BORDER_CONSTANT, borderValue=0)
    dark = (gray < 220).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(dark, 8)
    mask = np.zeros_like(gray)
    for label in range(1, count):
        x, y, w, h, area = map(int, stats[label])
        if area > max(80, np.count_nonzero(inner) * .06):
            continue
        component = labels[y:y+h, x:x+w] == label
        if np.any(interior[y:y+h, x:x+w][component] == 0):
            continue
        mask[y:y+h, x:x+w][component] = 255
    return cv2.bitwise_and(cv2.dilate(mask, np.ones((3, 3), np.uint8)), inner)


def bubble_shape(candidate, gray=None):
    """Outline + exact horizontal interior spans, without reducing an oval to a box."""
    x,y,w,h=candidate["box"]
    mask=candidate["interior"]
    contours,_=cv2.findContours(mask,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
    contour=cv2.approxPolyDP(max(contours,key=cv2.contourArea),.8,True).reshape(-1,2)
    outline=(contour+np.array([x,y])).astype(int).tolist()
    scale=max(1.0,min(w,h)/180.0)
    inset=max(5,min(round(12*scale),round(min(w,h)*.045)))
    clean_mask=mask
    has_border_dark=False
    if gray is not None and 0<=x and 0<=y and y+h<=gray.shape[0] and x+w<=gray.shape[1]:
        crop=gray[y:y+h,x:x+w]
        dark=(crop<200).astype(np.uint8)
        n_lbl,labels,_,_=cv2.connectedComponentsWithStats(dark,8)
        if n_lbl>1:
            eroded=cv2.erode(mask,np.ones((5,5),np.uint8),borderType=cv2.BORDER_CONSTANT,borderValue=0)
            border_dark=np.zeros((h,w),np.uint8)
            for lbl in range(1,n_lbl):
                comp=labels==lbl
                if np.any(eroded[comp]==0):
                    border_dark[comp]=255
            if np.any(border_dark&(mask>0)):
                clean_mask=mask.copy()
                clean_mask[border_dark>0]=0
                has_border_dark=bool(np.any(border_dark&(eroded>0)))
    inner=cv2.erode(clean_mask,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(inset*2+1,inset*2+1)),borderType=cv2.BORDER_CONSTANT,borderValue=0)
    sx,sy,sw,sh=candidate["safe"];cx=min(w-1,max(0,round(sx+sw/2-x)))
    rows=[]
    for yy in range(h):
        if not inner[yy,cx]:continue
        left=right=cx
        while left>0 and inner[yy,left-1]:left-=1
        while right+1<w and inner[yy,right+1]:right+=1
        if right-left>=12:rows.append([y+yy,x+left,x+right+1])
    if not rows:return outline,None
    clamped_asymmetric=False
    if gray is not None:
        core_rows=[r for r in rows if sy<=r[0]<sy+sh] or rows
        left_exts=[max(0,sx-r[1]) for r in core_rows]
        right_exts=[max(0,r[2]-(sx+sw)) for r in core_rows]
        ext_l=float(np.median(left_exts));ext_r=float(np.median(right_exts))
        max_l=max(left_exts);max_r=max(right_exts)
        if abs(ext_l-ext_r)>inset*.5 or max_l-ext_l>inset*.5 or max_r-ext_r>inset*.5:
            cap_x=round(min(ext_l,ext_r)+inset*.5)
            min_x,max_x=sx-cap_x,sx+sw+cap_x
            trimmed_x=[[r[0],max(min_x,r[1]),min(max_x,r[2])] for r in rows if min(max_x,r[2])-max(min_x,r[1])>=12]
            if len(trimmed_x)>=12:
                rows=trimmed_x;clamped_asymmetric=True
        ext_t=max(0,sy-rows[0][0]);ext_b=max(0,rows[-1][0]-(sy+sh))
        if abs(ext_b-ext_t)>inset*2:
            cap_y=round(min(ext_t,ext_b)+inset)
            min_y,max_y=sy-cap_y,sy+sh+cap_y
            trimmed_y=[r for r in rows if min_y<=r[0]<=max_y]
            if len(trimmed_y)>=12:
                rows=trimmed_y;clamped_asymmetric=True
    left=min(r[1] for r in rows);right=max(r[2] for r in rows)
    shape={"rows":rows,"center":[sx+sw/2,sy+sh/2],"box":[left,rows[0][0],right-left,rows[-1][0]-rows[0][0]+1]}
    # A transparent balloon can leave the mask short on one side; extend it only
    # up to the first dark stroke. Split children and other detectors are skipped.
    if gray is not None and not has_border_dark and not clamped_asymmetric and candidate.get('detector')=='ai_balloon' and not candidate.get('parent_box') and not candidate.get('geometry_evidence'):
        from .shape_completion import complete_shape
        shape=complete_shape(shape,candidate["box"],gray)
    return outline,shape


def cjk_region_allowed(text, confidence, touches_edge, ink_ratio, variation, fill):
    characters = re.findall(r"[\u3041-\u3096\u30a1-\u30fa\u3400-\u9fff\uac00-\ud7af]", text)
    if not characters:
        return False
    if touches_edge:
        # Rescue well-read dialogue clipped by a panel edge; retain manual warnings.
        return len(characters) >= 3 and confidence >= 70 and ink_ratio <= .30 and variation <= 10 and min(fill) >= 235
    return not (len(characters) == 1 and confidence < 70)


def clean_block_reason(manifest, region):
    """Force is a review preference, never permission to erase weak CJK/art.

    Re-evaluate legacy manifests too: a new scan is not required for the gate.
    This is a confidence/geometry guard, not a semantic face detector.
    """
    if region.get('highres_conflict'):
        return 'HighRes phát hiện mask chạm SFX hoặc chữ vùng khác'
    if region.get('detector') == 'comic_text_ai':
        return 'Khung AI chữ chưa phải mask nét chữ: cần clean thủ công'
    if region.get('clean_method')=='model_supported_text' and region.get('auto_clean'):
        return None  # Renderer recomputes the model agreement and head exclusion.
    lang = manifest.get('lang', '')
    cjk = any(v.startswith(('jpn', 'chi_', 'kor')) for v in lang.split('+'))
    if not cjk:
        return None
    if region.get('detector') == 'ai_balloon' and float(region.get('detector_confidence') or 0) < .9:
        return 'AI chưa đủ tin cậy: không cho ép clean'
    _, _, w, h = region['box']
    if w*h > manifest['width']*manifest['height']*.08:
        return 'Vùng lớn có thể gộp panel/nhân vật: cần clean thủ công'
    if region.get('clean_method')=='punctuation_components':
        if region.get('detector')=='ai_balloon' and float(region.get('detector_confidence') or 0)>=.9 and region.get('ocr_status')=='punctuation_geometry' and region.get('auto_clean') and not region.get('warnings'):
            return None  # Renderer independently recomputes this geometric proof.
        return 'Chưa xác nhận hình học dấu câu'
    confidence = float(region.get('confidence', 0))
    chars = re.findall(r'[\u3041-\u3096\u30a1-\u30fa\u3400-\u9fff\uac00-\ud7af]', region.get('source', ''))
    if region.get('detector') == 'hybrid_closed_balloon':
        if confidence < 85 or len(chars) < 3 or region.get('geometry_evidence') != 'closed_white_component' or region.get('clean_method') != 'japanese_bubble_components':
            return 'Bong bóng tách cần OCR Nhật rõ và hình học khép kín'
    if confidence < 70 or (len(chars) < 3 and confidence < 85):
        return 'OCR yếu: không cho ép clean nét có thể là tranh'
    if not region.get('auto_clean') and region.get('clean_method') != 'japanese_bubble_components':
        return 'Mask chưa đủ bằng chứng chữ: cần clean thủ công'
    if not region.get('auto_clean'):
        warnings = region.get('warnings', [])
        if not warnings or any(w != 'Chữ sát viền' for w in warnings):
            return 'Nền/nét chưa xác định là chữ: không cho ép clean tranh'
    return None


def unexplained_ink_limit(candidate, text, confidence):
    """A strong learned balloon mask can admit a few OCR-missed punctuation strokes.

    This does not relax background flatness, total ink, perimeter or component gates.
    """
    chars=re.findall(r'[\u3041-\u3096\u30a1-\u30fa\u3400-\u9fff]',text)
    if candidate.get('detector')=='ai_balloon' and candidate.get('detector_confidence',0)>=.95 and confidence>=80 and len(chars)>=3:
        return .06
    return .015


def analyse(input_path, out, lang="eng", rtl=True, psm=11, cancel=None, detector='opencv', layout='opencv', detail='standard', *, skip_tesseract=False):
    started = time.monotonic()
    check_cancel(cancel)
    if psm not in (3, 5, 6, 11, 12):
        raise ValueError("PSM được hỗ trợ: 3, 5, 6, 11, 12")
    executable = tesseract_path()
    available = _available_tesseract_languages(executable)
    missing = [s for s in lang.split("+") if s not in available]
    if missing:
        raise ValueError("Thiếu ngôn ngữ OCR: " + ", ".join(missing))
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    if (out / "manifest.json").exists():
        raise FileExistsError("Thư mục đã có manifest; dùng thư mục mới để giữ mapping cũ")
    original_rgb = read_image(input_path)
    rgb = analysis_image(original_rgb,detector)
    analysis_size=[rgb.shape[1],rgb.shape[0]]
    original_size=[original_rgb.shape[1],original_rgb.shape[0]]
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    if detail not in ('standard', 'multiscale', 'koharu', 'koharu_highres'):
        raise ValueError('Chế độ quét không hợp lệ')
    highres = None
    if detail == 'koharu_highres':
        if detector != 'ai':
            raise ValueError('HighRes cần bật detector AI')
        from . import koharu_highres
        highres = koharu_highres.detect(original_rgb, cancel)
    layout_tensors = None
    if detector == 'ai':
        from .balloon_ai import detect
        from .comic_text_ai import detect as detect_comic_text
        if detail == 'standard':
            text_detections=detect_comic_text(rgb)
        else:
            from .comic_text_ai import detect_multiscale
            text_detections=detect_multiscale(rgb,cancel=cancel)
        proposals = detect(rgb)
        if detail == 'koharu':
            from .model_preview import koharu_outputs, koharu_text
            layout_tensors = koharu_outputs(rgb)
            for item in koharu_text(rgb, layout_tensors):
                x,y,w,h=item['box']
                def coverage(box):
                    xx,yy,ww,hh=box
                    return max(0,min(x+w,xx+ww)-max(x,xx))*max(0,min(y+h,yy+hh)-max(y,yy))/max(1,min(w*h,ww*hh))
                if any(coverage(d['box'])>.35 for d in text_detections):continue
                if any(coverage(p['box'])>.9 for p in proposals):item['kind']='in_bubble'
                text_detections.append(item)
        elif highres is not None:
            sx_a = analysis_size[0] / max(1, original_size[0])
            sy_a = analysis_size[1] / max(1, original_size[1])
            def _scale_hr_box(b):
                hx, hy, hw, hh = b
                nx = max(0, min(analysis_size[0] - 1, round(hx * sx_a)))
                ny = max(0, min(analysis_size[1] - 1, round(hy * sy_a)))
                nw = max(1, min(analysis_size[0] - nx, round((hx + hw) * sx_a) - nx))
                nh = max(1, min(analysis_size[1] - ny, round((hy + hh) * sy_a) - ny))
                return [nx, ny, nw, nh]
            hr_balloons = [
                (b, _scale_hr_box(b['box']))
                for b in highres.get('balloon', ())
                if b.get('confidence', 0) >= .50 and b.get('polygons')
            ]
            # 1) Fuse 1920x1920 HighRes text detections into analysis space so splitters
            #    and balloon recovery see crisp text anchors missed at lower scales.
            for item in highres.get('text', ()):
                if item.get('ambiguous_sfx') or item.get('confidence', 0) < .35:
                    continue
                sbox = _scale_hr_box(item['box'])
                x, y, w, h = sbox
                if min(w, h) < 8:
                    continue
                def _cov_hr(box):
                    xx, yy, ww, hh = box
                    return max(0, min(x + w, xx + ww) - max(x, xx)) * max(0, min(y + h, yy + hh) - max(y, yy)) / max(1, min(w * h, ww * hh))
                if any(_cov_hr(d['box']) > .35 for d in text_detections):
                    continue
                in_bub = (any(_cov_hr(p['box']) > .80 for p in proposals)
                          or any(_cov_hr(hb) > .80 for _, hb in hr_balloons))
                text_detections.append({
                    'box': sbox,
                    'confidence': max(.86, float(item['confidence'])) if in_bub else float(item['confidence']),
                    'kind': 'in_bubble' if in_bub else 'free_text',
                })
            # 2) Rescue genuine speech balloons detected by 1920x1920 HighRes that 640px
            #    balloon.onnx missed, provided they enclose non-SFX text detections.
            page_area_a = analysis_size[0] * analysis_size[1]
            for raw_b, hbox in hr_balloons:
                bx, by, bw, bh = hbox
                if min(bw, bh) < 24 or bw * bh > page_area_a * .12:
                    continue
                already = False
                for p in proposals:
                    px, py, pw, ph = p['box']
                    inter = max(0, min(bx + bw, px + pw) - max(bx, px)) * max(0, min(by + bh, py + ph) - max(by, py))
                    iou = inter / max(1, bw * bh + pw * ph - inter)
                    if iou >= .25 or inter / max(1, min(bw * bh, pw * ph)) >= .55:
                        already = True
                        break
                if already:
                    continue
                has_txt = any(
                    d.get('kind') == 'in_bubble' and d.get('confidence', 0) >= .45
                    and (max(0, min(bx + bw, d['box'][0] + d['box'][2]) - max(bx, d['box'][0]))
                         * max(0, min(by + bh, d['box'][1] + d['box'][3]) - max(by, d['box'][1]))
                         / max(1, d['box'][2] * d['box'][3])) >= .65
                    for d in text_detections
                )
                if not has_txt:
                    continue
                bmask = np.zeros((bh, bw), np.uint8)
                for poly in raw_b['polygons']:
                    if len(poly) >= 3:
                        pts = np.array([[round(px * sx_a) - bx, round(py * sy_a) - by] for px, py in poly], np.int32)
                        cv2.fillPoly(bmask, [pts], 255)
                if cv2.countNonZero(bmask) >= 400:
                    proposals.append({
                        'box': hbox,
                        'interior': bmask,
                        'detector': 'ai_balloon',
                        'detector_confidence': max(.91, float(raw_b['confidence'])),
                    })
        # Replace a coarse inset AI silhouette only when an independently
        # enclosed white component agrees spatially. This restores text near
        # balloon edges without growing a rectangle into surrounding artwork.
        closed_candidates=bubble_candidates(gray)
        for proposal in proposals:
            x,y,w,h=proposal['box'];matches=[]
            for closed in closed_candidates:
                xx,yy,ww,hh=closed['box']
                overlap=max(0,min(x+w,xx+ww)-max(x,xx))*max(0,min(y+h,yy+hh)-max(y,yy))
                iou=overlap/max(1,w*h+ww*hh-overlap)
                if iou>=.55 and ww*hh<=w*h*1.8 and ww*hh<=gray.size*.08:matches.append((iou,closed))
            if matches:
                closed=max(matches,key=lambda item:item[0])[1]
                proposal.update(box=closed['box'][:],interior=closed['interior'].copy())
        if _has_japanese(lang):
            from .bubble_refinement import split_closed_balloons, split_text_groups, split_vertical_text_groups, split_text_groups_watershed, split_text_groups_separator, mark_merged_suspects, recover_text_balloons
            proposals = split_closed_balloons(rgb, proposals, text_detections) if text_detections else split_closed_balloons(rgb, proposals)
            proposals = recover_text_balloons(rgb, proposals, text_detections)
            proposals = split_text_groups(rgb, proposals, text_detections)
            proposals = split_vertical_text_groups(rgb, proposals, text_detections)
            proposals = split_text_groups_watershed(rgb, proposals, text_detections)
            proposals = split_text_groups_separator(rgb, proposals, text_detections)
            proposals = mark_merged_suspects(proposals, text_detections)
        candidates = []
        for candidate in proposals:
            check_cancel(cancel)
            rect = safe_rectangle(candidate['interior'])
            if rect and min(rect[2:]) >= 20:
                x,y,_,_ = candidate['box']
                candidate['safe'] = [x+rect[0], y+rect[1], rect[2], rect[3]]
                candidates.append(candidate)
    elif detector == 'opencv':
        candidates = bubble_candidates(gray)
    else:
        raise ValueError('Detector không được hỗ trợ: '+str(detector))
    check_cancel(cancel)
    regional = any(v.startswith(("jpn", "chi_", "kor")) for v in lang.split("+"))
    # Baberu supplies the final text but cannot replace Tesseract's word
    # boxes and confidence used to split balloons and prove an erasure.
    # Skip the subprocess only when those exact word results are available.
    read_region = region_ocr
    if skip_tesseract and detector == 'ai' and lang in ('jpn', 'jpn_vert'):
        read_region = partial(region_ocr, word_reader=_cached_ocr_reader(executable, lang))
    words = [] if regional else ocr_words(rgb, lang, psm, 45)
    region_calls = 0
    lobe_calls = 0
    regions = []
    ignored = len(words)
    lazy_heads = None
    def _unread_is_art_or_face(candidate):
        nonlocal lazy_heads
        if detector != 'ai':
            return False
        from .bubble_refinement import _has_text_support
        if _has_text_support(candidate['box'], text_detections, 0.20):
            return False
        if candidate.get('detector') == 'hybrid_closed_balloon':
            return True
        if candidate.get('detector_confidence', 1.0) < .86:
            return True
        if lazy_heads is None:
            try:
                from . import head_protection
                lazy_heads = head_protection.detect(rgb)
            except Exception:
                lazy_heads = []
        cx, cy, cw, ch = candidate['box']
        c_area = max(1, cw * ch)
        for hx, hy, hw, hh in lazy_heads:
            inter = max(0, min(cx + cw, hx + hw) - max(cx, hx)) * max(0, min(cy + ch, hy + hh) - max(cy, hy))
            if inter / c_area >= .40:
                return True
        return False

    def retain_unread(candidate, group):
        # An AI balloon is useful for mapping even when OCR misses punctuation.
        # Never invent OCR confidence or a clean mask for it, and never turn an
        # enclosed character face or unbacked white artwork pocket into a blocker.
        if candidate.get('detector') not in ('ai_balloon', 'hybrid_closed_balloon'):
            return
        if _unread_is_art_or_face(candidate):
            return
        outline, shape = bubble_shape(candidate, gray)
        _,_,cw,ch = candidate['box']
        regions.append({'outline':outline, 'shape':shape, 'box':candidate['box'],
                        'safe':candidate['safe'], 'source':' '.join(g['text'] for g in group) or '[OCR chưa đọc được]',
                        'confidence':0, 'ocr_status':'unconfirmed', 'clean_method':'review_only',
                        'ocr_evidence':{'source':'tesseract','coordinate_space':'analysis_pixels','confidence_scale':'word_0_100',
                            'words':[{'text':g['text'],'confidence':g['confidence'],'box':g['box']} for g in group],
                            'mean_word_confidence':sum(g['confidence'] for g in group)/len(group) if group else None,
                            'note':'Legacy confidence=0 is a decision placeholder, not OCR evidence.'},
                        'auto_clean':False, 'fill':[255,255,255],
                        'warnings':['Chưa xác nhận được chữ gốc; chỉ giữ vùng để ghép bản dịch'],
                        'detector':candidate['detector'], 'detector_confidence':candidate['detector_confidence'],
                        '_mask':np.zeros((ch,cw),np.uint8)})
    for candidate in candidates:
        check_cancel(cancel)
        x, y, w, h = candidate["box"]
        interior = candidate["interior"]
        if _has_japanese(lang) and candidate.get('detector_confidence',0)>=.9 and w*h<=gray.size*.08:
            from .text_recovery import punctuation_mask, outline_interior
            outline,shape=bubble_shape(candidate,gray)
            polygon=outline_interior({'box':candidate['box'],'outline':outline})
            punctuation=punctuation_mask(rgb[y:y+h,x:x+w],polygon)
            if punctuation:
                mask,kind=punctuation
                regions.append({'box':candidate['box'],'safe':candidate['safe'],'outline':outline,'shape':shape,
                                'source':'…' if kind=='ellipsis' else kind,'confidence':0,
                                'ocr_status':'punctuation_geometry','punctuation_kind':kind,
                                'clean_method':'punctuation_components','auto_clean':True,'warnings':[],
                                'fill':_paper_fill(rgb[y:y+h,x:x+w], polygon),'detector':'ai_balloon',
                                'detector_confidence':candidate['detector_confidence'],'_mask':mask})
                continue
        group = []
        candidate_words = words
        if regional and '_words' in candidate:
            candidate_words = candidate.pop('_words')
        elif regional:
            # Bound cost and exclude large panel backgrounds from regional OCR.
            if w*h > gray.size*.16 or region_calls >= 64 or time.monotonic()-started > 90:
                retain_unread(candidate, [])
                continue
            region_calls += 1
            try:
                candidate_words = read_region(rgb, candidate, lang, cancel)
            except Cancelled:
                raise
            except RuntimeError:  # timed out region; retain page processing
                check_cancel(cancel)
                retain_unread(candidate, [])
                continue
        for word in candidate_words:
            wx, wy, ww, wh = word["box"]
            cx, cy = int(wx + ww / 2) - x, int(wy + wh / 2) - y
            if 0 <= cx < w and 0 <= cy < h and interior[cy, cx]:
                group.append(word)
        if not group:
            retain_unread(candidate, [])
            continue
        if _has_japanese(lang) and lobe_calls < 32 and region_calls < 64 and time.monotonic()-started < 75:
            base_confidence = sum(v['confidence'] for v in group)/len(group)
            # Several separate text groups in one silhouette also signals a chain
            # of joined bubbles, even when OCR confidence is high.
            text_groups = sum(1 for d in text_detections if d.get('kind') == 'in_bubble' and d['confidence'] >= .85 and
                              _box_overlap(d['box'], candidate['box']) >= .9) if detector == 'ai' else 0
            if base_confidence < 80 or text_groups >= 3:
                from .bubble_refinement import lobe_candidates
                confirmed = []
                pending = [candidate]
                while pending and len(confirmed) < 8:
                    parent = pending.pop(0)
                    children = lobe_candidates(rgb, parent)
                    kept = []
                    for child in children:
                        check_cancel(cancel)
                        rect = safe_rectangle(child['interior'])
                        if rect is None or min(rect[2:]) < 20:
                            kept = []
                            break
                        cx,cy,_,_ = child['box']; child['safe']=[cx+rect[0],cy+rect[1],rect[2],rect[3]]
                        if lobe_calls >= 32 or region_calls >= 64:
                            kept = []
                            break
                        lobe_calls += 1
                        region_calls += 1
                        try:
                            child_words = read_region(rgb, child, lang, cancel)
                        except Cancelled:
                            raise
                        except RuntimeError:
                            kept = []
                            break
                        text = ''.join(v['text'] for v in child_words)
                        chars = re.findall(r'[\u3041-\u3096\u30a1-\u30fa\u3400-\u9fff]', text)
                        confidence = sum(v['confidence'] for v in child_words)/max(1,len(child_words))
                        if len(chars) < 3 or confidence < 85:
                            kept = []
                            break
                        child['_words'] = child_words; kept.append(child)
                    if kept:
                        pending.extend(kept)  # each lobe may itself be a joined pair
                    elif parent is not candidate:
                        confirmed.append(parent)
                if len(confirmed) >= 2:
                    candidates.extend(confirmed)
                    continue
        ignored -= len(group)
        inner = cv2.erode(interior, np.ones((7, 7), np.uint8),
                          borderType=cv2.BORDER_CONSTANT, borderValue=0)
        crop_gray = gray[y:y+h, x:x+w]
        glyph_mask = np.zeros((h, w), np.uint8)
        touches_edge = False
        for word in group:
            wx, wy, ww, wh = word["box"]
            left, top = max(0, wx-x-2), max(0, wy-y-2)
            right, bottom = min(w, wx-x+ww+2), min(h, wy-y+wh+2)
            if right <= left or bottom <= top:
                continue
            dark = (crop_gray[top:bottom, left:right] < 210).astype(np.uint8) * 255
            if np.any((dark > 0) & (inner[top:bottom, left:right] == 0)):
                touches_edge = True
            glyph_mask[top:bottom, left:right] |= dark
        glyph_mask = cv2.dilate(glyph_mask, np.ones((3, 3), np.uint8))
        glyph_mask = cv2.bitwise_and(glyph_mask, inner)
        pixels = rgb[y:y+h, x:x+w][(inner > 0) & (crop_gray >= 220)]
        ink_ratio = float(np.count_nonzero((crop_gray < 210) & (inner > 0)) / max(1, np.count_nonzero(inner)))
        confidence = sum(v["confidence"] for v in group) / len(group)
        color = np.median(pixels, axis=0) if len(pixels) else np.array([255, 255, 255])
        variation = float(np.max(np.std(pixels.astype(np.float32), axis=0))) if len(pixels) else 255
        # Unaccounted ink is guarded independently of flat background and model confidence.
        unexplained = np.count_nonzero((crop_gray < 210) & (inner > 0) & (glyph_mask == 0))
        unexplained_ratio = unexplained / max(1, np.count_nonzero(inner))
        reasons = []
        if touches_edge:
            reasons.append("Chữ sát viền")
        ink_limit=unexplained_ink_limit(candidate,''.join(g['text'] for g in group),confidence)
        if variation > 7 or min(color) < 235 or ink_ratio > .24 or unexplained_ratio > ink_limit:
            reasons.append("Nền/chi tiết chưa đủ tin cậy")
        if confidence < 70:
            reasons.append("OCR có độ tin cậy thấp")
        if candidate.get('detector') == 'ai_balloon' and candidate.get('detector_confidence', 1) < .9:
            reasons.append('AI chưa đủ tin cậy: cần duyệt vùng')
        if candidate.get('detector') == 'hybrid_closed_balloon':
            jp_count = len(re.findall(r'[\u3041-\u3096\u30a1-\u30fa\u3400-\u9fff\uac00-\ud7af]', ''.join(g['text'] for g in group)))
            if confidence < 85 or jp_count < 3:
                reasons.append('Bong bóng tách cần OCR Nhật rõ')
            if candidate.get('geometry_evidence') != 'closed_white_component':
                reasons.append('Bong bóng tách cần hình học khép kín')
        if regional and w*h > gray.size*.08:
            reasons.append("Vùng lớn có thể gộp panel/nhân vật; chỉ nhận diện để duyệt")
        if not np.any(glyph_mask):
            reasons.append("Không có mặt nạ chữ")
        if regional and not cjk_region_allowed("".join(g["text"] for g in group), confidence, touches_edge, ink_ratio, variation, color):
            # CJK OCR can hallucinate letters from panel edges and illustration lines.
            retain_unread(candidate, group)
            continue
        clean_method = "ocr_boxes"
        japanese = any(v.startswith("jpn") for v in lang.split("+")) and re.search(r"[\u3041-\u3096\u30a1-\u30fa\u3400-\u9fff]", "".join(g["text"] for g in group))
        if japanese and (not touches_edge or confidence >= 70) and confidence >= 45 and variation <= 7 and min(color) >= 235 and ink_ratio <= .24:
            # Component filtering may reject a large or boundary-connected glyph.
            # Do not report a successful clean if recognized ink survives the mask.
            recognized_ink = (crop_gray < 210) & (inner > 0) & (glyph_mask > 0)
            glyph_mask = japanese_bubble_ink(crop_gray, interior)
            clean_method = "japanese_bubble_components"
            if np.any(recognized_ink & (glyph_mask == 0)):
                reasons.append('Mask chưa phủ hết chữ đã nhận diện')
            if ((candidate.get('detector') == 'hybrid_closed_balloon'
                 or (candidate.get('detector') == 'ai_balloon' and candidate.get('detector_confidence', 0) >= .95 and not touches_edge))
                    and confidence >= 85):
                # The complete component mask covers every isolated glyph inside
                # the flat-white interior; OCR boxes may miss a dash or a glyph.
                ink = (crop_gray < 210) & (inner > 0)
                if np.any(ink) and not np.any(ink & (glyph_mask == 0)):
                    reasons = [reason for reason in reasons if reason != 'Nền/chi tiết chưa đủ tin cậy']
            # Retain prior warnings: additional ink may still need manual review.
            if candidate.get('detector_confidence',0)>=.95 and confidence>=85:
                ink=(crop_gray<210)&(interior>0)
                if np.any(ink) and not np.any(ink&(glyph_mask==0)):
                    reasons=[reason for reason in reasons if reason!='Chữ sát viền']
        outline, shape = bubble_shape(candidate, gray)
        regions.append({"outline": outline, "shape": shape, "box": candidate["box"], "safe": candidate["safe"],
                        **({'merged_suspect': candidate['merged_suspect']} if candidate.get('merged_suspect') else {}),
                        "source": " ".join(g["text"] for g in group),
                        'detector': candidate.get('detector', 'opencv'),
                        'detector_confidence': candidate.get('detector_confidence'),
                        'geometry_evidence': candidate.get('geometry_evidence'),
                        'parent_box': candidate.get('parent_box'),
                        'ocr_method': group[0].get('ocr_pass','base'),
                        "confidence": round(confidence, 1), "clean_method": clean_method, "auto_clean": not reasons,
                        "warnings": reasons, "fill": color.astype(int).tolist(),
                        "_mask": glyph_mask})
    extra_text_count = 0
    if detector == 'ai':
        from .comic_text_ai import detect as detect_comic_text, uncovered_regions
        check_cancel(cancel)
        extra = uncovered_regions(text_detections, regions)
        if not regions and not extra and any(code in ('jpn', 'jpn_vert') for code in lang.split('+')):
            from .printed_ocr import recover
            extra = recover(rgb, available, cancel)
        extra_text_count = len(extra)
        regions.extend(extra)
        proof_manifest={'lang':lang,'width':rgb.shape[1],'height':rgb.shape[0]}
        unresolved=[r for r in regions if r.get('detector')=='ai_balloon' and
                    (not r.get('auto_clean') or clean_block_reason(proof_manifest,r))]
        if unresolved:
            from .balloon_clean import page_evidence, supported_mask
            evidence = page_evidence(rgb, remember=True)
            for region in unresolved:
                proof=supported_mask(rgb,region,*evidence)
                if proof is not None:
                    rx, ry, rw, rh = region['box']
                    fill = _paper_fill(rgb[ry:ry+rh, rx:rx+rw], (proof == 0).astype(np.uint8))
                    region.update(_mask=proof,clean_method='model_supported_text',auto_clean=True,warnings=[],fill=fill,
                                  proof_accel=os.environ.get('MANGA_ACCEL', 'auto').lower())
    if layout not in ('opencv','koharu','magi'):raise ValueError('Model bố cục không hợp lệ')
    if layout == 'koharu' and highres is not None:
        panels = [p['box'] for p in highres['panel']]
        if not panels:
            panels = panel_rectangles(gray)
            highres['panel_fallback'] = 'opencv'
    elif layout=='koharu':
        from .model_preview import koharu_panels, koharu_mask, koharu_outputs, MODELS
        tensors=layout_tensors if layout_tensors is not None else koharu_outputs(rgb)
        panels=koharu_panels(rgb,tensors)
        # Reuse only when both operations see the identical pixels. Large AI
        # scans use a reduced image, so they deliberately take the old path.
        if analysis_size==original_size:
            cached_mask=koharu_mask(rgb,tensors)
            np.savez_compressed(out/'koharu_mask_cache.npz', mask=cached_mask,
                image_digest=hashlib.sha256(rgb.tobytes()).hexdigest(),
                mask_digest=hashlib.sha256(cached_mask.tobytes()).hexdigest(),
                model_digest=MODELS['koharu'][1])
    elif layout=='magi':
        from .magi_layout import panels as magi_panels
        panels=magi_panels(rgb)
    else:panels = panel_rectangles(gray) if detector == 'ai' else []
    if highres is None:
        regions = reading_order(regions, rtl, panels, panels_sorted=layout=='magi' and rtl, page_size=analysis_size)
    project_regions(regions,analysis_size,original_size)
    if highres is None or layout != 'koharu' or not highres['panel']:
        panels=[project_box(box,analysis_size,original_size) for box in panels]
    else:
        panels=panel_order(panels, rtl, page_size=original_size)
    if highres is not None:
        extra = koharu_highres.extra_regions(highres, regions, original_size)
        extra_text_count += len(extra)
        regions.extend(extra)
        regions = reading_order(regions, rtl, panels, panels_sorted=layout=='magi' and rtl, page_size=original_size)
    regions = drop_duplicate_regions(regions)
    for index, region in enumerate(regions, 1):
        region['id'] = f'B{index:03d}'
    if highres is not None:
        koharu_highres.annotate(highres, regions, original_rgb)
    masks = out / "masks"
    masks.mkdir(exist_ok=True)
    from . import engine_learning
    for region in regions:
        region['bubble_font_style'] = bubble_font_style(region)
        try:
            geom = engine_learning._extract_region_geometry(region)
            region['archetype'] = engine_learning.classify_bubble_archetype(
                geom['box'],
                mask_fill_ratio=geom['mask_fill_ratio'],
                aspect_ratio=geom['aspect_ratio'],
                circularity=geom['circularity'],
                jaggedness=geom['jaggedness'],
                lobe_count=geom['lobe_count'],
                has_border=geom['has_border'],
                text_len=geom['text_len'],
            )
        except Exception:
            region['archetype'] = 'oval_standard'
        raw_mask = region.pop("_mask")
        if region.get('clean_method') == 'model_supported_text':
            region['proof_sha256'] = hashlib.sha256(np.ascontiguousarray(raw_mask, dtype=np.uint8).tobytes()).hexdigest()
        save_image(masks / (region["id"] + ".png"), raw_mask)
    save_image(out / "original.png", original_rgb)
    # ScriptUI draws its live region overlays on the unmarked thumbnail.
    # Avoid writing unused full-res preview.png (~7 MiB/page) or copying full RGB.
    thumb = Image.fromarray(original_rgb)
    thumb.thumbnail((440, 520))
    thumb.save(out / "original_small.png", compress_level=3)
    thumb_arr = np.array(thumb)
    _numbered_review(thumb_arr.copy(), regions, original_size).save(out / "review_small.png", compress_level=3)
    sx_t = thumb_arr.shape[1] / max(1, original_size[0])
    sy_t = thumb_arr.shape[0] / max(1, original_size[1])
    for region in regions:
        color = (0, 160, 70) if region["auto_clean"] else (230, 120, 0)
        pts = np.array([[round(px * sx_t), round(py * sy_t)] for px, py in region["outline"]], np.int32)
        if len(pts):
            cv2.polylines(thumb_arr, [pts], True, color, 1)
        x, y, _, _ = region["box"]
        cv2.putText(thumb_arr, region["id"], (round(x * sx_t), max(10, round(y * sy_t) - 2)), cv2.FONT_HERSHEY_SIMPLEX, 0.38, color, 1)
    Image.fromarray(thumb_arr).save(out / "preview_small.png", compress_level=3)
    manifest = {"schema": 1, "evidence_version": EVIDENCE_VERSION, "clean_policy_version": CLEAN_POLICY_VERSION,
                "input": str(Path(input_path).resolve()), "width": original_size[0],
                "height": original_size[1], 'analysis_size':analysis_size, 'detection_detail':detail, "lang": lang, "rtl": bool(rtl), "regions": regions,
                "ignored_words": max(0, ignored), "seconds": round(time.monotonic()-started, 3),
                "mapping": [], 'detector': detector, 'panels': panels,
                'extra_text_regions': extra_text_count,'layout_model':layout}
    if highres is not None:
        manifest['koharu_highres'] = highres
    if detector=='ai':
        from .hardware import runtime_info, SESSION_REPORTS
        manifest['hardware']={'profile':runtime_info(),'sessions':dict(SESSION_REPORTS)}
    write_json(out / "manifest.json", manifest)
    return {"manifest": str(out / "manifest.json"), **manifest}


def _coverage(a, b):
    x, y, w, h = a
    u, v, p, q = b
    return (max(0, min(x + w, u + p) - max(x, u)) * max(0, min(y + h, v + q) - max(y, v))) / max(1, w * h)


def duplicate_boxes(a, b):
    """Two detections of the same balloon (same rule as koharu_highres.duplicate)."""
    small, large = sorted((_coverage(a, b), _coverage(b, a)))
    return small >= .70 and large >= .82


def _region_rank(region):
    text = re.sub(r'\s', '', region.get('source') or '')
    _, _, w, h = region['box']
    return (bool(region.get('auto_clean')), float(region.get('detector_confidence') or 0),
            len(text), w * h)


def drop_duplicate_regions(regions):
    """Keep one region per physical balloon.

    Two overlapping detections of one bubble (Vol 33 p.011/061) made HighRes see the
    other copy's text as foreign ink, so both were protected: nothing was erased and
    the translation was hidden. Keep the better-evidenced copy, in original order.
    """
    keep = list(regions)
    dropped = set()
    for i, a in enumerate(keep):
        if i in dropped:
            continue
        for j in range(i + 1, len(keep)):
            if j in dropped:
                continue
            b = keep[j]
            if not duplicate_boxes(a['box'], b['box']):
                continue
            loser = j if _region_rank(a) >= _region_rank(b) else i
            dropped.add(loser)
            if loser == i:
                break
    return [r for k, r in enumerate(keep) if k not in dropped]


def _box_overlap(inner, outer):
    x,y,w,h=inner;X,Y,W,H=outer
    return max(0,min(x+w,X+W)-max(x,X))*max(0,min(y+h,Y+H)-max(y,Y))/max(1,w*h)


def clean_overlay(rgb, manifest, mapping, root, cancel=None):
    """Apply the baseline clean gates and return the overlay in memory."""
    selected = {v["id"] for v in mapping if v["clean"]}
    forced = {v["id"] for v in mapping if v["clean"] and v["force"]}
    if rgb.shape[:2] != (manifest["height"], manifest["width"]):
        raise ValueError("Ảnh gốc không khớp kích thước manifest")
    overlay = np.zeros((*rgb.shape[:2], 4), np.uint8)
    applied, skipped, blocked, skip_reason_codes = [], [], {}, {}
    protected = None
    if manifest.get('koharu_highres'):
        from .koharu_highres import protected_pixels
        protected = protected_pixels(manifest, selected)
    proof_rgb=None
    model_proof=None
    for region in manifest["regions"]:
        check_cancel(cancel)
        if region["id"] not in selected:
            continue
        reason = clean_block_reason(manifest, region)
        if reason:
            skipped.append(region['id'])
            blocked[region['id']] = reason
            skip_reason_codes[region['id']] = 'SAFETY_GATE_REJECTED'
            continue
        mask_path = root / "masks" / (region["id"] + ".png")
        if (not region["auto_clean"] and region["id"] not in forced) or not mask_path.is_file():
            skipped.append(region["id"])
            if not region['auto_clean'] and region['id'] not in forced:
                warnings = region.get('warnings') or []
                detail = '; '.join(map(str, warnings)) if isinstance(warnings, list) else str(warnings)
                blocked[region['id']] = 'Chưa được phép clean tự động' + (': ' + detail if detail else '')
                skip_reason_codes[region['id']] = 'AUTO_CLEAN_DISABLED_REVIEW'
            else:
                blocked[region['id']] = 'Thiếu file mask chữ: cần clean thủ công'
                skip_reason_codes[region['id']] = 'TEXT_MASK_FILE_MISSING'
            continue
        x, y, w, h = region["box"]
        with Image.open(mask_path) as image:
            mask = np.array(image.convert("L"))
        if mask.shape != (h, w):
            raise ValueError("Mask không khớp kích thước vùng: " + region["id"])
        if protected is not None and np.any(protected[y:y+h, x:x+w] & (mask > 0)):
            skipped.append(region['id'])
            blocked[region['id']] = 'HighRes giữ lại chữ hoặc SFX chưa duyệt'
            skip_reason_codes[region['id']] = 'HIGHRES_PROTECTED'
            continue
        if not np.any(mask):
            skipped.append(region['id'])
            blocked[region['id']] = 'Mask rỗng: chưa xóa được chữ, cần clean thủ công'
            skip_reason_codes[region['id']] = 'TEXT_MASK_EMPTY'
            continue
        if region.get('clean_method')=='model_supported_text':
            recorded_sha = region.get('proof_sha256')
            if recorded_sha and hashlib.sha256(np.ascontiguousarray(mask, dtype=np.uint8).tobytes()).hexdigest() != recorded_sha:
                skipped.append(region['id']);blocked[region['id']]='Không xác minh được mask chữ và vùng bảo vệ mặt';continue
            from .balloon_clean import page_evidence, supported_mask
            size=manifest.get('analysis_size',[manifest['width'],manifest['height']])
            if proof_rgb is None:proof_rgb=cv2.resize(rgb,tuple(size),interpolation=cv2.INTER_AREA)
            if model_proof is None:model_proof=page_evidence(proof_rgb)
            geometry=region.get('analysis_geometry',region)
            proof=supported_mask(proof_rgb,geometry,*model_proof)
            expected=project_mask(proof,region['box']) if proof is not None else None
            same_box = project_box(geometry['box'],size,[manifest['width'],manifest['height']])==region['box']
            if not same_box or expected is None:
                skipped.append(region['id']);blocked[region['id']]='Không xác minh được mask chữ và vùng bảo vệ mặt';continue
            if not np.array_equal(mask, expected):
                is_legacy = (manifest.get('evidence_version', 1) < EVIDENCE_VERSION
                             or manifest.get('clean_policy_version', 0) < CLEAN_POLICY_VERSION)
                cur_accel = os.environ.get('MANGA_ACCEL', 'auto').lower()
                proof_accel = str(region.get('proof_accel') or '').lower()
                allow_drift = is_legacy or not (proof_accel == 'cpu' and cur_accel == 'cpu')
                rad = min(3, max(1, math.ceil(max(manifest['width'] / max(1, size[0]), manifest['height'] / max(1, size[1])))))
                if not allow_drift or not _masks_match_boundary(mask, expected, radius=rad, min_iou=0.99):
                    skipped.append(region['id']);blocked[region['id']]='Không xác minh được mask chữ và vùng bảo vệ mặt';continue
            mask = expected
            if protected is not None and np.any(protected[y:y+h, x:x+w] & (mask > 0)):
                skipped.append(region['id'])
                blocked[region['id']] = 'HighRes giữ lại chữ hoặc SFX chưa duyệt'
                skip_reason_codes[region['id']] = 'HIGHRES_PROTECTED'
                continue
            if not np.any(mask):
                skipped.append(region['id'])
                blocked[region['id']] = 'Mask rỗng: chưa xóa được chữ, cần clean thủ công'
                skip_reason_codes[region['id']] = 'TEXT_MASK_EMPTY'
                continue
        if region.get('detector') == 'hybrid_closed_balloon':
            from .bubble_refinement import closed_interior
            geometry = region.get('analysis_geometry', region)
            size = manifest.get('analysis_size', [manifest['width'], manifest['height']])
            if project_box(geometry['box'], size, [manifest['width'], manifest['height']]) != region['box']:
                skipped.append(region['id']); blocked[region['id']] = 'Tọa độ bong bóng tách không khớp'; continue
            if proof_rgb is None:
                proof_rgb = cv2.resize(rgb, tuple(size), interpolation=cv2.INTER_AREA)
            interior = closed_interior(proof_rgb, geometry['box'])
            gx, gy, gw, gh = geometry['box']
            expected = None if interior is None else japanese_bubble_ink(
                cv2.cvtColor(proof_rgb[gy:gy+gh, gx:gx+gw], cv2.COLOR_RGB2GRAY), interior)
            if expected is None or not np.array_equal(mask, project_mask(expected, region['box'])):
                skipped.append(region['id']); blocked[region['id']] = 'Không xác minh được viền/mask bong bóng tách'; continue
        if region.get('clean_method')=='punctuation_components':
            from .text_recovery import punctuation_mask, outline_interior
            geometry=region.get('analysis_geometry',region)
            size=manifest.get('analysis_size',[manifest['width'],manifest['height']])
            if region.get('analysis_geometry'):
                if project_box(geometry['box'],size,[manifest['width'],manifest['height']])!=region['box']:
                    skipped.append(region['id']);blocked[region['id']]='Tọa độ mask dấu câu không khớp';continue
                if proof_rgb is None:proof_rgb=cv2.resize(rgb,tuple(size),interpolation=cv2.INTER_AREA)
                gx,gy,gw,gh=geometry['box'];crop=proof_rgb[gy:gy+gh,gx:gx+gw]
            else:crop=rgb[y:y+h,x:x+w]
            polygon=outline_interior(geometry)
            proof=punctuation_mask(crop,polygon) if polygon is not None else None
            expected=project_mask(proof[0],region['box']) if proof is not None else None
            if proof is None or proof[1]!=region.get('punctuation_kind') or not np.array_equal(mask,expected):
                skipped.append(region['id']);blocked[region['id']]='Mask dấu câu không khớp kiểm tra pixel';continue
        patch = overlay[y:y+h, x:x+w]
        patch[mask > 0, :3] = region["fill"]
        patch[mask > 0, 3] = 255
        applied.append(region["id"])
    for region_id in skipped:
        skip_reason_codes.setdefault(region_id, 'MASK_PROOF_REJECTED')
    return overlay, {"applied": applied, "skipped": skipped, "blocked": blocked, "skip_reason_codes": skip_reason_codes}


def render_clean(manifest_path, mapping, cancel=None, preview=False, *, preserve_manifest=False):
    manifest_path = Path(manifest_path).resolve()
    root = manifest_path.parent
    manifest = validate_manifest(read_json(manifest_path))
    mapping = checked_mapping(manifest, mapping)
    rgb = read_image(root / "original.png")
    overlay, result = clean_overlay(rgb, manifest, mapping, root, cancel)
    cleaned = rgb.copy()
    painted = overlay[:, :, 3] > 0
    cleaned[painted] = overlay[:, :, :3][painted]
    prefix = "trial_" if preview else ""
    save_image(root / (prefix + "clean_overlay.png"), overlay)
    save_image(root / (prefix + "clean.png"), cleaned)
    if not preview and not preserve_manifest:
        manifest["mapping"] = mapping
        manifest["clean_ids"] = result['applied']
        manifest['clean_policy_version'] = 2
        manifest['clean_blocked'] = result['blocked']
        manifest['clean_skip_reason_codes'] = result['skip_reason_codes']
        write_json(manifest_path, manifest)
    thumb = Image.fromarray(cleaned)
    thumb.thumbnail((440, 520))
    thumb.save(root / (prefix + "clean_small.png"))
    return {"overlay": str(root / (prefix + "clean_overlay.png")), "preview": str(root / (prefix + "clean_small.png")), **result,
            "manifest": str(manifest_path)}


def _numbered_review(image, regions, page_size, selected=None):
    """Draw boxes at the same thumbnail scale used by ScriptUI hit-testing."""
    height, width = image.shape[:2]
    sx, sy = width / page_size[0], height / page_size[1]

    def box(rect, color, thickness):
        x, y, w, h = rect
        cv2.rectangle(image, (round(x * sx), round(y * sy)),
                      (round((x + w) * sx) - 1, round((y + h) * sy) - 1), color, thickness)

    blue, orange = (18, 89, 212), (209, 72, 15)
    order = sorted(enumerate(regions, 1), key=lambda pair: pair[1]["id"] == selected)
    for number, region in order:
        chosen = region["id"] == selected
        color = orange if chosen else blue
        if chosen:
            box(region["safe"], blue, 1)
        box(region["box"], color, 2 if chosen else 1)
        label = str(number)
        (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, .4, 1)
        x = max(0, min(round(region["box"][0] * sx), width - tw - 6))
        y = max(0, min(round(region["box"][1] * sy), height - th - 6))
        cv2.rectangle(image, (x, y), (x + tw + 5, y + th + 5), color, cv2.FILLED)
        cv2.putText(image, label, (x + 3, y + th + 2), cv2.FONT_HERSHEY_SIMPLEX,
                    .4, (255, 255, 255), 1, cv2.LINE_AA)
    return Image.fromarray(image)


def preview_review(data, folder, selected=None, clean_preview=None):
    """Render reviewed order into a native ScriptUI image."""
    import uuid
    validate_manifest(data)
    root = Path(folder)
    original = root / "original.png"
    with Image.open(original) as source:
        if source.size != (data["width"], data["height"]):
            raise ValueError("Kích thước preview không khớp")
    preview = root / "original_small.png"
    if clean_preview:
        if clean_preview not in {"ui_engine_clean_small.png", "trial_clean_small.png"}:
            raise ValueError("Ảnh clean thử không hợp lệ")
        preview = root / clean_preview
    elif not preview.is_file():
        preview = original
    with Image.open(preview) as source:
        thumb = source.convert("RGB")
        thumb.thumbnail((440, 520))
    marked = _numbered_review(np.asarray(thumb).copy(), data["regions"], (data["width"], data["height"]), selected)
    path = root / ("review_" + uuid.uuid4().hex[:8] + ".png")
    marked.save(path)
    return {"preview": str(path.resolve())}
