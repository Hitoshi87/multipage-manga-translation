"""Deterministic checks. Passing these checks does not establish translation quality."""
import json
import re
import unicodedata
from collections import Counter

from .dialogue import forbidden_matches, strip_honorifics

PLACEHOLDER = re.compile(r'\{\{[^{}]+\}\}|\{[A-Za-z_][A-Za-z0-9_]*\}|%\([^)]+\)[a-zA-Z]|%[0-9]*\$?[sdif]|<[^<>]+>')
JAPANESE = re.compile(r'[\u3040-\u30ff\u31f0-\u31ff\u3400-\u4dbf\u4e00-\u9fff\uff66-\uff9f]')
MAX_LENGTH_RATIO = 4.0
# Symbols that scanlation lettering does not use or that comic fonts cannot draw.
ODD_SYMBOLS = re.compile(
    r'[*_`#|<>\\\[\]{}\u2661\u2665\u266a\u266b\u2605\u2606\u2192\u2740\u2764\u300c\u300d\u300e\u300f\uff01-\uff5e]'
    r'|[\U0001F300-\U0001FAFF\u2600-\u27BF]|\.{4,}|\u2026\.+|[^\W\d_]/[^\W\d_]|\((?:TN|Note|lit\.)[^)]*\)', re.I)
DASH_IN_TEXT = re.compile(r'[\u2014\u2013]|\s-\s|--')
DASH_IN_SOURCE = re.compile(r'[\u2015\u2500\u2014\u2013\uff0d-]')
WORD = re.compile(r"[^\W\d_]+(?:[’'-][^\W\d_]+)*")
SENTENCE_END = re.compile(r'[.!?…\n]+')
AI_APPOSITIVE = re.compile(
    r'^\s*[A-Z][a-z]+(?:[ -][A-Z][a-z]+)*,\s+(?i:người|kẻ|một|nguyên là|tức)\b'
    r'|,\s*(?i:(?:người|kẻ)\s+\w+|(?:thứ|cái|nơi|điều)\s+(?:mà|vừa|được)\b'
    r'|(?:nguyên là|tức cha của|tức mẹ của)\b)', re.MULTILINE)
FINAL_PARTICLE = re.compile(r'\b(đấy|nhỉ)[\s.!?…’”"»)\]]*$', re.IGNORECASE)
FLAGS = frozenset(('ocr_suspect', 'speaker_unclear', 'ambiguous_reference', 'glossary_conflict', 'needs_review', 'no_dialogue'))

TAKE_IN = re.compile(r'引き?取|引きと[らりるれろっ]')
EXPLICIT_ADOPTION = re.compile(r'養[子女]|ようし縁組|縁組|養親')
ADOPTION_ADDED = re.compile(
    r'\b(?:con\s+nuôi|nhận\s+(?:[^,.!?…\n]{1,50}?\s+)?làm\s+con)\b', re.IGNORECASE)
ENTRUSTED_CARE = re.compile(r'預か|あずか')
ADOPTION_WORDING = re.compile(r'\bnhận\s+nuôi\b', re.IGNORECASE)
SEMANTIC_REVIEW_CHECKS = {
    'meaning_temporary_care': (
        'The Japanese describes temporary care until a relative can take the child in. '
        'Translate 預かる as temporarily looking after the child and 引き取る as the relative taking the child in. '
        'Keep the time limit and the unfinished ending if present. Avoid the ambiguous Vietnamese phrase '
        '“nhận nuôi” here. Do not imply adoption.'),
    'meaning_adoption_added': (
        'Verify whether the Japanese explicitly asserts adoption. '
        'If it only says taking the child in or bringing the child home, remove the added adoption claim.'),
}


def adds_adoption(source, translation):
    """Flag an explicit family-status claim introduced when rendering 引き取る."""
    source = unicodedata.normalize('NFKC', source)
    return bool(TAKE_IN.search(source) and not EXPLICIT_ADOPTION.search(source)
                and ADOPTION_ADDED.search(unicodedata.normalize('NFC', translation)))


