"""Python mirror of the lettering planner in scripts/core.jsxinc.

Photoshop does the real typesetting; this module reproduces the planner so that
fit can be estimated without Photoshop (auto-shorten, QA, previews). The two
implementations are kept in step by tests/test_layout_plan_parity.py.

Three-tier layout scoring architecture (P4-A):
1. Hard constraints: line width <= balloon band width, glyph/bounds fit,
   preservation of authored manual line breaks and native editable text layers.
2. Semantic scoring: clause boundaries, Vietnamese compounds & algorithmic
   reduplication, function-word dangling guard, proper-name/title binding
   (evaluated on pre-uppercase source tokens), number+unit binding, and
   sentence-final particle orphan protection.
3. Visual scoring: line raggedness, font size maximization, smoothing,
   centering, vertical shift, and balloon fill utilization.

Attribution (MIT License):
Portions of the general Vietnamese compound vocabulary and linguistic break
categories are adapted from surinatheworld/lilybeta (`app/core/vi_words.py`,
commit `3f75b9b`), Copyright (c) 2026 surinatheworld, licensed under the MIT
License (permission granted with attribution and license notice preserved).
"""
import math
import re

# Tuned via sensitivity analysis on non-held-out development data (W2b_s0.80).
SEMANTIC_WEIGHTS = {
    'clause': 0.15,
    'func': 0.50,
    'compound': 0.60,
    'name': 0.60,
    'num_unit': 0.60,
    'particle': 0.65,
    'quality_scale': 0.80,
}

FUNCTION_WORDS = frozenset((
    'và', 'của', 'với', 'cho', 'từ', 'để', 'về', 'là', 'một', 'các', 'những', 'tự',
    'ở', 'tại', 'trong', 'trên', 'dưới', 'như', 'bằng', 'rằng', 'nếu', 'vì', 'bị',
    'sẽ', 'đã', 'đang', 'rất', 'hãy', 'đừng', 'chớ', 'không', 'chẳng', 'chả', 'mỗi', 'mọi', 'cái', 'mà',
))
FINAL_PARTICLES = frozenset((
    'ạ', 'à', 'ừ', 'nhé', 'nha', 'nhỉ', 'hả', 'hở', 'hử', 'chứ', 'đấy', 'đây', 'đó',
    'vậy', 'thế', 'đi', 'nào', 'thôi', 'cơ', 'kìa', 'luôn', 'chưa', 'không', 'nữa', 'quá', 'lên', 'mà', 'nè',
))
TITLE_WORDS = frozenset((
    'ông', 'bà', 'anh', 'chị', 'em', 'cô', 'chú', 'bác', 'cậu', 'bé', 'thầy', 'ngài', 'lão',
    'sĩ', 'đốc', 'trưởng', 'phó', 'sư', 'vua',
))
UNIT_WORDS = frozenset((
    'yên', 'đồng', 'đô', 'triệu', 'tỷ', 'tỉ', 'nghìn', 'ngàn', 'vạn', 'trăm',
    'tháng', 'năm', 'ngày', 'tuần', 'giờ', 'phút', 'giây', 'lần', 'tuổi',
    'người', 'vị', 'món', 'phần', 'cái', 'chiếc', 'con', 'chén', 'bát', 'ly', 'đĩa',
    'tầng', 'phòng', 'bước', 'mét', 'km', 'cm', 'mm', 'kg', 'g', 'ml', 'lít', '%',
))
ORDINAL_HEADS = frozenset(('thế', 'kỷ', 'tầng', 'chương', 'tập', 'phần', 'số', 'phòng', 'bàn', 'hạng', 'loại'))
NUM_WORDS = frozenset((
    'một', 'hai', 'ba', 'bốn', 'năm', 'sáu', 'bảy', 'tám', 'chín', 'mười',
    'vài', 'mấy', 'nửa', 'cả', 'chục', 'trăm', 'nghìn', 'ngàn', 'vạn', 'triệu', 'tỷ',
))

