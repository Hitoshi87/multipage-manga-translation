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
_VI_NAME = re.compile(
    r'\b(?i:anh|chị|cô|chú|bác|ông|bà|thầy|em|cậu|bạn|ngài)\s+'
    r'([A-ZÀ-Ỹ][a-zà-ỹ]{1,30}(?:\s+[A-ZÀ-Ỹ][a-zà-ỹ]{1,30})?)\b')
_PRONOUNS = {
    'tôi', 'tớ', 'em', 'cháu', 'con', 'mình', 'tao', 'ta',
    'anh', 'chị', 'cô', 'chú', 'bác', 'ông', 'bà', 'thầy', 'cậu', 'bạn', 'ngài', 'mày',
    'bố', 'mẹ', 'cha', 'ba', 'má', 'cụ', 'dì', 'dượng', 'thím', 'mợ',
    'huynh', 'đệ', 'tỷ', 'muội', 'ngươi', 'mi', 'chàng', 'nàng', 'sếp',
}
_SELF = _PRONOUNS
_OTHER = _PRONOUNS
_DIRECT_PAIR = re.compile(
    r'\b([^\W\d_]+)\s+(?:mời|hỏi|nhờ|đãi|cảm ơn|xin lỗi|giúp|chờ|gọi|gặp|bảo|nói với|đưa|tặng|kể cho|tin|nghe|khuyên)\s+([^\W\d_]+)\b')
_JP_STOPWORDS = frozenset({
    '今日', '昨日', '明日', '本当', '大丈夫', '自分', '人間', '仕事', '時間', '場所',
    '気持ち', '言葉', '理由', '問題', '必要', '意味', '名前', '世界', '今度', '最初',
    '最後', '一緒', '全然', '普通', '特別', '大変', '無理', '残念', '心配', '安心',
    '約束', '秘密', '先生', 'みんな', 'ところ', 'こちら', 'そちら', 'あちら', 'どちら',
    'やっぱり', 'やはり', 'そんな', 'こんな', 'あんな', 'どんな', 'ちょっと',
})


def evidence_stamp(segment, decision, roles):
    """Preserve normal OCR locators and bind derived evidence to the exact editor input."""
    return dict(decision=decision['id'] if decision else None,
                fingerprint=service.digest([segment['region_id'], decision,
                                            [segment.get(k) for k in roles]]), roles=roles)


def _corrections(row, scope, *, allow_unverified=False):
    decision, segment = row['approval'], row['segment']
    if not decision or not decision['changed'] or any(c in segment['jp'] for c in '「」『』“”'):
        return
    speaker = context._confirmed(segment, 'speaker', scope=scope, allow_unverified=allow_unverified)
    listener = context._confirmed(segment, 'addressee', scope=scope, allow_unverified=allow_unverified)
    if not listener or speaker == listener:
        return
    vi = decision['text']
    name = _NAMED.match(re.sub(r'\s+', '', segment['jp']))
    latin = _VI_NAME.findall(vi)
    if name and len(latin) == 1:
        yield 'alias', listener, name[1], latin[0], ['addressee']
    if not speaker:
        return
    lowered = vi.casefold()
    matched_pairs = set()
    for match in _DIRECT_PAIR.finditer(lowered):
        first, second = match.group(1), match.group(2)
        if first != second and first in _SELF and second in _OTHER:
            if not re.search(rf'\b{re.escape(second)} (?:ấy|ta|đó|trai|gái|tôi|mình|của|cậu|em)\b', lowered):
                matched_pairs.add((first, second))
    if len(matched_pairs) == 1:
        first, second = next(iter(matched_pairs))
        yield 'address', speaker, listener, first + ' → ' + second, ['speaker','addressee']


