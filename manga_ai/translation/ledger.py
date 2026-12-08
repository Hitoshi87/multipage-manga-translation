"""Recover source-grounded terminology from completed earlier groups."""
import unicodedata

from .grouping import completed_before, reading_order
from .qa import term_matches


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
