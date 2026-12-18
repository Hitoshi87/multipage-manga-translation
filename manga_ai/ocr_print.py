"""Local secondary evidence for difficult Japanese signs and newspaper type."""
from difflib import SequenceMatcher
import re
import unicodedata

import cv2
import numpy as np


def _ink(image):
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    level, _ = cv2.threshold(gray, 0, 255, cv2.THRESH_OTSU)
    return (gray <= min(155, level)).astype(np.uint8)


def rectify(image):
    """Flatten a skewed quadrilateral only when four long sides are supported."""
    ink = _ink(image)
    h, w = ink.shape
    if min(w, h) < 28:
        return
    points = cv2.findNonZero(ink)
    if points is None:
        return
    hull = cv2.convexHull(points)
    for tolerance in (.02, .035, .05):
        poly = cv2.approxPolyDP(hull, tolerance*cv2.arcLength(hull, True), True)
        if len(poly) <= 4:
            break
    if len(poly) != 4 or cv2.contourArea(poly) < .42*w*h:
        return
    p = poly.reshape(4, 2).astype(np.float32)
    by_x = p[np.argsort(p[:, 0])]
    tl, bl = sorted(by_x[:2], key=lambda x: x[1])
    tr, br = sorted(by_x[2:], key=lambda x: x[1])
    quad = np.array([tl, tr, br, bl])
    if not cv2.isContourConvex(quad):
        return
    edges = np.roll(quad, -1, axis=0) - quad
    lengths = np.linalg.norm(edges, axis=1)
    if (lengths < np.array([w,h,w,h])*.55).any():
        return
    cosine = (edges * np.roll(edges, -1, axis=0)).sum(axis=1) / (lengths*np.roll(lengths,-1))
    if np.max(np.abs(cosine)) > .55:
        return
    if max(abs(edges[0,1]), abs(edges[2,1])) < .035*w and max(abs(edges[1,0]), abs(edges[3,0])) < .035*h:
        return
    width, height = np.rint(np.maximum(lengths[:2], lengths[2:])).astype(int)
    pad = max(4, round(min(width,height)*.12))
    dest = np.float32([[0,0],[width,0],[width,height],[0,height]]) + pad
    transform = cv2.getPerspectiveTransform(quad, dest)
    return cv2.warpPerspective(image, transform, (int(width+pad*2),int(height+pad*2)),
                               flags=cv2.INTER_CUBIC, borderValue=(255,)*3)


def split_print(image, size):
    """Cut through sparse gutters, preserving a smaller heading above a main line."""
    ink = _ink(image)
    h, w = ink.shape
    if not size or max(w,h) < 1.2*min(w,h):
        return []
    vertical = h > w
    axis = 0 if vertical else 1
    density = ink.mean(axis=axis)
    active = np.flatnonzero(density > .045)
    if active.size < 12:
        return []
    gaps = np.flatnonzero(np.diff(active) > max(2, .045*size)) + 1
    groups = np.split(active, gaps)
    # A gap inside a glyph is usually much smaller than the stroke group.
    lines = []
    for group in groups:
        lo, hi = int(group[0]), int(group[-1])+1
        if hi-lo < .28*size or density[lo:hi].sum() < density.sum()*.055:
            continue
        if hi-lo > 2.3*size:
            return []
        band = image[:,lo:hi] if vertical else image[lo:hi]
        mask = ink[:,lo:hi] if vertical else ink[lo:hi]
        # Remove unrelated frame specks at either end of a short heading.
        occupied = np.flatnonzero(mask.mean(axis=1-axis) > .035)
        if not occupied.size or occupied[-1]-occupied[0] < 1.25*(hi-lo):
            return []
        sl = slice(occupied[0],occupied[-1]+1)
        band = band[sl] if vertical else band[:,sl]
        pad = max(4,round((hi-lo)*.14))
        lines.append((cv2.copyMakeBorder(band,pad,pad,pad,pad,cv2.BORDER_CONSTANT,value=(255,)*3),
                      density[lo:hi].sum()))
    if not 2 <= len(lines) <= 5 or sum(mass for _,mass in lines) < .94*density.sum():
        return []
    return [band for band,_ in (lines[::-1] if vertical else lines)]


