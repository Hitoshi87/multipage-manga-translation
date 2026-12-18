"""Image-backed second readings for Japanese OCR."""
from difflib import SequenceMatcher
import re
import unicodedata

import cv2
import numpy as np

from .ocr_adaptive import strip_border_stroke_intrusions, suppress_vertical_furigana_noise


def refine_tight_crop(
    crop: np.ndarray,
    *,
    vertical: bool = True,
    paper_level: int = 200,
    dark_threshold: int = 175,
    strip_borders: bool = True,
    suppress_furigana: bool = True,
    return_meta: bool = False,
):
    """Clean a tight bubble crop by stripping border-stroke intrusions and vertical furigana noise.

    Always falls back safely when uncertain and preserves interior glyphs/punctuation.
    """
    out = crop.copy() if isinstance(crop, np.ndarray) else crop
    border_meta = {'changed': False, 'removed_components': 0, 'removed_pixels': 0, 'preserved_interior_components': 0}
    furi_meta = {'changed': False, 'suppressed_columns': [], 'main_columns': [], 'removed_pixels': 0}

    if isinstance(out, np.ndarray) and out.ndim == 3:
        if strip_borders:
            out, border_meta = strip_border_stroke_intrusions(
                out, paper_level=paper_level, dark_threshold=dark_threshold, return_meta=True
            )
        if suppress_furigana and vertical:
            out, furi_meta = suppress_vertical_furigana_noise(
                out, paper_level=paper_level, dark_threshold=dark_threshold, return_meta=True
            )

    meta = {
        'changed': bool(border_meta['changed'] or furi_meta['changed']),
        'border_stripped': bool(border_meta['changed']),
        'furigana_suppressed': bool(furi_meta['changed']),
        'border': border_meta,
        'furigana': furi_meta,
    }
    return (out, meta) if return_meta else out


def weak_transcription(region):
    confidence = region.get('confidence')
    return region.get('ocr_status') != 'punctuation_geometry' and (
        region.get('ocr_status') == 'unconfirmed' or
        isinstance(confidence, (int, float)) and confidence < 70)


def _letters(text):
    return ''.join(c for c in unicodedata.normalize('NFKC', text) if c.isalnum())


def _tesseract_text(region):
    if region.get('ocr_method') or (region.get('ocr_evidence') or {}).get('source') == 'tesseract':
        raw = region.get('source') or ''
        from .translation.evidence import is_sentinel
        if is_sentinel(raw):
            return ''
        return _letters(raw)
    return ''


def _comparable(value, reference):
    return bool(reference and len(value) >= 5 and value != reference
                and SequenceMatcher(None, value, reference, autojunk=False).ratio() >= .6)


def needs_evidence(value, region):
    if weak_transcription(region):
        return True
    first = _letters(value)
    _, _, w, h = region['box']
    return (w >= 4*h and len(first) >= 10) or (h >= 4*w and len(first) >= 10) or _comparable(first, _tesseract_text(region))


def resolve_common_glyphs(value):
    """Correct visually ambiguous glyphs in narrowly defined Japanese words."""
    value = re.sub(r'(一|ひと)ロ(?=フライ|サイズ|ずつ|で(?:食べ|飲)|食べ|飲[むんみめも])', r'\g<1>口', value)
    return re.sub(r'((?:昆布|こんぶ|コンブ|海苔|のり)の)価(?=煮)', r'\g<1>佃', value)


def page_evidence(pixels):
    """Return optional OCR support models. A missing model leaves Baberu usable."""
    from .comic_text_ai import detect
    from .model_preview import ctd_mask

    try:
        return ctd_mask(pixels), detect(pixels, threshold=.65)
    except (ImportError, OSError, RuntimeError):
        return None


def _owned(box, proposals):
    x, y, w, h = box
    for proposal in proposals:
        a, b, aw, bh = proposal['box']
        overlap = max(0, min(x + w, a + aw) - max(x, a)) * max(0, min(y + h, b + bh) - max(y, b))
        if overlap >= aw * bh * .75:
            return True
    return False


def _text_window(supported):
    h, w = supported.shape
    yy, xx = np.nonzero(supported)
    margin = max(6, round(min(w, h) * .06))
    left, top = max(0, int(xx.min()) - margin), max(0, int(yy.min()) - margin)
    right, bottom = min(w, int(xx.max()) + margin + 1), min(h, int(yy.max()) + margin + 1)
    return np.s_[top:bottom, left:right]


