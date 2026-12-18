"""Bounded dialogue continuity and deterministic lettering cleanup."""
import re
import unicodedata

HONORIFIC = re.compile(r'(?<=[^\W\d_])\s*[-\u2010-\u2015\u2212\uff0d]\s*'
                       r'(?:senpai|sensei|sama|chan|dono|san|kun)(?!\w)', re.I)
PROTECTED = re.compile(r'\{\{[^{}]+\}\}|\{[A-Za-z_][A-Za-z0-9_]*\}|%\([^)]+\)[a-zA-Z]|%[0-9]*\$?[sdif]|<[^<>]+>')
ADDRESS = re.compile(r'\b(?:tôi|tớ|tao|mày|mình|bạn|anh|chị|em|cậu|ông|bà|thầy|cô|chú|bác|con|cháu)\b', re.I)


_KINSHIP_STEMS = frozenset({
    'onii', 'onee', 'obaa', 'ojii', 'okaa', 'otoo', 'otou', 'oyaji',
    'okyaku', 'oka', 'oji', 'oba', 'nii', 'nee', 'baa', 'jii', 'kaa', 'tou', 'an',
})
_STEM_BEFORE = re.compile(r'([^\W\d_]+)$')


def strip_honorifics(text):
    """Dashes only; do not remove Vietnamese words, kinship stems, or edit placeholders."""
    spans = [m.span() for m in PROTECTED.finditer(text)]
    removed = 0
    def replace(match):
        nonlocal removed
        if any(match.start() < end and match.end() > start for start, end in spans):
            return match.group()
        stem = _STEM_BEFORE.search(text[:match.start()])
        if stem and stem.group(1).casefold() in _KINSHIP_STEMS:
            return match.group()
        removed += 1
        return ''
    return HONORIFIC.sub(replace, text), removed


LATIN_NAME = re.compile(r"[^\W\d_]+(?:[ ’'-][^\W\d_]+)*")


def is_latin_name(value):
    return (isinstance(value, str) and bool(LATIN_NAME.fullmatch(value))
            and all(c in " ’'-" or unicodedata.name(c, '').startswith('LATIN ') for c in value))


def forbidden_matches(text, terms):
    """Match complete terms outside placeholders and markup."""
    if not terms:
        return []
    pattern = r'(?<!\w)(?:' + '|'.join(map(re.escape, sorted(terms, key=len, reverse=True))) + r')(?!\w)'
    protected = [match.span() for match in PROTECTED.finditer(text)]
    return [match for match in re.finditer(pattern, text)
            if not any(start < match.end() and match.start() < end for start, end in protected)]


def glossary_replacements(glossary, forbidden_terms):
    """Read unambiguous alias → name lines from a series glossary."""
    replacements = {}
    for line in glossary.splitlines():
        aliases, separator, canonical = line.strip().removeprefix('- ').replace('->', '→').partition('→')
        canonical = canonical.strip()
        if not separator or not is_latin_name(canonical) or canonical in forbidden_terms:
            continue
        # Multiword names are written as names. Leave free-form glossary notes advisory.
        words = canonical.split()
        if len(words) > 1 and not all(word[0].isupper() for word in words):
            continue
        for alias in map(str.strip, aliases.split('/')):
            if alias in forbidden_terms:
                replacements.setdefault(alias, set()).add(canonical)
    return {alias: next(iter(names)) for alias, names in replacements.items() if len(names) == 1}


def replace_glossary_aliases(text, replacements):
    parts = []
    end = 0
    changes = []
    for match in forbidden_matches(text, replacements):
        original = match.group()
        canonical = replacements[original]
        parts.extend((text[end:match.start()], canonical))
        end = match.end()
        changes.append({'kind': 'glossary_replaced', 'from': original, 'to': canonical})
    parts.append(text[end:])
    return ''.join(parts), changes


def chef_conflict(jp, vi):
    return ('味沢' in jp and '新宿' not in jp
            and bool(re.search(r'(?i)\b(?:Shinjuku|Ajizawa)\b', vi)))


def chef_name(jp, vi):
    """Leave place names, placeholders and ambiguous lines for review."""
    if not chef_conflict(jp, vi):
        return vi, []
    names = re.findall(r'(?i)\b(?:Shinjuku|Ajizawa|Ajisawa)\b', vi)
    if len(names) != jp.count('味沢') or len({name.casefold() for name in names}) != 1:
        return vi, []
    text, changes = replace_glossary_aliases(vi, {name: 'Ajisawa' for name in names})
    return (text, changes) if len(changes) == len(names) else (vi, [])


def prior_translations(run, group):
    """Earlier completed snapshots only; unverified dialogue is not canon."""
    prior = {}
    for previous in run.get('groups', []):
        if previous['id'] == group['id']:
            break
        if previous.get('status') != 'completed':
            continue
        targets = {t['id']: t for t in previous.get('targets', [])}
        for row in previous.get('results', []):
            target = targets.get(row['id'])
            if target and isinstance(row.get('semantic_translation'), str) and row['semantic_translation'].strip():
                prior[row['id']] = (target, row)
    result = []
    for context in group.get('context', []):
        if context['id'] not in prior:
            continue
        target, row = prior[context['id']]
        if any(row.get(k) != context.get(k) or target.get(k) != context.get(k)
               for k in ('source_revision', 'segment_version')):
            continue
        result.append({'id':context['id'], 'page_id':context.get('page_id'), 'jp':context['jp'],
                       'vi':row['semantic_translation'], 'status':row.get('status', 'needs_review'),
                       'provenance':'human_approved' if row.get('status')=='human_approved' else 'unverified_draft',
                       'flags':row.get('flags', []), 'source_revision':row.get('source_revision'), 'segment_version':row.get('segment_version'), 'speaker':{'status':'unknown'}, 'addressee':{'status':'unknown'}})
    return result


def scene_translations(items, decisions):
    """Join to context_only by ID. Keep revision guards and human/draft provenance."""
    ranks = {d['id']: d['rank'] for d in decisions}
    result = []
    for item in items:
        if not ranks.get(item['id']):
            continue
        if item['status'] != 'human_approved' and set(item['flags']) & {
                'ocr_suspect', 'speaker_unclear', 'ambiguous_reference', 'glossary_conflict', 'no_dialogue'}:
            continue
        result.append({k: v for k, v in item.items() if k not in ('jp', 'page_id', 'speaker', 'addressee')})
    return sorted(result, key=lambda t: ranks[t['id']])


def adds_address_terms(old, new):
    return bool({m.group().casefold() for m in ADDRESS.finditer(new)} -
                {m.group().casefold() for m in ADDRESS.finditer(old)})