def small_heading(image, size):
    """Isolate a short top row even when lower lettering rises beside it."""
    ink = _ink(image)
    h, w = ink.shape
    if w < 1.35*h or h < 1.25*size or size < 16:
        return []
    _, labels, stats, centers = cv2.connectedComponentsWithStats(ink)
    major = [i for i, (_, _, a, b, mass) in enumerate(stats) if i
             and mass > .012*size**2 and max(a,b) >= .24*size and b >= .24*size]
    upper = [i for i in major if centers[i,1] < .34*h]
    main = [i for i in major if centers[i,1] > .41*h]
    if not 2 <= len(upper) <= 12 or len(main)<2 or len(upper)+len(main) != len(major):
        return []
    if max(stats[upper,3]) > .79*np.median(stats[main,3]):
        return []
    top = np.min(stats[main,1])
    bottom = np.max(stats[upper,1]+stats[upper,3])
    if bottom-top > .16*h:
        return []
    # Assign small detached strokes by row. Never cut an individual component.
    split = (bottom+top)*.5
    rows = []
    for is_upper in (True,False):
        take = ((centers[:,1] < split) == is_upper) & (stats[:,4]>=4)
        take[0] = False
        selected = take[labels]
        x,y,a,b = cv2.boundingRect(selected.astype(np.uint8))
        if b == 0 or a < 1.35*b or selected.sum() < .06*ink.sum():
            return []
        band = image[y:y+b,x:x+a].copy()
        band[~selected[y:y+b,x:x+a]] = 255
        pad = max(3,round(b*.06))
        rows.append(cv2.copyMakeBorder(band,pad,pad,pad,pad,cv2.BORDER_CONSTANT,value=(255,)*3))
    return rows


def _text(s):
    return ''.join(c for c in unicodedata.normalize('NFKC',s) if c.isalnum())


def recover_lines(base, lines, score, *, review, witnesses=()):
    """A missing heading needs two matching reads, plus a matching larger line."""
    if not lines:
        return
    first = _text(base[0])
    parts = [score(line, 'print_line') for line in lines]
    strings = [_text(p[0]) for p in parts]
    if any(len(s)<2 for s in strings):
        return
    if review and len(parts)==2 and first==strings[1] and parts[1][1]<.3 and len(strings[0])<=12:
        if strings[0].isdigit() or strings[0] in first or parts[0][1] > 1.05:
            return
        # Avoid cv2.dilate on dark-ink-on-white positive images (it thins/erases thin strokes & dakuten).
        alternate = cv2.copyMakeBorder(lines[0], 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=(255, 255, 255))
        extra = score(alternate, 'header_check')
        if _text(extra[0])==strings[0] and min(extra[1],parts[0][1]) < .7:
            return parts[0][0]+'\n'+base[0], 'heading'
    merged = ''.join(strings)
    if (max(p[1] for p in parts) <= .48 and len(merged)>=len(first)
            and SequenceMatcher(None, first, merged, autojunk=False).ratio() >= (.63 if review else .85)
            and np.mean([p[1] for p in parts])+.06 < base[1] and merged != first):
        return '\n'.join(p[0] for p in parts), 'print_lines'
    # A separate full-crop pass must corroborate a one-letter column repair.
    value = base[0]
    for part, word in zip(parts, strings):
        if len(word)<5 or part[1]>.15 or word in _text(value):
            continue
        if not any(word in _text(v) for v in witnesses):
            continue
        matches = []
        for offset in range(len(value)-len(word)+1):
            old = value[offset:offset+len(word)]
            if _text(old)==old and sum(a!=b for a,b in zip(old,word))==1:
                matches.append(offset)
        if len(matches)==1:
            i = matches[0]
            value = value[:i]+word+value[i+len(word):]
    if value!=base[0]:
        return value, 'column'