def _faint_ellipsis(crop, outline, reading):
    """Keep OCR dots when the image independently shows evenly spaced dots."""
    if not all(char in '.．…・·' for char in reading):
        return False
    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
    diameter_limit = max(5, round(min(gray.shape) * .065))
    inset = max(5, diameter_limit | 1)
    interior = cv2.erode(outline, np.ones((inset, inset), np.uint8),
                         borderType=cv2.BORDER_CONSTANT, borderValue=0) > 0
    size = np.count_nonzero(interior)
    if not size or np.count_nonzero((gray >= 230) & interior) < size * .94:
        return False
    _, _, stats, centers = cv2.connectedComponentsWithStats(((gray < 205) & interior).astype(np.uint8))
    selected = stats[1:, 4] >= 3
    parts, dots = stats[1:][selected], centers[1:][selected]
    if not 5 <= len(parts) <= 42:
        return False
    width, height, area = parts[:, 2:].T
    if (np.any(np.maximum(width, height) > diameter_limit)
            or np.any((width / height < .5) | (width / height > 2))
            or np.any(area < width * height * .43)):
        return False
    diameter = np.median(np.maximum(width, height))
    for axis in (0, 1):
        ordered = dots[np.argsort(dots[:, axis])]
        groups = np.split(ordered, np.flatnonzero(np.diff(ordered[:, axis]) > 3 * diameter) + 1)
        if len(groups) > 3 or any(len(group) < 5 for group in groups):
            continue
        for group in groups:
            along = group[:, 1 - axis]
            across = group[:, axis]
            gaps = np.diff(np.sort(along))
            if gaps.min() < diameter * 1.4 or gaps.max() > diameter * 8 or gaps.std() > gaps.mean() * .25:
                break
            slope, offset = np.polyfit(along, across, 1)
            if abs(slope) > .25 or np.max(abs(across - (along * slope + offset))) > diameter:
                break
        else:
            return True
    return False


def _merge_length_changes(value, first, second, indices, reference):
    """Splice small edits when a separate OCR read agrees with both ends."""
    match = SequenceMatcher(None, first, second, autojunk=False)
    if abs(len(first) - len(second)) > 6 or match.ratio() < .82:
        return value
    edits = []
    for kind, a, b, c, d in match.get_opcodes():
        if kind == 'equal' or max(b-a, d-c) > 4 or min(a, c, len(first)-b, len(second)-d) < 2:
            continue
        left, right = second[c-2:c], second[d:d+2]
        supported = second[c-2:d+2]
        if (first[a-2:a] != left or first[b:b+2] != right or supported not in reference
                or first[a-2:b+2] in reference):
            continue
        start = indices[a]
        end = indices[b-1] + 1 if b > a else start
        if end-start != b-a:
            continue  # Preserve punctuation within the original edit span.
        edits.append((start, end, second[c:d]))
    for start, end, corrected in reversed(edits):
        value = value[:start] + corrected + value[end:]
    return value


def _merge_second_reading(value, alternate, reference, *, limit=2):
    """Reuse locally corroborated edits while retaining primary punctuation."""
    first, second = _letters(value), _letters(alternate)
    indices = [i for i, c in enumerate(value) if c.isalnum()]
    if first == second or ''.join(_letters(value[i]) for i in indices) != first or len(indices) != len(first):
        return value

    # A bubble edge can be decoded as a short invented prefix. Both the tight
    # crop and the independent reading must agree where the real text starts.
    prefix = len(first) - len(second)
    if 2 <= prefix <= 6 and len(second) >= 8 and first[prefix:] == second and reference.startswith(second[:6]):
        return value[indices[prefix]:]

    if len(first) != len(second):
        return _merge_length_changes(value, first, second, indices, reference)
    changes = [i for i, (a, b) in enumerate(zip(first, second)) if a != b]
    if len(changes) > limit:
        return value
    corrected = list(value)
    for i in changes:
        start = max(0, min(i - 1, len(second) - 3))
        primary, tight = first[start:start+3], second[start:start+3]
        if (len(tight) == 3 and tight in reference and primary not in reference
                and len(_letters(value[indices[i]])) == 1):
            corrected[indices[i]] = second[i]
    return ''.join(corrected)


def _center_gap(ink, margin):
    width = ink.shape[1]
    lo, hi = round(width*(.5-margin)), round(width*(.5+margin))
    cuts = np.flatnonzero(~ink[:, lo:hi].any(axis=0)) + lo
    if cuts.size:
        return int(cuts[np.argmin(abs(cuts - width/2))])
    return None


