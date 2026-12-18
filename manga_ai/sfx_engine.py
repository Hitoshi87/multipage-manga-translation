"""Standalone manga SFX scanner, JP->VI scanlation lexicon, and non-destructive placement planner."""
from __future__ import annotations

import copy
import inspect
import math
import re
import unicodedata
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from .engine import read_image
from .tone_screentone import _repeat_vectors

# ---------------------------------------------------------------------------
# Built-in 150+ Japanese -> Vietnamese Manga SFX Lexicon
# ---------------------------------------------------------------------------

_STYLE_DEFAULTS = {
    "culinary": {
        "recommended_mode": "replace",
        "recommended_font_role": "sfx_culinary",
        "stroke_color": [255, 255, 255],
        "fill_color": [24, 20, 18],
    },
    "dramatic": {
        "recommended_mode": "replace",
        "recommended_font_role": "sfx_horror",
        "stroke_color": [255, 255, 255],
        "fill_color": [12, 12, 16],
    },
    "impact": {
        "recommended_mode": "replace",
        "recommended_font_role": "sfx_impact",
        "stroke_color": [255, 255, 255],
        "fill_color": [10, 10, 10],
    },
    "action": {
        "recommended_mode": "replace",
        "recommended_font_role": "sfx_slash",
        "stroke_color": [255, 255, 255],
        "fill_color": [18, 18, 22],
    },
    "motion": {
        "recommended_mode": "replace",
        "recommended_font_role": "sfx_slash",
        "stroke_color": [255, 255, 255],
        "fill_color": [22, 22, 26],
    },
    "emotion": {
        "recommended_mode": "replace",
        "recommended_font_role": "sfx_ambient",
        "stroke_color": [255, 255, 255],
        "fill_color": [30, 30, 34],
    },
    "ambient": {
        "recommended_mode": "replace",
        "recommended_font_role": "sfx_ambient",
        "stroke_color": [255, 255, 255],
        "fill_color": [34, 34, 38],
    },
    "voice": {
        "recommended_mode": "replace",
        "recommended_font_role": "sfx_handwritten",
        "stroke_color": [255, 255, 255],
        "fill_color": [26, 26, 30],
    },
}


def _e(
    vi_sfx: str,
    vi_gloss: str,
    category: str,
    *,
    mode: str | None = None,
    font_role: str | None = None,
    stroke: list[int] | None = None,
    fill: list[int] | None = None,
    context_overrides: dict[tuple[str, ...], str] | None = None,
) -> dict:
    base = _STYLE_DEFAULTS[category]
    return {
        "vi_sfx": vi_sfx,
        "vi_gloss": vi_gloss,
        "category": category,
        "recommended_mode": mode or base["recommended_mode"],
        "recommended_font_role": font_role or base["recommended_font_role"],
        "stroke_color": list(stroke if stroke is not None else base["stroke_color"]),
        "fill_color": list(fill if fill is not None else base["fill_color"]),
        "context_overrides": dict(context_overrides or {}),
    }