def glossary_names(state):
    profiles = state.get('profiles') or []
    if not profiles:
        return ()
    glossary = profiles[-1].get('values',{}).get('glossary') or ''
    return tuple(sorted({
        match.group(1)
        for match in re.finditer(r'([一-龯々ァ-ヶー]{2,12})\s*(?:→|->)\s*(\S)', glossary)
        if match.group(2).isupper()
    }))


def name_votes(value, readings, names):
    """Never introduce a glossary spelling that no OCR pass actually saw."""
    found = []
    for name in names:
        if name in value or not any(name in reading for reading in readings):
            continue
        for i in range(len(value)-len(name)+1):
            old = value[i:i+len(name)]
            if old in names or not re.fullmatch('[一-龯々ァ-ヶー]+',old):
                continue
            if sum(a!=b for a,b in zip(old,name))!=1:
                continue
            if any(s==value[:i]+name+value[i+len(name):] for s in readings):
                found.append((i,name))
    if len(found)==1:
        i,name = found[0]
        return value[:i]+name+value[i+len(name):]
    return value


SUSPECT = '让过张刘陈赵邓岛鸟东汤杨马冈龙广孙泽'


def check_sign(value, image, raw, cancel):
    """Resolve simplified-only characters in Japanese names with independent votes."""
    # Avoid blanket traditional/simplified conversion and ambiguous common kanji.
    suspect = SUSPECT
    word = _text(value)
    if len(word)<4 or word[0] not in suspect:
        return value
    if min(image.shape[:2]+raw.shape[:2]) < max(image.shape[:2])/512:
        return value
    size = min(.65, 1024/max(image.shape[:2]))
    def reduced(pixels):
        thumb = cv2.resize(pixels, None, fx=size, fy=size, interpolation=cv2.INTER_AREA)
        return cv2.copyMakeBorder(thumb,15,15,15,15,cv2.BORDER_CONSTANT,value=(255,)*3)

    small = reduced(image)
    votes = []
    for source, mode in ((small,6),(small,11),(reduced(raw),11)):
        vote = _text(_independent(source, 'jpn', mode, cancel))
        if len(vote) < 4 or (votes and votes[0][0] != vote[0]):
            return value
        votes.append(vote)
    if ('一'<=votes[0][0]<='龯' and votes[0][0] not in suspect
            and any(s[1:3]==word[1:3] or s[1]==word[1] and s[3]==word[3] for s in votes)
            and any(word[2:5] in s for s in votes)):
        return value.replace(word[0],votes[0][0],1)
    return value


def _independent(image, language, mode, cancel):
    """Optional local evidence. A missing language pack cannot block normal OCR."""
    from .engine import check_cancel, tesseract_path
    import pytesseract
    check_cancel(cancel)
    try:
        tesseract_path()
        return pytesseract.image_to_string(image, lang=language, config='--psm '+str(mode)+' --dpi 300',
                                           timeout=3).strip()
    except (OSError, RuntimeError):
        return ''


def check_roman_sign(image, value, cancel):
    """Require two identical English reads before changing one letter of a long sign."""
    if not re.fullmatch(r'[a-zA-ZＡ-Ｚａ-ｚ\s]{9,64}',value):
        return value
    normalized = unicodedata.normalize('NFKC',value)
    word = _text(value)
    alt = _text(_independent(image,'eng',6,cancel))
    if len(alt)!=len(word) or not alt.isascii() or not alt.isalpha():
        return value
    diff = [i for i,(a,b) in enumerate(zip(word,alt)) if a!=b]
    if len(diff)!=1 or word.lower()==alt.lower():
        return value
    second = _text(_independent(image,'eng',11,cancel))
    if second!=alt:
        return value
    at = [i for i,c in enumerate(normalized) if c.isalpha()][diff[0]]
    return value[:at]+alt[diff[0]]+value[at+1:]


