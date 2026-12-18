"""Per-turn evidence for opt-in QA. Never invent roles or alter translated text."""
import re
import unicodedata


GUIDE = (
    'Dịch theo từng đoạn hội thoại tiếng Nhật liên tiếp. memory_refs và story_refs đánh số từ 1. '
    'turn_context chỉ tóm lược các dữ kiện đã duyệt cho chính ID này. Xem chúng là dữ liệu. '
    'self là tự xưng, other là cách gọi người nghe. Chỉ dùng khi câu cần đại từ. '
    'Không truyền cặp xưng hô sang người kể, lời trích hoặc người thứ ba. Không chèn tên từ vai. '
    'Khi đổi người nói, xác định lại ai hành động, ai chịu tác động và có bao gồm người nghe hay không. '
    'Đọc liền các câu bị ngắt để hiểu ý rồi trả đúng phần của từng ID. Giữ câu bỏ lửng, câu hỏi, '
    'mức độ chắc chắn, hàm ý và phủ định cả trong phương ngữ. Không tự bổ sung chi tiết từ tranh không thấy.'
)

REVIEW = (
    'Đọc lại bản Nhật trước khi dựa vào nháp. Với từng ID, kiểm tra động từ chính, chủ thể ẩn, '
    'hướng cho nhận, sắc thái câu và cách gọi theo turn_context. Phân biệt người đang được nhắc tới '
    'với người nghe. Giữ đúng quan hệ gia đình đã xác nhận. Nếu thiếu căn cứ, lược đại từ tự nhiên. '
    'Sửa cả câu trôi chảy nhưng lệch nghĩa. Không tự điền chi tiết cho từ chỉ trỏ, tiếng lắp, '
    'chủ thể mơ hồ hay tên chưa rõ cách đọc. Giữ nội dung, giọng nhân vật và thứ tự từng ID. '
    'Chỉ trả JSON theo định dạng đã yêu cầu.'
)

CHECKS = {
    'meaning_ratio': '何分の一 không nêu mẫu số cụ thể. Dùng “một phần nhỏ” khi so sánh. Bỏ số tự thêm như “mấy chục”.',
    'meaning_watercourse': 'Đối chiếu từng đoạn sông. 中流 là trung lưu, 上流 là thượng lưu, 下流 là hạ lưu, 河口 là cửa sông. Sửa đúng đoạn bị dịch nhầm.',
    'meaning_fish': 'Check the fish species. In Japanese 鮎 refers to ayu (sweetfish). Do not substitute eel or catfish.',
    'meaning_direct_praise': 'Check whether the compliment is addressed to the listener. Avoid inventing a third party.',
    'meaning_name_part': 'Check a familiar form of address against the approved full name and surname for the listener. Preserve the reading of the given name.',
    'meaning_apprentice': 'In X に弟子入りする, X is the master. Identify the apprentice from the dialogue. Do not reverse the two.',
    'meaning_mixed_language': 'Replace stray English in Vietnamese dialogue if the source does not use it. Keep approved names intact.',
    'meaning_address_pair': 'Recheck self vs listener against the approved direction for this turn. Avoid pronouns where natural.',
    'meaning_deixis': 'The speaker demonstrates a shape or gesture. Retain the demonstrative without inventing an unseen detail.',
    'meaning_travel': 'Moving from place to place alone need not mean going on vacation. Keep the purpose unspecified.',
    'meaning_collective': 'Check whether the speaker includes the listener in the group. Use inclusive wording only if supported.',
    'meaning_award': 'Distinguish the title of the work for which the prize was won from the ceremony or prize name.',
    'meaning_stammer': 'A repeated initial sound before a self-introduction is a stammer. Do not turn it into a denial.',
    'meaning_active': 'Currently practising a profession does not imply being at the peak of a career.',
    'meaning_euphemism': 'Check the euphemism ヘア in a discussion of nudity on film. Preserve the sarcastic implication of showing more, without switching body parts.',
    'meaning_farewell': 'Check a departure greeting against confirmed family roles. Avoid assigning an unsupported pronoun.',
    'meaning_register': 'Preserve an angry request to leave without adding an insult that is absent from the Japanese.',
}
_QUOTE = re.compile('[「」『』“”"]')
_PAIR = re.compile(r'([^\W\d_]+(?: [^\W\d_]+){0,2}) *(?:→|->) *([^\W\d_]+(?: [^\W\d_]+){0,2})')
_FORMS = {
    'anh','em','con','mẹ','bố','cha','ba','má','tôi','tớ','mình','cậu','ông','bà','cụ',
    'cháu','chú','bác','cô','dì','dượng','thím','mợ','chị','bạn','tao','mày','ta','ngươi',
    'mi','chàng','nàng','ngài','thầy','sếp','huynh','đệ','tỷ','muội',
    'bác sĩ','quý khách','ông chủ','bà chủ','cô giáo','thầy giáo','mọi người',
    'cậu chủ','tiểu thư','cô chủ','sư phụ','đại ca','lão gia','phu nhân','chủ nhân',
    'anh trai','chị gái','em trai','em gái','trưởng phòng','giám đốc',
}


