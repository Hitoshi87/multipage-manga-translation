"""Deterministic checks. Passing these checks does not establish translation quality."""
import json
import re
import unicodedata
from collections import Counter

from .dialogue import forbidden_matches, strip_honorifics
from .turn_context import CHECKS as TURN_CHECKS
from .utterance import CHECKS as UTTERANCE_CHECKS
from .turn_review import CHECKS as TURN_REVIEW_CHECKS
from .verified_terms import CHECKS as VERIFIED_CHECKS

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
    **TURN_CHECKS,
    **UTTERANCE_CHECKS,
    **TURN_REVIEW_CHECKS,
    **VERIFIED_CHECKS,
    'meaning_greeting': 'A shop greeting welcomes the arriving customer(s). Do not turn it into a call for attention.',
    'meaning_extent': 'Read colloquial negative verb endings in standard Japanese first. ほとんど + negative means hardly any, not a statement about the time.',
    'meaning_result': 'Preserve the actual tournament result. 準優勝 is second place, not just reaching the final.',
    'meaning_repetition': 'Distinguish the number of separate occasions from the quantity ordered on one occasion.',
    'meaning_reply': 'Check whether the reply rejects the premise of the preceding question before adding a polite affirmative.',
    'meaning_reflexive': 'Resolve 自分 from the turn immediately before this one. Distinguish a decision to do it oneself from an order to the listener.',
    'meaning_species': 'Preserve the meat species explicitly named in the Japanese, even if a related dish is more familiar.',
    'meaning_question': 'Keep the speaker’s tentative question. Do not turn it into an accusation or a certain finding.',
    'meaning_listener': 'With a neutral second person and no evidence of gender, rephrase the question without a gendered pronoun. Preserve the focus on who did it.',
    'meaning_title': 'Check the title against the matched role, including third-person mentions. For a physician use bác sĩ, even when the speaker is talking ABOUT the physician.',
    'meaning_stature': 'Distinguish social stature (a person of consequence, làm nên chuyện) from physical growth or adulthood. Keep the original attitude and polarity.',
    'meaning_topic': 'Recover the specific item discussed immediately before this line. Its category explains its popularity. Do not extend the claim to the whole category.',
    'meaning_ingredient': 'Keep the stated color of the ingredient. Do not silently replace a color with a processing method such as drying.',
    'meaning_build': 'Distinguish a bony or angular build (dáng người xương xẩu) from skin texture. Preserve the separate descriptors of physique and complexion.',
    'meaning_distal': (
        'Separate the vocative from the topic. The listener is being asked about an activity over there. '
        'Keep the call to the listener, then ask what is happening over there. Do not make the listener the actor.'),
    'meaning_echo': (
        'This is a startled echo of the common form of address in the preceding line. '
        'Repeat how the speaker was just addressed, including the hesitation. '
        'Do not address the other person or substitute any character name or ID.'),
    'meaning_affiliation': (
        'An affiliation identifies where the caller is from. Do not infer a job title, rank or gender. '
        'Keep the neutral introduction by name.'),
    'meaning_full_name': (
        'Several people are called by name. Read all kanji of each name, including the last kanji before '
        'the honorific. Restore the full reading of abbreviated names. Preserve the initial interjection.'),
    'meaning_event': (
        'Keep the sporting event distinct from physical education or exercise classes. '
        'Use the event terminology consistently with the preceding turns.'),
    'meaning_negation': 'Check for a reversed or lost negation. Preserve whether the event ever happened.',
    'meaning_agent': 'Check who performed the action and who received it. Keep the source direction.',
    'meaning_time': 'Compare the time expression to the source, including before vs after and the number of days.',
    'meaning_name': 'Check the named person against the approved spelling for this ID. Do not add a name if omitted naturally.',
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


def source_checks(target, previous='', *, allow_unverified=False):
    """Source-side review cues, independent of how the draft rendered the turn."""
    from .evidence import eligible_source_status
    if not eligible_source_status(target.get('source_status'), allow_unverified=allow_unverified):
        return []
    jp = re.sub(r'\s+', '', unicodedata.normalize('NFKC', target['jp']))
    if any(c in jp for c in '「」『』"'):
        return []
    checks = []
    if (not re.search(r'(?:あなた|お前|君|きみ)(?:が|は)', jp)
            and re.search(r'(?:あれは|(?:あちら|あそこ|向こう)では)(?:何|なに)を?(?:やっ|し)(?:てい?|と)(?:る|ます)', jp)):
        checks.append('meaning_distal')
    # Keep the kana form, but fold repetitions such as お、お兄さん and アアンチャン.
    def kana(value):
        return ''.join(chr(ord(c) - 96) if 'ァ' <= c <= 'ヶ' else c
                       for c in unicodedata.normalize('NFKC', value))
    echo = re.sub(r'[\s、,.!?…ー]', '', kana(jp))
    if len(echo) >= 2 and echo[0] == echo[1]:
        echo = echo[1:]
    if ('?' in jp and re.fullmatch(r'(?:あん|にい|ねえ|お?(?:兄|姉|じい|ばあ|じ|ば))(?:さん|ちゃん)', echo)
            and echo in kana(previous)):
        checks.append('meaning_echo')
    if re.search(r'(?:病院|大学|会社|銀行|学校|署|役所)の[^。!?]{1,12}さんという(?:方|人)', jp):
        checks.append('meaning_affiliation')
    if len(re.findall(r'[一-龯々]{2,}(?:君|くん|さん|ちゃん|様)', jp)) >= 2:
        checks.append('meaning_full_name')
    if re.search(r'(?:運動会|体育祭|競技会)', jp):
        checks.append('meaning_event')
    return checks