# General Vietnamese multi-syllable compounds (domain-neutral; partially adapted
# from surinatheworld/lilybeta app/core/vi_words.py, MIT License, Copyright (c) 2026 surinatheworld).
VI_COMPOUNDS = frozenset((
    'cảm ơn', 'cám ơn', 'xin lỗi', 'xin chào', 'tạm biệt', 'nhất định', 'trân trọng', 'kiểm soát',
    'khoảnh khắc', 'nhỏ bé', 'to lớn', 'tất nhiên', 'dĩ nhiên', 'tuyệt vời', 'bình tĩnh', 'cẩn thận',
    'nguy hiểm', 'quan trọng', 'nghiêm túc', 'thoải mái', 'an toàn', 'thật sự', 'thực sự', 'chắc chắn',
    'hiển nhiên', 'đương nhiên', 'hình như', 'có lẽ', 'bất ngờ', 'ngạc nhiên', 'hoảng hốt', 'hoảng sợ',
    'lo lắng', 'bối rối', 'xấu hổ', 'ngại ngùng', 'ngượng ngùng', 'vui vẻ', 'hạnh phúc', 'buồn bã',
    'cô đơn', 'tức giận', 'giận dỗi', 'thất vọng', 'hy vọng', 'hi vọng', 'tin tưởng', 'tin cậy',
    'tôn trọng', 'ngưỡng mộ', 'quyết định', 'lựa chọn', 'chuẩn bị', 'giải thích', 'hiểu lầm', 'hiểu biết',
    'nhầm lẫn', 'nhận ra', 'phát hiện', 'thay đổi', 'tiếp tục', 'bắt đầu', 'kết thúc', 'dừng lại',
    'trở lại', 'quay lại', 'trở về', 'quay về', 'đi về', 'về nhà', 'ra ngoài', 'vào trong', 'hoàn thành',
    'thành công', 'thất bại', 'chiến thắng', 'chiến đấu', 'bảo vệ', 'giúp đỡ', 'cố gắng', 'nỗ lực',
    'chăm chỉ', 'khó khăn', 'khó chịu', 'dễ chịu', 'dễ dàng', 'dễ thương', 'đáng yêu', 'xinh đẹp',
    'đơn giản', 'phức tạp', 'đặc biệt', 'bình thường', 'kỳ lạ', 'kì lạ', 'lạ lùng', 'bí mật', 'sự thật',
    'dối trá', 'nói dối', 'lừa dối', 'vô nghĩa', 'vô ích', 'có ích', 'đáng sợ', 'đáng ghét', 'đáng tiếc',
    'kinh khủng', 'tồi tệ', 'tuyệt đối', 'hoàn hảo', 'hoàn toàn', 'vừa nãy', 'hồi nãy', 'lúc nãy',
    'bây giờ', 'từ giờ', 'lúc này', 'lúc đó', 'khi nào', 'bao giờ', 'lúc nào', 'sau này', 'trước đây',
    'hôm nay', 'hôm qua', 'ngày mai', 'tối nay', 'sáng nay', 'chiều nay', 'đêm nay', 'năm nay',
    'tuần sau', 'lần sau', 'lần này', 'lần đầu', 'ngày xưa', 'sáng sớm', 'buổi sáng', 'buổi trưa',
    'buổi chiều', 'buổi tối', 'ban đêm', 'nửa đêm', 'mọi người', 'mọi thứ', 'mọi chuyện', 'tất cả',
    'người ta', 'chúng ta', 'chúng tôi', 'chúng mình', 'bọn mình', 'bọn tôi', 'tụi mình', 'tụi tớ',
    'các cậu', 'các bạn', 'cậu ấy', 'cô ấy', 'anh ấy', 'chị ấy', 'em ấy', 'ông ấy', 'bà ấy', 'bạn ấy',
    'hắn ta', 'cô ta', 'anh ta', 'ai đó', 'gì đó', 'đâu đó', 'cái gì', 'chuyện gì', 'việc gì',
    'điều gì', 'thứ gì', 'cái đó', 'cái này', 'chỗ này', 'chỗ đó', 'ở đây', 'ở đó', 'đằng kia',
    'đằng ấy', 'đằng sau', 'phía trước', 'phía sau', 'phía trên', 'phía dưới', 'bên cạnh', 'bên trong',
    'bên ngoài', 'xung quanh', 'khắp nơi', 'thế nào', 'tại sao', 'vì sao', 'bởi vì', 'tại vì', 'cho nên',
    'vì vậy', 'nhưng mà', 'thế nhưng', 'tuy nhiên', 'nếu như', 'giá như', 'mặc dù', 'dù sao', 'dù vậy',
    'thế thì', 'vậy thì', 'thì ra', 'hóa ra', 'hoá ra', 'rốt cuộc', 'cuối cùng', 'đầu tiên', 'như vậy',
    'như thế', 'thế này', 'thế kia', 'như này', 'như kia', 'không thể', 'có thể', 'không sao', 'không phải',
    'phải không', 'đúng không', 'đúng vậy', 'đúng rồi', 'cũng được', 'được rồi', 'thôi nào', 'đi thôi',
    'biết đâu', 'lẽ nào', 'chẳng lẽ', 'thực ra', 'thật ra', 'thật tình', 'nói thật', 'nói chung',
    'ví dụ', 'chẳng hạn', 'vốn dĩ', 'bao nhiêu', 'mấy giờ', 'một chút', 'một lát', 'một lúc', 'một lần',
    'một mình', 'một ngày', 'chút xíu', 'quá đáng', 'rất nhiều', 'đôi khi', 'thỉnh thoảng', 'luôn luôn',
    'mãi mãi', 'ít khi', 'có khi', 'sau khi', 'trước khi', 'trong khi', 'trong lúc', 'cho đến', 'cho tới',
    'mãi đến', 'đến nỗi', 'đến mức', 'hơn nữa', 'ngoài ra', 'thêm nữa', 'còn nữa', 'vẫn còn', 'vẫn chưa',
    'đã từng', 'sắp sửa', 'vừa mới', 'mới đây', 'gần đây', 'sớm muộn', 'mau chóng', 'nhanh chóng',
    'lập tức', 'đột nhiên', 'bỗng nhiên', 'tự nhiên', 'cố ý', 'vô tình', 'tình cờ', 'ngẫu nhiên',
    'may mắn', 'xui xẻo', 'không may', 'gia đình', 'bố mẹ', 'cha mẹ', 'ba mẹ', 'ông bà', 'vợ chồng',
    'anh trai', 'chị gái', 'em gái', 'em trai', 'bạn bè', 'bạn thân', 'bạn gái', 'bạn trai', 'người yêu',
    'người lạ', 'cô gái', 'chàng trai', 'con gái', 'con trai', 'cô bé', 'cậu bé', 'trẻ con', 'phụ nữ',
    'đàn ông', 'con người', 'thiếu nữ', 'tiểu thư', 'công chúa', 'hoàng tử', 'đức vua', 'nữ hoàng',
    'đồng đội', 'đồng minh', 'kẻ thù', 'thầy giáo', 'cô giáo', 'giáo viên', 'học sinh', 'sinh viên',
    'bác sĩ', 'cảnh sát', 'đầu bếp', 'nhà hàng', 'khách sạn', 'cửa hàng', 'siêu thị', 'công viên',
    'bệnh viện', 'trường học', 'lớp học', 'công ty', 'thành phố', 'đất nước', 'thế giới', 'vũ trụ',
    'bầu trời', 'mặt trời', 'mặt trăng', 'ngôi sao', 'thời tiết', 'thời gian', 'thời điểm', 'thời kỳ',
    'tương lai', 'quá khứ', 'hiện tại', 'ký ức', 'kỷ niệm', 'giấc mơ', 'ước mơ', 'giấc ngủ', 'sức mạnh',
    'sức khỏe', 'sức khoẻ', 'khả năng', 'cơ hội', 'lý do', 'lí do', 'nguyên nhân', 'kết quả', 'mục tiêu',
    'nhiệm vụ', 'kế hoạch', 'tình hình', 'tình trạng', 'cảm giác', 'cảm thấy', 'cảm xúc', 'tình cảm',
    'tình yêu', 'trái tim', 'tâm trạng', 'tâm tư', 'tính cách', 'thái độ', 'hành động', 'lời nói',
    'lời hứa', 'hứa hẹn', 'câu chuyện', 'nói chuyện', 'trò chuyện', 'lắng nghe', 'trả lời', 'câu hỏi',
    'suy nghĩ', 'ý nghĩ', 'ý kiến', 'ý tưởng', 'vấn đề', 'chuyện này', 'chuyện đó', 'việc này', 'việc đó',
    'người này', 'người đó', 'nơi này', 'nơi đó', 'làm việc', 'công việc', 'sai lầm', 'lỗi lầm',
    'trách nhiệm', 'cơ thể', 'khuôn mặt', 'đôi mắt', 'mái tóc', 'bàn tay', 'đôi tay', 'giọng nói',
    'nụ cười', 'mỉm cười', 'nước mắt', 'khóc lóc', 'buồn ngủ', 'mệt mỏi', 'đói bụng', 'chăm sóc',
    'nghỉ ngơi', 'thư giãn', 'điện thoại', 'tin nhắn', 'máy tính', 'trò chơi', 'âm nhạc', 'bài hát',
    'chính xác', 'nhanh lên', 'từ từ', 'chậm lại', 'im lặng', 'yên lặng', 'bâng khuâng', 'khoan đã', 'chờ chút',
    'chờ đã', 'đợi đã', 'đợi chút', 'trời ơi', 'chết tiệt', 'khốn kiếp', 'chính mình', 'bản thân',
    'thân thiết', 'quen thuộc', 'làm quen', 'quen biết', 'toàn bộ', 'toàn thân', 'thật lòng', 'thành thật',
    'chân thành', 'từ trước', 'ngồi xuống', 'đứng dậy', 'đứng lên', 'nằm xuống', 'trưởng thành',
    'lớn lên', 'chịu đựng', 'tha thứ', 'xin phép', 'làm phiền', 'phiền phức', 'rắc rối', 'yên tâm',
    'an tâm', 'cảm động', 'xúc động', 'tự do', 'nhân vật', 'công bằng', 'sư phụ', 'đệ tử', 'rõ ràng',
    'cả hai', 'phân biệt', 'quan hệ', 'sẵn sàng', 'giải quyết', 'cùng nhau', 'sống chung',
    'phục vụ', 'giám đốc', 'tai nạn', 'giao thông', 'địa phương', 'hội nghị', 'xử lý', 'thế kỷ',
    'chính phủ', 'nghị sĩ', 'quốc hội', 'chủ tịch', 'rác thải', 'công nghiệp', 'nông nghiệp', 'lâm nghiệp',
    'phương pháp', 'vũ lực', 'bạo lực', 'khả nghi', 'nghi ngờ', 'nhất thời', 'tạm thời', 'đặc sản',
    'bắt cóc', 'hợp tác', 'cạnh tranh', 'đầu tư', 'tài sản', 'bất động', 'động sản', 'cá nhân', 'công cộng',
    'thực tế', 'chi tiết', 'điều kiện', 'tiêu chuẩn', 'chất lượng', 'số lượng', 'tự hào', 'tự tin',
    'độc lập', 'công lý', 'pháp luật', 'quyền lực', 'nghĩa vụ', 'quyền lợi', 'lợi ích', 'ăn vạ',
    'đồ dùng', 'dời lịch', 'tổ chức', 'hệ thống', 'môi trường', 'xã hội', 'kinh tế', 'chính trị',
    'văn hóa', 'lịch sử', 'khoa học', 'kỹ thuật', 'nghệ thuật', 'thể thao', 'giáo dục', 'y tế', 'quân đội',
    'tòa án', 'nhà nước', 'địa điểm', 'khu vực', 'phản ứng', 'ảnh hưởng', 'phát triển', 'xây dựng',
    'bảo đảm', 'đảm bảo', 'duy trì', 'cải thiện', 'nâng cao', 'tăng cường', 'giảm thiểu', 'hoạt động',
    'quản lý', 'nhân viên', 'đồng nghiệp', 'khách hàng', 'bữa sáng', 'bữa trưa', 'bữa tối', 'nấu ăn',
    'món ăn', 'đồ ăn', 'thức ăn', 'ăn uống', 'uống nước',
    'lão già', 'ông già', 'bà già', 'ông nội', 'bà nội', 'ông ngoại', 'bà ngoại', 'hiệu trưởng',
    'trực thuộc', 'đại học', 'trung học', 'tiểu học', 'mẫu giáo', 'nhà trẻ', 'phúc lợi', 'cơ sở',
    'hội thao', 'người thân', 'gia tài', 'tài năng', 'thiên tài', 'di sản', 'thừa kế', 'thuyết phục',
    'ép buộc', 'tận mắt', 'chứng kiến', 'nối nghiệp', 'học hành', 'đứng đầu', 'giải nhất', 'bận rộn',
    'dụng cụ', 'thỏa thuận', 'thoả thuận', 'đồng ý', 'liên lạc', 'tự xưng', 'bữa ăn', 'nguyên liệu',
    'chế biến', 'ẩm thực', 'bếp trưởng', 'phụ bếp', 'thực đơn', 'khẩu vị', 'hương vị', 'đạo diễn',
    'sản xuất', 'chương trình', 'phóng viên', 'nhà báo', 'tờ báo', 'bệnh nhân', 'phẫu thuật',
    'thuốc men', 'tội nghiệp', 'đáng thương',
))

