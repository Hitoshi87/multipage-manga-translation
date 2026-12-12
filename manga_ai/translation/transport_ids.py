"""Request-local IDs for text-only translation. Never reconcile by row position."""
import json
import re
from copy import deepcopy


def _aliases(ids):
    return {key: f'T{i:03}' for i, key in enumerate(ids, 1)}


def fact_chars(section, compact_ids=None):
    """Measure the section as sent, keeping original IDs in the local audit."""
    if compact_ids is not None:
        aliases = _aliases(compact_ids)
        section = {**section, 'facts': [
            {**fact, 'target_ids': [aliases[key] for key in fact['target_ids']]}
            for fact in section['facts']
        ]}
    return len(json.dumps(section, ensure_ascii=False))


def compact(payload):
    original = [s['id'] for s in payload['segments']]
    if not original or len(set(original)) != len(original) or payload['task']['target_ids'] != original:
        raise ValueError('Invalid translation targets')
    if payload.get('output_ids', original) != original:
        raise ValueError('Invalid output IDs')
    aliases = _aliases(original)
    reserved = {s['id'] for s in payload.get('context_only', [])}
    if reserved.intersection(original) or set(aliases.values()).intersection(reserved.union(original)):
        raise ValueError('Ambiguous translation IDs')
    result = deepcopy(payload)
    result['task']['target_ids'] = list(aliases.values())
    if 'output_ids' in result:
        result['output_ids'] = list(aliases.values())
    for key in ('segments', 'draft_translations', 'meaning_checks'):
        for row in result.get(key, []):
            row['id'] = aliases[row['id']]
    for section in ('series_memory', 'story_rag'):
        for row in result.get(section, {}).get('facts', []):
            row['target_ids'] = [aliases[key] for key in row['target_ids']]
    for key, fields in [('quote_links', ('source_id', 'quote_id')),
                        ('adjacent_question_replies', ('question_id', 'reply_id'))]:
        for link in result.get(key, []):
            for field in fields:
                link[field] = aliases.get(link[field], link[field])
    return result, {short: key for key, short in aliases.items()}


def restore(raw, mapping):
    if not isinstance(raw, str):
        raise ValueError('Empty translation response')
    obj = json.loads(re.sub(r'^\x60\x60\x60(?:json)?\s*|\s*\x60\x60\x60$', '', raw.strip()))
    rows = obj.get('translations') if isinstance(obj, dict) else None
    if (not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows)
            or [row.get('id') for row in rows] != list(mapping)):
        raise ValueError('Target IDs missing, duplicated, unexpected or out of order')
    for row in rows:
        row['id'] = mapping[row['id']]
    return json.dumps(obj, ensure_ascii=False)
