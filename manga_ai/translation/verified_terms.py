"""Advisory evidence for strict QA v7.1. Never write a spelling back to memory."""
import re
import unicodedata
from collections import defaultdict

from .evidence import eligible_source_status
from .turn_context import _QUOTE, _role

GUIDE = (
    ' Đối chiếu name_readings với furigana đã duyệt tại bóng đó. Ưu tiên tên đã duyệt, '
    'giữ biệt danh nhất quán, không tự thêm quan hệ họ hàng từ cách gọi người lớn tuổi. '
    'Phân biệt người hành động với người chịu tác động và người chỉ chịu hậu quả.'
)
CHECKS = {
    'meaning_reading': 'Kiểm tên theo furigana đã xác nhận tại chính ID này. Không đoán cách đọc khác từ kanji.',
    'meaning_reading_conflict': 'Có nhiều cách đọc hoặc tên đã duyệt không khớp furigana. Giữ tên đã duyệt và đánh dấu cần kiểm tra.',
    'meaning_nickname': 'Kiểm lại biệt danh kana và âm ngắt ッ. Giữ nhất quán cách viết tên Nhật, không dịch thành từ tiếng Việt.',
    'meaning_elder': 'Kiểm tuổi và quan hệ theo chiều người nói → người nghe. Cách gọi thân mật người lớn tuổi chưa xác định nội ngoại.',
    'meaning_term': 'Kiểm lại thuật ngữ với term hoặc glossary đã duyệt cho chính ID này.',
    'meaning_permission': 'Xác định ai có thẩm quyền cấp phép và ai xin phép. Không đảo hai vai.',
    'meaning_passive': 'Xác định người bị hủy hôn và bên chủ động hủy. Phân biệt với gia đình chịu tai tiếng.',
    'meaning_population': '過疎 chỉ tình trạng thưa dân hoặc suy giảm dân số. Không tự đổi thành già hóa.',
    'meaning_fragment': 'Kiểm lại mệnh đề nối bằng て và câu tiếp theo. Đừng tự thêm ý muốn nếu chỉ kể thứ tự sự việc.',
    'meaning_referent': 'Giữ liên hệ của その子供 với người đã nhắc trước đó. Kiểm tra câu dịch có làm mất chi tiết này không.',
    'meaning_rebuke': 'Đối chiếu yêu cầu dừng lại với câu Nhật. Tránh tự thêm nhận xét miệt thị nội dung người kia nói.',
}

# Limited Hepburn for confirmed Japanese name readings only. Reject unknown sounds.
_KANA = dict(zip(
    'あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめもやゆよらりるれろわをん'
    'がぎぐげござじずぜぞだぢづでどばびぶべぼぱぴぷぺぽ',
    ('a i u e o ka ki ku ke ko sa shi su se so ta chi tsu te to na ni nu ne no '
     'ha hi fu he ho ma mi mu me mo ya yu yo ra ri ru re ro wa o n '
     'ga gi gu ge go za ji zu ze zo da ji zu de do ba bi bu be bo pa pi pu pe po').split(),
    strict=True))
_GLIDES = dict(zip('きしちにひみりぎじびぴ', 'ky sh ch ny hy my ry gy j by py'.split(), strict=True))


def romanize(kana):
    normalized = unicodedata.normalize('NFKC', kana)
    kana = ''.join(chr(ord(c) - 96) if 'ァ' <= c <= 'ヶ' else c for c in normalized)
    out = ''
    double = False
    i = 0
    while i < len(kana):
        c = kana[i]
        i += 1
        if c == 'っ' and not double:
            double = True
            continue
        if c not in _KANA:
            return None
        sound = _KANA[c]
        if i < len(kana) and kana[i] in 'ゃゅょ' and c in _GLIDES:
            sound = _GLIDES[c] + {'ゃ': 'a', 'ゅ': 'u', 'ょ': 'o'}[kana[i]]
            i += 1
        if double:
            if sound[0] not in 'kstpch':
                return None
            out += 't' if sound.startswith('ch') else sound[0]
            double = False
        out += sound
    return out.capitalize() if out and not double else None