SMOOTHING = (.97, .94, .91, .88, .85, .82, .79, .76, .73, .70, .67, .64, .61, .58)
SAFE_MICRO_LEADING_FLOOR = 1.12
_OPEN = re.compile('[“‘(]')
_CLOSE = re.compile('[”’)]')
_OPEN_END = re.compile('[“‘(]$')
_PUNCT_STRIP = '.,!?;:…"\'“”‘’()[]«»—–-'
_CLAUSE_END = frozenset(',.!?;:…')
_HYPHEN_SPLIT = re.compile(
    r'^([^\s\u2013\u2014-]*[A-Za-z\u00c0-\u024f\u1e00-\u1eff]{2,}[\u2013\u2014-])([A-Za-z\u00c0-\u024f\u1e00-\u1eff]{2,}[^\s\u2013\u2014-]*)$'
    r'|^([^\s\u2013\u2014-]*[A-Za-z\u00c0-\u024f\u1e00-\u1eff]{2,})([\u2013\u2014-]{2,}[.!?\u2026\u201d\u2019)]*)$'
)
_EMERGENCY_SEP_SPLIT = re.compile(
    r'^([^\s\u2013\u2014/-]*[A-Za-z0-9\u00c0-\u024f\u1e00-\u1eff]+[\u2013\u2014/-])([A-Za-z0-9\u00c0-\u024f\u1e00-\u1eff].*)$'
)
_EMERGENCY_PUNCT_SPLIT = re.compile(
    r'^([^\s]*[A-Za-z0-9\u00c0-\u024f\u1e00-\u1eff](?:[,;:\u2026]+|\.{2,}|[!?]{2,}))([\u201c\u2018"(]?[A-Za-z0-9\u00c0-\u024f\u1e00-\u1eff]{2,}.*)$'
)
_ONSET_RE = re.compile(r'^(ngh|ng|gh|gi|kh|nh|ph|th|tr|ch|qu|[bcdđghklmnpqrstvx])?')
_VOWEL_RE = re.compile(r'[aăâeêioôơuưy]')
_ALPHA_RE = re.compile(r'^[a-z\u00e0-\u024f\u1e00-\u1eff]+$')
_NUM_TOKEN_RE = re.compile(r'^[$€£¥₫]?\d+(?:[.,]\d+)?%?$')
_PLAIN_NUM_RE = re.compile(r'^\d+(?:[.,]\d+)?%?$')
_UPPER_CHAR_RE = re.compile(r'[A-Z\u00c0-\u00d6\u00d8-\u00de\u0102\u0110\u0128\u0168\u01a0\u01af\u1ea0-\u1ef8]')
_LOWER_CHAR_RE = re.compile(r'[a-z\u00e0-\u00f6\u00f8-\u00ff\u0103\u0111\u0129\u0169\u01a1\u01b0\u1ea1-\u1ef9]')