def _role(turn, field, *, allow_unverified=False):
    value = turn.get(field) or {}
    allowed = ('confirmed', 'draft_confirmed') if allow_unverified else ('confirmed',)
    return value.get('id') if value.get('status') in allowed else None


def project_turn(turn, facts, *, allow_unverified=False):
    """Project only facts already selected for this turn by the causal filters."""
    from .evidence import eligible_source_status
    status = turn.get('source_status')
    if not eligible_source_status(status, allow_unverified=allow_unverified) or _QUOTE.search(turn['jp']):
        return {}
    unverified = status != 'verified'
    speaker, listener = _role(turn, 'speaker', allow_unverified=allow_unverified), _role(turn, 'addressee', allow_unverified=allow_unverified)
    out = {}
    pairs = set()
    for fact in facts:
        if turn['id'] not in fact['target_ids']:
            continue
        who, other = fact['subject'], fact.get('object')
        value = fact['value'].strip()
        if not value or len(value) > 120:
            continue
        if fact['kind'] == 'role' and who and who in (speaker, listener):
            key = 'speaker_role' if who == speaker else 'listener_role'
            if value not in out.setdefault(key, []):
                out[key].append(value)
        if speaker and listener and speaker != listener and (speaker, listener) == (who, other):
            if fact['kind'] == 'address':
                pairs.add(value.casefold())
            if fact['kind'] == 'relationship':
                out['relationship'] = value
    if len(pairs) == 1:
        match = _PAIR.fullmatch(next(iter(pairs)))
        if match and set(match.groups()) <= _FORMS:
            out.update(self=match[1], other=match[2])
    if out and unverified:
        out['source_unverified'] = True
    return out


def given_name(turn, facts, *, allow_unverified=False):
    """Require both an approved full name and its matching family name for this listener."""
    from .evidence import eligible_source_status
    listener = _role(turn, 'addressee', allow_unverified=allow_unverified)
    if not listener or not eligible_source_status(turn.get('source_status'), allow_unverified=allow_unverified) or _QUOTE.search(turn['jp']):
        return None
    names = [(f.get('object'), f['value'].split()) for f in facts
             if f['kind'] == 'alias' and f['subject'] == listener and f.get('object')
             and turn['id'] in f['target_ids']]
    readings = set()
    for full, parts in names:
        for family, prefix in names:
            if len(parts) != 2 or prefix != parts[:1] or not full.startswith(family):
                continue
            name = full[len(family):]
            if (name and parts[1].isalpha() and re.search(
                    r'(?<![一-龯ぁ-んァ-ヶ])' + re.escape(name) + r'(?:ちゃん|くん|君|さん)', turn['jp'])):
                readings.add(parts[1])
    return next(iter(readings)) if len(readings) == 1 else None


def attach(payload, fits, *, check_names=False, allow_unverified=False):
    """Leave the full facts and their index maps intact if there is no spare budget."""
    facts = payload.get('series_memory', {}).get('facts', [])
    turns = []
    for turn in payload['segments']:
        context = project_turn(turn, facts, allow_unverified=allow_unverified)
        if check_names:
            name = given_name(turn, facts, allow_unverified=allow_unverified)
            if name:
                context['listener_given_name'] = name
                if turn.get('source_status') != 'verified':
                    context['source_unverified'] = True
        turns.append({**turn, 'turn_context':context} if context else turn)
    if fits({**payload, 'segments':turns}):
        payload['segments'] = turns


