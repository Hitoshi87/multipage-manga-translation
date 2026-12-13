"""Local, causal checks for Smart Vision. No calls or changes to saved observations."""
from collections import Counter, defaultdict
import re

from ..io import read_json
from . import visual_roles as vr
from .grouping import _TIME_CUT
from .evidence import is_sentinel

ROLES = ('speaker', 'addressee')


def _break(segment):
    frame = segment.get('utterance', {}).get('frame', {})
    return frame.get('scene_start') or _TIME_CUT.match(segment.get('jp', '').strip())


def _previous(previous, root, refs):
    if not previous:
        return ()
    path = vr.cache_file(root, previous)
    if not path.is_file():
        return ()
    data = read_json(path)
    if data['image_digest'] != previous['image_digest']:
        return ()
    segments = [r for r in previous['segments'] if not is_sentinel(r.get('jp')) and r['source_status'] != 'excluded']
    last = ()
    for segment, result in zip(segments, vr.infer(segments, data, refs, {}, {}), strict=True):
        if _break(segment):
            last = ()
        frame = segment.get('utterance', {}).get('frame', {})
        if frame.get('mode') in ('thought', 'narration') or frame.get('switch_at'):
            last = ()
            continue
        if all(result['hints'][k] for k in ROLES):
            last = tuple(result['hints'][k]['id'] for k in ROLES)
    return last


def _portraits(info, refs):
    """Best view per identity. Repeated views of one person are not rival identities."""
    import numpy as np
    if not refs or not info['features']:
        return {}, []
    scores = np.asarray(info['features']) @ np.asarray([v for _, v in refs]).T
    peak = defaultdict(float)
    faces = []
    for row in scores:
        per_id = defaultdict(float)
        for (who, _), score in zip(refs, row):
            if np.isfinite(score):
                per_id[who] = max(per_id[who], float(score))
        ranked = sorted(per_id.items(), key=lambda x: -x[1])
        if not ranked:
            faces.append(('', 0., 0.))
            continue
        name, high = ranked[0]
        margin = high - (ranked[1][1] if len(ranked) > 1 else 0)
        faces.append((name, high, margin))
        for who, value in ranked:
            peak[who] = max(peak[who], value)
    return dict(peak), faces


def _segment_panel(segment, info):
    x, y, w, h = segment['box']
    return vr._panel([x, y, x+w, y+h], info['panels'])


def _scene_portraits(info, refs, panels, start, end):
    """Keep feature indices aligned with MAGI links. Ignore shared/ambiguous panels."""
    allowed = set(panels[start:end]) - set(panels[:start] + panels[end:]) - {None}
    indices = [i for i, box in enumerate(info['characters']) if vr._panel(box, info['panels']) in allowed]
    peak, matched = _portraits({'features': [info['features'][i] for i in indices]}, refs)
    faces = [('', 0., 0.)] * len(info['characters'])
    for i, hit in zip(indices, matched, strict=True):
        faces[i] = hit
    return peak, faces


def _view(segment, info, faces):
    x, y, w, h = segment['box']
    box = [x, y, x+w, y+h]
    panel = _segment_panel(segment, info)
    actors = {}
    best = []
    for i, (person, (name, score, gap)) in enumerate(zip(info['characters'], faces)):
        if panel is None or vr._panel(person, info['panels']) != panel:
            continue
        if score >= .85 and gap >= .025:
            actors[name] = max(actors.get(name, 0), score)
        affinity = max((a[i] for rect, a in zip(info['texts'], info['links'])
                        if i < len(a) and vr._iou(rect, box) >= .12), default=0)
        if affinity >= .90 and score >= .77 and gap >= .025:
            best.append((affinity, score, name))
    best.sort(reverse=True)
    linked = best[0][2] if best and (len(best) == 1 or best[0][0]-best[1][0] > .05) else ''
    return panel, actors, linked


def _only(items):
    return next(iter(items)) if len(items) == 1 else ''


def _magi(row, field):
    hint = row['hints'][field] or {}
    return row[field] or (hint.get('id', '') if hint.get('origin') != 'smart_vision' else '')


