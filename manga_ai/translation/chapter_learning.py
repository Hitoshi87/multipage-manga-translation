"""Editor-only chapter extracts and proposals from explicit semantic corrections."""
from collections import defaultdict
import json
import re

from ..feedback_importer import current_semantic_approvals
from ..io import write_json
from . import series_context as context, service
from .series_memory import Scope

_TERM = re.compile(r'[一-龯々]+(?:ノ[一-龯々]+)*|[ァ-ヶー]{3,16}')
_NAMED = re.compile(r'^(?:すいません|すみません|おい|あの|ねえ|いいか)?([一-龯々]{2,5}|[ァ-ヶー]{2,12})(?:さん|くん|君|ちゃん|様|先生)(?!が|の|を|に|と|から|も|へ)')
_VI_NAME = re.compile(r'\b(?i:anh|chị|cô|chú|bác|ông|bà|thầy|em|cậu|bạn|ngài)\s+([A-Z][a-z]{1,30})\b')
_SELF = {'tôi', 'tớ', 'em', 'cháu', 'con', 'mình', 'tao'}
_OTHER = {'anh', 'chị', 'cô', 'chú', 'bác', 'ông', 'bà', 'thầy', 'cậu', 'bạn', 'ngài', 'mày'}


def evidence_stamp(segment, decision, roles):
    """Preserve normal OCR locators and bind derived evidence to the exact editor input."""
    return dict(decision=decision['id'] if decision else None,
                fingerprint=service.digest([segment['region_id'], decision,
                                            [segment.get(k) for k in roles]]), roles=roles)


def _corrections(row, scope):
    decision, segment = row['approval'], row['segment']
    if not decision or not decision['changed'] or any(c in segment['jp'] for c in '「」『』“”'):
        return
    speaker = context._confirmed(segment, 'speaker', scope=scope)
    listener = context._confirmed(segment, 'addressee', scope=scope)
    if not listener or speaker == listener:
        return
    vi = decision['text']
    name = _NAMED.match(re.sub(r'\s+', '', segment['jp']))
    latin = _VI_NAME.findall(vi)
    if name and len(latin) == 1:
        yield 'alias', listener, name[1], latin[0], ['addressee']
    if not speaker:
        return
    words = set(re.findall(r'[^\W\d_]+', vi.casefold()))
    own, other = words & _SELF, words & _OTHER
    if len(own) == len(other) == 1:
        first, second = next(iter(own)), next(iter(other))
        # Require a direct construction. Kinship and third-person mentions are not addresses.
        if (re.search(rf'\b{first} (?:mời|hỏi|nhờ|đãi|cảm ơn|xin lỗi|giúp|chờ|gọi|gặp) {second}\b', vi.casefold())
                and not re.search(rf'\b{second} (?:ấy|ta|đó|trai|gái|tôi|mình|của|cậu|em)\b', vi.casefold())):
            yield 'address', speaker, listener, first + ' → ' + second, ['speaker','addressee']


def _summary(rows, cue, scope):
    """Extract complete utterances on separate pages sharing a topic. No generated claims."""
    if not cue:
        topics = defaultdict(set)
        for row in rows:
            for term in _TERM.findall(row['segment']['jp']):
                # A family name often appears first as part of a full name.
                for length in range(2, min(12, len(term)) + 1):
                    if not term[length-1] in 'ノー':
                        topics[term[:length]].add(row['page'])
        cue = max(topics, key=lambda term: (len(topics[term]), len(term)), default='')
    if len(cue) < 2:
        return
    per_page = {}
    for row in rows:
        jp = row['segment']['jp']
        if cue not in jp:
            continue
        text = row['approval']['text'] if row['approval'] else jp
        text = ' '.join(text.split())
        if not 5 <= len(text) <= 180 or text in [v[0] for v in per_page.values()]:
            continue
        score = (bool(row['approval']), min(len(text), 90))
        if row['page'] not in per_page or score > per_page[row['page']][1]:
            per_page[row['page']] = (text, score, row)
    items = list(per_page.values())
    if len(items) < 2:
        return
    if len(items) > 4:
        items = [items[0], *items[-3:]]
    # A greeting alone conveys little. Include the next verified reply or continuation
    # only if direction is known and it stays inside the same exchange.
    turns = {(r['page'], r['segment']['order']): r for r in rows}
    def direction(row):
        return tuple(context._confirmed(row['segment'], k, scope=scope)
                     for k in ('speaker', 'addressee'))
    lines, sources = [], []
    remaining = 900 - sum(len(x[0]) + 5 for x in items)
    for text, _, row in items:
        lines.append('“' + text + '”')
        sources.append(row)
        following = turns.get((row['page'], row['segment']['order'] + 1))
        if not following or not following['approval'] or not all(direction(row)):
            continue
        if direction(following) not in (direction(row), direction(row)[::-1]):
            continue
        detail = ' '.join(following['approval']['text'].split())
        if 15 <= len(detail) <= 180 and detail not in text and len(detail) + 5 <= remaining:
            remaining -= len(detail) + 5
            lines.append('“' + detail + '”')
            sources.append(following)
    return cue, ' / '.join(lines), sources