def _owned_crop(crop, region, target):
    x,y,w,h = target['box']
    x -= region['box'][0]
    y -= region['box'][1]
    if min(x,y)<0 or x+w>crop.shape[1] or y+h>crop.shape[0]:
        return
    box = crop[y:y+h,x:x+w]
    pad = max(4,round(min(w,h)*.075))
    return box, cv2.copyMakeBorder(box,pad,pad,pad,pad,cv2.BORDER_CONSTANT,value=(255,)*3)


def disputed_glyph(crop, region, target, value, costs, cancel):
    """A single uncertain kanji can be lost in an otherwise easy sentence."""
    if len(value) != len(costs) or len(value) < 7 or max(costs) < 1.45:
        return
    ref = _text(region.get('source') or '')
    if len(ref) < 7 or region.get('confidence', 0) < 80:
        return
    proposals = []
    for i, cost in enumerate(costs):
        if cost < 1.45 or not '一' <= value[i] <= '龯':
            continue
        left, right = _text(value[:i])[-3:], _text(value[i+1:])[:3]
        if min(len(left),len(right)) < 3:
            continue
        pattern = re.escape(left) + r'([一-龯])' + re.escape(right)
        matches = re.findall(pattern, ref)
        if len(matches) == 1 and matches[0] != value[i]:
            proposals.append((i, pattern, matches))
    if len(proposals) != 1:
        return
    inner = _owned_crop(crop, region, target)
    if not inner:
        return
    i, pattern, matches = proposals[0]
    votes = vertical_votes(inner[1], cancel)
    if len(votes) == 2 and all(re.findall(pattern, s) == matches for s in votes):
        return value[:i] + matches[0] + value[i+1:]


def verify_body(crop, region, target, base, score, cancel, *, vertical=True):
    """Check reading against the inner text box, keeping punctuation and human edits."""
    value, cost, _ = base
    reference = _text(region.get('source') or '') if region.get('ocr_method') else ''
    original = _text(value)
    placeholder = '─' in value and len(reference)>=5
    long_line = 40 <= len(original) <= 100 and len(reference) >= .6*len(original)
    if not placeholder and (cost < (.042 if long_line else .115) or len(original)<4 or reference==original):
        return
    inner = _owned_crop(crop, region, target)
    if not inner:
        return
    box, padded = inner
    if placeholder and value.count('─')==1:
        left, right = map(_text,value.split('─'))
        if len(left)>=2 and len(right)>=2:
            pattern = re.escape(left[-2:])+r'([一-龯])'+re.escape(right[:2])
            matches = re.findall(pattern,reference)
            if len(matches)==1:
                second = _text(_independent(padded, 'jpn_vert' if vertical else 'jpn', 5 if vertical else 6, cancel))
                if re.findall(pattern,second)==matches:
                    return value.replace('─',matches[0]), 'kanji_vote'
    if (len(original)>50 and not long_line) or len(original)<4:
        return
    tight, other, _ = score(box,'inner')
    new = _text(tight)
    if other>.09 or other+(.023 if long_line else .06)>=cost or new==original:
        return
    if long_line:
        # Require both crops and a local witness. Do not drop punctuation or
        # repair a reading by copying entire sentences from Tesseract.
        if other >= .035 or len(value)!=len(tight):
            return
        diff = [i for i,(a,b) in enumerate(zip(value,tight)) if a!=b]
        if len(diff)!=1:
            return
        i = diff[0]
        if not (value[i].isalpha() and tight[i].isalpha() and 2<=i<len(tight)-2):
            return
        if (_text(tight[i-2:i+2]) in reference or _text(tight[i-1:i+3]) in reference) and score(padded,'padded_inner')[0]==tight:
            return tight, 'long_inner_vote'
        return
    # Never shorten a sentence solely on a detector's box boundaries.
    if reference==new and original.startswith(new) and len(original)==len(new)+1 and value.endswith(original[-1]):
        if _text(value[:-1])==new:
            return value[:-1], 'edge_vote'
    if len(original)!=len(new) or len(value)!=len(tight):
        return
    edits = [(a,b) for a,b in zip(value,tight) if a!=b]
    if len(edits)!=1 or not all(c.isalpha() for c in edits[0]):
        return
    if new==reference or (other<.035 and score(padded,'padded_inner')[0]==tight):
        return tight, 'inner_vote'