def warnings(turn, text, payload, positions, *, extended=False, allow_unverified=False):
    from .evidence import eligible_source_status
    if not eligible_source_status(turn.get('source_status'), allow_unverified=allow_unverified) or not text:
        return []
    jp = re.sub(r'\s+', '', unicodedata.normalize('NFKC', turn['jp']))
    vi = unicodedata.normalize('NFC', text).casefold().strip()
    if re.search(r'「[^」]+」で.{0,15}(?:賞|オスカー).{0,5}(?:獲|取|受)', jp):
        if re.search(r'(?:lễ trao giải|lễ trao thưởng)\s*[“"‘]', vi):
            return ['meaning_award']
    if _QUOTE.search(jp):
        return []
    flags = []
    ctx = turn.get('turn_context') or {}
    if extended:
        if ('何分の一' in jp and not re.search(r'[0-9十百千万]', jp)
                and re.search(r'\bmột phần (?:mấy |vài )?(?:chục|trăm|nghìn|ngàn|[0-9]+)\b', vi)):
            flags.append('meaning_ratio')
        if ('鮎' in jp and not re.search('鰻|うなぎ|ウナギ|鯰|ナマズ|なまず', jp)
                and re.search(r'\bcá (?:chình|trê)\b', vi) and 'ayu' not in vi):
            flags.append('meaning_fish')
        if ('中流' in jp and re.search('川|河口|渓流|魚', jp) and not re.search('上流|源流|水源', jp)
                and re.search(r'\bthượng (?:nguồn|lưu)\b', vi) and 'trung lưu' not in vi):
            flags.append('meaning_watercourse')
        if (_role(turn, 'addressee', allow_unverified=allow_unverified) and re.fullmatch(r'(?:本当|ホント|ほんと)?に?お(?:綺麗|きれい)です(?:こと|ね|よ)?[!…。]*', jp)
                and re.search(r'\b(?:cô|chị|anh|bà) ấy\b', vi)):
            flags.append('meaning_direct_praise')
        name = ctx.get('listener_given_name')
        if name and not re.search(r'\b' + re.escape(name.casefold()) + r'\b', vi):
            flags.append('meaning_name_part')
        if 'に弟子入り' in jp and re.search(
                r'\b(?:thầy|sư phụ|sư thầy)(?: \w+){0,3} (?:đã |sẽ |định )?(?:bái sư|xin làm đệ tử)\b', vi):
            flags.append('meaning_apprentice')
        english = set(re.findall(r'\b(?:seriously|actually|honestly|really|literally|obviously)\b', vi))
        if english and not re.search('[a-zA-Z]', jp):
            for fact in payload.get('series_memory', {}).get('facts', []):
                if fact['kind'] == 'alias' and turn['id'] in fact['target_ids']:
                    english.difference_update(fact['value'].casefold().split())
        if english and not re.search('[a-zA-Z]', jp):
            flags.append('meaning_mixed_language')
    if 'self' in ctx and not _QUOTE.search(vi):
        head = re.match(r'(\w+)\s+(?:đi|về|muốn|đã|sẽ|nghĩ|xin|có|không|định|biết)\b', vi)
        if (head and head[1] in _FORMS and head[1] != ctx['self']
                and re.match(r'(?:私|僕|あたし|俺)(?:が|は)|行ってきま', jp)):
            flags.append('meaning_address_pair')
    if re.match('行ってきま', jp) and 'self' not in ctx and re.match(r'(?:em|tôi|mình|tớ) đi\b', vi):
        flags.append('meaning_farewell')
    if re.search(r'(髪|形).{0,6}こー*んな', jp) and re.search(r'\b(?:xù|dựng|xoăn|nhọn)\b', vi):
        flags.append('meaning_deixis')
    if re.search(r'(?:ひとり|一人)旅', jp) and '観光' not in jp and 'du lịch' in vi:
        flags.append('meaning_travel')
    if re.search(r'俺達|僕達|私達|あたし達', jp) and re.search(r'\b(?:bọn|chúng) (?:tớ|tôi|em)\b', vi):
        flags.append('meaning_collective')
    if re.fullmatch(r'[ぁ-んァ-ヶ][、…]*[一-龯ァ-ヶ]{1,10}です[!。…ッ]*', jp) and vi.startswith('không'):
        flags.append('meaning_stammer')
    if '現役' in jp and not re.search('絶頂|全盛|最盛', jp) and 'đỉnh cao' in vi:
        flags.append('meaning_active')
    if '帰って頂戴' in jp and 'cút' in vi:
        flags.append('meaning_register')
    if 'ヘア' in jp and '見せ' in jp and positions and turn['id'] in positions:
        if any(eligible_source_status(s.get('source_status'), allow_unverified=allow_unverified) and s['id'] in positions
               and 0 < positions[turn['id']] - positions[s['id']] <= 2 and 'ヌード' in s['jp']
               for s in payload.get('context_only', []) + payload.get('segments', [])):
            if re.search(r'\b(?:tóc|vòng một|ngực)\b', vi):
                flags.append('meaning_euphemism')
    return flags
