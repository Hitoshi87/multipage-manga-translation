"""Recover source-grounded terminology from completed earlier groups."""
import re
import unicodedata

from .grouping import completed_before, reading_order
from .qa import term_matches

_CANDIDATE_TERM_RE = re.compile(
    r'[\u4e00-\u9fff]{2,6}の[\u4e00-\u9fff]{1,4}|[\u4e00-\u9fff]{3,8}|[ァ-ヶー]{4,14}'
)
_GENERIC_JP_TERMS = frozenset({
    '大丈夫', '一生懸命', '申し訳', '有難う', '本当', '一番', '一緒', '最初', '最後',
})


def causal_ledger(state, run, group, limit=24):
    from .service import same_source

    sources, positions = reading_order(state)
    current_text = unicodedata.normalize('NFKC', '\n'.join(t['jp'] for t in group['targets']))
    terms = {}
    for previous in completed_before(run, group, positions):
        stored = previous.get('causal_ledger')
        if not isinstance(stored, dict) or not isinstance(stored.get('terms'), list):
            continue
        snapshots = {t['id']: t for t in previous['targets']}
        rows = {r['id']: r for r in previous.get('results', [])}
        for term in stored['terms']:
            if not isinstance(term, dict):
                continue
            sid, jp, vi = (term.get(key) for key in ('source_id', 'jp', 'vi'))
            if not all(isinstance(value, str) and value.strip() for value in (sid, jp, vi)):
                continue
            key = unicodedata.normalize('NFKC', jp)
            if key not in current_text:
                continue
            snapshot, row, source = snapshots.get(sid), rows.get(sid), sources.get(sid)
            if not snapshot or not row or not same_source(snapshot, source) or not same_source(row, source):
                continue
            text = row.get('semantic_translation')
            if (set(row.get('flags', [])) & {'ocr_suspect', 'glossary_conflict'} or
                    not isinstance(text, str) or not term_matches(jp, vi, source['jp'], text)):
                continue
            # Keep the first surviving usage stable across chapters.
            terms.setdefault(key, {'jp': jp, 'vi': vi, 'source_id': sid, 'provenance': 'unverified_draft'})
    return list(terms.values())[:limit]


def repeating_jp_terms(state, run, group, *, existing=(), glossary='', min_count=1, limit=8):
    """Find JP proper-noun/dish/place phrases seen >= min_count times in earlier completed groups.

    Default min_count=1 catches the 2nd total occurrence (1 earlier + current group) before it
    diverges. Rows flagged ocr_suspect are still checked when validated visual_ocr agrees on the
    exact candidate phrase (e.g. a minor kana mismatch elsewhere in the bubble).
    """
    from .evidence import valid_visual_ocr
    from .service import same_source

    sources, positions = reading_order(state)
    current_text = unicodedata.normalize('NFKC', '\n'.join(t['jp'] for t in group['targets']))
    current_candidates = set(_CANDIDATE_TERM_RE.findall(current_text))
    if not current_candidates:
        return []
    skip = {unicodedata.normalize('NFKC', item) for item in existing if isinstance(item, str)}
    skip.update(_GENERIC_JP_TERMS)
    norm_glossary = unicodedata.normalize('NFKC', glossary or '')
    pages_by_id = {p.get('page_id'): p for p in state.get('pages', []) if isinstance(p, dict)}
    counts = {}
    first_seen = {}
    for previous in completed_before(run, group, positions):
        snapshots = {t['id']: t for t in previous['targets']}
        rows = {r['id']: r for r in previous.get('results', [])}
        for sid, snapshot in snapshots.items():
            row, source = rows.get(sid), sources.get(sid)
            if not row or not source or not same_source(snapshot, source) or not same_source(row, source):
                continue
            flags = set(row.get('flags', []))
            if 'glossary_conflict' in flags:
                continue
            agreed_visual = None
            if 'ocr_suspect' in flags:
                visual = valid_visual_ocr(source, page=pages_by_id.get(source.get('page_id')))
                main_text = visual.get('main_text') if isinstance(visual, dict) else None
                if not isinstance(main_text, str) or not main_text.strip():
                    continue
                agreed_visual = unicodedata.normalize('NFKC', main_text)
            vi = row.get('semantic_translation')
            if not isinstance(vi, str) or not vi.strip():
                continue
            jp_norm = unicodedata.normalize('NFKC', source['jp'])
            matched = set(_CANDIDATE_TERM_RE.findall(jp_norm)) & current_candidates
            pos = positions.get(sid, 0)
            for term in matched:
                if term in skip or (norm_glossary and term in norm_glossary):
                    continue
                if agreed_visual is not None and term not in agreed_visual:
                    continue
                counts[term] = counts.get(term, 0) + 1
                prev_first = first_seen.get(term)
                if prev_first is None or pos < prev_first[0]:
                    first_seen[term] = (pos, sid, vi.strip()[:160])
    ranked = sorted(
        (term for term, cnt in counts.items() if cnt >= min_count),
        key=lambda term: (-counts[term], first_seen[term][0], term),
    )
    return [
        {'jp': term, 'count': counts[term], 'first_source_id': first_seen[term][1],
         'first_vi': first_seen[term][2]}
        for term in ranked[:limit]
    ]
