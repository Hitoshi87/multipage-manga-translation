"""Japanese second reads for small or tilted type. Never edits page geometry."""
from difflib import SequenceMatcher
import unicodedata

import cv2
import numpy as np

from .koharu_highres import ocr_input, paint
from . import ocr_print


def _rotate(image, angle, paper):
    """Rotate into a canvas large enough for all four corners."""
    h, w = image.shape[:2]
    m = cv2.getRotationMatrix2D((w/2, h/2), angle, 1.)
    width, height = np.ceil(np.abs(m[:, :2]) @ (w, h)).astype(int)
    m[:, 2] += ((width-w)/2, (height-h)/2)
    return cv2.warpAffine(image, m, (int(width), int(height)), flags=cv2.INTER_CUBIC,
                          borderValue=(paper,)*3)


def _trim(image, paper):
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    ink = cv2.absdiff(gray, np.full_like(gray, paper))
    x, y, w, h = cv2.boundingRect((ink > 85).astype(np.uint8))
    if not w or not h:
        return image
    pad = max(3, round(min(w, h)*.06))
    return cv2.copyMakeBorder(image[y:y+h, x:x+w], pad, pad, pad, pad,
                              cv2.BORDER_CONSTANT, value=(paper,)*3)


def _target(manifest, region, *, include_body=False):
    page = manifest.get('koharu_highres')
    if not page or not any(lang in ('jpn','jpn_vert') for lang in manifest.get('lang','').split('+')):
        return
    owned = [t for t in page['text'] if t.get('owner') == region['id'] and t.get('style_hint')]
    if len(owned) != 1:
        return
    t = owned[0]
    style = t['style_hint']
    angle = style['tilt_deg']
    size = style.get('component_px') or 0
    if not 3 <= abs(angle) <= 35:
        angle = 0.
    narrow = max(t['box'][2:]) >= 5*min(t['box'][2:])
    poster = (region.get('ocr_status') == 'unconfirmed' and size > 0
              and min(t['box'][2:]) >= 1.4*size and not region.get('auto_clean'))
    if not angle and not (include_body and region.get('ocr_method')) and not (poster or narrow or 0 < size < max(28, manifest['height']*.0105) or region.get('proposal_model')):
        return
    if min(t['box'][2:]) < 10 or not t['polygons'] or not size:
        return
    return t, angle


def _luma(rgb):
    r, g, b = rgb[0], rgb[1], rgb[2]
    return int(round(0.299 * r + 0.587 * g + 0.114 * b))