def _key(value):
    value = value.casefold().translate(str.maketrans('āīūēō', 'aiueo'))
    return re.sub('ou|oo|uu', lambda m: m[0][0], value)


def _evidence(turn, payload):
    """Use only this target's verified ruby, never another person's matching kanji."""
    jp = turn['jp']
    names = defaultdict(set)
    terms = defaultdict(set)
    for fact in payload.get('series_memory', {}).get('facts', []):
        if turn['id'] not in fact['target_ids'] or fact.get('status', 'approved') != 'approved':
            continue
        if fact['kind'] in ('alias', 'character') and fact.get('object') and fact['object'] in jp:
            names[fact['object']].add(fact['value'].strip())
        if fact['kind'] in ('term', 'glossary') and fact['subject'] in jp:
            term = fact['subject']
            value = fact['value'].strip()
            if len(term) >= 2 and re.fullmatch(r"[\w ’'-]{2,48}", value):
                terms[term].add(value)
    readings = defaultdict(set)
    for ruby in turn.get('furigana', []):
        if ruby.get('status') != 'verified' or ruby.get('source_id') != turn['id']:
            continue
        base = ruby.get('base', '')
        if not re.fullmatch('[一-龯々][一-龯々ノヶ]{0,7}', base) or base not in jp:
            continue
        if base not in names and not re.search(
                r'(?<![一-龯々])' + base + r'(?:さん|くん|ちゃん|君|様|先生|じいちゃん|ばあちゃん)', jp):
            continue
        readings[base].add(romanize(ruby['reading']))
    return names, terms, readings


def _eligible(turn, *, allow_unverified=False):
    return eligible_source_status(turn.get('source_status'), allow_unverified=allow_unverified) and not _QUOTE.search(turn['jp'])


def _quoted_term(turn, text, payload):
    """A quoted label followed by の仕事 is a job description, not reported speech."""
    match = re.fullmatch(r'[^「」『』“”"]*「([^「」『』“”"]{2,32})」の(?:仕事|サービス|料金)[^「」『』“”"]*', turn['jp'])
    if not match:
        return []
    _, terms, _ = _evidence(turn, payload)
    values = terms.get(match[1], set())
    if len(values) == 1 and not _contains(text, next(iter(values))):
        return ['meaning_term']
    return []


def _contains(text, value):
    phrase = re.escape(unicodedata.normalize('NFC', value).casefold())
    return re.search(r'(?<!\w)' + phrase + r'(?!\w)', text)


def _conflict(base, readings, names):
    if len(readings) > 1:
        return True
    reading = next(iter(readings))
    return bool(reading and any(_key(value) != _key(reading) for value in names.get(base, ())))


def attach(payload, fits, *, allow_unverified=False):
    """Add optional guidance without displacing either source or the v7 turn data."""
    task = payload['task']
    extended = {**task, 'context_check': task['context_check'] + GUIDE}
    if fits({**payload, 'task': extended}):
        payload['task'] = extended
    turns = list(payload['segments'])
    for i, turn in enumerate(turns):
        if not _eligible(turn, allow_unverified=allow_unverified) or not turn.get('furigana'):
            continue
        names, _, readings = _evidence(turn, payload)
        hints = {base: next(iter(values)) for base, values in readings.items()
                 if None not in values and not _conflict(base, values, names)}
        if hints:
            turns[i] = {**turn, 'name_readings': hints}
            if not fits({**payload, 'segments': turns}):
                turns[i] = turn
    payload['segments'] = turns


