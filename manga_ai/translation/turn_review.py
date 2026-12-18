"""v7.4 text QA. Hints stay local to a verified bubble and never approve a name."""
import re
import unicodedata

from .turn_context import _QUOTE
from .verified_terms import romanize, _contains

GUIDE = (
    ' Đọc turn_checks theo đúng bóng. Nếu đổi người nghe, dịch lần lượt từng vế trong cùng một ID. '
    'Cặp xưng hô của người nghe đầu chỉ áp dụng trước switch_at. Không suy ra quan hệ từ gợi ý. '
    'Phân biệt lời gọi, lời nhắc về người thứ ba và tiếng lóng. Đối chiếu vai và cách đọc đã duyệt. '
    'Không biến tên nơi làm việc thành phương tiện. Nếu không rõ cách đọc tên, đánh dấu needs_review.'
)
CHECKS = {
    'listener_switch': 'Xem lại chỗ đổi người nghe. Lời ngăn trực tiếp như ダメだってば hoặc ダメだったら không phải điều kiện nếu người nói đang bảo ai đó dừng lại.',
    'company_reading': 'Chưa đủ chứng cứ về cách đọc tên công ty. Giữ thông tin công ty, tránh tự đặt tên và đánh dấu needs_review.',
    'company_spelling': 'Kiểm tra tên công ty theo cách đọc đã xác nhận cho bóng này.',
    'company_work': 'Phân biệt nơi làm việc với phương tiện. Đối chiếu tên công ty đứng trước で và nghề nghiệp đi sau.',
    'slang_person': 'Kiểm tra cách gọi thông tục あんちゃん, アンちゃん (anh chàng) và tính từ đi trước. Đừng ghép thành tên riêng nếu không có căn cứ.',
    'elliptical_action': 'Đọc động từ lược từ lời ngay trước. Không tự suy hành động là gọi điện lại chỉ vì đang nói qua điện thoại.',
    'hesitation': 'あの… dùng để ngập ngừng hoặc mở lời. Không tự thêm lời xin lỗi khi thiếu căn cứ.',
}
_COMPANY = re.compile(r'([一-龯々ァ-ヶー]{1,10}?)(商事|物産|製薬|自動車|電機|工業|銀行|建設)(?=の|で|に|は|へ|を|[、。…\s]|$)')
_CALL = re.compile(r'(?:[、。！？!?,…]|\.{2,})\s*(?:も[うぉ]?[やい]だ[ぁァ]?\s*)?'
                   r'([一-龯ァ-ヶ]{1,6}(?:ちゃん|くん|君|さん|先生))\s*(?=ダメ|だめ|やめ|待って|こら|聞いて|お願い|助けて)')
_SLANG = re.compile(r'(?:トッポイ|とっぽい|チャラい|若い|威勢のいい|そこの|あの)(?:アン|あん)ちゃん')


def validate_switch(frame, jp, speaker, listener):
    marker, second = frame.get('switch_at', ''), frame.get('second_listener', '')
    if not isinstance(marker, str) or not isinstance(second, str):
        raise ValueError('Mốc đổi vai và ID phải là văn bản')
    marker, second = marker.strip(), second.strip()
    if not marker and not second:
        return {}
    if (not speaker or not listener or frame.get('mode') != 'dialogue' or _QUOTE.search(jp)
            or not marker or len(marker) > 60 or jp.count(marker) != 1 or not jp.split(marker)[0].strip()
            or not second or len(second) > 120 or not second.isprintable()
            or second in (speaker, listener) or second.casefold() == 'unknown'):
        raise ValueError('Cần hai người nghe khác nhau và mốc tiếng Nhật duy nhất nằm sau vế đầu')
    return dict(switch_at=marker, second_listener=second)