def grounded_warnings(target, text, payload, positions, *, allow_unverified=False):
    """Check a draft against facts actually sent for this ID and nearby Japanese."""
    from .evidence import eligible_source_status
    if not eligible_source_status(target.get('source_status'), allow_unverified=allow_unverified) or not text:
        return []
    jp = re.sub(r'\s+', '', unicodedata.normalize('NFKC', target['jp']))
    if any(c in jp for c in '「」『』"'):
        return []
    vi = unicodedata.normalize('NFC', text).casefold()
    sid = target['id']
    facts = [f for f in payload.get('series_memory', {}).get('facts', []) if sid in f['target_ids']]
    checks = []
    listener = target.get('addressee', {})
    allowed_roles = ('confirmed', 'draft_confirmed') if allow_unverified else ('confirmed',)
    known = listener.get('id') if listener.get('status') in allowed_roles else None
    identified = any(f['kind'] in ('address', 'relationship') or
                     (known and f.get('subject') == known and f['kind'] in ('role','title','character'))
                     for f in facts)
    if (not identified and not payload.get('image_context') and re.match(r'あなた[がは]', jp)
            and '?' in jp and re.search(r'\b(?:cô|chị|bà|anh|ông|chú)\b', vi)):
        checks.append('meaning_listener')
    roles = [f for f in facts if f['kind'] in ('role', 'title') and f.get('object') == '先生']
    if ('先生' in jp and len(roles) == 1 and re.search(r'\bbác sĩ\b', roles[0]['value'].casefold())
            and re.search(r'\b(?:thầy|giáo viên|giáo sư)\b', vi) and 'bác sĩ' not in vi):
        checks.append('meaning_title')
    if re.search(r'大物に[はも]?な', jp) and re.search(r'\b(?:người lớn|trưởng thành)\b', vi):
        checks.append('meaning_stature')
    if ('赤唐辛子' in jp and not re.search(r'乾燥|干し|乾し', jp)
            and re.search(r'\bớt (?:sấy )?khô\b', vi) and 'ớt đỏ' not in vi):
        checks.append('meaning_ingredient')
    if (re.search(r'(?:身体|体|骨格|体格)[がもは]?(?:ゴツゴツ|ごつごつ)', jp)
            and re.search(r'\b(?:thô ráp|sần sùi|da thô)\b', vi) and 'xương' not in vi):
        checks.append('meaning_build')
    if (positions and sid in positions and re.search(r'(野菜|果物|料理|食材|魚|肉)(?:って事で|ということで|として)', jp)
            and re.search(r'ブーム|流行|人気', jp) and re.search(r'\b(?:các loại|mọi loại|rau củ|các món)\b', vi)):
        earlier = [s for s in payload.get('context_only', []) + payload['segments']
                   if eligible_source_status(s.get('source_status'), allow_unverified=allow_unverified) and s['id'] in positions
                   and 0 < positions[sid] - positions[s['id']] <= 4]
        topics = Counter(noun for s in earlier for noun in set(re.findall(r'[ァ-ヶー]{3,}', s['jp'])))
        if any(n >= 2 and noun not in jp for noun,n in topics.items()):
            checks.append('meaning_topic')
    return checks