def _variants(crop, region, t, angle):
    style = t['style_hint']
    paper = _luma(style['paper_rgb'])
    size = style.get('component_px') or min(t['box'][2:])*.25
    support = paint([t], region['box'])
    radius = max(2, min(20, round(size*.17)))
    support = cv2.dilate(support, np.ones((2*radius+1,)*2, np.uint8))
    tight = crop.copy()
    tight[support == 0] = paper
    if angle:
        tight = _rotate(tight, angle, paper)
    tight = _trim(tight, paper)
    if min(tight.shape[:2]) < 10:
        return
    yield 'deskew' if angle else 'tight', tight
    gray = cv2.cvtColor(tight, cv2.COLOR_RGB2GRAY)
    if min(gray.shape) < 100:
        gray = cv2.resize(gray, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    smooth = cv2.GaussianBlur(gray, (0, 0), 1.2)
    sharp = cv2.addWeighted(gray, 1.8, smooth, -.8, 0.)
    _, binary = cv2.threshold(sharp, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    if paper < 128:
        binary = 255 - binary
    yield 'contrast', cv2.cvtColor(binary, cv2.COLOR_GRAY2RGB)


def _bands(image, size):
    """Separate two or three clear lines/columns, skipping narrow ruling lines."""
    h, w = image.shape[:2]
    if max(h,w) < 1.45*min(h,w) or not size:
        return []
    vertical = h > w
    ink = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY) < 155
    projection = np.count_nonzero(ink, axis=0 if vertical else 1)
    occupied = np.flatnonzero(projection > .045*max(h,w))
    if not len(occupied):
        return []
    gaps = np.flatnonzero(np.diff(occupied) > max(2, size*.12))+1
    lines = []
    for run in np.split(occupied, gaps):
        if not .6*size <= (run[-1]-run[0]+1) <= 1.8*size:
            continue
        lo, hi = max(0, run[0]-2), run[-1]+3
        local = ink[:,lo:hi] if vertical else ink[lo:hi]
        if np.count_nonzero(local) < .10*ink.sum():
            continue
        strip = image[:,lo:hi] if vertical else image[lo:hi]
        clean = _trim(strip, 255)
        pad = max(1, round(.18*min(clean.shape[:2])))
        lines.append(cv2.copyMakeBorder(clean, pad,pad,pad,pad,cv2.BORDER_CONSTANT,value=(255,)*3))
    if 2 <= len(lines) <= 3:
        return lines[::-1] if vertical else lines
    return []


def _halves(image, paper):
    """Make room for narrow type in Baberu's square input without cutting ink."""
    h, w = image.shape[:2]
    if max(h,w) < 5 * min(h,w):
        return []
    positive = 255 - image if paper < 128 else image
    gray = cv2.cvtColor(positive, cv2.COLOR_RGB2GRAY)
    vertical = h > w
    length = max(w,h)
    clear = np.flatnonzero((gray >= 150).all(axis=1 if vertical else 0))
    clear = clear[(clear >= length*.38) & (clear <= length*.62)]
    if not clear.size:
        return []
    cut = int(clear[np.argmin(abs(clear - length/2))])
    parts = np.split(positive, [cut], axis=0 if vertical else 1)
    if any(np.count_nonzero(p < 150) < p.size*.015 for p in parts):
        return []
    return [_trim(p, 255) for p in parts]


def _letters(value):
    return ''.join(c for c in unicodedata.normalize('NFKC', value) if c.isalnum())


def _pick(base, alternatives, review):
    """Token cost is relative evidence only, never permission to verify a region."""
    first, cost, _ = base
    a = _letters(first)
    best = base
    for candidate in alternatives:
        second, other, _ = candidate
        b = _letters(second)
        if not b or other > .55 or not .68*len(a) <= len(b) <= 1.38*len(a):
            continue
        if a == b or a.isdigit() != b.isdigit():
            continue
        match = SequenceMatcher(None, a, b, autojunk=False).ratio()
        if match < (.58 if review else .80):
            continue
        if not review and (other > .17 or len(a) < 5 or len(b) < len(a)):
            continue
        if other + max(.045, cost*.17) < cost and other < best[1]:
            best = candidate
    return best


def _call_read(read, image, *, cancel=None, token_costs=None, stats=None, skip_blank=False):
    kwargs = {'cancel': cancel}
    if token_costs is not None:
        kwargs['token_costs'] = token_costs
    if skip_blank and getattr(read, '__module__', '') == 'manga_ai.baberu_ocr':
        kwargs['skip_blank'] = True
    if stats is not None:
        import inspect
        try:
            params = inspect.signature(read).parameters
            if 'stats' in params or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
                kwargs['stats'] = stats
        except (TypeError, ValueError):
            pass
    return read(image, **kwargs)


def read_region(raw, manifest, region, read, cancel=None, *, names=(), stats_out=None, skip_blank=False):
    crop = ocr_input(raw, manifest, region)
    target = _target(manifest, region)
    body = target or _target(manifest, region, include_body=True)
    if not body:
        value = _call_read(read, crop, cancel=cancel, stats=stats_out, skip_blank=skip_blank).strip()
        if (manifest.get('koharu_highres') and region.get('ocr_status')=='unconfirmed'
                and 'jpn' in manifest.get('lang','') and not region.get('auto_clean')):
            sign = ocr_print.check_roman_sign(crop, value, cancel)
            if sign != value:
                return crop, sign, dict(method='roman_vote', candidate_before_check=value)
        return crop, value, None

    base_costs = []

    def score(image, kind):
        costs = []
        value = _call_read(read, image, token_costs=costs, cancel=cancel, stats=stats_out if kind == 'base' else None, skip_blank=skip_blank).strip()
        if kind == 'base':
            base_costs.extend(costs)
        return value, float(np.mean(costs)) if costs else 100., kind

    t, angle = body
    original = score(crop, 'base')
    vertical = 'jpn_vert' in manifest.get('lang','').split('+')
    if vertical and region.get('ocr_method'):
        cap = ocr_print.end_rule(crop,region,t,original[0],score,cancel)
        if cap:
            return crop, cap[0], dict(method=cap[1], candidate_before_check=original[0])
    if vertical:
        normalized = ocr_print.variant_vote(crop,region,t,original[0],cancel)
        if normalized:
            return crop, normalized, dict(method='variant_vote',candidate_before_check=original[0])
        if region.get('ocr_method'):
            checked = ocr_print.disputed_glyph(crop, region, t, original[0], base_costs, cancel)
            if checked:
                return crop, checked, dict(method='glyph_vote', candidate_before_check=original[0])
    if region.get('ocr_method'):
        verified = ocr_print.verify_body(crop,region,t,original,score,cancel,vertical=vertical)
        if verified:
            text, method = verified
            return crop, text, dict(method=method, candidate_before_check=original[0])
    review = region.get('proposal_model') == 'koharu_highres'
    if not target or original[1] < .14 or len(_letters(original[0])) < (2 if review else 3):
        retry = ocr_print.retry_print(crop,region,t,original,score,_rotate,vertical)
        if retry:
            return crop, retry[0], dict(method=retry[1], candidate_before_check=original[0])
        return crop, original[0], None
    options = []
    positive = None
    for kind, image in _variants(crop, region, t, angle):
        options.append(score(image, kind))
        if kind == 'contrast':
            continue
        paper = _luma(t['style_hint']['paper_rgb'])
        positive = 255-image if paper < 128 else image
        if angle and original[1] >= .21:
            warped = ocr_print.rectify(positive)
            if warped is not None:
                options.append(score(warped, 'perspective'))
        strips = _halves(image, paper)
        method = 'halves'
        if not strips and review and angle and paper >= 170:
            strips = _bands(image, t['style_hint']['component_px'])
            method = 'lines'
        if strips:
            parts = [score(part, 'line') for part in strips]
            if all(len(_letters(p[0])) >= 2 and p[1] < .65 for p in parts):
                cost = np.average([p[1] for p in parts], weights=[len(p[0]) for p in parts])
                options.append((''.join(p[0] for p in parts), float(cost), method))
    best = _pick(original, options, review)
    value, _, method = best
    if positive is not None and (review or not region.get('auto_clean')) and best[1] > .16:
        size = t['style_hint']['component_px']
        lines = ocr_print.small_heading(positive, size) if review else []
        if not lines:
            lines = ocr_print.split_print(positive, size)
        result = ocr_print.recover_lines(best, lines, score, review=review,
                                        witnesses=[p[0] for p in options])
        if result:
            value, method = result
        elif angle and paper >= 160 and (best[1] > .2 or original[1] > .65):
            columns = ocr_print.ruled_columns(crop, paint([t],region['box']), _rotate,size)
            if columns:
                parts = [score(line, 'ruled_column') for line in columns]
                recovered = ocr_print.recover_columns(parts, best, [p[0] for p in [original]+options])
                if recovered:
                    value, method = recovered, 'ruled_columns'
        if review:
            sign = positive
            tilt = t['style_hint']['tilt_deg']
            if not angle and 0 < abs(tilt) < 3 and ocr_print._text(value)[:1] in ocr_print.SUSPECT:
                sign = next((v for _,v in _variants(crop,region,t,tilt)),positive)
            checked = ocr_print.check_sign(value, sign, crop, cancel)
            if checked != value:
                value, method = checked, 'sign_vote'
    if method=='base':
        retry = ocr_print.retry_print(crop,region,t,original,score,_rotate,vertical)
        if retry:
            value, method = retry
    if names:
        candidates = [p[0] for p in [original]+options if p[1] <= best[1]+.12]
        checked = ocr_print.name_votes(value, candidates, names)
        if checked != value:
            value, method = checked, 'glossary_vote'
    trace = dict(angle=angle, method=method, alternatives=len(options),
                 primary_cost=round(original[1],4), chosen_cost=round(best[1],4))
    if value != best[0]:
        trace['candidate_before_check'] = best[0]
        trace['precheck_cost'] = trace.pop('chosen_cost')
    return crop, value, trace