def _company(turn, payload, match):
    base, full = match[1], match[0]
    names = set()
    for fact in payload.get('series_memory', {}).get('facts', []):
        if turn['id'] not in fact['target_ids'] or fact.get('status', 'approved') != 'approved':
            continue
        if fact['kind'] in ('alias', 'character'):
            cue = fact.get('object')
        elif fact['kind'] in ('term', 'glossary'):
            cue = fact['subject']
        else:
            continue
        if cue in (base, full):
            names.add(fact['value'].strip())
    for ruby in turn.get('furigana', []):
        if (ruby.get('status') == 'verified' and ruby.get('source_id') == turn['id']
                and ruby.get('base') == base):
            value = romanize(ruby.get('reading', ''))
            if value:
                names.add(value)
    result = {'source': full}
    if len(names) == 1:
        result['reading'] = next(iter(names))
    else:
        result['reading_unresolved'] = True
    return result


def hints(turn, payload, *, allow_unverified=False):
    from .evidence import eligible_source_status
    jp = turn['jp']
    if not eligible_source_status(turn.get('source_status'), allow_unverified=allow_unverified) or _QUOTE.search(jp):
        return {}
    out = {}
    frame = turn.get('utterance', {})
    if frame.get('switch_at'):
        out['switch_at'] = frame['switch_at']
        out['second_listener'] = frame['second_listener']
        from .turn_context import project_turn
        second_turn = {**turn, 'addressee': {'status': 'confirmed', 'id': frame['second_listener']}}
        second_ctx = project_turn(second_turn, payload.get('series_memory', {}).get('facts', []),
                                  allow_unverified=allow_unverified)
        if second_ctx:
            out['second_listener_context'] = second_ctx
    elif frame.get('mode') not in ('thought', 'narration'):
        call = _CALL.search(jp)
        if call and jp[:call.start()].strip(' …、。!?！？.') and jp.count(call[1]) == 1:
            out['possible_switch_at'] = call[1]
    company = _COMPANY.search(jp)
    if company:
        out['company'] = _company(turn, payload, company)
    if _SLANG.search(jp):
        out['idiom'] = 'Cách gọi anh chàng, kiểm tra trước khi coi là tên riêng.'
    if re.search(r'もう一回\s*シタイ', jp):
        out['ellipsis'] = 'Hành động bỏ lửng. Kiểm tra hàm ý từ hội thoại, tránh tự thêm hành động cụ thể.'
    if out and turn.get('source_status') != 'verified':
        out['source_unverified'] = True
    return out


def attach(payload, fits, *, allow_unverified=False):
    segments = []
    for turn in payload['segments']:
        checks = hints(turn, payload, allow_unverified=allow_unverified)
        segments.append(dict(turn, turn_checks=checks) if checks else turn)
    task = dict(payload['task'], utterance_guide=payload['task']['utterance_guide'] + GUIDE)
    if not fits({**payload, 'segments': segments, 'task': task}):
        raise ValueError('Không đủ chỗ cho QA v7.4. Hãy giảm số bóng trong nhóm.')
    payload.update(segments=segments, task=task)


def warnings(turn, text, *, allow_unverified=False):
    from .evidence import eligible_source_status
    if not text or not eligible_source_status(turn.get('source_status'), allow_unverified=allow_unverified) or _QUOTE.search(turn['jp']):
        return []
    checks = turn.get('turn_checks', {})
    vi = unicodedata.normalize('NFC', text).casefold()
    jp = re.sub(r'\s+', '', turn['jp'])
    flags = []
    if 'possible_switch_at' in checks or ('switch_at' in checks and
            re.search('ダメだったら|だめだったら', jp) and re.search(r'\b(nếu|thì|giá mà)\b', vi)):
        flags.append('listener_switch')
    company = checks.get('company')
    if company:
        if company.get('reading_unresolved'):
            flags.append('company_reading')
        elif not _contains(vi, company['reading']):
            flags.append('company_spelling')
        if '自動車で' in jp and '営業' in jp and re.search(r'\b(bằng|lái|đi) (xe|ô tô)', vi):
            flags.append('company_work')
    if 'idiom' in checks and re.search(r'\b(cô|chị|nàng|toppoi|topoi|gái)\b', vi):
        flags.append('slang_person')
    if 'ellipsis' in checks and re.search(r'\b(gọi|điện thoại|alo) lại\b', vi):
        flags.append('elliptical_action')
    if re.fullmatch(r'あ?あの[おぉォー…．.]*', jp) and 'xin lỗi' in vi:
        flags.append('hesitation')
    return flags
