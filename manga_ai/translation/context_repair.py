"""Opt-in v7.2. Make one auditable edit to a reviewed line, never approve it."""
import re
import unicodedata
from difflib import SequenceMatcher

from . import qa, turn_context, verified_terms
from .dialogue import PROTECTED


def _scoped(payload, section, sid):
    return [f for f in payload.get(section, {}).get('facts', [])
            if sid in f['target_ids'] and f.get('status', 'approved') == 'approved']


def _single(text, pattern, replacement):
    matches = list(re.finditer(pattern, text, re.I))
    if len(matches) != 1:
        return text
    match = matches[0]
    value = match.expand(replacement)
    if match[0][0].isupper():
        value = value[0].upper() + value[1:]
    return text[:match.start()] + value + text[match.end():]


def _reading(turn, text, payload, listener, memory):
    # Replace one addressed name, never a third-person name or a reading from another line.
    names, _, readings = verified_terms._evidence(turn, payload)
    if not listener or names or len(readings) != 1 or turn['jp'].count('さん') > 1:
        return text
    base, values = next(iter(readings.items()))
    if (len(values) != 1 or None in values or turn.get('name_readings', {}).get(base) not in values
            or not re.match(r'^[ぁ-んァ-ヶー…、\s]*' + re.escape(base) + r'(?:さん|くん|君|様|ちゃん)(?:[？?!！、。…]|$)', turn['jp'])):
        return text
    name = next(iter(values))
    hits = list(re.finditer(r'\b(?:[Aa]nh|[Cc]hị|[Cc]ô|[Cc]ậu|[Ôô]ng|[Bb]à|[Ee]m) ([A-Z][a-z]{2,24})(?=[?!….,]|$)', text))
    if len(hits) != 1:
        return text
    hit = hits[0]
    if not any(f['subject'] == listener and f['kind'] in ('alias', 'character', 'role') for f in memory):
        return text
    if any(hit[1] in f['value'].split() for f in memory if f['kind'] in {'alias', 'character'}):
        return text
    return text[:hit.start(1)] + name + text[hit.end(1):]


def _address(turn, jp, text, memory, *, allow_unverified=False):
    # Recompute the direction from approved facts. A visual suggestion or story alone is insufficient.
    pair = turn_context.project_turn(turn, memory, allow_unverified=allow_unverified)
    if 'self' not in pair:
        return text
    if re.match(r'^(?:行ってきま|(?:私|僕|あたし|俺)[がは])', jp) and not re.search('あなた|キミ|お前|君|たち|達', jp):
        return _single(text, r'^(?:Tôi|Tớ|Em|Con|Cháu|Anh|Chị|Cậu)(?= (?:đi|về|muốn|nghĩ|xin|định)\b)', pair['self'])
    if re.match(r'^(?:あなた|君|キミ|お前)(?:が|は|[、!？]|いったい)', jp):
        return _single(text, r'^(?:Cậu|Em|Anh|Chị|Bạn|Mày)(?= (?:sao|đang|định|có|nghĩ|muốn)\b)', pair['other'])
    return text


def _nickname(jp, vi, memory, listener):
    """Only a repeated standalone kana vocative with one unambiguous reading."""
    match = re.fullmatch(r'([ァ-ヶ]{1,4}ッちゃん)[ッ!、。…]*\1(?:だろう|だよね|ですか)?[?!.。…]*', jp)
    if not match or any(f['kind'] in ('alias', 'character') and f['subject'] == listener for f in memory):
        return vi
    name = verified_terms.romanize(match[1])
    if not name:
        return vi
    tokens = re.findall(r'\b[^\W\d_]+\b', vi)
    if len(tokens) < 2 or tokens.count(tokens[0]) != 2:
        return vi
    first = tokens[0]
    plain = ''.join(c for c in unicodedata.normalize('NFD', first) if not unicodedata.combining(c))
    if not first.istitle() or first == plain or plain + 'chan' != name:
        return vi
    return re.sub(r'\b' + re.escape(first) + r'(?:-chan)?\b', name, vi)