# Mirrorable 1-to-1 Vietnamese tone-strip & register maps (identical in Python and ES3).
_VI_TONE_BASE = {
    'á': ('a', True), 'à': ('a', False), 'ả': ('a', True), 'ã': ('a', True), 'ạ': ('a', True),
    'ắ': ('ă', True), 'ằ': ('ă', False), 'ẳ': ('ă', True), 'ẵ': ('ă', True), 'ặ': ('ă', True),
    'ấ': ('â', True), 'ầ': ('â', False), 'ẩ': ('â', True), 'ẫ': ('â', True), 'ậ': ('â', True),
    'é': ('e', True), 'è': ('e', False), 'ẻ': ('e', True), 'ẽ': ('e', True), 'ẹ': ('e', True),
    'ế': ('ê', True), 'ề': ('ê', False), 'ể': ('ê', True), 'ễ': ('ê', True), 'ệ': ('ê', True),
    'í': ('i', True), 'ì': ('i', False), 'ỉ': ('i', True), 'ĩ': ('i', True), 'ị': ('i', True),
    'ó': ('o', True), 'ò': ('o', False), 'ỏ': ('o', True), 'õ': ('o', True), 'ọ': ('o', True),
    'ố': ('ô', True), 'ồ': ('ô', False), 'ổ': ('ô', True), 'ỗ': ('ô', True), 'ộ': ('ô', True),
    'ớ': ('ơ', True), 'ờ': ('ơ', False), 'ở': ('ơ', True), 'ỡ': ('ơ', True), 'ợ': ('ơ', True),
    'ú': ('u', True), 'ù': ('u', False), 'ủ': ('u', True), 'ũ': ('u', True), 'ụ': ('u', True),
    'ứ': ('ư', True), 'ừ': ('ư', False), 'ử': ('ư', True), 'ữ': ('ư', True), 'ự': ('ư', True),
    'ý': ('y', True), 'ỳ': ('y', False), 'ỷ': ('y', True), 'ỹ': ('y', True), 'ỵ': ('y', True),
}
_VI_NFD_COMPOSE = {
    'a\u0300': 'à', 'a\u0301': 'á', 'a\u0303': 'ã', 'a\u0309': 'ả', 'a\u0323': 'ạ',
    'a\u0306': 'ă', 'a\u0302': 'â',
    'ă\u0300': 'ằ', 'ă\u0301': 'ắ', 'ă\u0303': 'ẵ', 'ă\u0309': 'ẳ', 'ă\u0323': 'ặ',
    'â\u0300': 'ầ', 'â\u0301': 'ấ', 'â\u0303': 'ẫ', 'â\u0309': 'ẩ', 'â\u0323': 'ậ',
    'e\u0300': 'è', 'e\u0301': 'é', 'e\u0303': 'ẽ', 'e\u0309': 'ẻ', 'e\u0323': 'ẹ',
    'e\u0302': 'ê',
    'ê\u0300': 'ề', 'ê\u0301': 'ế', 'ê\u0303': 'ễ', 'ê\u0309': 'ể', 'ê\u0323': 'ệ',
    'i\u0300': 'ì', 'i\u0301': 'í', 'i\u0303': 'ĩ', 'i\u0309': 'ỉ', 'i\u0323': 'ị',
    'o\u0300': 'ò', 'o\u0301': 'ó', 'o\u0303': 'õ', 'o\u0309': 'ỏ', 'o\u0323': 'ọ',
    'o\u0302': 'ô', 'o\u031b': 'ơ',
    'ô\u0300': 'ồ', 'ô\u0301': 'ố', 'ô\u0303': 'ỗ', 'ô\u0309': 'ổ', 'ô\u0323': 'ộ',
    'ơ\u0300': 'ờ', 'ơ\u0301': 'ớ', 'ơ\u0303': 'ỡ', 'ơ\u0309': 'ở', 'ơ\u0323': 'ợ',
    'u\u0300': 'ù', 'u\u0301': 'ú', 'u\u0303': 'ũ', 'u\u0309': 'ủ', 'u\u0323': 'ụ',
    'u\u031b': 'ư',
    'ư\u0300': 'ừ', 'ư\u0301': 'ứ', 'ư\u0303': 'ữ', 'ư\u0309': 'ử', 'ư\u0323': 'ự',
    'y\u0300': 'ỳ', 'y\u0301': 'ý', 'y\u0303': 'ỹ', 'y\u0309': 'ỷ', 'y\u0323': 'ỵ',
}
_VI_COMBINING = frozenset('\u0300\u0301\u0302\u0303\u0306\u0309\u031b\u0323')