def semantic_warning(source, translation):
    """Distinguish an ambiguous placement translation from an explicit adoption claim."""
    source = unicodedata.normalize('NFKC', source)
    translation = unicodedata.normalize('NFC', translation)
    if not TAKE_IN.search(source) or EXPLICIT_ADOPTION.search(source):
        return None
    explicit = ADOPTION_ADDED.search(translation)
    if ENTRUSTED_CARE.search(source) and 'まで' in source:
        if ADOPTION_WORDING.search(translation) or explicit:
            return 'meaning_temporary_care'
    if explicit:
        return 'meaning_adoption_added'
    return None


def term_matches(jp, vi, source, translation):
    source = unicodedata.normalize('NFKC', source)
    translation = unicodedata.normalize('NFC', translation).casefold()
    phrase = re.escape(unicodedata.normalize('NFC', vi).casefold())
    return unicodedata.normalize('NFKC', jp) in source and bool(re.search(r'(?<!\w)' + phrase + r'(?!\w)', translation))


def ledger_terms(notes, targets, rows):
    if not isinstance(notes, dict) or not isinstance(notes.get('terms'), list):
        return []
    terms = {}
    for entry in notes['terms'][:12]:
        if not isinstance(entry, dict) or set(entry) != {'jp', 'vi'}:
            continue
        jp, vi = entry['jp'], entry['vi']
        if not all(isinstance(value, str) and 1 <= len(value.strip()) <= 64 and
                   all(c.isalnum() or unicodedata.category(c).startswith('M') or c in " ・-’'" for c in value)
                   for value in (jp, vi)):
            continue
        jp, vi = jp.strip(), vi.strip()
        if not JAPANESE.search(jp) or JAPANESE.search(vi):
            continue
        for target, row in zip(targets, rows):
            if set(row['flags']) & {'ocr_suspect', 'glossary_conflict'}:
                continue
            if term_matches(jp, vi, target['jp'], row['vi']):
                terms.setdefault(unicodedata.normalize('NFKC', jp),
                                 {'jp': jp, 'vi': vi, 'source_id': target['id'], 'provenance': 'unverified_draft'})
                break
    return list(terms.values())


def validate_response(raw, targets, *, notes=None, check_honorifics=True):
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError('Empty translation response')
    cleaned = re.sub(r'^```(?:json)?\s*|\s*```$', '', raw.strip())
    try:
        obj = json.loads(cleaned)
    except (ValueError, TypeError) as exc:
        raise ValueError('Invalid translation JSON') from exc
    if not isinstance(obj, dict) or set(obj) - {'translations', 'ledger_notes'} or not isinstance(obj.get('translations'), list):
        raise ValueError('Invalid translation schema')
    expected = [s['id'] for s in targets]
    if len(expected) != len(set(expected)):
        raise ValueError('Duplicate target IDs')
    rows = obj['translations']
    for r in rows:
        if not isinstance(r, dict):
            continue
        for extra in list(set(r) - {'id', 'vi', 'flags', 'source_evidence'}):
            r.pop(extra, None)
        if 'source_evidence' in r and r['source_evidence'] is None:
            r.pop('source_evidence', None)
        if 'flags' not in r or r['flags'] is None:
            r['flags'] = []
        elif isinstance(r['flags'], list):
            norm_flags = []
            for f in r['flags']:
                if f is None or (isinstance(f, str) and f.strip().lower() in ('', 'none', 'ok', 'clean')):
                    continue
                if isinstance(f, str):
                    mapped = f if f in FLAGS else 'needs_review'
                    if mapped not in norm_flags:
                        norm_flags.append(mapped)
                else:
                    norm_flags.append(f)
            r['flags'] = norm_flags
    if any(not isinstance(r, dict) or not {'id', 'vi', 'flags'}.issubset(r) or set(r)-{'id','vi','flags','source_evidence'} or not isinstance(r['id'], str)
           or not isinstance(r['vi'], str) or not isinstance(r['flags'], list)
           or (r['vi'] == '') != ('no_dialogue' in r['flags'])
           or (r['vi'] != '' and not r['vi'].strip())
           or any(not isinstance(f, str) or f not in FLAGS for f in r['flags']) for r in rows):
        raise ValueError('Invalid translation entry')
    if [r['id'] for r in rows] != expected:
        raise ValueError('Target IDs missing, duplicated, unexpected or out of order')
    for target, row in zip(targets, rows):
        if Counter(PLACEHOLDER.findall(target['jp'])) != Counter(PLACEHOLDER.findall(row['vi'])):
            raise ValueError('Placeholder or markup mismatch: ' + target['id'])
        if 'source_evidence' in row:
            evidence=row['source_evidence']
            valid=isinstance(evidence,dict) and 'main_text' in evidence and not (set(evidence)-{'main_text','furigana'})
            if valid:
                readings=evidence.get('furigana',[]);main=evidence['main_text']
                valid=isinstance(main,str) and bool(main.strip()) and len(main)<=4000 and isinstance(readings,list) and len(readings)<=32
                if valid:
                    for item in readings:
                        if not isinstance(item,dict) or set(item)!={'base','reading'} or not isinstance(item['base'],str) or not item['base'].strip() or item['base'] not in main or len(item['base'])>80 or not isinstance(item['reading'],str) or not item['reading'].strip() or len(item['reading'])>80:
                            valid=False;break
            if valid:evidence['furigana']=readings
            else:
                # The optional vision observation can fail independently of a
                # structurally valid translation. Keep the draft, flag review.
                row.pop('source_evidence');row['_source_evidence_error']='invalid_visual_evidence'
                for flag in ('ocr_suspect','needs_review'):
                    if flag not in row['flags']:row['flags'].append(flag)
    for target, row in zip(targets, rows):
        warnings = qa_warnings(target['jp'], row['vi'], check_honorifics=check_honorifics)
        if warnings:
            row['_qa_warnings'] = warnings
            if 'japanese_left' in warnings and 'needs_review' not in row['flags']:
                row['flags'].append('needs_review')
    if notes is not None:
        notes.extend(ledger_terms(obj.get('ledger_notes'), targets, rows))
    return rows