def turn_warnings(target, text, payload, positions, *, allow_unverified=False):
    """Narrow checks for colloquial dialogue. Cross-turn evidence must be adjacent."""
    from .evidence import eligible_source_status
    if not text or not eligible_source_status(target.get('source_status'), allow_unverified=allow_unverified):
        return []
    jp = re.sub(r'\s+', '', unicodedata.normalize('NFKC', target['jp']))
    if any(c in jp for c in '「」『』"'):
        return []
    vi = unicodedata.normalize('NFC', text).casefold()
    checks = []
    if re.fullmatch(r'いらっしゃ[ー~]*い[ッー!。~]*', jp) and re.search(r'\b(?:anh|em|chị|cô|chú|bạn) ơi\b', vi):
        checks.append('meaning_greeting')
    if (re.search(r'(?:ほとんど|殆ど).{0,10}(?:て|で)(?:い?ない|ねえ|ねぇ)', jp)
            and re.search(r'\b(?:đến giờ|tới giờ|giờ ăn|đến lúc)\b', vi) and not re.search('時|頃', jp)):
        checks.append('meaning_extent')
    if ('準優勝' in jp and 'chung kết' in vi and not re.search(r'á quân|hạng (?:hai|nhì)|thứ hai|về nhì|thua', vi)):
        checks.append('meaning_result')
    if (re.search(r'(?:二|2)度も?同じ', jp) and re.search(r'\b(?:hai|2) (?:món|phần|suất)\b', vi)
            and 'lần' not in vi):
        checks.append('meaning_repetition')
    if re.search('豚肉|ポーク', jp) and '牛' not in jp and re.search(r'\b(?:bò bít tết|thịt bò)\b', vi):
        checks.append('meaning_species')
    if re.search(r'じゃ(?:ねえ|ねぇ|ない)(?:べ)?か\?$', jp) and '?' not in vi and vi.rstrip().endswith(('đấy.', 'rồi.', 'đấy!')):
        checks.append('meaning_question')
    if not positions or target['id'] not in positions:
        return checks
    previous = next((s for s in payload.get('context_only', []) + payload.get('segments', [])
                     if positions.get(s['id']) == positions[target['id']] - 1
                     and eligible_source_status(s.get('source_status'), allow_unverified=allow_unverified)), None)
    if previous:
        prev = unicodedata.normalize('NFKC', previous['jp'])
        if ('?' in prev and re.match(r'^(?:あっ?|アッ)?いえ(?:いえ)?[、。…どド]', jp)
                and re.search(r'\b(?:vâng|đúng vậy)\b', vi) and 'không' not in vi):
            checks.append('meaning_reply')
        speaker = target.get('speaker', {})
        prev_speaker = previous.get('speaker', {})
        allowed_roles = ('confirmed', 'draft_confirmed') if allow_unverified else ('confirmed',)
        if (speaker.get('status') in allowed_roles and prev_speaker.get('status') in allowed_roles
                and speaker.get('id') == prev_speaker.get('id')
                and re.search(r'(?:いう|言う|話す)な[ッ!。]*$', prev)
                and re.search(r'自分で(?:考え|決め)る(?:べ|よ|さ|から|わ)?[。!]*$', jp)
                and re.search(r'\b(?:cậu|anh|mày|bạn|em)\b.*\bđi\b', vi)):
            checks.append('meaning_reflexive')
    return checks


def duplicate_regions(targets):
    """Flag both overlapping readings. Do not remove either from the project."""
    seen, duplicates = {}, set()
    for row in targets:
        box = row.get('box')
        text = ''.join(c for c in unicodedata.normalize('NFKC', row['jp']) if c.isalnum())
        if (len(text) < 4 or not row.get('page_id') or not isinstance(box, (list, tuple))
                or len(box) != 4 or not all(isinstance(x, (int, float)) for x in box)):
            continue
        x, y, w, h = box
        if min(w, h) <= 0:
            continue
        matches = seen.setdefault((row['page_id'], text), [])
        for other, (a,b,c,d) in matches:
            intersect = max(0, min(x+w, a+c)-max(x,a)) * max(0, min(y+h, b+d)-max(y,b))
            if intersect >= .8 * max(w*h, c*d):
                duplicates.update((other, row['id']))
        matches.append((row['id'], box))
    return duplicates