def _to_vi_nfc_lower(text):
    """Fold Vietnamese NFD combining sequences into lowercase NFC (pure-ES3 parity)."""
    s = text.lower()
    out = []
    for ch in s:
        if ch in _VI_COMBINING and out:
            merged = _VI_NFD_COMPOSE.get(out[-1] + ch)
            if merged:
                out[-1] = merged
                continue
        out.append(ch)
    return ''.join(out)


def _bare(word):
    return _to_vi_nfc_lower(word).strip(_PUNCT_STRIP)


def _has_trailing_punct(word):
    return word.rstrip('"\'”’)') != word.rstrip(_PUNCT_STRIP)


def _has_leading_punct(word):
    return word.lstrip('"\'“‘(') != word.lstrip(_PUNCT_STRIP)


def _ends_clause(word):
    trimmed = word.rstrip('"\'”’)')
    return bool(trimmed) and trimmed[-1] in _CLAUSE_END


def _is_title_case(word):
    # Normalize NFD combining marks for case inspection without lowercasing
    stripped = word.strip(_PUNCT_STRIP)
    if len(stripped) < 2:
        return False
    first = stripped[0]
    if not _UPPER_CHAR_RE.match(first):
        return False
    # Require at least one lowercase letter so ALL-CAPS tokens are not mistaken for proper names
    return bool(_LOWER_CHAR_RE.search(stripped[1:]))


def _strip_vi_tones(syllable):
    out = []
    trac = False
    for ch in syllable:
        entry = _VI_TONE_BASE.get(ch)
        if entry:
            out.append(entry[0])
            if entry[1]:
                trac = True
        else:
            out.append(ch)
    return ''.join(out), trac


def is_vi_reduplication(a, b):
    """Algorithmic Vietnamese reduplication check with tone-harmony false-positive guard."""
    if len(a) < 2 or len(b) < 2 or not _ALPHA_RE.match(a) or not _ALPHA_RE.match(b):
        return False
    if a == b:
        return True
    if (a in FUNCTION_WORDS or b in FUNCTION_WORDS or a in FINAL_PARTICLES or b in FINAL_PARTICLES
            or a in NUM_WORDS or b in NUM_WORDS or a in UNIT_WORDS or b in UNIT_WORDS
            or a in TITLE_WORDS or b in TITLE_WORDS):
        return False
    pa, trac_a = _strip_vi_tones(a)
    pb, trac_b = _strip_vi_tones(b)
    if trac_a != trac_b:
        return False
    if not _VOWEL_RE.search(pa) or not _VOWEL_RE.search(pb):
        return False
    ha = _ONSET_RE.match(pa).group(0)
    hb = _ONSET_RE.match(pb).group(0)
    ra, rb = pa[len(ha):], pb[len(hb):]
    return len(ra) >= 2 and ra == rb and ha != hb


def _is_joined(left, right):
    if _has_trailing_punct(left) or _has_leading_punct(right):
        return False
    a, b = _bare(left), _bare(right)
    return (f'{a} {b}' in VI_COMPOUNDS) or is_vi_reduplication(a, b)


def _is_num_unit(left, right):
    if _has_trailing_punct(left) or _has_leading_punct(right):
        return False
    a, b = _bare(left), _bare(right)
    if (bool(_NUM_TOKEN_RE.match(a)) or a in NUM_WORDS) and b in UNIT_WORDS:
        return True
    if a in ORDINAL_HEADS and bool(_PLAIN_NUM_RE.match(b)):
        return True
    return False


def _is_proper_pair(left_src, right_src, is_first_tok):
    if _has_trailing_punct(left_src) or _has_leading_punct(right_src):
        return False
    if not _is_title_case(right_src):
        return False
    if (not is_first_tok) and _is_title_case(left_src):
        return True
    if _bare(left_src) in TITLE_WORDS:
        return True
    return False


def _emergency_split_token(word):
    """Split a token at internal hyphens/dashes/slashes/punctuation without stranding trailing marks."""
    parts = []
    cur = word
    for _ in range(6):
        m = _EMERGENCY_SEP_SPLIT.match(cur)
        if m:
            parts.append(m.group(1))
            cur = m.group(2)
            continue
        m = _EMERGENCY_PUNCT_SPLIT.match(cur)
        if m:
            parts.append(m.group(1))
            cur = m.group(2)
            continue
        m = _HYPHEN_SPLIT.match(cur)
        if m:
            parts.append(m.group(1) or m.group(3))
            cur = m.group(2) or m.group(4)
            continue
        break
    parts.append(cur)
    return parts


def _tokenize_paragraph(p, emergency_split=False):
    raw = p.strip().split() or ['']
    tokens, glue = [], []
    for w in raw:
        if emergency_split:
            parts = _emergency_split_token(w)
            for idx, part in enumerate(parts):
                tokens.append(part)
                glue.append(idx + 1 < len(parts))
            continue
        m = _HYPHEN_SPLIT.match(w)
        if m:
            tokens.append(m.group(1) or m.group(3))
            glue.append(True)
            tokens.append(m.group(2) or m.group(4))
            glue.append(False)
        else:
            tokens.append(w)
            glue.append(False)
    return tokens, glue