def _reconcile(rows, segments, info, peak, faces, prior, recent):
    strong = {k for k, score in peak.items() if score >= .90}
    clear = Counter(k for k, score, gap in faces if score >= .82 and gap >= .05)
    visible = {k for k in clear if clear[k] >= 2 or peak[k] >= .85}
    seen = strong | visible
    # Multiple confirmed views can recover profiles facing away from the camera.
    supported = seen | {k for k in recent if peak.get(k, 0) >= .75}
    if not strong:
        supported.clear()
    if prior and not set(prior) & strong:
        prior = ()
    evidence = [r.get('smart_evidence', {}).get('suggested', ('', '')) for r in rows]
    magi = [tuple(_magi(r, k) for k in ROLES) for r in rows]
    views = [_view(s, info, faces) for s in segments]
    remap = _corrections(evidence, magi, views, strong, supported, recent, prior)
    for i, (row, segment) in enumerate(zip(rows, segments, strict=True)):
        frame = segment.get('utterance', {}).get('frame', {})
        if (frame.get('mode') in ('thought', 'narration') or frame.get('switch_at')
                or segment.get('kind') in ('sfx', 'narration', 'caption', 'monologue')):
            if row.get('smart_evidence'):
                for k in ROLES:
                    if (row['hints'][k] or {}).get('origin') == 'smart_vision':
                        row['hints'][k] = None
            continue
        if row['speaker'] or row['addressee']:
            for key in ROLES:
                hint = row['hints'][key] or {}
                if (hint.get('origin') == 'smart_vision'
                        and (hint['id'] not in supported or hint['id'] in magi[i])):
                    row['hints'][key] = None
            continue
        _resolve(i, rows, evidence, magi, views, strong, visible, supported, recent, prior, remap)


def _corrections(evidence, magi, views, strong, supported, recent, prior):
    # A gallery ID can be consistently confused across turns. Require independent
    # agreement from MAGI before using a replacement across the scene.
    votes = defaultdict(Counter)
    for raw, local in zip(evidence, magi):
        for who, name in zip(raw, local):
            if who and name and name in strong:
                votes[who][name] += 1
    remap = {}
    for raw, (_, _, linked) in zip(evidence, views):
        if raw[0] and raw[0] not in supported and linked in strong and linked != raw[1]:
            votes[raw[0]][linked] += 1
    for who, counts in votes.items():
        if (who not in supported and len(counts) == 1
                and (sum(counts.values()) >= 2 or any(who in pair and pair[::-1] in evidence and all(pair)
                                                    for pair in evidence))):
            remap[who] = next(iter(counts))
    # A single pair across a scene can have a spurious third identity. Prefer
    # two independently grounded participants to a weak historical look-alike.
    named = {k for pair in evidence for k in pair if k}
    # One unsupported ID repeated on both sides does not establish a pair.
    if len(named) < 2:
        return {}
    if len(named) == 2 and len(named & strong) == 1:
        weak = _only(named-strong)
        if weak not in recent:
            duo = strong if len(strong) == 2 else set(prior)
            spare = _only(duo-named)
            if spare and spare in strong and weak not in {name for pair in magi for name in pair}:
                remap[weak] = spare
    return remap