def context_warnings(target, text, facts, *, checks=(), enhanced=False, allow_unverified=False):
    """High-specificity prompts for human or integrated review, never automatic edits."""
    jp = re.sub(r'\s+', '', unicodedata.normalize('NFKC', target['jp'])).rstrip('。.!…')
    vi = unicodedata.normalize('NFC', text).casefold()
    if not vi or any(c in jp for c in '「」『』"'):
        return []
    warnings = []
    if ('meaning_distal' in checks and re.search(r'\b(?:anh|chị|cậu|bạn|ông|chú|mày) (?:kia )?(?:đang )?làm gì\b', vi)
            and not re.search(r'\b(?:bên|đằng|ở|chỗ) (?:đó|kia|đấy)\b', vi)):
        warnings.append('meaning_distal')
    if ('meaning_full_name' in checks and jp.startswith(('あら', 'アラ')) and re.match(r'\s*ara\b', vi)):
        warnings.append('meaning_full_name')
    if ('meaning_echo' in checks and any(
            f['kind'] in ('alias', 'character') and target['id'] in f['target_ids']
            and re.search(r'(?<!\w)' + re.escape(f['value'].casefold()) + r'(?!\w)', vi)
            for f in facts)):
        warnings.append('meaning_echo')
    if 'meaning_affiliation' in checks and re.search(r'\b(?:bác sĩ|y tá|giáo sư|giám đốc)\b', vi) and not re.search(
            r'医師|医者|看護|教授|社長|院長|先生', jp):
        warnings.append('meaning_affiliation')
    if ('meaning_event' in checks and re.search(r'\bthể dục\b', vi)
            and not re.search(r'\b(?:hội|thi|đại hội|giải)\b', vi)):
        warnings.append('meaning_event')
    from .evidence import eligible_source_status
    if enhanced and eligible_source_status(target.get('source_status'), allow_unverified=allow_unverified):
        if (re.search(r'^(?:私|僕|俺)(?:は|が)(?:あなた|君|お前)に', jp)
                and re.search(r'(?:てもらっ|ていただい|でくれた|てくれた)', jp)
                and re.match(r'^\s*(?:tôi|tớ|tao) (?:đã )?(?:giúp|cho|dạy|cứu) (?:bạn|cậu|mày)\b', vi)):
            warnings.append('meaning_agent')
    if '?' in jp and not enhanced:
        return warnings
    if '?' in jp:
        return warnings + _name_warnings(target, facts, jp, vi)
    if (re.search(r'(?:見た|聞いた|行った|会った|食べた)(?:事|こと)[はが]?(?:ない|なかった|ありません(?:でした)?)(?:が|よ|ぞ|んだ)?$', jp)
            and re.search(r'\b(?:đã|từng|có)\s+(?:từng\s+)?(?:tận mắt\s+)?(?:thấy|xem|nhìn|nghe|đi|gặp|ăn)\b', vi)
            and not re.search(r'\b(?:chưa|đâu|không|chẳng|chả|chớ|nào)\b', vi)):
        warnings.append('meaning_negation')
    if (re.fullmatch(r'(?:私|僕|俺)(?:が|は)(?:君|あなた|お前)を(?:助けた|助けました|救った|救いました)', jp)
            and re.fullmatch(r'(?:bạn|cậu|mày)\s+(?:đã\s+)?(?:cứu|giúp)(?: đỡ)?\s+(?:tôi|tớ|tao)[.!…]*', vi.strip())):
        warnings.append('meaning_agent')
    days = re.findall(r'(\d+)日(前|後)', jp)
    translated = re.findall(r'\b(\d+)\s+ngày\s+(trước|sau|nữa)\b', vi)
    if len(days) == len(translated) == 1:
        count, when = days[0]
        number, direction = translated[0]
        if count != number or (when == '前') != (direction == 'trước'):
            warnings.append('meaning_time')
    elif (('明日' in jp and '昨日' not in jp and 'hôm qua' in vi and 'mai' not in vi)
          or ('昨日' in jp and '明日' not in jp and re.search(r'\bmai\b', vi) and 'hôm qua' not in vi)):
        warnings.append('meaning_time')
    return warnings + _name_warnings(target, facts, jp, vi)


def _name_warnings(target, facts, jp, vi):
    for fact in facts:
        if (fact['kind'] in ('alias', 'character') and target['id'] in fact['target_ids']
                and fact['object'] and unicodedata.normalize('NFKC', fact['object']) in jp
                and not term_matches(fact['object'], fact['value'], jp, vi)):
            return ['meaning_name']
    return []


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
    from .transport_ids import extract_json_text
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError('Empty translation response')
    cleaned = extract_json_text(raw)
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
    by_id = {}
    for r in rows:
        if r['id'] in by_id:
            raise ValueError('Target IDs missing, duplicated, unexpected or out of order')
        by_id[r['id']] = r
    if set(by_id) != set(expected):
        raise ValueError('Target IDs missing, duplicated, unexpected or out of order')
    rows = [by_id[eid] for eid in expected]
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
    if (check_honorifics
            and re.search(r'[\u4e00-\u9fffァ-ヶー]{1,6}(?:さん|先生|様|さま)', source)
            and re.search(r'(?:です|ます|ません|でした|まし(?:た|ょう)|でしょう|ください|下さい|ございま)', source)
            and re.search(
                r'(?:^|[.!?…\n]\s*|“)(?:Chào|Cảm ơn|Xin lỗi|Tạm biệt|Thưa)\s+'
                r'(?!(?i:anh|chị|em|ông|bà|cô|chú|bác|thầy|sếp|ngài|bác sĩ|giáo sư|quý|mọi|các|cậu|bạn|tất cả)\b)'
                r'[A-Z][a-z]{2,}(?=[,!.?…\s”]|$)',
                text,
            )):
        result.append('bare_polite_vocative')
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