def wrap_scored(paragraphs, widths, measure, source_paragraphs=None, emergency_split=False):
    """Three-tier line breaking: hard width fit + semantic cost + visual raggedness.

    Returns (quality_cost, lines) or None. When `source_paragraphs` is given
    (pre-uppercase source text), proper-name detection inspects original casing
    while measuring widths on `paragraphs`.
    """
    words, glues = [], []
    for p in paragraphs:
        ws, gs = _tokenize_paragraph(p, emergency_split=emergency_split)
        words.append(ws)
        glues.append(gs)
    src_words = None
    if source_paragraphs and len(source_paragraphs) == len(paragraphs):
        candidate_src = []
        ok_src = True
        for i, sp in enumerate(source_paragraphs):
            sws, _ = _tokenize_paragraph(sp, emergency_split=emergency_split)
            if len(sws) != len(words[i]):
                ok_src = False
                break
            candidate_src.append(sws)
        if ok_src:
            src_words = candidate_src

    opened = []
    for ws in words:
        depth = 0
        row = [0]
        for w in ws:
            depth += len(_OPEN.findall(w)) - len(_CLOSE.findall(w))
            row.append(max(0, depth))
        opened.append(row)

    w_clause = SEMANTIC_WEIGHTS['clause']
    w_func = SEMANTIC_WEIGHTS['func']
    w_comp = SEMANTIC_WEIGHTS['compound']
    w_name = SEMANTIC_WEIGHTS['name']
    w_num = SEMANTIC_WEIGHTS['num_unit']
    w_part = SEMANTIC_WEIGHTS['particle']
    q_scale = SEMANTIC_WEIGHTS['quality_scale']
    memo = {}

    def solve(row, par, start):
        if row == len(widths):
            return (0.0, 0.0, []) if par == len(words) else None
        if par >= len(words) or widths[row] <= 0:
            return None
        key = (row, par, start)
        if key in memo:
            return memo[key]
        best = None
        content = ''
        for end in range(start, len(words[par])):
            sep = '' if (end == start or glues[par][end - 1]) else ' '
            content += sep + words[par][end]
            width = measure(content)
            if width > widths[row]:
                break
            nxt = end + 1 == len(words[par])
            tail = solve(row + 1, par + 1 if nxt else par, 0 if nxt else end + 1)
            if not tail:
                continue
            row_w = widths[row]
            if len(widths) >= 3 and (row == 0 or row == len(widths) - 1):
                cap_w = row_w * .84
                if width <= cap_w:
                    rag = ((cap_w - width) / row_w) ** 2
                else:
                    rag = .45 * (((width - cap_w) / row_w) ** 2)
            else:
                rag = ((row_w - width) / row_w) ** 2
            sem = 0.0
            raw = words[par][end]
            last = _to_vi_nfc_lower(raw).rstrip('.,!?;:…')
            if not nxt:
                right = words[par][end + 1]
                before = words[par][end - 1] if end > start else ''
                src_l = src_words[par][end] if src_words else raw
                src_r = src_words[par][end + 1] if src_words else right
                if glues[par][end]:
                    sem += .55
                if _ends_clause(raw):
                    rag = max(0.0, rag - w_clause)
                else:
                    if _is_joined(raw, right):
                        sem += w_comp
                    if _is_proper_pair(src_l, src_r, end == 0):
                        sem += w_name
                    if _is_num_unit(raw, right):
                        sem += w_num
                    if (_bare(raw) in FUNCTION_WORDS
                            and not _has_trailing_punct(raw)
                            and not _has_leading_punct(right)):
                        if not (before and _is_joined(before, raw)):
                            sem += w_func
                if _OPEN_END.search(raw):
                    sem += 2.0
                if raw in ('…', '...'):
                    sem += 1.0
                if opened[par][end + 1] > 0:
                    sem += .4
                if (end + 1 == len(words[par]) - 1
                        and len(words[par]) >= 3
                        and not _has_trailing_punct(raw)
                        and _bare(right) in FINAL_PARTICLES):
                    # Avoid double-counting with the next row's single-word orphan penalty
                    # (+0.50 for <=3 chars, +0.08 for >3 chars) so every stranded final
                    # particle carries a uniform total semantic penalty of w_part.
                    next_orphan = .5 if len(_bare(right)) <= 3 else .08
                    sem += max(0.0, w_part - next_orphan)
            if end == start and len(words[par]) > 1:
                bare_l = re.sub('[“”‘’"()]', '', last)
                sem += .5 if len(bare_l) <= 3 else .08
            dp_cost = tail[0] + rag + sem
            q_cost = tail[1] + rag + sem * q_scale
            if best is None or dp_cost < best[0]:
                best = (dp_cost, q_cost, [content] + tail[2])
        memo[key] = best
        return best

    solved = solve(0, 0, 0)
    return (solved[1], solved[2]) if solved else None