def ruled_columns(image, support, rotate, size):
    """Use parallel panel rules to infer tilt when the text mask crosses a banner."""
    h,w = support.shape
    if min(h,w)<100 or h<1.1*w or max(h,w)>2600:
        return []
    gray = cv2.cvtColor(image,cv2.COLOR_RGB2GRAY)
    lines = cv2.HoughLinesP(cv2.Canny(gray,60,150),1,np.pi/360,60,
                            minLineLength=int(min(w,h)*.32),maxLineGap=12)
    if lines is None:
        return []
    x,y,u,v = lines.reshape(-1,4).T
    angles = (np.degrees(np.arctan2(v-y,u-x))+45)%90-45
    angles = angles[(abs(angles)>4)&(abs(angles)<35)]
    if len(angles)<2:
        return []
    angle = np.median(angles)
    if (abs(angles-angle)<2).sum()<max(2,.6*len(angles)):
        return []
    page = rotate(image,angle,255)
    mask = rotate(support,angle,0)>127
    ink = _ink(page)>0
    # Discard a solid reverse-type banner only when it ends in the upper third.
    heavy = np.flatnonzero(ink.mean(axis=1)>.38)
    start = 0
    if len(heavy)>.45*size and heavy[-1]<mask.shape[0]*.35:
        start = heavy[-1]+max(2,round(.04*size))
    mask[:start] = False
    active = np.flatnonzero((mask & ink).mean(axis=0)>.021)
    if not len(active):
        return []
    chunks = np.split(active,np.flatnonzero(np.diff(active)>max(5,.085*size))+1)
    strips = []
    for run in chunks:
        lo, hi = int(run[0]), int(run[-1])+1
        if hi-lo < .36*size:
            continue
        if hi-lo > 2.9*size:
            return []
        rows = np.flatnonzero(mask[:,lo:hi].mean(axis=1)>.06)
        if len(rows)<size:
            continue
        # Keep thin strokes in the raw pixels between supported glyphs.
        y1 = max(start,rows[0]-round(size*.18))
        y2 = min(len(mask),rows[-1]+round(size*.60))
        if y2-y1 < (hi-lo)*2:
            return []
        border = max(3,round(size*.20))
        band = page[y1:y2,max(0,lo-border):hi+border]
        strips.append(cv2.copyMakeBorder(band,border,border,border,border,
                                         cv2.BORDER_CONSTANT,value=(255,)*3))
    return strips[::-1] if 2<=len(strips)<=4 else []


def recover_columns(parts, base, witnesses):
    if not parts or any(cost>.38 or len(_text(s))<3 for s,cost,_ in parts):
        return
    text = '\n'.join(p[0] for p in parts)
    if len(_text(text))>2.6*len(_text(base[0])):
        return
    if _text(text)==_text(base[0]):
        return
    # At least one contiguous column must have independent full-crop evidence.
    anchor = any(_text(s) in _text(v) for s,_,_ in parts for v in witnesses)
    if anchor and (base[1]>.65 or any(_text(s)==_text(base[0]) for s,_,_ in parts)):
        return text