def _choppy_commas(text):
    for sentence in SENTENCE_END.split(text):
        clauses = sentence.split(',')
        if len(clauses) >= 4 and 0 < len(WORD.findall(sentence)) < 12:
            return True
        inner = [bool(WORD.fullmatch(clause.strip())) for clause in clauses[1:-1]]
        if any(first and second for first, second in zip(inner, inner[1:])):
            return True
    return False


def qa_warnings(source, text, *, forbidden_terms=(), previous_text='', speaker=None, previous_speaker=None,
                check_honorifics=True):
    """Deterministic hints for review; they do not judge translation quality."""
    result = []
    meaning = semantic_warning(source, text)
    if meaning:
        result.append(meaning)
    if JAPANESE.search(text):
        result.append('japanese_left')
    # Very short interjections inflate the ratio, so require some source text.
    if DASH_IN_TEXT.search(text) and not DASH_IN_SOURCE.search(source):
        result.append('dash_added')
    # Source-supported decorative marks are meaningful; only warn about them
    # when introduced without a matching source mark.
    if any(not (all(ch in '♡♥♪♫★☆' for ch in m.group()) and all(ch in source for ch in m.group()))
           for m in ODD_SYMBOLS.finditer(text)):
        result.append('odd_symbols')
    stripped = text.strip()
    # A line that is only dots is a deliberate silent reaction, not a style problem.
    if re.search(r'[^\W_]', stripped):
        if stripped[:1] in ('\u2026', '.') and re.match(r'^(\u2026|\.{2,})', stripped):
            result.append('leading_ellipsis')
        if len(re.findall(r'\u2026|\.{3}', text)) > 1:
            result.append('ellipsis_heavy')
    if check_honorifics and strip_honorifics(text)[1]:
        result.append('honorific_left')
    if _choppy_commas(text):
        result.append('choppy_commas')
    if AI_APPOSITIVE.search(text):
        result.append('ai_appositive')
    if forbidden_matches(text, forbidden_terms):
        result.append('glossary_leftover')
    if speaker and speaker == previous_speaker:
        current_particle, previous_particle = FINAL_PARTICLE.search(text), FINAL_PARTICLE.search(previous_text)
        if current_particle and previous_particle and current_particle[1].lower() == previous_particle[1].lower():
            result.append('repeated_particle')
    if len(source.strip()) >= 3 and len(text.strip()) / len(source.strip()) > MAX_LENGTH_RATIO:
        result.append('long_for_bubble')
    return result
