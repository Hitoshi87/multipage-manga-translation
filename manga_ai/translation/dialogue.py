"""Bounded dialogue continuity and deterministic lettering cleanup."""
import re
import unicodedata

HONORIFIC = re.compile(r'(?<=[^\W\d_])\s*[-\u2010-\u2015\u2212\uff0d]\s*'
                       r'(?:senpai|sensei|sama|chan|dono|san|kun)(?!\w)', re.I)
PROTECTED = re.compile(r'\{\{[^{}]+\}\}|\{[A-Za-z_][A-Za-z0-9_]*\}|%\([^)]+\)[a-zA-Z]|%[0-9]*\$?[sdif]|<[^<>]+>')
ADDRESS = re.compile(r'\b(?:tôi|tớ|tao|mày|mình|bạn|anh|chị|em|cậu|ông|bà|thầy|cô|chú|bác|con|cháu)\b', re.I)


def strip_honorifics(text):
    """Dashes only; do not remove Vietnamese words or edit placeholders."""
    spans = [m.span() for m in PROTECTED.finditer(text)]
    removed = 0
    def replace(match):
        nonlocal removed
        if any(match.start() < end and match.end() > start for start, end in spans):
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


def adds_address_terms(old, new):
    return bool({m.group().casefold() for m in ADDRESS.finditer(new)} -
                {m.group().casefold() for m in ADDRESS.finditer(old)})