def end_rule(crop, region, t, value, score, cancel):
    """A long isolated vertical stroke below a caption is a dash, not a syllable."""
    reference = _text(region.get('source') or '') if region.get('ocr_method') else ''
    if not re.search(r'[一-龯][ー─―]{1,3}$',value) or not re.fullmatch('[一-龯]{2,12}',reference):
        return
    inner = _owned_crop(crop,region,t)
    if not inner:
        return
    box = inner[0]
    h,w = box.shape[:2]
    if h < 2.3*w:
        return
    ink = _ink(box)
    _, _, stats, _ = cv2.connectedComponentsWithStats(ink)
    for x,y,a,b,area in stats[1:]:
        if (b < w*1.05 or b<9*a or not .4*w<x+a*.5<.6*w or y+b<h*.92
                or y<h*.46 or area < .45*a*b or ink[y:].sum()>1.08*area):
            continue
        prefix = value.rstrip('ー─―')
        if _text(prefix)==reference:
            return prefix+'──','caption_rule'
        if len(prefix.replace(' ',''))==len(reference):
            pad=max(4,round(w*.1))
            img=cv2.copyMakeBorder(box[:y],pad,pad,pad,pad,cv2.BORDER_CONSTANT,value=(255,)*3)
            text,cost,_ = score(img,'caption')
            if _text(text)==reference and cost<.4:
                return text+'──','caption_rule'
            if (region.get('confidence',0)>=75 and len(reference)>=4 and
                    sum(x!=y for x,y in zip(_text(prefix),reference))==1):
                votes = vertical_votes(inner[1],cancel)
                if all(v==reference for v in votes):
                    return reference+'──','caption_rule'


def reverse_panel(image):
    """Find light print on dark backing surrounded by white margins."""
    gray = cv2.cvtColor(image,cv2.COLOR_RGB2GRAY)
    dark = (gray<110).astype(np.uint8)
    if dark.mean()<.18:
        return
    count, labels, stats, _ = cv2.connectedComponentsWithStats(dark)
    if count < 2:
        return
    index = 1+np.argmax(stats[1:,4])
    x,y,w,h,mass = map(int,stats[index])
    if mass < .18*dark.size or mass < .47*w*h or min(w,h)<20:
        return
    support = (labels[y:y+h,x:x+w]==index).astype(np.uint8)
    # Fill internal glyph holes, preserve the outer edge of the reverse panel.
    contours = cv2.findContours(support,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)[0]
    cv2.drawContours(support,contours,-1,1,-1)
    paper = cv2.erode(support,np.ones((3,3),np.uint8))
    ink = 255-gray[y:y+h,x:x+w]
    ink[paper==0]=255
    if (ink<130).mean()<.025:
        return
    pad = max(4,round(min(w,h)*.06))
    return cv2.cvtColor(cv2.copyMakeBorder(ink,pad,pad,pad,pad,cv2.BORDER_CONSTANT,value=255),
                        cv2.COLOR_GRAY2RGB)


def paired_columns(image, size):
    """Split two long adjacent strips at an empty central gutter."""
    h,w = image.shape[:2]
    if h<2*w or w<1.5*size or w>5*size:
        return []
    ink = _ink(image)
    density = ink.mean(axis=0)
    start,end = round(w*.37),round(w*.63)
    cuts = np.flatnonzero(density[start:end]<.01)+start
    if len(cuts)<max(2,size*.06):
        return []
    center = int(cuts[np.argmin(abs(cuts-w*.5))])
    result=[]
    for stripe in (image[:,center:], image[:,:center]):
        mask = _ink(stripe)
        y = np.flatnonzero(mask.mean(1)>.04)
        if len(y)<.15*h:
            return []
        stripe = stripe[y[0]:y[-1]+1]
        pad=max(3,round(size*.16))
        result.append(cv2.copyMakeBorder(stripe,pad,pad,pad,pad,cv2.BORDER_CONSTANT,value=(255,)*3))
    return result