def _summary(rows, cue, scope, *, allow_unverified=False):
    """Extract complete utterances on separate pages sharing a topic. No generated claims."""
    if not cue:
        topics = defaultdict(set)
        for row in rows:
            for term in _TERM.findall(row['segment']['jp']):
                # A family name often appears first as part of a full name.
                for length in range(2, min(12, len(term)) + 1):
                    cand = term[:length]
                    if cand[-1] not in 'ノー' and cand not in _JP_STOPWORDS:
                        topics[cand].add(row['page'])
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
        return tuple(context._confirmed(row['segment'], k, scope=scope, allow_unverified=allow_unverified)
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


def _rows(project, binding, end, state, *, include_accepted=False, storage_root=None, allow_unverified=False):
    approvals = current_semantic_approvals(state)
    accepted_rows = {}
    if include_accepted and state.get('runs'):
        for group in state['runs'][-1].get('groups', []):
            for row in group.get('results', []):
                if row.get('status') == 'human_approved' and row.get('semantic_translation'):
                    accepted_rows[row['id']] = {
                        'id': 'accept-' + row['id'] + '-' + str(row.get('approved_at') or ''),
                        'text': row['semantic_translation'],
                        'before': row.get('draft_translation') or row.get('provider_translation') or '',
                        'changed': row['semantic_translation'] != (row.get('draft_translation') or ''),
                        'volume': str(end[0]),
                    }
    root = storage_root if storage_root is not None else project.parent
    project_rel = context._project_rel(project, root)
    active = context._evidence_revisions(root, binding, service.load, verified_only=not allow_unverified,
                                         allow_unverified=allow_unverified)
    by_id = {e['segment_id']: e for key, e in binding['sources'].items()
             if key in active and e['project'] == project_rel and 'learning' not in e}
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
            if approval is None and include_accepted:
                approval = accepted_rows.get(s['id'])
            yield dict(page=page['page_id'], entry=entry, segment=s, approval=approval)


def workbench(store, project, binding_path, binding, request, *, storage_root=None, allow_unverified=False):
    from .memory_workbench import _propose
    root = storage_root if storage_root is not None else project.parent
    scope = Scope(binding['series'], binding['edition'], binding['order_revision'])
    end = binding['pages'][request['page_id']]['position']
    cue = request.get('cue', '').strip()
    if cue and not 2 <= len(cue) <= 40:
        raise ValueError('Cụm từ tóm tắt cần 2–40 ký tự.')
    state = service.load(project)
    rows = list(_rows(project, binding, end, state, include_accepted=request.get('include_accepted', True),
                      storage_root=root, allow_unverified=allow_unverified))
    glossary = state['profiles'][-1]['values'].get('glossary', '') if state.get('profiles') else ''
    proposals = []
    entries = {}

    def add(kind, subject, obj, value, sources, roles):
        refs = []
        for r in sources:
            s = r['segment']
            decision = r['approval']
            entry = dict(r['entry'], learning=evidence_stamp(s, decision, roles))
            ref = context._source_entry(root, entry)[2]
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

    summary = _summary(rows, cue, scope, allow_unverified=allow_unverified)
    if summary:
        term, text, sources = summary
        add('chapter_summary', f'Chương {end[0]}.{end[1]}', term, text, sources, [])
    seen = set()
    for row in rows:
        for kind, subject, obj, value, roles in _corrections(row, scope, allow_unverified=allow_unverified):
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
    result = _propose(store, root, binding, dict(
        fact_id=selected['id'], kind=selected['kind'], subject=selected['subject'], object=selected['object'],
        value=selected['value'], valid_from=selected['valid_from'], source_ref=first['reference'],
        source_revision=first['revision'], supporting_sources=extra, editor=request['editor'], revision=revision),
        allow_unverified=allow_unverified)
    return dict(result, status='proposed')


_EXTRACT_SYSTEM = (
    'You extract strictly grounded, causal Series Memory proposals from one manga chapter up to the given page. '
    'Do NOT invent facts or spoil unseen events. Every proposed fact must cite 1-8 exact source_ref IDs from the input '
    '(chapter_summary requires >= 2 distinct pages). Allowed kinds: character, alias, title, role, term, glossary, '
    'relationship, address, event, scene, chapter_summary. '
    'For address, value MUST be "self → other" (directional: subject speaks to object). '
    'For relationship/address, both subject and object are required. '
    'Return JSON only: {"proposals":[{"kind":"...","subject":"...","object":"...","value":"...",'
    '"source_refs":["..."]}]}.'
)


def extract_chapter_memory(project, binding_path, page_id, *, include_accepted=True, cancel=None,
                           storage_root=None, allow_unverified=False):
    """Propose causal, evidence-pinned chapter memory facts via the project's LLM profile.

    Never auto-approves or writes to SQLite; returns reviewable proposals ready for editor approval.
    """
    from pathlib import Path
    from .series_memory import FACT_TYPES, STORY_KINDS
    from .transport_ids import extract_json_text

    project = Path(project).resolve()
    binding_file = Path(binding_path).resolve()
    if storage_root is not None:
        root = Path(storage_root).resolve()
    elif project.is_relative_to(binding_file.parent):
        root = binding_file.parent
    else:
        root = project.parent
    binding = context._binding(binding_file)[0]
    scope = Scope(binding['series'], binding['edition'], binding['order_revision'])
    if page_id not in binding['pages']:
        raise ValueError('Trang chưa được đăng ký trong binding.')
    end = binding['pages'][page_id]['position']
    state = service.load(project)
    if not state.get('profiles'):
        raise ValueError('Cần cấu hình profile API trước khi trích xuất memory.')
    profile = state['profiles'][-1]['values']
    rows = list(_rows(project, binding, end, state, include_accepted=include_accepted,
                      storage_root=root, allow_unverified=allow_unverified))
    if not rows:
        return {'proposals': [], 'verified': 0}
    lines = []
    by_ref = {}
    for r in rows:
        ref = context._source_entry(root, r['entry'])[2]
        by_ref[ref] = r
        seg = r['segment']
        item = {'source_ref': ref, 'page': r['page'], 'jp': seg['jp']}
        if r['approval'] and r['approval'].get('text'):
            item['vi'] = r['approval']['text']
        sp = context._confirmed(seg, 'speaker', scope=scope, allow_unverified=allow_unverified)
        ad = context._confirmed(seg, 'addressee', scope=scope, allow_unverified=allow_unverified)
        if sp:
            item['speaker'] = sp
        if ad:
            item['addressee'] = ad
        lines.append(item)
    limit = int(profile.get('max_input_chars', 24000))
    while len(lines) > 1 and len(_EXTRACT_SYSTEM) + len(json.dumps({'lines': lines}, ensure_ascii=False)) > limit:
        lines.pop(0)
    if cancel and Path(cancel).exists():
        raise ValueError('Đã hủy')
    raw, meta = service.call_provider(
        {**profile, 'json_mode': True, 'temperature': 0, 'thinking': 'disabled', '_reject_redirect': True},
        _EXTRACT_SYSTEM,
        {'series': scope.series, 'chapter': end[:2], 'lines': lines},
    )
    obj = json.loads(extract_json_text(raw))
    raw_items = obj.get('proposals') if isinstance(obj, dict) else None
    if not isinstance(raw_items, list):
        raise ValueError('API trích xuất memory trả sai định dạng proposals.')
    proposals = []
    for item in raw_items[:32]:
        if not isinstance(item, dict):
            continue
        kind = item.get('kind')
        subject = str(item.get('subject') or '').strip()
        obj_val = str(item.get('object') or '').strip()
        value = str(item.get('value') or '').strip()
        refs = [r for r in dict.fromkeys(item.get('source_refs') or []) if isinstance(r, str) and r in by_ref]
        if kind not in FACT_TYPES or not subject or not value or not 1 <= len(refs) <= 8:
            continue
        if kind in ('address', 'relationship') and not obj_val:
            continue
        cited = [by_ref[r] for r in refs]
        if kind == 'chapter_summary' and len({tuple(c['entry']['position']) for c in cited}) < 2:
            continue
        valid_from = max(c['entry']['position'] for c in cited)
        key = service.digest([vars(scope), kind, subject, obj_val, value, sorted(refs)])
        proposals.append({
            'id': 'llm-' + key,
            'kind': kind,
            'subject': subject[:200],
            'object': obj_val[:200],
            'value': value[:1000],
            'valid_from': valid_from,
            'source_ref': refs[0],
            'source_revision': cited[0]['segment']['source_revision'],
            'supporting_sources': [{'reference': r, 'revision': by_ref[r]['segment']['source_revision']} for r in refs[1:]] if kind in STORY_KINDS else [],
            'origin': 'llm_extract',
        })
    return {'proposals': proposals, 'verified': len(rows), 'lines_sent': len(lines), 'metadata': meta}