def warnings(turn, text, payload, *, allow_unverified=False):
    if not text or not eligible_source_status(turn.get('source_status'), allow_unverified=allow_unverified):
        return []
    jp = re.sub(r'\s+', '', unicodedata.normalize('NFKC', turn['jp']))
    vi = unicodedata.normalize('NFC', text).strip().casefold()
    if _QUOTE.search(jp):
        return _quoted_term(turn, vi, payload)
    if _QUOTE.search(vi):
        return []
    names, terms, readings = _evidence(turn, payload)
    flags = []
    words = {_key(w) for w in re.findall(r'[^\W\d_]+', vi)}
    for base, values in readings.items():
        if _conflict(base, values, names):
            flags.append('meaning_reading_conflict')
        elif None not in values and base not in names and _key(next(iter(values))) not in words:
            flags.append('meaning_reading')
    for term, values in terms.items():
        if len(values) != 1 or any(term != other and term in other for other in terms):
            continue
        if not _contains(vi, next(iter(values))):
            flags.append('meaning_term')
    ctx = turn.get('turn_context', {})
    speaker = _role(turn, 'speaker', allow_unverified=allow_unverified)
    listener = _role(turn, 'addressee', allow_unverified=allow_unverified)
    if speaker and listener and speaker != listener:
        # A clipped kana nickname should not acquire Vietnamese tone marks.
        nick = re.search(r'(?<![ァ-ヶ])([ァ-ヶ]{1,4})ッちゃん', jp)
        if nick and not any(nick[0] in name or name in nick[0] for name in names):
            stem = romanize(nick[1])
            if stem:
                for word in re.findall(r'[^\W\d_]+', unicodedata.normalize('NFC', text)):
                    if not word.istitle():
                        continue
                    word = word.casefold()
                    plain = ''.join(c for c in unicodedata.normalize('NFD', word) if not unicodedata.combining(c))
                    if plain != word and plain == _key(stem) + 't':
                        flags.append('meaning_nickname')
        if (re.search(r'[一-龯ァ-ヶ](?:じい|ばあ)(?:ちゃん|さん)', jp)
                and not ctx.get('relationship') and not re.search('祖父|祖母|孫', jp)
                and re.search(r'\b(?:ông|bà) (?:nội|ngoại)\b', vi)):
            flags.append('meaning_elder')
        if (ctx.get('other') in ('ông', 'bà', 'ngài') and ctx.get('self') not in ('tớ', 'tao')
                and re.search(r'\b(?:tớ|tao|mày)\b', vi) and re.search(r'\b(?:cậu|mày)\b', vi)
                and re.search('俺|僕|私|あんた|あなた', jp)):
            flags.append('meaning_elder')
    if ('知事の許可' in jp and '知事に許可を与え' not in jp
            and re.search(r'\b(?:cấp phép|cho phép) (?:cho )?(?:ngài )?thống đốc\b', vi)):
        flags.append('meaning_permission')
    if (re.search(r'に(?:一方的に)?婚約を(?:解消|破棄)された', jp) and re.search('家は.{0,10}世間', jp)
            and re.search(r'\b(?:nhà|gia đình|gia tộc|dòng họ) \w+ bị [^.!?]{0,48}hủy (?:hôn|đính)', vi)):
        flags.append('meaning_passive')
    if '過疎' in jp and '高齢' not in jp and re.search(r'\bgià h[oó]a\b', vi):
        flags.append('meaning_population')
    if (re.search(r'(?:大学|高校|学校)(?:を)?(?:出て|卒業して)[、….,]*$', jp)
            and not re.search('たい|つもり|希望', jp) and re.search(r'\bmuốn (?:tốt nghiệp|ra trường)\b', vi)):
        flags.append('meaning_fragment')
    if (re.search(r'(?:男性|男|彼)と.{0,18}その子供を(?:おろ|堕ろ)', jp)
            and 'phá thai' in vi and not re.search(r'\b(?:con|của|với anh ta|với hắn)\b', vi)):
        flags.append('meaning_referent')
    if (re.search('いい(?:かげん|加減)にして', jp) and not re.search('馬鹿|くだらな|でたらめ', jp)
            and re.search(r'\bnói (?:nhảm|nhăng cuội|vớ vẩn)\b', vi)):
        flags.append('meaning_rebuke')
    return list(dict.fromkeys(flags))