JP_VI_SFX_LEXICON: dict[str, dict] = {
    # --- Culinary / Kitchen / Dining (30) ---
    "ジュワー": _e("Xèo xèo", "tiếng chiên/nướng xèo xèo", "culinary"),
    "ジュワ": _e("Xèo", "tiếng xèo nhẹ trên chảo nóng", "culinary"),
    "ジュー": _e("Xèo xèo", "tiếng thịt nướng xèo trên vỉ", "culinary"),
    "グツグツ": _e("Sùng sục", "tiếng nước dùng/nồi súp sôi sùng sục", "culinary"),
    "コトコト": _e("Lục bục", "tiếng hầm nhỏ lửa liu riu", "culinary"),
    "コトッ": _e("Cạch", "tiếng đặt chén/đĩa xuống bàn", "culinary"),
    "コトン": _e("Cạch", "tiếng đặt bát đĩa gọn gàng", "culinary"),
    "サクッ": _e("Rộp", "tiếng cắn lớp vỏ giòn rộp", "culinary"),
    "サクサク": _e("Rồm rộp", "tiếng nhai đồ chiên giòn rụm", "culinary"),
    "パリッ": _e("Giòn tan", "tiếng vỏ giòn tách nhẹ", "culinary"),
    "パリパリ": _e("Lốp bốp giòn", "tiếng nhai giòn tan liên hồi", "culinary"),
    "カリッ": _e("Rụm", "tiếng cắn lớp cháy cạnh giòn rụm", "culinary"),
    "カリカリ": _e("Rôm rốp", "tiếng nhai giòn cứng", "culinary"),
    "シャキッ": _e("Sần sật", "tiếng rau củ tươi giòn", "culinary"),
    "シャキシャキ": _e("Sần sật", "tiếng nhai rau tươi giòn", "culinary"),
    "ゴクッ": _e("Ực", "tiếng nuốt nước bọt/uống một ngụm", "culinary"),
    "ゴクリ": _e("Ực", "tiếng nuốt ực căng thẳng hoặc thèm thuồng", "culinary"),
    "ゴクゴク": _e("Ừng ực", "tiếng uống nước liên tục", "culinary"),
    "モグモグ": _e("Nhoàm nhoàm", "tiếng nhai thức ăn đầy miệng", "culinary"),
    "パクッ": _e("Ngoạm", "tiếng há miệng đớp gọn miếng ăn", "culinary"),
    "ムシャムシャ": _e("Ngấu nghiến", "tiếng ăn ngấu nghiến ngon lành", "culinary"),
    "ズルズル": _e("Sì sụp", "tiếng húp mì/canh nóng", "culinary"),
    "チュル": _e("Soạt húp", "tiếng húp sợi mì trơn tuột", "culinary"),
    "カチャ": _e("Lách cách", "tiếng dao dĩa/bát đũa va nhẹ", "culinary"),
    "カチャカチャ": _e("Lách cách", "tiếng va chạm đồ bếp liên tiếp", "culinary"),
    "トントン": _e(
        "Cộc cộc / Băm đều",
        "tiếng thái đều trên thớt hoặc gõ nhẹ",
        "culinary",
        context_overrides={
            ("bếp", "dao", "thớt", "thái", "băm", "nấu", "kitchen", "knife", "chop", "cook"): "Băm đều",
            ("cửa", "gõ", "vai", "door", "knock", "tap"): "Cộc cộc",
        },
    ),
    "シュッ": _e("Soạt", "tiếng vung dao bén hoặc xịt hơi nhanh", "culinary", font_role="sfx_slash"),
    "シュバッ": _e("Soạt!", "tiếng vung chém hoặc rút nhanh sắc gọn", "action", font_role="sfx_slash"),
    "ズバッ": _e("Phập!", "tiếng chém dứt khoát trúng đích", "action", font_role="sfx_slash"),
    "ビュン": _e("Vút!", "tiếng lao vút xé gió", "motion", font_role="sfx_slash"),
    "ギュン": _e("Vút mạnh!", "tiếng bứt tốc xoáy gió", "motion", font_role="sfx_slash"),
    "ジャキ": _e("Xoạch!", "tiếng giương lưỡi thép/vũ khí sắc lạnh", "action", font_role="sfx_slash"),
    "フワッ": _e("Thoang thoảng", "hương thơm hoặc độ mềm bồng bềnh tỏa ra", "culinary", font_role="sfx_ambient"),
    "ホカホカ": _e("Nghi ngút", "hơi nóng thơm lừng bốc lên từ món ăn", "culinary", font_role="sfx_ambient"),
    "アツアツ": _e("Nóng hổi", "món ăn vừa ra lò nóng bỏng tay", "culinary", font_role="sfx_ambient"),
    "プシュー": _e("Xì hơi", "tiếng hơi nước/nồi áp suất xì mạnh", "culinary"),
    "チン": _e("Ting!", "tiếng chuông lò vi sóng/chuông bếp", "culinary"),
    "ドボドボ": _e("Òng ọc", "tiếng rót chất lỏng đậm đặc", "culinary"),
    "トクトク": _e("Róc rách", "tiếng rót rượu/nước sốt đều tay", "culinary"),
    "ジュル": _e("Chẹp chẹp", "tiếng nuốt nước miếng thèm ăn", "culinary"),
    "ペロッ": _e("Liếm", "tiếng liếm môi thưởng thức", "culinary"),
    "シャカシャカ": _e("Lắc đều", "tiếng lắc bình/trộn gia vị nhanh tay", "culinary"),
    "ゴリゴリ": _e("Kèn kẹt", "tiếng xay tiêu/nghiền hạt mạnh tay", "culinary"),

    # --- Dramatic / Atmosphere / Tension (28) ---
    "ゴゴゴ": _e("Ầm ầm", "khí thế áp đảo rền vang", "dramatic", font_role="sfx_horror"),
    "ドドド": _e("Ầm ầm", "tiếng rung chuyển dồn dập đầy uy lực", "dramatic", font_role="sfx_impact"),
    "シーン": _e("Im phăng phắc", "không gian lặng ngắt như tờ", "dramatic", font_role="sfx_ambient"),
    "ザワザワ": _e("Xôn xao", "tiếng đám đông bàn tán rì rào", "dramatic", font_role="sfx_ambient"),
    "ザワッ": _e("Xôn xao", "tiếng ồ lên bất chợt trong đám đông", "dramatic", font_role="sfx_ambient"),
    "ピリピリ": _e("Căng thẳng", "bầu không khí căng như dây đàn", "dramatic", font_role="sfx_horror"),
    "ズーン": _e("Nặng trĩu", "cảm giác đè nặng/sốc tâm lý trầm trọng", "dramatic", font_role="sfx_horror"),
    "ガーン": _e("SỐC!", "cú sốc như sét đánh ngang tai", "dramatic", font_role="sfx_impact"),
    "チーン": _e("Tắt ngấm", "hụt hẫng cạn lời", "dramatic", font_role="sfx_ambient"),
    "ヒュ": _e("Vù lạnh", "cơn gió lạnh lùa qua sống lưng", "dramatic", font_role="sfx_ambient"),
    "ゾワ": _e("Rợn gáy", "cảm giác ớn lạnh chạy dọc sống lưng", "dramatic", font_role="sfx_horror"),
    "ゾワゾワ": _e("Rợn tóc gáy", "cảm giác bất an rợn người kéo dài", "dramatic", font_role="sfx_horror"),
    "ボワ": _e("Bừng lên", "hơi nóng/ánh sáng/khí tức bùng tỏa", "dramatic"),
    "キラッ": _e("Lấp lánh", "ánh sáng lóe lên tinh tế", "ambient"),
    "キラキラ": _e("Lấp lánh", "tỏa sáng lung linh rạng rỡ", "ambient"),
    "ピカッ": _e("Lóe sáng", "tia sáng chói lòa bất ngờ", "dramatic", font_role="sfx_impact"),
    "ギラッ": _e("Sắc lạnh", "ánh mắt hoặc lưỡi dao lóe lên đầy sát khí", "dramatic", font_role="sfx_slash"),
    "ズズ": _e("Lầm lì", "tiếng bước tiến hoặc kéo lê nặng nề", "dramatic"),
    "メキメキ": _e("Răng rắc", "tiếng nứt gãy hoặc sức mạnh căng tràn", "dramatic"),
    "ミシミシ": _e("Cọt kẹt", "tiếng gỗ/sàn nhà rên rỉ chịu lực", "dramatic"),
    "ジリジリ": _e("Hầm hập", "sức nóng hoặc áp lực tăng dần", "dramatic"),
    "モヤモヤ": _e("Bứt rứt", "tâm trạng mù mờ khó chịu", "emotion"),
    "ドヨーン": _e("U ám", "không khí nặng nề u uất bao trùm", "dramatic"),
    "パァ": _e("Bừng sáng", "khuôn mặt hoặc khung cảnh sáng bừng vui vẻ", "ambient"),
    "フッ": _e("Phù", "tiếng bật cười khẽ hoặc thở nhẹ", "ambient"),
    "スッ": _e("Nhẹ nhàng", "động tác êm ái dứt khoát không tiếng động", "motion", font_role="sfx_ambient"),
    "ヒソヒソ": _e("Xì xào", "tiếng thì thầm to nhỏ", "voice"),
    "ドンヨリ": _e("Nặng nề", "bầu không khí u tối ảm đạm", "dramatic"),

    # --- Action / Impact / Motion / Door / Environment (55) ---
    "ドン": _e("ĐÙNG!", "tiếng va đập mạnh đầy uy lực", "impact"),
    "ドーン": _e("ĐÙNG!", "tiếng chấn động lớn bùng nổ", "impact"),
    "バン": _e("RẦM!", "tiếng đập bàn/đóng sầm dứt khoát", "impact"),
    "バーン": _e("RẦM!", "tiếng bung mở hoặc nổ lớn ấn tượng", "impact"),
    "ガタッ": _e(
        "Rầm / Xộc",
        "tiếng ghế bật đứng dậy hoặc vật rung mạnh",
        "impact",
        context_overrides={
            ("ghế", "đứng", "bàn", "chair", "stand", "rattle"): "Xộc",
            ("cửa", "đập", "va", "slam", "crash"): "Rầm",
        },
    ),
    "ガタン": _e("Rầm!", "tiếng vật nặng đổ xuống hay tàu xóc", "impact"),
    "バタン": _e("RẦM!", "tiếng sập cửa mạnh hoặc ngã vật ra", "impact"),
    "パチパチ": _e(
        "Bốp bốp / Lách tách",
        "tiếng vỗ tay hoặc tiếng lửa/dầu nổ lách tách",
        "action",
        context_overrides={
            ("lửa", "bếp", "dầu", "nướng", "chiên", "fire", "oil", "cook", "spark"): "Lách tách",
            ("vỗ tay", "tay", "clap", "applause"): "Bốp bốp",
        },
    ),
    "サッ": _e("Vụt", "động tác nhanh gọn dứt khoát", "motion"),
    "バッ": _e("Phắt", "quay phắt, bật dậy hoặc tung ra tức thì", "motion"),
    "ギュッ": _e("Siết chặt", "nắm chặt, ôm chặt đầy quyết tâm", "action"),
    "ガシッ": _e("Chộp chặt", "nắm bắt mạnh mẽ không buông", "action"),
    "パシッ": _e("Bốp", "tiếng tát/đập gọn vào tay hoặc vật", "impact"),
    "バシッ": _e("Bốp!", "tiếng đánh mạnh sắc gọn", "impact"),
    "ドサッ": _e("Bịch", "vật nặng rơi hoặc ngã phịch xuống đất", "impact"),
    "ポトン": _e("Cộp", "vật nhỏ rơi nhẹ xuống mặt bàn/đất", "ambient"),
    "ドボン": _e("Tủm!", "tiếng rơi tõm xuống nước", "impact"),
    "バシャ": _e("Ào!", "tiếng nước bắn tung tóe", "action"),
    "ザブ": _e("Ùm", "tiếng lao xuống nước hoặc dội nước", "action"),
    "ザァ": _e("Rào rào", "tiếng mưa đổ hoặc gió lớn thổi qua", "ambient"),
    "ザーザー": _e("Rào rào", "tiếng mưa rơi tầm tã liên hồi", "ambient"),
    "ゴロゴロ": _e("Ầm ầm", "tiếng sấm rền hoặc vật lăn ầm ầm", "dramatic"),
    "ビュッ": _e("Vút", "tiếng gió rít hoặc vật bay sượt qua", "motion"),
    "ヒュン": _e("Vèo", "tiếng phóng lao/bay vèo nhanh", "motion"),
    "シュン": _e("Vụt", "lướt đi cực nhanh hoặc xìu xuống", "motion"),
    "ザッ": _e("Xoẹt", "tiếng bước chân phanh gấp hoặc kéo mạnh", "motion"),
    "ダッ": _e("Vút!", "lao vút chạy đi hết tốc lực", "motion"),
    "タタタ": _e("Lộp cộp", "tiếng bước chân chạy nhanh liên tiếp", "motion"),
    "コツコツ": _e("Cộp cộp", "tiếng gót giày gõ đều trên sàn", "ambient"),
    "ズン": _e("Thình", "bước chân nặng hoặc chấn động trầm", "impact"),
    "ドカン": _e("BÙM!", "tiếng nổ lớn vang dội", "impact"),
    "ボカン": _e("BÙM!", "tiếng nổ bùng khói lửa", "impact"),
    "ガシャン": _e("CHOANG!", "tiếng vỡ tan tành đồ thủy tinh/sành sứ", "impact"),
    "パリン": _e("Xoảng!", "tiếng ly chén/kính vỡ gọn", "impact"),
    "ビリッ": _e("Xoẹt!", "tiếng xé toạc giấy/vải hoặc giật điện", "action"),
    "ブチッ": _e("Phựt!", "tiếng đứt dây hoặc đứt gân giận dữ", "action"),
    "カチッ": _e("Tách", "tiếng bật công tắc/khóa bấm", "ambient"),
    "ガチャ": _e("Cạch", "tiếng vặn tay nắm mở cửa", "action"),
    "ガチャリ": _e("Cạch", "tiếng khóa cửa xoay mở rõ tiếng", "action"),
    "ギィ": _e("Kẽo kẹt", "tiếng bản lề cửa cũ mở chậm rãi", "dramatic"),
    "ガラガラ": _e("Roạt roạt", "tiếng kéo cửa trượt gỗ kiểu Nhật", "action"),
    "コンコン": _e("Cốc cốc", "tiếng gõ cửa lịch sự", "ambient"),
    "ピンポン": _e("Kính coong", "tiếng chuông cửa vang lên", "ambient"),
    "プルル": _e("Reng reng", "tiếng chuông điện thoại reo", "ambient"),
    "ジー": _e("Rè rè", "tiếng máy chạy hoặc sóng nhiễu", "ambient"),
    "ブーン": _e("Vo ve", "tiếng động cơ/côn trùng rung rền", "ambient"),
    "クルッ": _e("Xoay phắt", "quay người hoặc xoay vật gọn gàng", "motion"),
    "パタッ": _e("Phạch", "tiếng gấp sách/đóng nắp hoặc gục xuống", "action"),
    "ペラ": _e("Lật trang", "tiếng giở trang giấy nhẹ nhàng", "ambient"),
    "ポン": _e("Bộp", "tiếng vỗ nhẹ lên vai hoặc mở nút chai", "action"),
    "ピョン": _e("Tót", "nhảy bật lên nhẹ nhàng", "motion"),
    "スタスタ": _e("Rảo bước", "bước đi nhanh nhẹn thẳng tiến", "motion"),
    "ドタドタ": _e("Rầm rập", "tiếng chạy vội vã náo loạn", "motion"),
    "バタバタ": _e("Lạch bạch", "tiếng chạy rối rít hoặc vỗ cánh", "motion"),
    "スルスル": _e("Trơn tuột", "tuột đi mượt mà không cản trở", "motion"),
    "ズルッ": _e("Trượt", "trượt chân hoặc kéo lê nặng", "motion"),
    "ツルッ": _e("Trơn trượt", "bề mặt trơn tuột hoặc trượt chân", "motion"),
    "ポキッ": _e("Rắc", "tiếng bẻ khớp tay hoặc cành cây gãy", "action"),
    "ボキッ": _e("Rắc!", "tiếng gãy giòn mạnh", "impact"),
    "グサッ": _e("Phập!", "lưỡi dao đâm ngập hoặc lời nói đâm trúng tim đen", "impact"),
    "ザクッ": _e("Xoẹt!", "lưỡi dao chém/cắt ngọt mạnh", "action"),
    "キン": _e("Keng!", "tiếng kim loại chạm nhau sắc bén", "action"),
    "ガキン": _e("KENG!", "tiếng kim loại va đập cực mạnh", "impact"),
    "ビシッ": _e("Đét!", "tiếng quất mạnh hoặc chỉ thẳng dứt khoát", "impact"),
    "ペシッ": _e("Bép", "tiếng vỗ nhẹ cảnh cáo", "action"),
    "ゴツン": _e("Cốp!", "tiếng cụng đầu đau điếng", "impact"),
    "ポカッ": _e("Cốc", "tiếng gõ đầu trêu chọc", "action"),

    # --- Emotion / Heartbeat / Facial / Voice (46) ---
    "ドキッ": _e("Thịch", "tim đập hụt một nhịp vì bất ngờ", "emotion"),
    "ドキ": _e("Thịch", "nhịp tim giật nhẹ", "emotion"),
    "ドキドキ": _e("Thình thịch", "tim đập liên hồi hồi hộp", "emotion"),
    "ニコッ": _e("Tủm tỉm", "mỉm cười hiền hòa rạng rỡ", "emotion"),
    "ニコニコ": _e("Tươi cười", "nụ cười rạng rỡ thân thiện", "emotion"),
    "ニヤッ": _e("Nhếch mép", "cười khẩy đầy ẩn ý hoặc tự đắc", "emotion"),
    "ニヤリ": _e("Nhếch mép", "nụ cười nửa miệng thâm sâu", "emotion"),
    "ニヤニヤ": _e("Cười tủm", "cười khoái trá không giấu nổi", "emotion"),
    "ゾクッ": _e("Rùng mình", "lạnh sống lưng bất chợt", "emotion", font_role="sfx_horror"),
    "ビクッ": _e("Giật thót", "giật nảy người vì giật mình", "emotion"),
    "ハッ": _e("Chợt!", "sực tỉnh nhận ra điều quan trọng", "emotion", font_role="sfx_impact"),
    "チラッ": _e("Liếc", "liếc mắt nhìn nhanh đầy dò xét", "emotion"),
    "チラチラ": _e("Liếc qua liếc lại", "đảo mắt nhìn lén nhiều lần", "emotion"),
    "ため息": _e("Thở dài", "tiếng thở dài ngao ngán/mệt mỏi", "voice"),
    "ハァ": _e("Haizz", "tiếng thở dài nhẹ nhõm hoặc mệt mỏi", "voice"),
    "フフ": _e("Hì hì", "tiếng cười khẽ tinh quái", "voice"),
    "クスクス": _e("Khúc khích", "tiếng cười khúc khích nhỏ nhẹ", "voice"),
    "ゲラゲラ": _e("Ha hả", "tiếng cười phá lên sảng khoái", "voice"),
    "シクシク": _e("Thút thít", "tiếng khóc nức nở khe khẽ", "voice"),
    "ウルウル": _e("Rưng rưng", "đôi mắt ngấn lệ sắp khóc", "emotion"),
    "ポロッ": _e("Lăn dài", "giọt nước mắt rơi xuống má", "emotion"),
    "ボロボロ": _e("Giàn giụa", "nước mắt rơi lã chã hoặc tơi tả", "emotion"),
    "ムッ": _e("Hậm hực", "cau mày bực dọc ngay lập tức", "emotion"),
    "イラッ": _e("Bực bội", "cơn cáu gắt nổi lên đột ngột", "emotion"),
    "プンプン": _e("Phùng má", "tức giận dỗi hờn ra mặt", "emotion"),
    "カッ": _e("Nóng mặt", "mặt đỏ bừng vì giận hoặc thẹn", "emotion", font_role="sfx_impact"),
    "ピクッ": _e("Giật nhẹ", "khóe mắt/ngón tay khẽ giật", "emotion"),
    "ギクッ": _e("Chột dạ", "giật mình vì bị nói trúng tim đen", "emotion"),
    "ギョッ": _e("Giật nảy", "sững sờ hoảng hốt trợn mắt", "emotion", font_role="sfx_impact"),
    "ポカン": _e("Ngẩn tò te", "há hốc miệng ngơ ngác không hiểu gì", "emotion"),
    "ボー": _e("Thẫn thờ", "ngẩn người mất hồn", "emotion"),
    "ジーッ": _e("Chằm chằm", "nhìn xoáy không chớp mắt", "emotion"),
    "ジロッ": _e("Lườm", "ánh nhìn sắc lạnh cảnh cáo", "emotion"),
    "キョロキョロ": _e("Ngó nghiêng", "đảo mắt nhìn quanh tìm kiếm", "emotion"),
    "コクッ": _e("Gật", "gật đầu đồng ý dứt khoát", "emotion"),
    "ブンブン": _e("Lắc lia lịa", "lắc đầu hoặc vẫy tay liên tục", "motion"),
    "ブルブル": _e("Run cầm cập", "run rẩy toàn thân vì sợ hoặc lạnh", "emotion", font_role="sfx_horror"),
    "ガタガタ": _e("Run lẩy bẩy", "run rẩy mạnh đến va cả răng", "emotion", font_role="sfx_horror"),
    "フラフラ": _e("Chao đảo", "bước đi loạng choạng kiệt sức", "emotion"),
    "クラッ": _e("Choáng váng", "đầu óc quay cuồng tối sầm", "emotion"),
    "ホッ": _e("Phù", "thở phào nhẹ nhõm", "emotion"),
    "ギュル": _e("Sôi bụng", "tiếng bụng réo vì đói", "culinary"),
    "グー": _e("Ọt ọt", "tiếng bụng đói kêu to hoặc ngủ say", "culinary"),
    "スヤスヤ": _e("Say giấc", "hơi thở đều đặn ngủ ngon lành", "ambient"),
    "ムクッ": _e("Bật dậy", "ngồi bật dậy từ giường", "motion"),
    "ペコッ": _e("Cúi chào", "cúi đầu lễ phép cảm ơn/xin lỗi", "motion"),
    "キャー": _e("ÁÁÁ!", "tiếng hét thất thanh", "voice", font_role="sfx_impact"),
    "ワァ": _e("Oa!", "tiếng reo vui ngạc nhiên", "voice"),
    "ガヤガヤ": _e("Ồn ào", "tiếng nói chuyện rộn ràng náo nhiệt", "voice"),
    "ペチャクチャ": _e("Tía lia", "tiếng trò chuyện ríu rít không ngớt", "voice"),
    "ボソッ": _e("Lẩm bẩm", "nói nhỏ một câu bên lề", "voice"),
    "コソコソ": _e("Lén lút", "thì thào hoặc lén lút hành động", "voice"),
    "ウズウズ": _e("Ngứa ngáy", "nóng lòng muốn ra tay ngay", "emotion"),
    "ワクワク": _e("Háo hức", "phấn khích mong chờ", "emotion"),
    "ソワソワ": _e("Bồn chồn", "đứng ngồi không yên lo lắng", "emotion"),
    "ズキズキ": _e("Nhói buốt", "cơn đau nhức nhói từng cơn", "emotion"),
}