def _resolve(i, rows, evidence, magi, views, strong, visible, supported, recent, prior, remap):
    r, raw, local = rows[i], evidence[i], magi[i]
    panel, actors, linked = views[i]
    seen = strong | visible
    if not r.get('smart_evidence'):
        # A pause can belong to a speaker when the same balloon link
        # is bracketed by a question and its reply in the same panel.
        if (0 < i < len(rows) - 1 and not any(local) and panel is not None
                and r.get('kind') in ('', None, 'dialogue') and re.fullmatch(r'[.．…]{2,}', r['text'])
                and views[i-1][0] == panel == views[i+1][0]
                and magi[i-1] == magi[i+1][::-1] and linked == magi[i-1][0]
                and len(actors) == 2 and set(magi[i-1]) == set(actors) and set(actors) <= strong
                and re.search('[?？]', rows[i-1]['text'])):
            for key, name in zip(ROLES, magi[i-1]):
                r['hints'][key] = dict(id=name, status='candidate', origin='role_consensus')
            r['reasons'].append('Khoảng lặng giữa câu hỏi và câu trả lời cùng khung')
        return
    s, a = [remap.get(name, name) for name in raw]
    before = tuple((r['hints'][k] or {}).get('id', '') for k in ROLES)
    if s not in supported:
        s = ''
    if a not in supported:
        a = ''
    if local[0]:
        if a == local[0] and s and s != local[0]:
            a = s
        s = local[0]
    if local[1]:
        a = local[1]
    if not local[0] and linked in seen and strong:
        if linked == a and s and s != a:
            partner = _only({k for k in actors if k != linked and actors[k] >= .90})
            s, a = a, partner or s
        elif s and linked != s and linked != a and linked in strong:
            other = _only({k for k in actors if k in strong and k != linked and actors[k] >= .90})
            if other:
                s, a = linked, other
    if i and i+1 < len(rows) and a and not local[0] and magi[i-1][0] == a:
        reply = magi[i+1][0]
        if reply in actors and reply != a and evidence[i+1][1] == a:
            s = reply
    if prior and i == 0 and s == prior[0] and prior[1] in actors:
        a = prior[1]
    if (i == 0 and not s and not raw[0] and a and prior and a == prior[1]
            and not actors and not linked and not local[0]):
        s = prior[0]
    if s and not a and not local[1]:
        if len(actors) == 2 and s in actors and linked == s:
            a = _only(set(actors)-{s})
        if not a and prior and s in prior and (raw[1] or i == 0):
            other = _only(set(prior)-{s})
            if other in supported or not (visible-{s}) and not (set(actors)-{s}):
                a = other
        if not a and len(strong) == 2 and s in strong and (raw[1] and not actors or linked == s and i and magi[i-1][0]):
            a = _only(strong-{s})
        if not a and len(actors) == 2 and s in actors and raw[1]:
            a = _only(set(actors)-{s})
        if not a and i+1 < len(rows) and not raw[1]:
            partner = magi[i+1][0] or views[i+1][2]
            if partner and partner != s and partner in actors:
                a = partner
        if not a and i and not raw[1] and s in strong and linked == s:
            partner = magi[i-1][0]
            if partner != s and partner in strong:
                a = partner
        if not a and i and evidence[i-1][1] == s and evidence[i-1][0] in seen and not raw[1]:
            a = evidence[i-1][0]
    if not s and not a and prior and not any(raw) and set(prior) <= seen and len(seen) == 2:
        # Unattributed continuation across a page: require a dominant visible
        # speaker and an established partner, never infer from empty text.
        dominant = _only(strong)
        if dominant in prior and len(r['text']) >= 12 and not actors and not _TIME_CUT.match(r['text']):
            s, a = dominant, _only(set(prior)-{dominant})
    # If only a reaction is visible, a continuing exclamation may
    # belong to the other member of the established pair.
    if (i and not raw[1] and raw[0] in recent and local[0] and not local[1]
            and not linked and magi[i-1] == (raw[0], local[0])
            and set(magi[i-1]) == set(prior) and re.search('[〜～ーッ！!]', r['text'])):
        s, a = magi[i-1]
    if a == s or not strong:
        s, a = local
    if (s, a) != before:
        r['role_check'] = dict(before=list(before), after=[s, a], linked=linked,
                               panel=panel, cast=sorted(actors), prior=list(prior))
        r['reasons'] = [note for note in r['reasons'] if not note.startswith('Mâu thuẫn ')]
    if not s and not a and any(raw):
        r['reasons'].append('Có thể là nhân vật mới. Kiểm tra mẫu trước khi gán.')
    if (s, a) != before:
        for k, who, fixed in zip(ROLES, (s, a), local):
            if not fixed or who != fixed:
                r['hints'][k] = (dict(id=who, status='candidate', origin='role_consensus') if who else None)
        r['reasons'].append('Đối chiếu ảnh và lượt thoại · '+(s or '?')+' → '+(a or '?'))


def apply(root, page, previous, gallery, rows):
    if not gallery or not rows:
        return
    refs = []
    recent = set()
    last = None
    for p, sample in gallery:
        if last is not p:
            cache_path = vr.cache_file(root, p)
            if not cache_path.is_file():
                raise ValueError('Mẫu MAGI không còn khớp ảnh.')
            data = read_json(cache_path)
            last = p
        i = sample['number']-1
        if (data['image_digest'] == p['image_digest'] and 0 <= i < len(data['features'])
                and sample['box'] == data['characters'][i]):
            refs.append((sample['identity'], data['features'][i]))
            if previous and p is previous:
                recent.add(sample['identity'])
        else:
            raise ValueError('Mẫu MAGI không còn khớp ảnh.')
    page_cache = vr.cache_file(root, page)
    if not page_cache.is_file():
        raise ValueError('Cần kiểm tra mẫu MAGI.')
    info = read_json(page_cache)
    if info['image_digest'] != page['image_digest'] or not refs:
        raise ValueError('Cần kiểm tra mẫu MAGI.')
    segments = {s['id']:s for s in page['segments']}
    seq = [segments[r['segment_id']] for r in rows]
    prior = () if _break(seq[0]) else _previous(previous, root, refs)
    cuts = [0]+[i for i, s in enumerate(seq) if i and _break(s)]+[len(rows)]
    panels = [_segment_panel(s, info) for s in seq] if len(cuts) > 2 else []
    for start, end in zip(cuts, cuts[1:]):
        peak, faces = (_scene_portraits(info, refs, panels, start, end) if panels else _portraits(info, refs))
        _reconcile(rows[start:end], seq[start:end], info, peak, faces,
                   prior if start == 0 else (), recent if not start and not _break(seq[0]) else set())