def _read_wide_line(value, crop, ink, read):
    """Avoid squeezing a long horizontal line into one 224px image."""
    h, w = ink.shape
    if w < 4*h or len(_letters(value)) < 10:
        return value
    # Split only where a whole column is clear of ink.
    cut = _center_gap(ink, .07)
    if cut is None:
        return value
    paper = tuple(int(v) for v in np.median(crop[~ink], axis=0)) if np.any(~ink) else (255, 255, 255)
    left_c = cv2.copyMakeBorder(crop[:, :cut], 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=paper)
    right_c = cv2.copyMakeBorder(crop[:, cut:], 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=paper)
    left, right = read(left_c).strip(), read(right_c).strip()
    parts = [_letters(part) for part in (left, right)]
    first, second = _letters(value), ''.join(parts)
    if (first != second and min(map(len, parts)) >= 3 and abs(len(first) - len(second)) <= 2
            and SequenceMatcher(None, first, second, autojunk=False).ratio() >= .82):
        return left + right
    return value


def _read_tall_line(value, crop, ink, read):
    """Avoid squeezing a tall narrow vertical line into one 224px image."""
    h, w = ink.shape
    if h < 4*w or len(_letters(value)) < 10:
        return value
    lo, hi = round(h * .40), round(h * .60)
    cuts = np.flatnonzero(~ink[lo:hi, :].any(axis=1)) + lo
    if not cuts.size:
        return value
    cut = int(cuts[np.argmin(abs(cuts - h / 2))])
    paper = tuple(int(v) for v in np.median(crop[~ink], axis=0)) if np.any(~ink) else (255, 255, 255)
    top_c = cv2.copyMakeBorder(crop[:cut, :], 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=paper)
    bot_c = cv2.copyMakeBorder(crop[cut:, :], 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=paper)
    top_t, bot_t = read(top_c).strip(), read(bot_c).strip()
    parts = [_letters(part) for part in (top_t, bot_t)]
    first, second = _letters(value), ''.join(parts)
    if (first != second and min(map(len, parts)) >= 3 and abs(len(first) - len(second)) <= 2
            and SequenceMatcher(None, first, second, autojunk=False).ratio() >= .82):
        return top_t + bot_t
    return value


def _read_vertical_columns(value, crop, ink, supported, reference, read):
    """Give dense vertical columns more pixels per glyph on the second read."""
    length = len(_letters(value))
    if length < 24 or crop.shape[1] >= 2*crop.shape[0]:
        return value
    cut = _center_gap(ink, .10)
    if cut is None:
        return value
    slices = (slice(cut, None), slice(None, cut))
    masks = [supported[:, side] for side in slices]
    if min(np.count_nonzero(mask) for mask in masks) < np.count_nonzero(supported) * .15:
        return value
    right, left = (read(crop[:, side][_text_window(mask)]).strip() for side, mask in zip(slices, masks))
    if min(len(_letters(right)), len(_letters(left))) < 5:
        return value
    return _merge_second_reading(value, right+left, reference, limit=max(2, length//5))


def refine(value, region, crop, evidence, read, *, vertical=False):
    """Return a displayable source and an optional reason or discarded OCR guess."""
    if evidence is None:
        return value, None

    from .text_recovery import outline_interior, punctuation_mask

    mask, proposals = evidence
    x, y, w, h = region['box']
    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
    med = float(np.median(gray)) if gray.size else 255.0
    ink = (gray > min(180.0, med + 45.0)) if med < 110.0 else (gray < 180)
    supported = (mask[y:y+h, x:x+w] > 0) & ink
    count = np.count_nonzero(supported)
    owns_text = _owned(region['box'], proposals)

    if weak_transcription(region) and not owns_text and count <= np.count_nonzero(ink) * .05:
        outline = outline_interior(region)
        if (outline is not None and not punctuation_mask(crop, outline)
                and not _faint_ellipsis(crop, outline, value)):
            return '', {'reason': 'no_text_evidence', 'candidate': value}

    if not owns_text or count < 30:
        return value, None

    window = _text_window(supported)
    tight = refine_tight_crop(crop[window], vertical=vertical, strip_borders=True, suppress_furigana=vertical)
    if w >= 4*h and len(_letters(value)) >= 10:
        return _read_wide_line(value, tight, ink[window], read), None
    if vertical and h >= 4*w and len(_letters(value)) >= 10:
        value = _read_tall_line(value, tight, ink[window], read)
    reference = _tesseract_text(region)
    if _comparable(_letters(value), reference):
        if tight.shape[0] * tight.shape[1] <= w * h * .84:
            limit = max(2, len(_letters(value))//5) if vertical else 2
            value = _merge_second_reading(value, read(tight).strip(), reference, limit=limit)
        if vertical and _comparable(_letters(value), reference):
            value = _read_vertical_columns(value, tight, ink[window], supported[window], reference, read)
    return value, None