def plan_layout(shape, paragraphs, unit_width, ref_ratio, o):
    """Largest readable size for `paragraphs` inside `shape` (rows of [y, left, right])."""
    if o.get('autoLayout') and not o.get('lineCount'):
        ranked = layout_candidates(shape, paragraphs, unit_width, ref_ratio, o)
        return ranked[0] if ranked else None
    rows = {r[0]: r for r in shape['rows']}
    area = sum(r[2] - r[1] for r in shape['rows'])
    max_width = max(r[2] - r[1] for r in shape['rows'])
    cx0, cy0 = shape['center']
    body = [r[0] for r in shape['rows'] if r[2] - r[1] >= max_width * .5]
    if body:
        cy0 = (min(body) + max(body) + 1) / 2
    weights = [(r, r[2] - r[1]) for r in shape['rows'] if r[2] - r[1] >= max_width * .5]
    if weights:
        cx0 = sum((r[1] + r[2]) / 2 * w for r, w in weights) / sum(w for _, w in weights)
    bw, bh = shape['box'][2], shape['box'][3]

    def span(top, bottom):
        lo, hi = math.floor(top), math.ceil(bottom)
        left, right = -math.inf, math.inf
        if hi <= lo:
            return None
        for y in range(lo, hi):
            r = rows.get(y)
            if not r:
                return None
            left = max(left, r[1])
            right = min(right, r[2])
        return (left, right) if right > left else None

    total = sum(unit_width(p.strip()) for p in paragraphs)
    step_y = max(1, bh * .01)
    shifts = [b * step_y for b in (0, -1, 1, -2, 2, -3, 3, -4, 4, -5, 5)]
    leading = o['leading']
    single_para = len(paragraphs) == 1

    def try_at(size, n, dy):
        rh = ref_ratio * size
        lead = size * leading
        acc = o.get('accRatio', ref_ratio * .78) * size
        cap = o.get('capRatio', ref_ratio * .56) * size
        top0 = cy0 + dy - acc - (n - 1) * lead / 2 + cap / 2
        if o.get('compactPad'):
            pad = min(max(1.0, size * .05), max(1.0, max_width * .02))
        else:
            pad = min(max(2.0, size * .12), max(2.0, max_width * .04))
        spans, widths = [], []
        total_width = 0
        for row in range(n):
            sp = span(top0 + row * lead, top0 + row * lead + rh)
            if not sp or sp[1] - sp[0] - 2 * pad <= 0:
                return None
            spans.append(sp)
            widths.append(sp[1] - sp[0] - 2 * pad)
            total_width += widths[-1]
        wrapped = wrap_scored(
            paragraphs,
            widths,
            lambda t: unit_width(t) * size if t else 0,
            o.get('sourceParagraphs'),
            emergency_split=bool(o.get('emergencySplit')),
        )
        if not wrapped:
            return None
        lines = wrapped[1]
        used = 0
        lo, hi = -math.inf, math.inf
        line_widths = []
        for row, line in enumerate(lines):
            w = unit_width(line) * size
            line_widths.append(w)
            used += w
            lo = max(lo, spans[row][0] + pad + w / 2)
            hi = min(hi, spans[row][1] - pad - w / 2)
        if lo > hi:
            return None
        axis = min(hi, max(lo, cx0))
        if abs(axis - cx0) > .07 * bw:
            return None
        sil = 0.0
        if single_para and len(line_widths) >= 3:
            max_lw = max(1.0, max(line_widths))
            pinch = 0.0
            mid_max = 0.0
            mid_sum = 0.0
            mid_band_max = 0.0
            for idx in range(1, len(line_widths) - 1):
                lw_i = line_widths[idx]
                mid_sum += lw_i
                if lw_i > mid_max:
                    mid_max = lw_i
                if widths[idx] > mid_band_max:
                    mid_band_max = widths[idx]
                nb = min(line_widths[idx - 1], line_widths[idx + 1])
                if lw_i < nb:
                    pinch += (nb - lw_i) / max_lw
            bulge = (max(0.0, line_widths[0] - mid_max * 1.05) + max(0.0, line_widths[-1] - mid_max * 1.05)) / max_lw
            sil = .85 * pinch + .55 * bulge
            # Oval diamond / belly balance bonus: gently reward wider middle lines in
            # tapered oval balloons when silhouette has no pinch or cap bulge.
            cap_band_avg = 0.5 * (widths[0] + widths[-1])
            if pinch == 0.0 and bulge == 0.0 and mid_band_max > cap_band_avg * 1.04:
                mid_avg = mid_sum / (len(line_widths) - 2)
                cap_avg = 0.5 * (line_widths[0] + line_widths[-1])
                if (mid_avg > cap_avg
                        and line_widths[0] <= mid_max and line_widths[-1] <= mid_max
                        and line_widths[0] >= mid_max * 0.42 and line_widths[-1] >= mid_max * 0.42):
                    belly_diff = min(0.30, (mid_avg - cap_avg) / max_lw)
                    cap_sym = 1.0 - min(0.5, abs(line_widths[0] - line_widths[-1]) / max_lw)
                    sil -= 0.22 * belly_diff * cap_sym
        fill = used * rh / max(1, area)
        sparse = o.get('fillWeight', 5) * max(0, o.get('fillTarget', .38) - fill)
        quality = (wrapped[0] / 2.5 + sil + 3 * abs(axis - cx0) / max(1, bw) + 3 * abs(dy) / max(1, bh) + sparse)
        return {'size': size, 'lines': lines, 'dx': axis - cx0, 'dy': dy, 'axis': axis, 'cy': cy0 + dy,
                'top': top0, 'baseline': top0 + acc, 'rh': rh, 'lead': lead, 'usage': used / total_width,
                'quality': quality, 'fill': fill}

    def feasible(size):
        lead = size * leading
        max_lines = min(24, math.floor(bh / lead) + 1)
        nmin = max(1, math.floor(total * size / max(1, bw)))
        for dy in shifts:
            best = None
            for n in range(nmin, min(max_lines, nmin + max(4, math.ceil(nmin * .6))) + 1):
                if o.get('lineCount') and n != o['lineCount']:
                    continue
                c = try_at(size, n, dy)
                if c and (best is None or c['quality'] < best['quality']):
                    best = c
            if best:
                return best
        return None

    best = feasible(o['min'])
    if not best:
        if (not o.get('_microTried')
                and o.get('microRescue', True) is not False
                and o.get('sizePolicy') != 'fixed'
                and _is_micro_bubble_eligible(shape, paragraphs)):
            return plan_micro_bubble_fit(shape, paragraphs, unit_width, ref_ratio, o)
        return None
    top = feasible(o['max'])
    if top:
        best = top
    else:
        low, high = o['min'], o['max']
        while high - low >= .5:
            mid = (low + high) / 2
            r = feasible(mid)
            if r:
                best, low = r, mid
            else:
                high = mid
    fit = best
    best_score = best['quality']
    for factor in SMOOTHING:
        size = fit['size'] * factor
        if size < o['min']:
            break
        alt = feasible(size)
        if alt:
            drop = max(0.0, 1.0 - factor)
            score = alt['quality'] + 1.2 * drop + 6.0 * drop * drop
            if score < best_score:
                best, best_score = alt, score
    if not o.get('_boosted') and o.get('sparseBoost', 0) > 1 and best['fill'] < o.get('sparseFill', 0):
        o2 = dict(o, max=o['max'] * o['sparseBoost'], _boosted=True)
        bigger = plan_layout(shape, paragraphs, unit_width, ref_ratio, o2)
        if bigger and bigger['size'] > best['size'] and bigger['fill'] > best['fill']:
            best = bigger
    return best