def _rows(project, binding, end, state):
    approvals = current_semantic_approvals(state)
    active = context._evidence_revisions(project.parent, binding, service.load, verified_only=True)
    by_id = {e['segment_id']: e for key, e in binding['sources'].items()
             if key in active and e['project'] == project.name and 'learning' not in e}
    for page in sorted(state['pages'], key=lambda p: p['ordinal']):
        location = binding['pages'].get(page['page_id'])
        if (not location or location['position'][:2] != end[:2] or location['position'] > end
                or location['ordinal'] != page['ordinal']):
            continue
        for s in page['segments']:
            entry = by_id.get(s['id'])
            if (not entry or entry['position'] != location['position'] or entry['page_id'] != page['page_id']
                    or location['revisions'].get(s['id']) != s['source_revision']):
                continue
            approval = approvals.get(s['id'])
            if approval and str(approval['volume']) != str(end[0]):
                approval = None
            yield dict(page=page['page_id'], entry=entry, segment=s, approval=approval)


def workbench(store, project, binding_path, binding, request):
    from .memory_workbench import _propose
    scope = Scope(binding['series'], binding['edition'], binding['order_revision'])
    end = binding['pages'][request['page_id']]['position']
    cue = request.get('cue', '').strip()
    if cue and not 2 <= len(cue) <= 40:
        raise ValueError('Cụm từ tóm tắt cần 2–40 ký tự.')
    state = service.load(project)
    rows = list(_rows(project, binding, end, state))
    glossary = state['profiles'][-1]['values'].get('glossary', '') if state.get('profiles') else ''
    proposals = []
    entries = {}

    def add(kind, subject, obj, value, sources, roles):
        refs = []
        for r in sources:
            s = r['segment']
            decision = r['approval']
            entry = dict(r['entry'], learning=evidence_stamp(s, decision, roles))
            ref = context._source_entry(project.parent, entry)[2]
            entries[ref] = entry
            refs.append(dict(reference=ref, revision=s['source_revision'], page=r['page'],
                             region=s['region_id'], jp=s['jp'], decision=decision['id'] if decision else None,
                             before=decision['before'] if decision else None, vi=decision['text'] if decision else None))
        key = service.digest([vars(scope), kind, subject, obj, value,
                              [(r['reference'], r['revision']) for r in refs]])
        proposals.append(dict(id='learn-'+key, kind=kind, subject=subject, object=obj, value=value,
                              sources=refs, valid_from=sources[-1]['entry']['position']))
        if kind == 'alias':
            proposals[-1]['glossary_lines'] = [line[:300] for line in glossary.splitlines() if obj in line][:3]

    summary = _summary(rows, cue, scope)
    if summary:
        term, text, sources = summary
        add('chapter_summary', f'Chương {end[0]}.{end[1]}', term, text, sources, ['speaker','addressee'])
    seen = set()
    for row in rows:
        for kind, subject, obj, value, roles in _corrections(row, scope):
            key = kind, subject, obj, value
            if key in seen:
                continue
            seen.add(key)
            add(kind, subject, obj, value, [row], roles)

    with store.transaction():
        revision = store.revision
        for proposal in proposals:
            existing = store.db.execute('SELECT status FROM facts WHERE id=?', (proposal['id'],)).fetchone()
            proposal['status'] = existing['status'] if existing else 'new'
    if request['action'] == 'learning_preview':
        return dict(revision=revision, proposals=proposals, verified=len(rows),
                    semantic=sum(bool(r['approval']) for r in rows))
    selected = next((p for p in proposals if p['id'] == request['proposal_id']), None)
    if not selected:
        raise ValueError('Nguồn, vai hoặc phản hồi đã thay đổi, hãy xem lại đề xuất.')
    if selected['status'] != 'new':
        return dict(revision=revision, fact_id=selected['id'], status=selected['status'])
    if request['revision'] != revision or not request['editor'].strip():
        raise ValueError('Cần người duyệt và revision hiện tại.')
    first, *extra = selected['sources']
    for ref in selected['sources']:
        binding['sources'][ref['reference']] = entries[ref['reference']]
    if len(json.dumps(binding, ensure_ascii=False, indent=2).encode()) >= context.BINDING_LIMIT:
        raise ValueError('Binding quá lớn, cần tách project theo chương.')
    # Persist locators first. An interrupted retry can reuse them, never a fact without proof.
    write_json(binding_path, binding)
    result = _propose(store, project.parent, binding, dict(
        fact_id=selected['id'], kind=selected['kind'], subject=selected['subject'], object=selected['object'],
        value=selected['value'], valid_from=selected['valid_from'], source_ref=first['reference'],
        source_revision=first['revision'], supporting_sources=extra, editor=request['editor'], revision=revision))
    return dict(result, status='proposed')