assert len(JP_VI_SFX_LEXICON) >= 130, f"Expected >= 130 SFX lexicon entries, got {len(JP_VI_SFX_LEXICON)}"

# Small vowel elongations (excluding palatal ャュョ which form core digraphs).
_SMALL_VOWELS = "ァィゥェォ"
_FOREIGN_DIGRAPH_PREFIX = set("フヴテデウトドツシジチクグ")
_WAVE_DASH_RE = re.compile(r"[〜～~－―─━−—–ｰ]+")
_STRIP_PUNCT_RE = re.compile(r"[\s!！?？…‥・。.、,，;；:：()（）「」『』\[\]【】{}<>《》*＊♪♫♡♥★☆\"'‘’“”`´^_+=|/\\]+")


def _hiragana_to_katakana(text: str) -> str:
    chars = []
    for ch in text:
        code = ord(ch)
        if 0x3041 <= code <= 0x3096:
            chars.append(chr(code + 0x60))
        else:
            chars.append(ch)
    return "".join(chars)


def _clean_jp_raw(text: str) -> str:
    norm = unicodedata.normalize("NFKC", str(text or ""))
    norm = _STRIP_PUNCT_RE.sub("", norm)
    norm = _WAVE_DASH_RE.sub("ー", norm)
    return norm


def _collapse_elongations(kata: str) -> str:
    """Replace elongated small vowels (e.g. ワァァ -> ワー) and collapse duplicate ー/ッ."""
    if not kata:
        return ""
    out: list[str] = []
    for ch in kata:
        if ch in _SMALL_VOWELS:
            prev = out[-1] if out else ""
            if prev in _FOREIGN_DIGRAPH_PREFIX:
                out.append(ch)
            elif prev == "ー":
                continue
            elif prev:
                out.append("ー")
        else:
            out.append(ch)
    collapsed = "".join(out)
    collapsed = re.sub(r"ー{2,}", "ー", collapsed)
    collapsed = re.sub(r"ッ{2,}", "ッ", collapsed)
    return collapsed


def _skeleton(kata: str) -> str:
    """Aggressive skeleton stripping ー, ッ, and non-digraph small vowels."""
    base = _collapse_elongations(kata)
    base = base.replace("ー", "").replace("ッ", "")
    # Collapse 4+ repeated single chars to 3 (keep ゴゴゴ distinct from ゴ).
    base = re.sub(r"(.)\1{3,}", r"\1\1\1", base)
    return base