def _edits(turn, jp, vi, payload, memory, story, codes, draft, *, allow_unverified=False):
    speaker = turn_context._role(turn, 'speaker')
    listener = turn_context._role(turn, 'addressee')
    pair = turn_context.project_turn(turn, memory, allow_unverified=allow_unverified)
    if 'meaning_mixed_language' in codes and '本気で' in jp and '思' in jp:
        if re.search(r'\bnghĩ\b[^.!?]*\bthật\b', vi, re.I):
            yield 'meaning_mixed_language', _single(vi, r'\bseriously nghĩ\b', 'nghĩ')
        else:
            yield 'meaning_mixed_language', _single(vi, r'\bseriously nghĩ\b', 'thật sự nghĩ')
    if 'meaning_apprentice' in codes and '弟子入りしたのは知' in jp:
        masters = {f['value'] for f in memory if f['kind'] in ('alias', 'character') and f.get('object')
                   and f['object'] + '先生に弟子入り' in jp and f['value'].isalpha()
                   and f['subject'] not in (speaker, listener)}
        if len(masters) == 1:
            master = re.escape(next(iter(masters)))
            yield 'meaning_apprentice', _single(vi, r'\bbiết thầy (' + master + r') đã bái sư(?=[.!…,])',
                                                r'biết chuyện nhận thầy \1 làm sư phụ')
    dining_role = [f['value'] for f in memory if f['kind'] == 'role' and f['subject'] == speaker
                   and re.search(r'\b(?:đầu bếp|phục vụ)\b', f['value'], re.I)]
    if (speaker and listener and speaker != listener and dining_role
            and re.fullmatch(r'どうします(?:か)?\?一人前下げま(?:す|しょう)か\?', jp)
            and any(re.search(r'\b(?:bữa ăn|bàn ăn|bữa tối|nhà hàng)\b', setting, re.I)
                    for setting in dining_role + [f['value'] for f in story])):
        yield 'serving', _single(vi, r'^(Anh|Chị|Ông|Bà) dùng món này chứ\? (Tôi|Em) bớt một phần nhé\?$',
                                 r'\1 tính sao? \2 dọn bớt một phần nhé?')
    if 'meaning_title' in codes and jp.count('先生') == 1 and not re.search('教師|教員|担任|師匠', jp):
        titles = [f for f in memory if f['kind'] in ('role', 'title') and f.get('object') == '先生']
        if (len(titles) == 1 and re.search(r'\bbác sĩ\b', titles[0]['value'], re.I)
                and any(re.search(r'\bbác sĩ\b', f['value'], re.I) for f in story)):
            yield 'meaning_title', _single(vi, r'\b(?:thầy|giáo viên|giáo sư)\b', 'bác sĩ')
    if 'meaning_stature' in codes and '大物' in jp and not re.search('大人|成人|成長', jp):
        yield 'meaning_stature', _single(vi, r'\bthành người lớn\b', 'làm nên chuyện')
    if 'meaning_build' in codes and '痩' in jp and not re.search('肌|皮膚|ざらざら', jp):
        yield 'meaning_build', _single(vi, r'\bthô ráp\b', 'xương xẩu')
    if 'meaning_extent' in codes and re.fullmatch(r'(?:ほとんど|殆ど)(?:食べて|食って)(?:い?ない|ねえ|ねぇ)(?:べ|よ|ぞ)?[!…。]*', jp):
        yield 'meaning_extent', _single(vi, r'^Chưa (?:tới|đến) giờ ăn\b', 'Hầu như chưa ăn gì')
    if 'meaning_reading' in codes:
        yield 'meaning_reading', _reading(turn, vi, payload, listener, memory)
    if speaker and listener and speaker != listener:
        yield 'meaning_address_pair', _address(turn, jp, vi, memory, allow_unverified=allow_unverified)
        if 'meaning_nickname' in codes:
            yield 'meaning_nickname', _nickname(jp, vi, memory, listener)
    # Review can turn a tentative question into an accusation. Reuse the same ID's draft
    # only when it retains the approved first person, names and numeric content.
    if ('meaning_question' in codes and pair.get('self') and draft and draft.endswith('?')
            and not PROTECTED.search(draft) and not turn_context._QUOTE.search(draft)
            and re.findall(r'\d+', draft) == re.findall(r'\d+', vi)
            and re.findall(r'\b[A-Z][a-z]+\b', draft) == re.findall(r'\b[A-Z][a-z]+\b', vi)
            and all(re.search(r'\b' + re.escape(pair['self']) + r'\b', s, re.I) for s in (vi, draft))
            and not qa.qa_warnings(turn['jp'], draft)
            and SequenceMatcher(None, draft, vi).ratio() >= .72):
        yield 'meaning_question', draft
    if 'meaning_direct_praise' in codes and listener and any(
            f['subject'] == listener and f['kind'] in ('alias', 'role', 'character') for f in memory):
        yield 'meaning_direct_praise', _single(vi, r'\b(cô|chị|anh|bà) ấy(?= (?:xinh đẹp|đẹp|xinh)\b)', r'\1')
    if 'meaning_greeting' in codes and re.fullmatch(r'(?:Anh|Em|Chị|Cô|Chú|Bạn) ơi[!~.…]*', vi, re.I):
        if speaker and any(f['subject'] == speaker and re.search(r'\b(?:quán|nhà hàng|cửa hàng)\b', f['value'], re.I)
                           for f in story):
            yield 'meaning_greeting', 'Mời quý khách vào ạ!'
    if 'meaning_reflexive' in codes and 'self' in pair and '考える' in jp:
        yield 'meaning_reflexive', _single(vi, r'\btự ' + re.escape(pair['other']) + r' nghĩ đi(?=[.!…]*$)',
                                            pair['self'] + ' tự nghĩ')
    if 'meaning_reply' in codes and listener and re.search(r'いえ[、…どド]', jp):
        yield 'meaning_reply', _single(vi, r'\bvâng(?=[, …\.]+mời\b)', 'không')
    if 'meaning_register' in codes and re.fullmatch(r'(?:帰って[ッ!。…]*)+帰って頂戴[ッ!。…]*', jp):
        if re.fullmatch(r'(?:cút (?:đi|khỏi đây)(?: ngay)?[!….\s]*)+', vi, re.I):
            yield 'meaning_register', re.sub(r'cút (?:đi|khỏi đây)( ngay)?',
                                            lambda m: 'Về ngay' if m[1] else 'Về đi', vi, flags=re.I)
    if 'meaning_deixis' in codes and '髪' in jp and not re.search('くせ|癖|逆立|巻|縮|爆発', jp):
        yield 'meaning_deixis', _single(vi, r'\b(?:xù|dựng|xoăn) (?:lên )?thế này\b', 'thế này')
    if 'meaning_travel' in codes and not re.search('休暇|旅行|遊び|観光', jp):
        yield 'meaning_travel', _single(vi, r'\bđi du lịch một mình\b', 'đi một mình')
    if 'meaning_ratio' in codes and jp.count('何分の一') == 1 and '比べ' in jp:
        yield 'meaning_ratio', _single(vi, r'\bmột phần (?:mấy |vài )?(?:chục|trăm|nghìn|ngàn)\b', 'một phần nhỏ')
    if ('meaning_fish' in codes and jp.count('鮎') == 1 and re.search('川|産卵|渓流|釣|魚', jp)
            and not re.search('鮎魚|鮎川|鮎美|鮎子', jp)):
        yield 'meaning_fish', _single(vi, r'\bcá (?:chình|trê)\b', 'cá ayu')
    if 'meaning_watercourse' in codes and jp.count('中流') == 1 and '中流階級' not in jp:
        yield 'meaning_watercourse', _single(vi, r'\bthượng (?:nguồn|lưu)\b', 'trung lưu')
    if 'meaning_repetition' in codes and '注文' in jp and not re.search('二人前|二品|二つ|二皿', jp):
        yield 'meaning_repetition', _single(vi, r'\bgọi hai món y hệt nhau\b', 'gọi cùng một món hai lần')
    if 'meaning_population' in codes and '老化' not in jp:
        yield 'meaning_population', _single(vi, r'\bdân số già hóa\b', 'dân số suy giảm')
    if 'meaning_ingredient' in codes and not re.search('ドライ|乾|干', jp):
        yield 'meaning_ingredient', _single(vi, r'\bớt (?:sấy )?khô\b', 'ớt đỏ')
    if 'meaning_species' in codes and '豚肉' in jp and 'ビーフ' not in jp:
        yield 'meaning_species', _single(vi, r'\bthịt bò\b', 'thịt lợn')