def _is_micro_bubble_eligible(shape, paragraphs):
    """True for tiny/narrow bubbles (<75px minor dim) or <=3 short words in narrow balloons."""
    bw, bh = shape['box'][2], shape['box'][3]
    minor = min(bw, bh)
    if minor < 75:
        return True
    if minor >= 100:
        return False
    word_count = 0
    max_wlen = 0
    for p in paragraphs:
        for w in p.strip().split():
            word_count += 1
            if len(w) > max_wlen:
                max_wlen = len(w)
    return 1 <= word_count <= 3 and max_wlen <= 16


def _has_emergency_splittable_tokens(paragraphs):
    for p in paragraphs:
        n_ws, _ = _tokenize_paragraph(p, emergency_split=False)
        e_ws, _ = _tokenize_paragraph(p, emergency_split=True)
        if len(e_ws) > len(n_ws):
            return True
    return False


def plan_micro_bubble_fit(shape, paragraphs, unit_width, ref_ratio, o):
    """Compact rescue planner for tiny/narrow bubbles when standard fit fails.

    Tries tighter horizontal padding, a safe leading floor (>= 1.12 so Vietnamese
    stacked diacritics never collide), and hyphen/punctuation-aware emergency token
    splitting ONLY when normal fit returns None.
    """
    base_cfg = dict(o, _microTried=True)
    normal = plan_layout(shape, paragraphs, unit_width, ref_ratio, base_cfg)
    if normal:
        return normal
    if o.get('sizePolicy') == 'fixed':
        return None

    orig_lead = float(o['leading'])
    safe_base_lead = max(SAFE_MICRO_LEADING_FLOOR, orig_lead)
    lead_steps = [safe_base_lead]
    if safe_base_lead > 1.18:
        lead_steps.append(1.18)
    if safe_base_lead > SAFE_MICRO_LEADING_FLOOR:
        lead_steps.append(SAFE_MICRO_LEADING_FLOOR)

    can_split = _has_emergency_splittable_tokens(paragraphs)
    attempts = []
    for idx, ld in enumerate(lead_steps):
        name = 'compact_pad' if idx == 0 else ('compact_pad_leading_mid' if ld > SAFE_MICRO_LEADING_FLOOR else 'compact_pad_leading')
        attempts.append((name, ld, False))
    if can_split:
        attempts.append(('emergency_split', safe_base_lead, True))
        if safe_base_lead > SAFE_MICRO_LEADING_FLOOR:
            attempts.append(('compact_full', SAFE_MICRO_LEADING_FLOOR, True))

    for strategy, ld, use_split in attempts:
        cfg = dict(o, leading=ld, compactPad=True, emergencySplit=use_split, _microTried=True)
        cfg.pop('_wrapPrep', None)
        cfg.pop('_candidateMemo', None)
        res = plan_layout(shape, paragraphs, unit_width, ref_ratio, cfg)
        if res:
            res = dict(res)
            res['microRescue'] = True
            res['rescueStrategy'] = strategy
            res['leadingRatio'] = ld
            return res
    return None


def layout_candidates(shape, paragraphs, unit_width, ref_ratio, o):
    """Rank the same bounded set used by automatic Photoshop placement."""
    cfg = dict(o, autoLayout=False)
    base = plan_layout(shape, paragraphs, unit_width, ref_ratio, cfg)
    if not base:
        return []
    result = [base]
    seen = {tuple(base['lines'])}
    if not o.get('lineCount'):
        for offset in (1, -1, 2, -2, 3, -3):
            cfg['lineCount'] = len(base['lines']) + offset
            if not 1 <= cfg['lineCount'] <= 24:
                continue
            plan = plan_layout(shape, paragraphs, unit_width, ref_ratio, cfg)
            if plan and tuple(plan['lines']) not in seen:
                seen.add(tuple(plan['lines']))
                result.append(plan)
    largest = max(plan['size'] for plan in result)
    for index, plan in enumerate(result):
        drop = max(0.0, 1.0 - plan['size'] / largest)
        plan['selectionScore'] = plan['quality'] + 1.2 * drop + 6.0 * drop * drop
        plan['candidateOrder'] = index
    result.sort(key=lambda plan: (plan['selectionScore'], plan['candidateOrder']))
    return result


def page_size_cap(sizes, factor, min_size):
    """Lower median x factor, never below the minimum size."""
    if not sizes:
        return None
    ordered = sorted(sizes)
    return max(min_size, factor * ordered[(len(ordered) - 1) // 2])


class FontMeasure:
    """Width/metrics from a TrueType font via Pillow, normalised to size 1."""

    def __init__(self, path, reference=100):
        from PIL import ImageFont
        self.font = ImageFont.truetype(str(path), reference)
        self.reference = reference
        self.cache = {}
        box = self.font.getbbox('ẤỮộgj')
        self.ref_ratio = (box[3] - box[1]) / reference
        base = self.font.getbbox('x', anchor='ls')[3]
        self.acc_ratio = -self.font.getbbox('Ấ', anchor='ls')[1] / reference
        self.cap_ratio = -self.font.getbbox('H', anchor='ls')[1] / reference
        self.baseline = base

    def unit(self, text):
        if text not in self.cache:
            self.cache[text] = self.font.getlength(text) / self.reference
        return self.cache[text]

    def options(self, **extra):
        return dict({'accRatio': self.acc_ratio, 'capRatio': self.cap_ratio}, **extra)


def rect_shape(box):
    x, y, w, h = box
    return {'box': list(box), 'center': [x + w / 2, y + h / 2],
            'rows': [[yy, x, x + w] for yy in range(int(math.floor(y)), int(math.ceil(y + h)))]}