def _reduce_repetitions(kata: str) -> list[str]:
    """Generate canonical repetition-reduced candidates preserving 2x vs 3x structure."""
    cands: list[str] = []
    if not kata:
        return cands
    # 1-char repetitions: ゴゴゴゴ -> ゴゴゴ, ゴゴ
    if len(kata) >= 3 and len(set(kata)) == 1:
        ch = kata[0]
        cands.extend([ch * 3, ch * 2, ch])
    # 2-char or 3-char repeating unit: ザワザワザワ -> ザワザワ, トントントン -> トントン
    for unit_len in (2, 3):
        if len(kata) >= unit_len * 2 and len(kata) % unit_len == 0:
            unit = kata[:unit_len]
            if unit * (len(kata) // unit_len) == kata:
                cands.append(unit * 2)
                cands.append(unit)
    # Prefix-repeated with trailing partial or single char (e.g. ドキドキド)
    for unit_len in (2, 3):
        if len(kata) > unit_len * 2:
            unit = kata[:unit_len]
            if kata.startswith(unit * 2):
                cands.append(unit * 2)
    # Deduplicate preserving order
    seen: set[str] = set()
    ordered: list[str] = []
    for item in cands:
        if item and item not in seen:
            seen.add(item)
            ordered.append(item)
    return ordered


def _build_lexicon_indices() -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    exact_idx: dict[str, str] = {}
    elong_idx: dict[str, str] = {}
    skel_idx: dict[str, str] = {}
    for canonical in JP_VI_SFX_LEXICON:
        raw_clean = _clean_jp_raw(canonical)
        kata = _hiragana_to_katakana(raw_clean)
        exact_idx.setdefault(raw_clean, canonical)
        exact_idx.setdefault(kata, canonical)
        el = _collapse_elongations(kata)
        elong_idx.setdefault(el, canonical)
        elong_idx.setdefault(el.rstrip("ッ"), canonical)
        elong_idx.setdefault(el.rstrip("ーッ"), canonical)
        sk = _skeleton(kata)
        if sk:
            # Prefer canonical entries without trailing ー/ッ or longer canonical if colliding
            skel_idx.setdefault(sk, canonical)
    # Explicit scanlation aliases for common spelling variants
    aliases = {
        "ジュワァ": "ジュワー",
        "ジュワァー": "ジュワー",
        "ジュワァッ": "ジュワー",
        "タメ息": "ため息",
        "タメヰキ": "ため息",
        "ためいき": "ため息",
        "ハア": "ハァ",
        "ハー": "ハァ",
        "シィーン": "シーン",
        "ドオオン": "ドーン",
        "バアアン": "バーン",
        "ガタ": "ガタッ",
        "サク": "サクッ",
        "パリ": "パリッ",
        "ゴク": "ゴクッ",
        "コト": "コトッ",
        "ニコ": "ニコッ",
        "ニヤ": "ニヤッ",
        "ゾク": "ゾクッ",
        "ビク": "ビクッ",
        "チラ": "チラッ",
        "シュ": "シュッ",
        "フワ": "フワッ",
        "ギュ": "ギュッ",
        "サ": "サッ",
        "バ": "バッ",
        "ハ": "ハッ",
    }
    for alias, target in aliases.items():
        if target in JP_VI_SFX_LEXICON:
            ak = _hiragana_to_katakana(_clean_jp_raw(alias))
            exact_idx.setdefault(_clean_jp_raw(alias), target)
            exact_idx.setdefault(ak, target)
            elong_idx.setdefault(_collapse_elongations(ak), target)
    return exact_idx, elong_idx, skel_idx


_EXACT_INDEX, _ELONG_INDEX, _SKEL_INDEX = _build_lexicon_indices()


def normalize_sfx_jp(jp_text: str) -> str:
    """Normalize a Japanese SFX string for matching (NFKC, kana-unified, elongation-collapsed)."""
    raw = _clean_jp_raw(jp_text)
    if not raw:
        return ""
    if raw in _EXACT_INDEX:
        return raw
    kata = _hiragana_to_katakana(raw)
    return _collapse_elongations(kata)


def translate_sfx_jp(jp_text: str, context_hint: str = "") -> dict:
    """Look up and translate Japanese manga SFX with elongation/repetition normalization."""
    raw = _clean_jp_raw(jp_text)
    kata = _hiragana_to_katakana(raw)
    hint_low = str(context_hint or "").casefold()

    canonical: str | None = None
    if raw:
        # Stage 1: Exact raw or exact katakana
        canonical = _EXACT_INDEX.get(raw) or _EXACT_INDEX.get(kata)

        # Stage 2: Collapse ー/ッ and small-vowel elongations
        if canonical is None:
            el = _collapse_elongations(kata)
            probes = [
                el,
                el.rstrip("ッ"),
                el.rstrip("ー"),
                el.rstrip("ーッ"),
                el.rstrip("ーッ") + "ー",
                el.rstrip("ーッ") + "ッ",
            ]
            for probe in probes:
                if probe in _EXACT_INDEX:
                    canonical = _EXACT_INDEX[probe]
                    break
                if probe in _ELONG_INDEX:
                    canonical = _ELONG_INDEX[probe]
                    break

        # Stage 3: Repetition reduction (ゴゴゴゴ -> ゴゴゴ, ザワザワザワ -> ザワザワ)
        if canonical is None:
            core = _collapse_elongations(kata).rstrip("ーッ")
            for reduced in _reduce_repetitions(core):
                for probe in (reduced, reduced + "ッ", reduced + "ー"):
                    if probe in _EXACT_INDEX:
                        canonical = _EXACT_INDEX[probe]
                        break
                    if probe in _ELONG_INDEX:
                        canonical = _ELONG_INDEX[probe]
                        break
                if canonical is not None:
                    break

        # Stage 4: Skeleton fallback (preserves 2x vs 1x difference)
        if canonical is None:
            sk = _skeleton(kata)
            if sk in _SKEL_INDEX:
                canonical = _SKEL_INDEX[sk]
            else:
                for reduced in _reduce_repetitions(sk):
                    if reduced in _SKEL_INDEX:
                        canonical = _SKEL_INDEX[reduced]
                        break

    if canonical is None:
        return {
            "matched": False,
            "canonical_jp": normalize_sfx_jp(jp_text),
            "vi_sfx": "",
            "vi_gloss": "",
            "category": "unknown",
            "recommended_mode": "gloss_beside",
            "recommended_font_role": "sfx_ambient",
            "stroke_color": [255, 255, 255],
            "fill_color": [20, 20, 20],
        }

    entry = JP_VI_SFX_LEXICON[canonical]
    vi_sfx = entry["vi_sfx"]
    if hint_low and entry["context_overrides"]:
        for keywords, override_text in entry["context_overrides"].items():
            if any(kw in hint_low for kw in keywords):
                vi_sfx = override_text
                break

    rec_mode = entry["recommended_mode"]
    if any(tok in hint_low for tok in ("hard", "complex_art", "art_heavy", "gloss")):
        rec_mode = "gloss_beside"

    return {
        "matched": True,
        "canonical_jp": canonical,
        "vi_sfx": vi_sfx,
        "vi_gloss": entry["vi_gloss"],
        "category": entry["category"],
        "recommended_mode": rec_mode,
        "recommended_font_role": entry["recommended_font_role"],
        "stroke_color": list(entry["stroke_color"]),
        "fill_color": list(entry["fill_color"]),
    }


# ---------------------------------------------------------------------------
# Image & Geometry Helpers
# ---------------------------------------------------------------------------

def _load_rgb(image_or_path) -> np.ndarray:
    if isinstance(image_or_path, (str, Path)):
        return read_image(image_or_path)
    if isinstance(image_or_path, Image.Image):
        img = image_or_path
        if "A" in img.getbands():
            rgba = img.convert("RGBA")
            base = Image.new("RGBA", rgba.size, "white")
            img = Image.alpha_composite(base, rgba)
        return np.array(img.convert("RGB"), dtype=np.uint8)
    arr = np.asarray(image_or_path)
    if arr.ndim == 2:
        return cv2.cvtColor(arr.astype(np.uint8), cv2.COLOR_GRAY2RGB)
    if arr.ndim == 3 and arr.shape[2] == 4:
        alpha = arr[:, :, 3:4].astype(np.float32) / 255.0
        comp = arr[:, :, :3].astype(np.float32) * alpha + 255.0 * (1.0 - alpha)
        return np.clip(np.rint(comp), 0, 255).astype(np.uint8)
    if arr.ndim == 3 and arr.shape[2] == 3:
        return np.ascontiguousarray(arr.astype(np.uint8))
    raise ValueError("Ảnh đầu vào phải là đường dẫn, PIL.Image hoặc numpy array RGB/Gray")


def _normalize_boxes(boxes, width: int, height: int) -> list[list[int]]:
    out: list[list[int]] = []
    for item in boxes or ():
        raw = item.get("box") if isinstance(item, dict) else item
        if not isinstance(raw, (list, tuple)) or len(raw) != 4:
            continue
        x, y, w, h = [int(round(v)) for v in raw]
        x0 = max(0, min(width, x))
        y0 = max(0, min(height, y))
        x1 = max(0, min(width, x + w))
        y1 = max(0, min(height, y + h))
        if x1 > x0 and y1 > y0:
            out.append([x0, y0, x1 - x0, y1 - y0])
    return out


def _detect_panel_frame_mask(gray: np.ndarray) -> np.ndarray:
    """Identify straight horizontal/vertical panel borders and hollow panel frames."""
    h, w = gray.shape
    dark = (gray < 140).astype(np.uint8)
    frame = np.zeros((h, w), np.uint8)

    # 1) Long thin straight horizontal & vertical lines (strip thick dark panels BEFORE opening
    # so narrow dark gaps between white letters inside a black panel never become fake panel lines!).
    h_len = max(55, int(round(w * 0.18)))
    v_len = max(55, int(round(h * 0.18)))
    thick_v = cv2.dilate(cv2.erode(dark, np.ones((17, 1), np.uint8)), np.ones((17, 1), np.uint8))
    thick_h = cv2.dilate(cv2.erode(dark, np.ones((1, 17), np.uint8)), np.ones((1, 17), np.uint8))
    h_lines = cv2.morphologyEx(dark & (1 - thick_v), cv2.MORPH_OPEN, np.ones((1, h_len), np.uint8))
    v_lines = cv2.morphologyEx(dark & (1 - thick_h), cv2.MORPH_OPEN, np.ones((v_len, 1), np.uint8))

    if np.any(h_lines):
        frame |= cv2.dilate(h_lines, np.ones((5, 1), np.uint8))
    if np.any(v_lines):
        frame |= cv2.dilate(v_lines, np.ones((1, 5), np.uint8))

    # 2) Large hollow rectangular panel frames (perimeter-concentrated large components).
    n, labels, stats, _ = cv2.connectedComponentsWithStats(dark, connectivity=8)
    for idx in range(1, n):
        x, y, cw, ch, area = map(int, stats[idx])
        if cw < max(80, int(w * 0.22)) or ch < max(80, int(h * 0.22)):
            continue
        fill_ratio = area / max(1, cw * ch)
        if fill_ratio >= 0.16:
            continue
        comp = labels[y:y + ch, x:x + cw] == idx
        border_band = np.zeros((ch, cw), bool)
        rim = min(14, max(4, min(cw, ch) // 12))
        border_band[:rim, :] = True
        border_band[-rim:, :] = True
        border_band[:, :rim] = True
        border_band[:, -rim:] = True
        if np.count_nonzero(comp & border_band) / max(1, area) >= 0.78:
            frame[y:y + ch, x:x + cw][comp] = 1

    return frame


def _suppress_halftone_dots(binary: np.ndarray) -> np.ndarray:
    """Remove tiny halftone / screentone dots and dense uniform dot fields."""
    if not np.any(binary):
        return binary
    h, w = binary.shape
    # Check connected components with 4-connectivity first so diagonal dot grids don't fuse.
    n, labels, stats, centroids = cv2.connectedComponentsWithStats(binary, connectivity=4)
    if n <= 1:
        return np.zeros_like(binary)

    keep = np.zeros(n, np.uint8)
    small_indices: list[int] = []
    for idx in range(1, n):
        x, y, cw, ch, area = map(int, stats[idx])
        # Tiny single dots (1x1..5x5 halftone dots)
        if area <= 18 and max(cw, ch) <= 6:
            continue
        # Ultra-thin isolated axis-aligned line segments
        if max(cw, ch) >= 55 and min(cw, ch) <= 3 and area / max(1, cw * ch) >= 0.65:
            continue
        # Very large solid background blobs (> 18% of page)
        if area > int(0.18 * h * w):
            continue
        keep[idx] = 1
        if area <= 42 and max(cw, ch) <= 9:
            small_indices.append(idx)

    # Reject dense uniform grids of medium halftone dots (e.g. 5x5 or 6x6 dots spaced evenly).
    # Use a 2D spatial hash grid (cell=26) so dense art scans stay O(N) instead of O(N^2).
    if len(small_indices) >= 8:
        pts = centroids[small_indices]
        areas = stats[small_indices, cv2.CC_STAT_AREA].astype(np.float32)
        cell_size = 26.0
        grid: dict[tuple[int, int], list[int]] = {}
        for pos in range(len(small_indices)):
            gx = int(pts[pos, 0] // cell_size)
            gy = int(pts[pos, 1] // cell_size)
            grid.setdefault((gx, gy), []).append(pos)

        for (gx, gy), cell_positions in grid.items():
            neigh_pos: list[int] = []
            for ox in (-1, 0, 1):
                for oy in (-1, 0, 1):
                    bucket = grid.get((gx + ox, gy + oy))
                    if bucket:
                        neigh_pos.extend(bucket)
            if len(neigh_pos) < 7:
                continue
            c_idx = np.asarray(cell_positions, dtype=np.int32)
            n_idx = np.asarray(neigh_pos, dtype=np.int32)
            cx = pts[c_idx, 0][:, None]
            cy = pts[c_idx, 1][:, None]
            ca = areas[c_idx][:, None]
            nx = pts[n_idx, 0][None, :]
            ny = pts[n_idx, 1][None, :]
            na = areas[n_idx][None, :]
            near = (np.abs(cx - nx) <= 26.0) & (np.abs(cy - ny) <= 26.0)
            tol = np.maximum(6.0, ca * 0.45)
            similar_counts = np.sum(near & (np.abs(na - ca) <= tol), axis=1)
            for local_i, cnt in enumerate(similar_counts):
                if int(cnt) >= 7:
                    keep[small_indices[cell_positions[local_i]]] = 0

    return keep[labels]


def _extract_cv_sfx_strokes(
    rgb: np.ndarray,
    gray: np.ndarray,
    bubble_mask: np.ndarray,
    panel_mask: np.ndarray,
) -> np.ndarray:
    """Multi-scale offline CV extractor for dark-on-light, white-on-dark, and outlined SFX."""
    h, w = gray.shape
    # Fast local background estimation (scale-adaptive)
    k = max(19, min(55, (min(h, w) // 18) | 1))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    # Downsample slightly if image is huge to keep morphological background fast
    scale = min(1.0, 960.0 / max(h, w))
    if scale < 1.0:
        sh, sw = max(1, round(h * scale)), max(1, round(w * scale))
        small = cv2.resize(gray, (sw, sh), interpolation=cv2.INTER_AREA)
        sk = max(11, (round(k * scale) | 1))
        skern = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (sk, sk))
        bg_hi = cv2.resize(cv2.morphologyEx(small, cv2.MORPH_CLOSE, skern), (w, h), interpolation=cv2.INTER_LINEAR)
        bg_lo = cv2.resize(cv2.morphologyEx(small, cv2.MORPH_OPEN, skern), (w, h), interpolation=cv2.INTER_LINEAR)
    else:
        bg_hi = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, kernel)
        bg_lo = cv2.morphologyEx(gray, cv2.MORPH_OPEN, kernel)

    allowed = (bubble_mask == 0) & (panel_mask == 0)

    # 1) Compute local mean & dark share first so dark-on-light and white-on-dark never self-fuse!
    blur_k = max(55, min(115, (min(h, w) // 7) | 1))
    local_mean = cv2.boxFilter(gray.astype(np.float32), -1, (blur_k, blur_k))
    dark_share = cv2.boxFilter((gray < 105).astype(np.float32), -1, (blur_k, blur_k))
    in_dark_panel = (local_mean < 115.0) & (dark_share >= 0.52)

    # 2) Bright/white strokes on genuinely dark background (large window so thick white glyphs
    # inside a dark panel don't self-dilute dark_share, while halftone patches stay rejected!)
    bright_cand = (
        (gray > 205)
        & (local_mean < 150.0)
        & (dark_share >= 0.34)
        & ((gray.astype(np.float32) - local_mean) >= 55.0)
        & allowed
    ).astype(np.uint8)
    bright_clean = np.zeros((h, w), np.uint8)
    if np.any(bright_cand):
        n, labels, stats, _ = cv2.connectedComponentsWithStats(bright_cand, connectivity=8)
        for idx in range(1, n):
            x, y, cw, ch, area = map(int, stats[idx])
            if area < 20 or max(cw, ch) < 7 or area > int(0.08 * h * w) or (cw * ch) > int(0.12 * h * w):
                continue
            x0, y0 = max(0, x - 4), max(0, y - 4)
            x1, y1 = min(w, x + cw + 4), min(h, y + ch + 4)
            comp = (labels[y0:y1, x0:x1] == idx).astype(np.uint8)
            ring = (cv2.dilate(comp, np.ones((7, 7), np.uint8)) > 0) & (comp == 0)
            if ring.any() and float(np.median(gray[y0:y1, x0:x1][ring])) < 105.0:
                bright_clean[y0:y1, x0:x1][comp > 0] = 1

    # 3) Dark strokes on lighter background (strictly excluded from dark-panel interiors & bright-glyph neighborhoods)
    dark_contrast = (bg_hi.astype(np.int16) - gray.astype(np.int16)) >= 32
    dark_allowed = allowed & (~in_dark_panel)
    if np.any(bright_clean):
        bright_zone = cv2.dilate(bright_clean, np.ones((21, 21), np.uint8)) > 0
        dark_allowed = dark_allowed & (~bright_zone)
    dark_cand = ((gray < 155) & dark_contrast & dark_allowed).astype(np.uint8)
    dark_clean = _suppress_halftone_dots(dark_cand)

    # 3) High-chroma colored SFX strokes
    chroma = np.ptp(rgb, axis=2)
    color_clean = np.zeros((h, w), np.uint8)
    if int((chroma >= 55).sum()) >= 30:
        color_cand = ((chroma >= 55) & allowed).astype(np.uint8)
        color_clean = _suppress_halftone_dots(color_cand)

    return np.maximum(np.maximum(dark_clean, bright_clean), color_clean)


def _segment_crosses_barrier(barrier: np.ndarray, p1: tuple[float, float], p2: tuple[float, float]) -> bool:
    x1, y1 = p1
    x2, y2 = p2
    dist = math.hypot(x2 - x1, y2 - y1)
    steps = max(4, int(dist / 2.0))
    xs = np.clip(np.rint(np.linspace(x1, x2, steps)).astype(int), 0, barrier.shape[1] - 1)
    ys = np.clip(np.rint(np.linspace(y1, y2, steps)).astype(int), 0, barrier.shape[0] - 1)
    return bool(np.any(barrier[ys, xs] > 0))


def _estimate_cluster_angle_and_orientation(cluster_mask: np.ndarray) -> tuple[float, str]:
    """Compute principal axis angle in [-60, 60] and orientation ('horizontal'|'vertical'|'slanted')."""
    ys, xs = np.nonzero(cluster_mask)
    h, w = cluster_mask.shape
    if len(xs) < 6:
        return 0.0, ("vertical" if h > w * 1.15 else "horizontal")

    # PCA on foreground coordinates
    coords = np.column_stack((xs.astype(np.float64), ys.astype(np.float64)))
    mean = coords.mean(axis=0)
    centered = coords - mean
    cov = np.cov(centered, rowvar=False)
    eigvals, eigvecs = np.linalg.eigh(cov)
    order = np.argsort(eigvals)[::-1]
    l1 = max(float(eigvals[order[0]]), 1e-6)
    l2 = max(float(eigvals[order[1]]), 1e-6)
    elong = math.sqrt(l1 / l2)
    vx, vy = float(eigvecs[0, order[0]]), float(eigvecs[1, order[0]])
    if vx < 0:
        vx, vy = -vx, -vy

    raw_angle = math.degrees(math.atan2(vy, vx))  # (-90, 90]

    # Also cross-check with sub-component centroid axis when multiple glyphs exist
    n_cc, _, stats, centroids = cv2.connectedComponentsWithStats(cluster_mask.astype(np.uint8), connectivity=8)
    valid_ccs = [i for i in range(1, n_cc) if stats[i, cv2.CC_STAT_AREA] >= 12]
    if len(valid_ccs) >= 3:
        cpts = centroids[valid_ccs]
        cc_centered = cpts - cpts.mean(axis=0)
        cc_cov = np.cov(cc_centered, rowvar=False)
        cevals, cevecs = np.linalg.eigh(cc_cov)
        corder = np.argsort(cevals)[::-1]
        cl1 = max(float(cevals[corder[0]]), 1e-6)
        cl2 = max(float(cevals[corder[1]]), 1e-6)
        if math.sqrt(cl1 / cl2) >= 2.2:
            cvx, cvy = float(cevecs[0, corder[0]]), float(cevecs[1, corder[0]])
            if cvx < 0:
                cvx, cvy = -cvx, -cvy
            raw_angle = math.degrees(math.atan2(cvy, cvx))
            elong = max(elong, math.sqrt(cl1 / cl2))

    # Cross-check with cv2.minAreaRect on foreground points
    pts_cv = np.column_stack((xs, ys)).astype(np.float32)
    (_, _), (rw, rh), rect_angle = cv2.minAreaRect(pts_cv)
    rect_elong = max(rw, rh) / max(1.0, min(rw, rh))

    # Case 1: Horizontal
    if abs(raw_angle) <= 12.0 and (w >= h * 0.85 or elong >= 1.25):
        return round(float(np.clip(raw_angle, -12.0, 12.0)), 2), "horizontal"

    # Case 2: Vertical
    if abs(raw_angle) >= 75.0 and h >= w * 1.15:
        dev = (raw_angle - 90.0) if raw_angle > 0 else (raw_angle + 90.0)
        return round(float(np.clip(dev, -15.0, 15.0)), 2), "vertical"

    # Case 3: Slanted
    if 12.0 < abs(raw_angle) < 75.0 and (elong >= 1.32 or rect_elong >= 1.45):
        clamped = float(np.clip(raw_angle, -60.0, 60.0))
        return round(clamped, 2), "slanted"

    # Compact / square glyph fallback
    if h > w * 1.2:
        return 0.0, "vertical"
    return 0.0, "horizontal"


def _classify_bg_complexity(
    rgb: np.ndarray,
    gray: np.ndarray | None,
    box: list[int],
    cluster_mask: np.ndarray,
) -> tuple[str, str]:
    """Classify local background around an SFX box into (bg_complexity, redraw_difficulty)."""
    h, w = rgb.shape[:2]
    x, y, bw, bh = box
    pad = max(14, min(32, max(bw, bh) // 3))
    x0, y0 = max(0, x - pad), max(0, y - pad)
    x1, y1 = min(w, x + bw + pad), min(h, y + bh + pad)
    sub_rgb = rgb[y0:y1, x0:x1]
    sub_gray = gray[y0:y1, x0:x1] if gray is not None else cv2.cvtColor(sub_rgb, cv2.COLOR_RGB2GRAY)

    local_fg = np.zeros((y1 - y0, x1 - x0), np.uint8)
    if cluster_mask.shape != (bh, bw):
        cm = cv2.resize((cluster_mask > 0).astype(np.uint8), (bw, bh), interpolation=cv2.INTER_NEAREST)
    else:
        cm = (cluster_mask > 0).astype(np.uint8)
    local_fg[y - y0:y - y0 + bh, x - x0:x - x0 + bw] = cm
    dilated_fg = cv2.dilate(local_fg, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
    ring = dilated_fg == 0

    if int(ring.sum()) < 30:
        return "complex_art", "hard"

    ring_gray = sub_gray[ring]
    ring_rgb = sub_rgb[ring]
    std_g = float(np.std(ring_gray))
    med_g = float(np.median(ring_gray))
    q95_dev = float(np.quantile(np.abs(ring_gray.astype(np.float32) - med_g), 0.95))
    color_std = float(np.max(np.std(ring_rgb.astype(np.float32), axis=0)))

    # 1) Flat paper / uniform fill
    if std_g <= 11.5 and q95_dev <= 18.0 and color_std <= 12.0:
        return "flat_paper", "easy"

    # 2) Periodic screentone check (requires high-pass texture energy + NCC-verified lattice!)
    non_med_share = float(np.mean(np.abs(ring_gray.astype(np.float32) - med_g) > 16.0))
    sub_f = sub_gray.astype(np.float32)
    highpass = sub_f - cv2.boxFilter(sub_f, -1, (11, 11))
    hp_std = float(np.std(highpass[ring]))
    if non_med_share >= 0.045 and hp_std >= 10.0 and sub_gray.shape[0] >= 20 and sub_gray.shape[1] >= 20:
        # Cap the correlation window to <= 220x220 native pixels so high-res crops stay < 3ms
        # without downsampling away fine screentone dot frequencies!
        sh, sw = sub_gray.shape
        if sh > 220 or sw > 220:
            win_h = min(sh, 220)
            win_w = min(sw, 220)
            best_win = (0, 0, -1)
            for wy in (0, max(0, (sh - win_h) // 2), sh - win_h):
                for wx in (0, max(0, (sw - win_w) // 2), sw - win_w):
                    cnt = int(ring[wy:wy + win_h, wx:wx + win_w].sum())
                    if cnt > best_win[2]:
                        best_win = (wy, wx, cnt)
            wy, wx, _ = best_win
            c_rgb = sub_rgb[wy:wy + win_h, wx:wx + win_w]
            c_hp = highpass[wy:wy + win_h, wx:wx + win_w]
            c_ring = ring[wy:wy + win_h, wx:wx + win_w]
        else:
            c_rgb = sub_rgb
            c_hp = highpass
            c_ring = ring

        g_norm = c_hp.copy()
        g_norm[~c_ring] = 0.0
        repeats = _repeat_vectors(c_rgb, c_ring)
        ch, cw = c_hp.shape
        verified_2d = []
        for dx, dy in repeats[:12]:
            ys_a = slice(0, ch - dy)
            ys_b = slice(dy, ch)
            if dx >= 0:
                xs_a = slice(0, cw - dx)
                xs_b = slice(dx, cw)
            else:
                xs_a = slice(-dx, cw)
                xs_b = slice(0, cw + dx)
            both = c_ring[ys_a, xs_a] & c_ring[ys_b, xs_b]
            if int(both.sum()) < 64:
                continue
            a = g_norm[ys_a, xs_a][both]
            b = g_norm[ys_b, xs_b][both]
            denom = math.sqrt(float(np.sum(a * a)) * float(np.sum(b * b))) + 1e-6
            if float(np.sum(a * b)) / denom >= 0.72:
                verified_2d.append((dx, dy))
        if verified_2d:
            ax, ay = verified_2d[0]
            if any(abs(ax * by - ay * bx) >= 4 for bx, by in verified_2d[1:]) or len(verified_2d) >= 2:
                return "screentone", "medium"

        # Fallback autocorrelation check for halftone dots with mild noise
        if std_g >= 12.0 and ch >= 24 and cw >= 24:
            best_ncc = 0.0
            for dy in range(0, 15, 2):
                for dx in range(-14, 15, 2):
                    if dx * dx + dy * dy < 16 or (dy == 0 and dx <= 0):
                        continue
                    ys_a = slice(0, ch - dy)
                    ys_b = slice(dy, ch)
                    if dx >= 0:
                        xs_a = slice(0, cw - dx)
                        xs_b = slice(dx, cw)
                    else:
                        xs_a = slice(-dx, cw)
                        xs_b = slice(0, cw + dx)
                    both = c_ring[ys_a, xs_a] & c_ring[ys_b, xs_b]
                    if int(both.sum()) < 100:
                        continue
                    a = g_norm[ys_a, xs_a][both]
                    b = g_norm[ys_b, xs_b][both]
                    denom = math.sqrt(float(np.sum(a * a)) * float(np.sum(b * b))) + 1e-6
                    ncc = float(np.sum(a * b)) / denom
                    if ncc > best_ncc:
                        best_ncc = ncc
            if best_ncc >= 0.72:
                return "screentone", "medium"

    # 3) Complex art vs mild gradient
    edges = cv2.Canny(sub_gray, 60, 160)
    edge_density = float(np.mean(edges[ring] > 0))
    if edge_density < 0.03 and std_g < 28.0:
        return "complex_art", "medium"
    return "complex_art", "hard"


def _classify_visual_style(
    cluster_mask: np.ndarray,
    gray_crop: np.ndarray,
    orientation: str,
    angle_deg: float,
    raw_ocr: str = "",
) -> str:
    """Classify SFX visual style into one of the 6 canonical manga SFX styles."""
    if raw_ocr:
        tr = translate_sfx_jp(raw_ocr)
        if tr["matched"]:
            role_to_style = {
                "sfx_impact": "impact_heavy",
                "sfx_slash": "speed_slash",
                "sfx_horror": "tremble_horror",
                "sfx_culinary": "culinary_sizzle",
                "sfx_ambient": "soft_ambient",
                "sfx_handwritten": "handwritten_note",
            }
            if tr["recommended_font_role"] in role_to_style:
                return role_to_style[tr["recommended_font_role"]]

    h, w = cluster_mask.shape
    mask_u8 = (cluster_mask > 0).astype(np.uint8)
    area = max(1, int(mask_u8.sum()))
    dist = cv2.distanceTransform(mask_u8, cv2.DIST_L2, 5)
    nz = dist[mask_u8 > 0]
    stroke_p80 = float(np.percentile(nz, 80) * 2.0) if nz.size else 2.0
    stroke_med = float(np.median(nz) * 2.0) if nz.size else 2.0

    contours, _ = cv2.findContours(mask_u8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    perim = sum(float(cv2.arcLength(c, True)) for c in contours)
    # Jaggedness / contour complexity
    compactness = (perim * perim) / max(1.0, 4.0 * math.pi * area)
    n_cc = len(contours)
    aspect = max(w, h) / max(1.0, min(w, h))

    # 1) Slanted or high-aspect slash strokes
    if orientation == "slanted" and abs(angle_deg) >= 16.0 and (aspect >= 1.5 or stroke_p80 < 14.0):
        return "speed_slash"
    # 2) Heavy bold impact lettering
    if stroke_p80 >= 11.0 or (stroke_med >= 6.5 and area >= 1200):
        return "impact_heavy"
    # 3) Jagged / trembling horror strokes
    if compactness >= 28.0 and stroke_med <= 6.5:
        return "tremble_horror"
    # 4) Multi-stroke wavy/bubbly culinary/sizzle strokes
    if n_cc >= 3 and 3.0 <= stroke_med <= 8.5 and area >= 350:
        return "culinary_sizzle"
    # 5) Small crisp handwritten note
    if max(w, h) <= 130 and stroke_med <= 4.2 and n_cc >= 2:
        return "handwritten_note"
    # 6) Delicate ambient fallback
    return "soft_ambient"


def _invoke_ocr(ocr_fn, crop: np.ndarray, box: list[int]) -> str:
    if ocr_fn is None:
        return ""
    try:
        sig = inspect.signature(ocr_fn)
        params = [
            p for p in sig.parameters.values()
            if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        ]
        if len(params) >= 2:
            out = ocr_fn(crop, box)
        else:
            out = ocr_fn(crop)
    except (TypeError, ValueError):
        out = ocr_fn(crop)
    if isinstance(out, dict):
        out = out.get("text") or out.get("ocr") or ""
    return str(out or "").strip()


_SFX_WORK_MAX_DIM = 1200
_SFX_RESIZE_TRIGGER = 1280
_SFX_MAX_REGIONS = 12


def _scale_work_box_to_native(
    wx0: int,
    wy0: int,
    wx1: int,
    wy1: int,
    scale_x: float,
    scale_y: float,
    orig_w: int,
    orig_h: int,
) -> tuple[int, int, int, int]:
    if scale_x == 1.0 and scale_y == 1.0:
        return int(wx0), int(wy0), int(wx1), int(wy1)
    nx0 = max(0, min(orig_w - 1, int(math.floor(wx0 / scale_x))))
    ny0 = max(0, min(orig_h - 1, int(math.floor(wy0 / scale_y))))
    nx1 = max(nx0 + 1, min(orig_w, int(math.ceil(wx1 / scale_x))))
    ny1 = max(ny0 + 1, min(orig_h, int(math.ceil(wy1 / scale_y))))
    return nx0, ny0, nx1, ny1


def _score_and_validate_sfx_cluster(
    work_cluster_mask: np.ndarray,
    work_rgb: np.ndarray,
    work_gray: np.ndarray,
    work_barrier: np.ndarray,
    work_bounds: tuple[int, int, int, int],
    native_bounds: tuple[int, int, int, int],
    member_comps: list[tuple],
    work_shape: tuple[int, int],
    orig_shape: tuple[int, int],
    work_min_area: int,
) -> tuple[bool, float, int]:
    """Validate an SFX candidate against giant illustration, gutter bleed, hatching,
    solid hair/coat block, and perimeter contrast guards.

    Returns (is_valid, glyph_confidence, work_fg_area).
    """
    work_h, work_w = work_shape
    orig_h, orig_w = orig_shape
    wx0, wy0, wx1, wy1 = work_bounds
    nx0, ny0, nx1, ny1 = native_bounds
    wbw, wbh = wx1 - wx0, wy1 - wy0
    nbw, nbh = nx1 - nx0, ny1 - ny0

    num_glyph_components = len(member_comps)
    if min(wbw, wbh) < 8 or not (1 <= num_glyph_components <= 28):
        return False, 0.0, 0

    # 1) Giant illustration & page-span limits (native coordinates)
    orig_page_area = orig_w * orig_h
    if (nbw * nbh) > int(0.12 * orig_page_area):
        return False, 0.0, 0
    if nbw > int(0.58 * orig_w) and nbh > int(0.58 * orig_h):
        return False, 0.0, 0
    if nbw > int(0.75 * orig_w) or nbh > int(0.75 * orig_h):
        minor_major = min(nbw, nbh) / max(1.0, max(nbw, nbh))
        if not (minor_major < 0.18 and 3 <= num_glyph_components <= 28):
            return False, 0.0, 0

    # 2) Scanner border / book-spine gutter bleed rejection
    touches_edge = (
        nx0 <= 4
        or ny0 <= 4
        or nx1 >= orig_w - 4
        or ny1 >= orig_h - 4
        or wx0 <= 1
        or wy0 <= 1
        or wx1 >= work_w - 1
        or wy1 >= work_h - 1
    )
    aspect = max(nbw, nbh) / max(1.0, min(nbw, nbh))
    min_edge_dim = max(14, int(min(orig_w, orig_h) * 0.012))
    if touches_edge and (min(nbw, nbh) < min_edge_dim or aspect > 11.0):
        return False, 0.0, 0
    if aspect >= 14.0 and min(wbw, wbh) <= 8:
        return False, 0.0, 0

    # 3) Foreground area & solid black hair/coat fill ratio guard
    work_fg_area = int(work_cluster_mask.sum())
    work_page_area = work_w * work_h
    if work_fg_area < work_min_area or work_fg_area > int(0.10 * work_page_area):
        return False, 0.0, work_fg_area

    fill_ratio = work_fg_area / max(1.0, wbw * wbh)
    if fill_ratio > 0.78:
        return False, 0.0, work_fg_area

    # Oriented bounding box fill ratio (accurately handles slanted SFX vs sparse art outlines)
    ys, xs = np.nonzero(work_cluster_mask)
    if len(xs) < 6:
        return False, 0.0, work_fg_area
    pts_cv = np.column_stack((xs, ys)).astype(np.float32)
    (_, _), (rw, rh), _ = cv2.minAreaRect(pts_cv)
    oriented_area = max(1.0, float(rw * rh))
    oriented_fill = work_fg_area / oriented_area
    if oriented_fill > 0.82 and min(rw, rh) >= 14.0 and num_glyph_components <= 3:
        return False, 0.0, work_fg_area
    if (wbw * wbh) >= int(0.025 * work_page_area) and oriented_fill < 0.08:
        return False, 0.0, work_fg_area

    # 4) Tangled cross-hatch web (enclosed hole count) & stroke-width uniformity
    contours, hierarchy = cv2.findContours(work_cluster_mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    n_holes = 0
    if hierarchy is not None:
        hier = hierarchy[0]
        for k, cnt in enumerate(contours):
            if int(hier[k][3]) >= 0 and cv2.contourArea(cnt) >= 4.0:
                n_holes += 1
    if n_holes > 28 or (num_glyph_components <= 4 and n_holes > 16):
        return False, 0.0, work_fg_area

    dist = cv2.distanceTransform(work_cluster_mask, cv2.DIST_L2, 5)
    nz = dist[work_cluster_mask > 0]
    if nz.size == 0:
        return False, 0.0, work_fg_area
    stroke_med = float(np.median(nz) * 2.0)
    stroke_p80 = float(np.percentile(nz, 80) * 2.0)
    stroke_p90 = float(np.percentile(nz, 90) * 2.0)
    stroke_ratio = stroke_p90 / max(1.0, stroke_med)

    # Massive solid art silhouette fused with hairline pen strokes
    if stroke_ratio > 4.2 and stroke_p90 >= 14.0:
        return False, 0.0, work_fg_area

    # Single/pair large hairline illustration drawing or hatching web
    if (wbw * wbh) >= int(0.015 * work_page_area) and stroke_med <= 2.2 and stroke_p80 <= 2.8 and num_glyph_components <= 2:
        return False, 0.0, work_fg_area

    # Sparse hairline pen-ink illustration curves / stray contour arcs (1-2px thin with sparse fill)
    if stroke_med <= 2.2 and stroke_p80 <= 2.6 and oriented_fill < 0.22:
        return False, 0.0, work_fg_area
    if num_glyph_components == 1 and stroke_p80 <= 2.6 and oriented_fill < 0.28:
        return False, 0.0, work_fg_area

    # Parallel thin cross-hatching stripes or dense tiny-speck clusters
    if num_glyph_components >= 6 and stroke_med <= 2.4 and stroke_p80 <= 3.2:
        hatch_like = 0
        for comp in member_comps:
            _, _, _, cw, ch, carea, _, _ = comp
            c_aspect = max(cw, ch) / max(1.0, min(cw, ch))
            c_fill = carea / max(1.0, cw * ch)
            if carea < 26 or c_aspect >= 4.0 or c_fill < 0.22:
                hatch_like += 1
        if (hatch_like / num_glyph_components) >= 0.60:
            return False, 0.0, work_fg_area

    if num_glyph_components >= 8:
        comp_areas = [float(comp[5]) for comp in member_comps]
        med_a = float(np.median(comp_areas))
        max_a = max(comp_areas)
        tiny_frac = sum(1 for a in comp_areas if a < 28.0) / num_glyph_components
        if tiny_frac >= 0.72 or (max_a / max(1.0, med_a) > 35.0 and med_a < 45.0):
            return False, 0.0, work_fg_area

    # 5) Meaningful contrast against immediate perimeter ring + hollowed solid hair/coat block guard
    ring_pad = 6
    rx0, ry0 = max(0, wx0 - ring_pad), max(0, wy0 - ring_pad)
    rx1, ry1 = min(work_w, wx1 + ring_pad), min(work_h, wy1 + ring_pad)
    local_mask = np.zeros((ry1 - ry0, rx1 - rx0), np.uint8)
    local_mask[wy0 - ry0:wy1 - ry0, wx0 - rx0:wx1 - rx0] = work_cluster_mask
    dilated = cv2.dilate(local_mask, np.ones((7, 7), np.uint8)) > 0
    raw_ring = dilated & (local_mask == 0)
    clean_ring = raw_ring & (work_barrier[ry0:ry1, rx0:rx1] == 0)
    ring = clean_ring if int(clean_ring.sum()) >= 16 else raw_ring
    if int(ring.sum()) < 10:
        return False, 0.0, work_fg_area

    sub_g = work_gray[ry0:ry1, rx0:rx1]
    sub_rgb = work_rgb[ry0:ry1, rx0:rx1]
    fg_bool = local_mask > 0
    med_fg_g = float(np.median(sub_g[fg_bool]))
    med_ring_g = float(np.median(sub_g[ring]))
    med_fg_rgb = np.median(sub_rgb[fg_bool], axis=0).astype(np.float32)
    med_ring_rgb = np.median(sub_rgb[ring], axis=0).astype(np.float32)
    ring_contrast = max(abs(med_fg_g - med_ring_g), float(np.max(np.abs(med_fg_rgb - med_ring_rgb))))
    if ring_contrast < 32.0:
        return False, 0.0, work_fg_area

    # Catch solid black hair/coat/shadow blocks whose outer rim was hollowed out by local MORPH_CLOSE:
    # real hollow letters (O/B/A) have bright paper inside their holes, whereas a hollowed solid art
    # silhouette has dark ink inside its interior matching med_fg_g!
    crop_g = work_gray[wy0:wy1, wx0:wx1]
    if med_fg_g < 120.0:
        if float(np.mean(crop_g < 105)) > 0.78:
            return False, 0.0, work_fg_area
        ext_cnts, _ = cv2.findContours(work_cluster_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if ext_cnts:
            filled = np.zeros_like(work_cluster_mask)
            cv2.drawContours(filled, ext_cnts, -1, 1, -1)
            hole_interior = (filled > 0) & (work_cluster_mask == 0)
            hole_px = int(hole_interior.sum())
            if hole_px >= 64:
                same_tone_frac = float(np.mean(np.abs(crop_g[hole_interior].astype(np.float32) - med_fg_g) < 35.0))
                if same_tone_frac >= 0.65 and (work_fg_area + hole_px) / oriented_area >= 0.55:
                    return False, 0.0, work_fg_area

    # 6) Compute glyph-likeness confidence score in [0.05, 0.99]
    contrast_score = min(1.0, ring_contrast / 140.0)
    if 0.18 <= oriented_fill <= 0.62:
        fill_score = 1.0
    elif oriented_fill < 0.18:
        fill_score = max(0.2, oriented_fill / 0.18)
    else:
        fill_score = max(0.2, 1.0 - (oriented_fill - 0.62) / 0.25)

    thickness_term = min(1.0, stroke_med / 4.0)
    uniformity_term = max(0.2, 1.0 - max(0.0, stroke_ratio - 1.8) / 3.0)
    stroke_score = 0.55 * thickness_term + 0.45 * uniformity_term

    if 2 <= num_glyph_components <= 16:
        comp_score = 1.0
    elif num_glyph_components == 1 or num_glyph_components <= 24:
        comp_score = 0.85
    else:
        comp_score = 0.70

    hole_penalty = max(0.0, (n_holes / max(1.0, float(num_glyph_components)) - 3.0) * 0.12)
    confidence = float(np.clip(
        0.35 * contrast_score + 0.25 * fill_score + 0.25 * stroke_score + 0.15 * comp_score - hole_penalty,
        0.05,
        0.99,
    ))
    return True, confidence, work_fg_area


def scan_page_sfx(
    image_or_path,
    bubble_boxes=(),
    *,
    text_mask: np.ndarray | None = None,
    ocr_fn=None,
    min_area: int = 180,
) -> list[dict]:
    """Scan standalone sound-effect clusters outside bubble_boxes.

    Resolution-normalizes pages with max(H, W) > 1280 to a 1200px working grid
    for scale-invariant clustering and <450ms latency, projecting surviving
    candidates accurately back to native coordinates.
    """
    rgb = _load_rgb(image_or_path)
    orig_h, orig_w = rgb.shape[:2]

    tm_native: np.ndarray | None = None
    if text_mask is not None:
        tm = np.asarray(text_mask)
        if tm.ndim == 3:
            tm = tm[:, :, 0]
        if tm.shape != (orig_h, orig_w):
            raise ValueError("text_mask phải có cùng kích thước HxW với ảnh đầu vào")
        tm_native = (tm > 0).astype(np.uint8)

    if max(orig_h, orig_w) > _SFX_RESIZE_TRIGGER:
        scale = float(_SFX_WORK_MAX_DIM) / float(max(orig_h, orig_w))
        work_w = max(1, int(round(orig_w * scale)))
        work_h = max(1, int(round(orig_h * scale)))
        work_rgb = cv2.resize(rgb, (work_w, work_h), interpolation=cv2.INTER_AREA)
    else:
        work_w, work_h = orig_w, orig_h
        work_rgb = rgb

    scale_x = work_w / float(orig_w)
    scale_y = work_h / float(orig_h)
    work_gray = cv2.cvtColor(work_rgb, cv2.COLOR_RGB2GRAY)

    norm_bubbles = _normalize_boxes(bubble_boxes, orig_w, orig_h)
    work_bubble_mask = np.zeros((work_h, work_w), np.uint8)
    for bx, by, bw, bh in norm_bubbles:
        wx0 = max(0, int(math.floor(bx * scale_x)) - 2)
        wy0 = max(0, int(math.floor(by * scale_y)) - 2)
        wx1 = min(work_w, int(math.ceil((bx + bw) * scale_x)) + 2)
        wy1 = min(work_h, int(math.ceil((by + bh) * scale_y)) + 2)
        work_bubble_mask[wy0:wy1, wx0:wx1] = 1

    work_panel_mask = _detect_panel_frame_mask(work_gray)

    if tm_native is not None:
        if work_w != orig_w or work_h != orig_h:
            tm_work = cv2.resize(tm_native, (work_w, work_h), interpolation=cv2.INTER_NEAREST)
        else:
            tm_work = tm_native
        raw_fg = ((tm_work > 0) & (work_bubble_mask == 0) & (work_panel_mask == 0)).astype(np.uint8)
        fg = _suppress_halftone_dots(raw_fg)
    else:
        fg = _extract_cv_sfx_strokes(work_rgb, work_gray, work_bubble_mask, work_panel_mask)

    if not np.any(fg):
        return []

    # Connected components of candidate strokes -> spatial-grid proximity clustering
    n_cc, labels, stats, centroids = cv2.connectedComponentsWithStats(fg, connectivity=8)
    comps = []
    for idx in range(1, n_cc):
        x, y, cw, ch, area = map(int, stats[idx])
        if area < 8 or max(cw, ch) < 4:
            continue
        comps.append((idx, x, y, cw, ch, area, float(centroids[idx][0]), float(centroids[idx][1])))

    if not comps:
        return []

    m = len(comps)
    parent = list(range(m))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    barrier = np.maximum(work_panel_mask, work_bubble_mask)
    page_cap = max(16, min(42, int(round(min(work_h, work_w) * 0.036))))
    giant_dim = max(160, int(round(min(work_w, work_h) * 0.22)))
    cell_size = max(16, page_cap)
    large_span_thresh = cell_size * 4

    grid: dict[tuple[int, int], list[int]] = {}
    large_indices: list[int] = []
    normal_indices: list[int] = []
    for i, comp in enumerate(comps):
        _, xi, yi, wi, hi, _, _, _ = comp
        if wi > large_span_thresh or hi > large_span_thresh:
            large_indices.append(i)
        else:
            normal_indices.append(i)
            gx0, gx1 = xi // cell_size, (xi + wi) // cell_size
            gy0, gy1 = yi // cell_size, (yi + hi) // cell_size
            for gx in range(gx0, gx1 + 1):
                for gy in range(gy0, gy1 + 1):
                    grid.setdefault((gx, gy), []).append(i)

    def _try_link(i: int, j: int) -> None:
        if find(i) == find(j):
            return
        _, xi, yi, wi, hi, _, cxi, cyi = comps[i]
        _, xj, yj, wj, hj, _, cxj, cyj = comps[j]
        dx = max(0, max(xi, xj) - min(xi + wi, xj + wj))
        if dx > page_cap:
            return
        dy = max(0, max(yi, yj) - min(yi + hi, yj + hj))
        if dy > page_cap:
            return
        gap = math.hypot(dx, dy)
        si = max(wi, hi)
        sj = max(wj, hj)
        adaptive_dist = min(page_cap, max(9.0, 0.55 * max(si, sj)))
        if gap > adaptive_dist:
            return
        max_s, min_s = (si, sj) if si >= sj else (sj, si)
        # Prevent merging wildly different scales across a wide gap
        if gap > 10.0 and max_s > max(12.0, min_s * 4.5):
            return
        # Prevent a giant illustration contour from pulling in an unrelated nearby SFX outside its box
        if gap > 4.0 and max_s >= giant_dim and max_s > min_s * 4.5:
            return
        if _segment_crosses_barrier(barrier, (cxi, cyi), (cxj, cyj)):
            return
        union(i, j)

    # Link normal components via 2D spatial grid
    for i in normal_indices:
        _, xi, yi, wi, hi, _, _, _ = comps[i]
        gx0, gx1 = (xi // cell_size) - 1, ((xi + wi) // cell_size) + 1
        gy0, gy1 = (yi // cell_size) - 1, ((yi + hi) // cell_size) + 1
        seen: set[int] = set()
        for gx in range(gx0, gx1 + 1):
            for gy in range(gy0, gy1 + 1):
                bucket = grid.get((gx, gy))
                if not bucket:
                    continue
                for j in bucket:
                    if j <= i or j in seen:
                        continue
                    seen.add(j)
                    _try_link(i, j)

    # Link large components against all spatially close components (only a few large components exist)
    for i in large_indices:
        _, xi, yi, wi, hi, _, _, _ = comps[i]
        x_lo, x_hi = xi - page_cap, xi + wi + page_cap
        y_lo, y_hi = yi - page_cap, yi + hi + page_cap
        for j in range(m):
            if j == i:
                continue
            _, xj, yj, wj, hj, _, _, _ = comps[j]
            if xj + wj < x_lo or xj > x_hi or yj + hj < y_lo or yj > y_hi:
                continue
            _try_link(i, j)

    groups: dict[int, list[int]] = {}
    for i in range(m):
        groups.setdefault(find(i), []).append(i)

    if work_w == orig_w and work_h == orig_h:
        work_min_area = min_area
    else:
        work_min_area = max(min(min_area, 150), int(round(min_area * scale_x * scale_y)))

    scored_candidates: list[dict] = []
    for member_indices in groups.values():
        if not (1 <= len(member_indices) <= 28):
            continue
        member_comps = [comps[i] for i in member_indices]
        wx0 = min(c[1] for c in member_comps)
        wy0 = min(c[2] for c in member_comps)
        wx1 = max(c[1] + c[3] for c in member_comps)
        wy1 = max(c[2] + c[4] for c in member_comps)
        wbw, wbh = wx1 - wx0, wy1 - wy0
        if min(wbw, wbh) < 8:
            continue

        nx0, ny0, nx1, ny1 = _scale_work_box_to_native(
            wx0, wy0, wx1, wy1, scale_x, scale_y, orig_w, orig_h,
        )
        nbw, nbh = nx1 - nx0, ny1 - ny0

        # Quick native bubble exclusion before mask build
        overlap_max = 0.0
        for bx, by, bbw, bbh in norm_bubbles:
            ox = max(0, min(nx1, bx + bbw) - max(nx0, bx))
            oy = max(0, min(ny1, by + bbh) - max(ny0, by))
            overlap_max = max(overlap_max, (ox * oy) / max(1, nbw * nbh))
        if overlap_max >= 0.35:
            continue

        # Fast size pre-check before allocating cluster_mask
        if (nbw * nbh) > int(0.12 * orig_w * orig_h) or (nbw > int(0.58 * orig_w) and nbh > int(0.58 * orig_h)):
            continue

        sub_labels = labels[wy0:wy1, wx0:wx1]
        work_cluster_mask = np.zeros((wbh, wbw), np.uint8)
        for comp in member_comps:
            work_cluster_mask[sub_labels == comp[0]] = 1

        is_valid, confidence, work_fg_area = _score_and_validate_sfx_cluster(
            work_cluster_mask,
            work_rgb,
            work_gray,
            barrier,
            (wx0, wy0, wx1, wy1),
            (nx0, ny0, nx1, ny1),
            member_comps,
            (work_h, work_w),
            (orig_h, orig_w),
            work_min_area,
        )
        if not is_valid:
            continue

        scored_candidates.append({
            "confidence": round(confidence, 4),
            "work_fg_area": work_fg_area,
            "work_bounds": (wx0, wy0, wx1, wy1),
            "native_bounds": (nx0, ny0, nx1, ny1),
            "work_cluster_mask": work_cluster_mask,
        })

    if not scored_candidates:
        return []

    # Rank by glyph-likeness confidence and cap output to at most 12 top SFX regions per page
    scored_candidates.sort(key=lambda item: (-item["confidence"], -item["work_fg_area"]))
    top_candidates = scored_candidates[:_SFX_MAX_REGIONS]

    native_gray_ref = work_gray if (work_w == orig_w and work_h == orig_h) else None
    inv_area_scale = 1.0 / max(1e-9, scale_x * scale_y)

    candidates = []
    for cand in top_candidates:
        wx0, wy0, wx1, wy1 = cand["work_bounds"]
        nx0, ny0, nx1, ny1 = cand["native_bounds"]
        nbw, nbh = nx1 - nx0, ny1 - ny0
        box = [int(nx0), int(ny0), int(nbw), int(nbh)]
        work_cluster_mask = cand["work_cluster_mask"]

        angle_deg, orientation = _estimate_cluster_angle_and_orientation(work_cluster_mask)
        bg_complexity, redraw_difficulty = _classify_bg_complexity(rgb, native_gray_ref, box, work_cluster_mask)
        crop = rgb[ny0:ny1, nx0:nx1]
        raw_ocr = _invoke_ocr(ocr_fn, crop, box)
        visual_style = _classify_visual_style(
            work_cluster_mask,
            work_gray[wy0:wy1, wx0:wx1],
            orientation,
            angle_deg,
            raw_ocr,
        )
        translation = translate_sfx_jp(raw_ocr, context_hint=f"{bg_complexity} {redraw_difficulty}") if raw_ocr else None
        native_area = cand["work_fg_area"] if (work_w == orig_w and work_h == orig_h) else int(round(cand["work_fg_area"] * inv_area_scale))

        candidates.append({
            "box": box,
            "area": native_area,
            "angle_deg": angle_deg,
            "orientation": orientation,
            "visual_style": visual_style,
            "bg_complexity": bg_complexity,
            "redraw_difficulty": redraw_difficulty,
            "raw_ocr": raw_ocr,
            "translation": translation,
            "confidence": cand["confidence"],
        })

    # Sort surviving top candidates deterministically in manga reading order: top band then right-to-left
    band_h = max(40, orig_h // 10)
    candidates.sort(key=lambda item: (item["box"][1] // band_h, -item["box"][0], item["box"][1]))

    results: list[dict] = []
    for idx, item in enumerate(candidates, 1):
        entry = {"id": f"SFX{idx:03d}"}
        entry.update(item)
        results.append(entry)
    return results


# ---------------------------------------------------------------------------
# Non-Destructive Manifest Storage & Placement Planner
# ---------------------------------------------------------------------------

_SFX_ID_RE = re.compile(r"^SFX[0-9]+$")


def upsert_sfx_region(manifest: dict, sfx_entry: dict) -> dict:
    """Insert or update an SFX region under manifest['sfx_regions'] without touching manifest['regions']."""
    if not isinstance(manifest, dict):
        raise ValueError("manifest phải là dict")
    if not isinstance(sfx_entry, dict):
        raise ValueError("sfx_entry phải là dict")

    existing_list = manifest.get("sfx_regions")
    if existing_list is None:
        existing_list = []
        manifest["sfx_regions"] = existing_list
    elif not isinstance(existing_list, list):
        raise ValueError("manifest['sfx_regions'] phải là danh sách")

    entry = copy.deepcopy(sfx_entry)
    sid = entry.get("id")
    if not sid:
        used_nums = []
        for item in existing_list:
            m = re.fullmatch(r"SFX([0-9]+)", str(item.get("id", "")))
            if m:
                used_nums.append(int(m.group(1)))
        next_num = (max(used_nums) + 1) if used_nums else 1
        sid = f"SFX{next_num:03d}"
        entry["id"] = sid
    elif not isinstance(sid, str) or not _SFX_ID_RE.fullmatch(sid):
        raise ValueError(f"ID SFX không hợp lệ (cần dạng SFX001): {sid}")

    box = entry.get("box")
    if not isinstance(box, (list, tuple)) or len(box) != 4:
        raise ValueError("SFX box phải có 4 tọa độ [x, y, w, h]")
    bx, by, bw, bh = [int(v) for v in box]
    if bw < 1 or bh < 1 or bx < 0 or by < 0:
        raise ValueError("Tọa độ SFX box không hợp lệ")
    if "width" in manifest and "height" in manifest:
        mw, mh = int(manifest["width"]), int(manifest["height"])
        if bx + bw > mw or by + bh > mh:
            raise ValueError("SFX box vượt kích thước trang trong manifest")
    entry["box"] = [bx, by, bw, bh]

    angle = float(entry.get("angle_deg", 0.0))
    entry["angle_deg"] = round(float(np.clip(angle, -60.0, 60.0)), 2)

    difficulty = str(entry.get("redraw_difficulty", "medium"))
    mode = entry.get("mode") or ("gloss_beside" if difficulty == "hard" else "replace")
    if mode not in ("replace", "gloss_beside"):
        raise ValueError(f"Chế độ đặt SFX không hợp lệ: {mode}")
    entry["mode"] = mode

    # Upsert strictly in manifest['sfx_regions'] — NEVER mutate manifest['regions']
    for idx, cur in enumerate(existing_list):
        if cur.get("id") == sid:
            existing_list[idx] = entry
            return entry
    existing_list.append(entry)
    return entry


def _boxes_overlap(a: list[int], b: list[int]) -> bool:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return ax < bx + bw and ax + aw > bx and ay < by + bh and ay + ah > by


def _quietness_score(gray: np.ndarray | None, box: list[int]) -> float:
    if gray is None:
        return 0.5
    x, y, w, h = box
    patch = gray[y:y + h, x:x + w]
    if patch.size == 0:
        return 0.0
    std = float(np.std(patch))
    gx = cv2.Sobel(patch, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(patch, cv2.CV_32F, 0, 1, ksize=3)
    grad = float(np.mean(np.hypot(gx, gy)))
    # Higher score = quieter/flatter margin (0..1)
    std_term = max(0.0, 1.0 - std / 65.0)
    grad_term = max(0.0, 1.0 - grad / 90.0)
    return round(0.55 * std_term + 0.45 * grad_term, 4)


def plan_sfx_placement(
    sfx_region: dict,
    image_or_shape,
    *,
    bubble_boxes=(),
    mode: str | None = None,
) -> dict:
    """Plan SFX typesetting placement in 'replace' or 'gloss_beside' mode.

    - 'replace': centered on the SFX box at angle_deg with a high-contrast stroke halo.
    - 'gloss_beside': compact '*xèo xèo*' placed in the quietest adjacent margin
      without overlapping the original SFX art or any speech bubbles.
    """
    gray: np.ndarray | None = None
    if isinstance(image_or_shape, (tuple, list)) and len(image_or_shape) >= 2 and all(isinstance(v, int) for v in image_or_shape[:2]):
        page_h, page_w = int(image_or_shape[0]), int(image_or_shape[1])
    else:
        rgb = _load_rgb(image_or_shape)
        page_h, page_w = rgb.shape[:2]
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)

    bx, by, bw, bh = [int(v) for v in sfx_region["box"]]
    angle_deg = round(float(np.clip(float(sfx_region.get("angle_deg", 0.0)), -60.0, 60.0)), 2)
    difficulty = str(sfx_region.get("redraw_difficulty", "medium"))
    chosen_mode = mode or sfx_region.get("mode") or ("gloss_beside" if difficulty == "hard" else "replace")
    if chosen_mode not in ("replace", "gloss_beside"):
        raise ValueError(f"Chế độ đặt SFX không hợp lệ: {chosen_mode}")

    # Resolve text & style defaults
    vi_text = str(sfx_region.get("vi_sfx") or sfx_region.get("translation_text") or "").strip()
    trans_meta = sfx_region.get("translation") if isinstance(sfx_region.get("translation"), dict) else None
    if not vi_text and trans_meta:
        vi_text = str(trans_meta.get("vi_sfx") or "").strip()
    if not vi_text and sfx_region.get("raw_ocr"):
        trans_meta = translate_sfx_jp(sfx_region["raw_ocr"], context_hint=difficulty)
        vi_text = str(trans_meta.get("vi_sfx") or "").strip()

    font_role = (
        sfx_region.get("recommended_font_role")
        or (trans_meta.get("recommended_font_role") if trans_meta else None)
        or "sfx_ambient"
    )
    fill_color = list(
        sfx_region.get("fill_color")
        or (trans_meta.get("fill_color") if trans_meta else None)
        or [18, 18, 18]
    )
    stroke_color = list(
        sfx_region.get("stroke_color")
        or (trans_meta.get("stroke_color") if trans_meta else None)
        or [255, 255, 255]
    )

    if chosen_mode == "replace":
        font_size = max(14, min(96, int(round(min(bw, bh) * 0.48))))
        stroke_px = max(2, min(8, int(round(font_size * 0.14))))
        return {
            "id": sfx_region.get("id", "SFX001"),
            "mode": "replace",
            "text": vi_text,
            "placement_box": [bx, by, bw, bh],
            "anchor": [bx + bw // 2, by + bh // 2],
            "angle_deg": angle_deg,
            "font_size_px": font_size,
            "font_role": font_role,
            "fill_color": fill_color,
            "stroke": {"enabled": True, "size": stroke_px, "color": stroke_color},
            "clean_required": True,
            "margin_side": "center",
            "quietness_score": 1.0,
        }

    # --- 'gloss_beside' mode ---
    raw_gloss = vi_text or str(sfx_region.get("vi_gloss") or "sfx").strip()
    clean_gloss = raw_gloss.strip("* ").lower()
    gloss_text = f"*{clean_gloss}*"

    font_size = max(12, min(28, int(round(min(page_w, page_h) * 0.018))))
    gw = max(48, min(int(page_w * 0.28), int(round(len(gloss_text) * font_size * 0.62)) + 12))
    gh = max(20, int(round(font_size * 1.5)) + 6)
    gap = 6

    norm_bubbles = _normalize_boxes(bubble_boxes, page_w, page_h)
    sfx_box = [bx, by, bw, bh]

    # Candidate quiet margin slots around the SFX box
    raw_slots = [
        ("right", bx + bw + gap, by + (bh - gh) // 2),
        ("left", bx - gap - gw, by + (bh - gh) // 2),
        ("bottom", bx + (bw - gw) // 2, by + bh + gap),
        ("top", bx + (bw - gw) // 2, by - gap - gh),
        ("bottom_right", bx + bw + gap, by + bh - gh),
        ("top_right", bx + bw + gap, by),
        ("bottom_left", bx - gap - gw, by + bh - gh),
        ("top_left", bx - gap - gw, by),
    ]

    best_slot = None
    for side, cx0, cy0 in raw_slots:
        x0 = max(4, min(page_w - gw - 4, cx0))
        y0 = max(4, min(page_h - gh - 4, cy0))
        cand = [int(x0), int(y0), int(min(gw, page_w - 8)), int(min(gh, page_h - 8))]
        if _boxes_overlap(cand, sfx_box):
            continue
        bubble_hit = any(_boxes_overlap(cand, b) for b in norm_bubbles)
        q_score = _quietness_score(gray, cand)
        # Heavily penalize bubble overlaps so clean margins always win
        rank = (0 if not bubble_hit else -2.0) + q_score
        if best_slot is None or rank > best_slot[0]:
            best_slot = (rank, side, cand, q_score)

    if best_slot is None:
        # Fallback: clamp below or above inside page bounds
        fy = min(page_h - gh - 4, by + bh + gap) if by + bh + gap + gh <= page_h else max(4, by - gap - gh)
        fx = max(4, min(page_w - gw - 4, bx))
        cand = [int(fx), int(fy), int(min(gw, page_w - 8)), int(min(gh, page_h - 8))]
        side = "bottom" if fy >= by else "top"
        q_score = _quietness_score(gray, cand)
    else:
        _, side, cand, q_score = best_slot

    gx, gy, g_w, g_h = cand
    return {
        "id": sfx_region.get("id", "SFX001"),
        "mode": "gloss_beside",
        "text": gloss_text,
        "placement_box": cand,
        "anchor": [gx + g_w // 2, gy + g_h // 2],
        "angle_deg": 0.0,
        "font_size_px": font_size,
        "font_role": "sfx_ambient",
        "fill_color": [20, 20, 20],
        "stroke": {"enabled": True, "size": 3, "color": [255, 255, 255]},
        "clean_required": False,
        "margin_side": side,
        "quietness_score": q_score,
    }