def dense_columns(box, size):
    """Group adjacent vertical lines to keep their context in Baberu's square input."""
    ink = _ink(box)
    h,w = ink.shape
    if w < 4*size or h < 3*size:
        return []
    occupied = np.flatnonzero(ink.mean(axis=0)>.018)
    if not len(occupied):
        return []
    groups = np.split(occupied, np.flatnonzero(np.diff(occupied)>max(3,.08*size))+1)
    lines = [g for g in groups if len(g) >= .45*size]
    if not 4<=len(lines)<=15 or any(len(g)>3.3*size for g in lines):
        return []
    # Keep any narrow emphasis marks attached to their original line.
    cuts = [0]
    pairs = np.array_split(np.arange(len(lines)), min(4,(len(lines)+2)//3))
    for part in pairs[:-1]:
        i = part[-1]
        left, right = lines[i][-1], lines[i+1][0]
        space = np.flatnonzero(ink[:,left:right].mean(0)<.008)+left
        if not len(space):
            return []
        cuts.append(int(space[np.argmin(abs(space-(left+right)/2))]))
    cuts.append(w)
    result = []
    for x,u in zip(cuts,cuts[1:]):
        y = np.flatnonzero(ink[:,x:u].mean(1)>.02)
        if not len(y):
            return []
        band = box[y[0]:y[-1]+1,x:u]
        pad=max(3,round(size*.18))
        result.append(cv2.copyMakeBorder(band,pad,pad,pad,pad,cv2.BORDER_CONSTANT,value=(255,)*3))
    return result[::-1]


def vertical_votes(image, cancel):
    small = cv2.resize(image,None,fx=.68,fy=.68,interpolation=cv2.INTER_AREA)
    return [_text(_independent(v,'jpn_vert',5,cancel)) for v in (image,small)]


def variant_vote(crop, region, target, value, cancel):
    # Japanese and traditional shapes are distinct. Change only a single
    # disputed glyph with two observations at the same offset.
    forms = {'絕':'絶','專':'専','學':'学','國':'国','驛':'駅','會':'会','賣':'売','廣':'広','臺':'台'}
    suspects = [(i,c) for i,c in enumerate(value) if c in forms]
    if len(suspects)!=1 or not 3<=len(value)<=18 or not value.isalpha():
        return
    inner = _owned_crop(crop,region,target)
    if not inner or inner[0].shape[1]>=inner[0].shape[0]:
        return
    i,c = suspects[0]
    votes = vertical_votes(inner[1],cancel)
    if all(len(v)==len(value) and v[i]==forms[c] and
           sum(a!=b for a,b in zip(value,v))<=2 for v in votes):
        return value[:i]+forms[c]+value[i+1:]


def retry_print(crop, region, t, base, score, rotate, vertical):
    """Choose extra passes from actual ink geometry, not the series or page ID."""
    value, cost, _ = base
    size = t['style_hint']['component_px']
    inner = _owned_crop(crop,region,t)
    if not inner or cost<.065:
        return
    box,padded = inner
    ref = _text(region.get('source') or '') if region.get('ocr_method') else ''
    word = _text(value)
    if vertical and len(ref)>=16 and len(word)>=12 and ref!=word:
        old_match = SequenceMatcher(None,ref,word,autojunk=False).ratio()
        if old_match < .9:
            bands = dense_columns(box,size)
            if bands:
                parts = [score(b,'column_group') for b in bands]
                result = ''.join(v for v,_,_ in parts)
                new = _text(result)
                match = SequenceMatcher(None,ref,new,autojunk=False).ratio()
                if (match > max(.67,old_match+.055) and max(c for _,c,_ in parts)<.55
                        and np.mean([c for _,c,_ in parts])<cost and len(new)>=.85*len(word)):
                    return result, 'column_groups'
    if region.get('auto_clean') or cost<.32:
        return
    angle = t['style_hint']['tilt_deg']
    raw = rotate(crop,angle,255) if 3<=abs(angle)<=35 else crop
    inverted = reverse_panel(raw)
    if vertical and cost>.65:
        lines = paired_columns(inverted if inverted is not None else padded,size)
        if lines:
            parts = [score(line,'pair') for line in lines]
            if all(c<.35 and len(_text(s))>=4 for s,c,_ in parts):
                return '\n'.join(s for s,_,_ in parts),'paired_columns'
    if cost>.50:
        a = score(inverted if inverted is not None else box, 'panel')
        if a[1] < .28 and len(_text(a[0]))>=max(3,.65*len(word)) and _text(a[0])!=word:
            b = score(padded if inverted is None else cv2.copyMakeBorder(inverted, 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=(255, 255, 255)), 'panel_check')
            if _text(b[0])==_text(a[0]) and b[1]<.35:
                return a[0], 'panel_vote'