def repair(turn, text, payload, positions, draft=None, *, allow_unverified=False):
    """Use eligible source and delivered evidence only. Ambiguity leaves the warning intact."""
    from .evidence import eligible_source_status
    if (not eligible_source_status(turn.get('source_status'), allow_unverified=allow_unverified)
            or not text or PROTECTED.search(text)
            or turn_context._QUOTE.search(turn['jp'] + text) or payload.get('image_context')):
        return text, None
    sid = turn['id']
    memory = _scoped(payload, 'series_memory', sid)
    story = _scoped(payload, 'story_rag', sid)
    if not memory or not story:
        return text, None
    jp = re.sub(r'\s+', '', unicodedata.normalize('NFKC', turn['jp']))
    if any(f['kind'] in ('term', 'glossary') and f['subject'] in jp for f in memory):
        return text, None
    if any(f['kind'] in ('alias', 'character') and f.get('object') and f['object'] in jp
           and not qa.term_matches(f['object'], f['value'], jp, text) for f in memory):
        return text, None
    codes = set(qa.turn_warnings(turn, text, payload, positions, allow_unverified=allow_unverified))
    codes.update(qa.grounded_warnings(turn, text, payload, positions, allow_unverified=allow_unverified))
    codes.update(turn_context.warnings(turn, text, payload, positions, extended=True, allow_unverified=allow_unverified))
    codes.update(verified_terms.warnings(turn, text, payload, allow_unverified=allow_unverified))
    if 'meaning_reading_conflict' in codes or len(codes) > 1:
        return text, None
    changes = [(code, value) for code, value in _edits(turn, jp, text, payload, memory, story, codes, draft,
                                                       allow_unverified=allow_unverified)
               if value != text]
    if len(changes) != 1:
        return text, None
    code, value = changes[0]
    if any(f['kind'] in ('alias', 'character') and f['value'].casefold() in text.casefold()
           and f['value'].casefold() not in value.casefold() for f in memory):
        return text, None
    return value, {'kind': 'context_repair', 'reason': code, 'from': text, 'to': value,
                   'memory_ids': [f['id'] for f in memory], 'story_ids': [f['id'] for f in story]}
