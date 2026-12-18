"""Offline context-aware font & typography selector for Vietnamese manga dialogue and SFX.

Purely deterministic (zero external APIs or heavy model weights). Combines bubble
geometry/metadata cues with Japanese and Vietnamese text cues to recommend concrete
PostScript fonts and typography parameters from a series ``style_profile`` or a list
of ``available_fonts``.
"""
from __future__ import annotations

import math
import re
import unicodedata

from .lettering_styles import resolve_context_role

DIALOGUE_ROLES = ('dialogue', 'box', 'shout', 'thought', 'whisper', 'title_menu')
SFX_ROLES = ('sfx_impact', 'sfx_slash', 'sfx_tremble', 'sfx_soft', 'sfx_sizzle')
_SFX_ROLE_ALIASES = {
    'sfx_culinary': 'sfx_sizzle',
    'sfx_horror': 'sfx_tremble',
    'sfx_ambient': 'sfx_soft',
    'sfx_handwritten': 'sfx_soft',
}

_CORE_ROLE_MAP = {
    'dialogue': 'dialogue',
    'whisper': 'dialogue',
    'thought': 'dialogue',
    'box': 'box',
    'title_menu': 'box',
    'shout': 'shout',
}

_DIALOGUE_DEFAULTS = {
    'dialogue': 'MTOAstroCity',
    'box': '000SamaritanTB',
    'shout': 'MTOJamai',
    'thought': 'Itim-Regular',
    'whisper': 'MTOAstroCity',
    'title_menu': '000SamaritanTB',
}

_SFX_DEFAULTS = {
    'sfx_impact': 'MTOJamai',
    'sfx_slash': 'Bangers-Regular',
    'sfx_tremble': 'Sriracha-Regular',
    'sfx_soft': 'Itim-Regular',
    'sfx_sizzle': 'Pangolin-Regular',
}

# Higher weight = stronger category match when scoring available PostScript fonts.
_FONT_AFFINITY = {
    'dialogue': (
        ('mtoastrocity', 100), ('ccwildwords', 92), ('pangolin', 88), ('itim', 86),
        ('svn-comic', 84), ('patrickhand', 76), ('mali', 74), ('comic', 65),
    ),
    'box': (
        ('000samaritantb', 100), ('samaritan', 96), ('svn-times', 92), ('georgia', 86),
        ('timesnewroman', 82), ('merriweather', 80), ('notoserif', 78), ('patrickhand', 74),
        ('svn-arial', 70), ('arial', 60), ('times', 58), ('serif', 55),
    ),
    'shout': (
        ('mtojamai', 100), ('bangers', 94), ('sriracha', 84), ('mtd-', 82),
        ('utm-', 80), ('ccwildwords', 74), ('impact', 72), ('heavy', 68),
        ('black', 66), ('bold', 60), ('comic', 52),
    ),
    'thought': (
        ('itim', 92), ('pangolin', 90), ('patrickhand', 88), ('mali', 84),
        ('000samaritantb', 82), ('svn-times', 80), ('mtoastrocity', 78),
        ('italic', 68), ('oblique', 66), ('light', 55),
    ),
    'whisper': (
        ('mtoastrocity', 90), ('patrickhand', 88), ('itim', 86), ('pangolin', 84),
        ('000samaritantb', 80), ('svn-times', 78), ('italic', 72), ('light', 64),
        ('thin', 60),
    ),
    'title_menu': (
        ('000samaritantb', 96), ('svn-times', 92), ('mtd-', 90), ('utm-', 88),
        ('sriracha', 84), ('bangers', 80), ('mtojamai', 78), ('georgia', 76),
        ('mali-bold', 74), ('bold', 60),
    ),
    'sfx_impact': (
        ('mtojamai', 100), ('bangers', 96), ('mtd-', 88), ('utm-', 86),
        ('impact', 84), ('heavy', 78), ('black', 74), ('bold', 64),
    ),
    'sfx_slash': (
        ('bangers', 98), ('sriracha', 94), ('mtojamai', 90), ('mtd-', 86),
        ('utm-', 84), ('italic', 70), ('bold', 62),
    ),
    'sfx_tremble': (
        ('sriracha', 96), ('mali', 86), ('pangolin', 84), ('mtd-', 80),
        ('utm-', 78), ('mtojamai', 74), ('itim', 68),
    ),
    'sfx_soft': (
        ('itim', 96), ('patrickhand', 94), ('pangolin', 88), ('mali', 86),
        ('000samaritantb', 76), ('italic', 70), ('light', 64),
    ),
    'sfx_sizzle': (
        ('pangolin', 92), ('sriracha', 90), ('mtojamai', 84), ('bangers', 80),
        ('mali', 78), ('utm-', 74), ('mtd-', 74),
    ),
}

_DIALOGUE_MODIFIERS = {
    'dialogue': {'italic': False, 'bold': False, 'uppercase_hint': False, 'size_scale': 1.0, 'tracking_delta': 0},
    'box': {'italic': False, 'bold': False, 'uppercase_hint': False, 'size_scale': 0.95, 'tracking_delta': 5},
    'shout': {'italic': False, 'bold': True, 'uppercase_hint': True, 'size_scale': 1.2, 'tracking_delta': -10},
    'thought': {'italic': True, 'bold': False, 'uppercase_hint': False, 'size_scale': 0.95, 'tracking_delta': 10},
    'whisper': {'italic': True, 'bold': False, 'uppercase_hint': False, 'size_scale': 0.85, 'tracking_delta': 15},
    'title_menu': {'italic': False, 'bold': True, 'uppercase_hint': True, 'size_scale': 1.15, 'tracking_delta': 20},
}

_TITLE_MENU_VI_RE = re.compile(
    r'^\s*(?:MENU\b\.?\s*\d*|CHƯƠNG\s+\d+|ĐỆ\s+\S+\s+THOẠI|TẬP\s+\d+|THỰC ĐƠN\b|MÓN\s+)',
    re.IGNORECASE,
)
_TITLE_MENU_JP_RE = re.compile(r'(?:MENU\s*\.?\s*\d*|第[0-9一二三四五六七八九十百]+話|お?品書き)')
_NARRATION_VI_RE = re.compile(
    r'^\s*(?:Năm\s+\d{3,4}\b|Tại\s+\S+|Ở\s+\S+|Ngày\s+\d+|Tháng\s+\d+|Sáng\s+hôm\s+sau|Hôm\s+sau|Cùng\s+lúc\s+đó|Vài\s+(?:ngày|tuần|tháng|năm)|Trong\s+khi\s+đó|\[.+\]|【.+】)',
    re.IGNORECASE,
)
_SHOUT_PUNCT_RE = re.compile(r'(?:!!+|\?!|!\?|！？|！！|っ！|ッ！|っ!|ッ!)')
_THOUGHT_WRAP_RE = re.compile(r'^(?:\(.*\)|（.*）|\*.*\*)$', re.DOTALL)
_ELLIPSIS_EDGE_RE = re.compile(r'^(?:\u2026|\.{2,})|(?:\u2026|\.{2,})$')

_SFX_JP_PATTERNS = {
    'sfx_slash': re.compile(r'(?:ザシュ|スパ|シュッ|シャキ|ズバ|ギュン|ビュン|シュバッ|ジャキ|キン)'),
    'sfx_tremble': re.compile(r'(?:ブルブル|ガタガタ|カタカタ|ゾク|プルプル|グラグラ|ビク|ガクガク|わなわな)'),
    'sfx_sizzle': re.compile(r'(?:ジュ[ウッー]|グツグツ|パチパチ|シュワ|コトコト|ボーッ|プシュー|モクモク|ぐつぐつ)'),
    'sfx_soft': re.compile(r'(?:ふわ|フワ|そよ|ぽわ|きら|キラ|すー|しん|ほっ|にこ|ぽつ|ふう|サラサラ|さらさら)'),
    'sfx_impact': re.compile(r'(?:ドゴ|ドン|バン|バキ|ガシャン|ズドン|ゴゴゴ|バッ|ボカン|ドーン|ガツン|バーン|ズガ)'),
}
_SFX_VI_PATTERNS = {
    'sfx_slash': re.compile(r'\b(?:XOẸT|PHẬP|VỤT|ROẸT|LOÉ|KENG|XOẠC|SOẠT)\b', re.IGNORECASE),
    'sfx_tremble': re.compile(r'\b(?:RUN|LẬP CẬP|RÙNG MÌNH|LẮC|GIẬT|RÉT|RUN RẨY)\b', re.IGNORECASE),
    'sfx_sizzle': re.compile(r'\b(?:XÈO|XÌ XÈO|SÙI|SÔI|LÁCH TÁCH|TÍ TÁCH|XÌ)\b', re.IGNORECASE),
    'sfx_soft': re.compile(r'\b(?:NHẸ|ÊM|LUNG LINH|PHE PHẨY|MỀM|KHẼ|TĨNH LẶNG|THOANG THOẢNG)\b', re.IGNORECASE),
    'sfx_impact': re.compile(r'\b(?:ẦM|RẦM|ĐÙNG|BÙM|XOẢNG|RẮC|BỐP|CHÁT|RẦM RẦM|UỲNH|OẦM)\b', re.IGNORECASE),
}

_SFX_STYLE_SPECS = {
    'sfx_impact': {'bold': True, 'italic': False, 'scale': 1.25, 'tracking': -20, 'angle_deg': -6.0, 'stroke_px': 4, 'fill_rgb': [20, 20, 20]},
    'sfx_slash': {'bold': True, 'italic': True, 'scale': 1.15, 'tracking': 10, 'angle_deg': -12.0, 'stroke_px': 3, 'fill_rgb': [15, 15, 25]},
    'sfx_tremble': {'bold': False, 'italic': True, 'scale': 0.95, 'tracking': 40, 'angle_deg': 4.0, 'stroke_px': 2, 'fill_rgb': [45, 40, 65]},
    'sfx_soft': {'bold': False, 'italic': True, 'scale': 0.85, 'tracking': 30, 'angle_deg': 0.0, 'stroke_px': 1, 'fill_rgb': [85, 90, 105]},
    'sfx_sizzle': {'bold': True, 'italic': False, 'scale': 1.0, 'tracking': 15, 'angle_deg': -4.0, 'stroke_px': 2, 'fill_rgb': [175, 45, 25]},
}


def _norm_font_key(name: str) -> str:
    return re.sub(r'[^a-z0-9-]+', '', str(name or '').lower())


def _match_available_font(target: str, available_fonts: tuple[str, ...] | list[str]) -> str | None:
    if not target or not available_fonts:
        return None
    target_key = _norm_font_key(target)
    for font in available_fonts:
        if font == target:
            return font
    for font in available_fonts:
        if _norm_font_key(font) == target_key:
            return font
    return None


def _pick_font(
    role: str,
    *,
    available_fonts=(),
    style_profile: dict | None = None,
    prefer_italic: bool = False,
    prefer_bold: bool = False,
    defaults: dict[str, str],
) -> tuple[str, dict | None, str]:
    fonts = [str(f).strip() for f in (available_fonts or ()) if isinstance(f, str) and f.strip()]
    resolved_style = resolve_context_role(style_profile, role) if style_profile else None
    if resolved_style and resolved_style.get('font'):
        style_font = str(resolved_style['font']).strip()
        if not fonts:
            return style_font, resolved_style, 'style_profile'
        matched = _match_available_font(style_font, fonts)
        if matched:
            return matched, resolved_style, 'style_profile'

    if fonts:
        affinities = _FONT_AFFINITY.get(role, ())
        best_font = fonts[0]
        best_score = -1
        for idx, font in enumerate(fonts):
            key = _norm_font_key(font)
            score = 0
            for token, weight in affinities:
                if token in key:
                    score = max(score, weight)
            if prefer_italic and ('italic' in key or 'oblique' in key):
                score += 18
            if prefer_bold and ('bold' in key or 'heavy' in key or 'black' in key):
                score += 16
            if not prefer_italic and not prefer_bold and 'regular' in key:
                score += 4
            # Slight deterministic preference for earlier list order on ties.
            ranked = score * 1000 - idx
            if ranked > best_score:
                best_score = ranked
                best_font = font
        return best_font, resolved_style, 'available_fonts'

    return defaults.get(role, 'MTOAstroCity'), resolved_style, 'default_fallback'


def _polygon_box_fill_ratio(region: dict) -> float:
    pts = region.get('outline') or ()
    box = region.get('box') or ()
    if not isinstance(pts, (list, tuple)) or len(pts) < 4 or not isinstance(box, (list, tuple)) or len(box) != 4:
        return 0.0
    if box[2] <= 0 or box[3] <= 0:
        return 0.0
    area = 0.0
    for i, pt in enumerate(pts):
        nxt = pts[(i + 1) % len(pts)]
        area += pt[0] * nxt[1] - nxt[0] * pt[1]
    return abs(area) / 2.0 / float(box[2] * box[3])


def _is_uppercase_shout(text_vi: str) -> bool:
    letters = [c for c in text_vi if c.isalpha()]
    if len(letters) < 4:
        return False
    upper = sum(1 for c in letters if c.isupper())
    return upper == len(letters)


def _contrast_stroke_rgb(fill_rgb: list[int]) -> list[int]:
    r, g, b = fill_rgb
    lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
    return [20, 20, 20] if lum >= 165 else [255, 255, 255]


def recommend_dialogue_font(
    region: dict | None,
    *,
    text_vi: str = '',
    text_jp: str = '',
    flags: tuple[str, ...] | list[str] = (),
    available_fonts: tuple[str, ...] | list[str] = (),
    style_profile: dict | None = None,
    page_height: float = 1440,
) -> dict:
    """Recommend a context-appropriate Vietnamese manga font and style modifiers for a dialogue region."""
    reg = region if isinstance(region, dict) else {}
    vi = unicodedata.normalize('NFC', str(text_vi or '')).strip()
    jp = unicodedata.normalize('NFKC', str(text_jp or '')).strip()
    flag_set = {str(f).strip().lower() for f in (flags or ()) if f}

    raw_shape = reg.get('shape')
    shape_name = raw_shape.strip().lower() if isinstance(raw_shape, str) else ''
    explicit_role = str(reg.get('role') or reg.get('bubble_font_style') or '').strip().lower()
    kind = str(reg.get('kind') or '').strip().lower()

    box = reg.get('box') if isinstance(reg.get('box'), (list, tuple)) and len(reg.get('box')) == 4 else None
    y_ratio = reg.get('y_ratio')
    if y_ratio is None and box is not None and page_height and page_height > 0:
        y_ratio = float(box[1]) / float(page_height)
    near_top = isinstance(y_ratio, (int, float)) and math.isfinite(y_ratio) and y_ratio <= 0.18

    try:
        jaggedness = float(reg.get('jaggedness') or 0.0)
    except (TypeError, ValueError):
        jaggedness = 0.0
    is_jagged = jaggedness >= 0.45 or shape_name in ('jagged', 'spiky', 'burst', 'starburst', 'shout')
    is_box = bool(reg.get('is_box')) or shape_name in ('box', 'rect', 'rectangle', 'square') or _polygon_box_fill_ratio(reg) >= 0.90
    is_cloud = bool(reg.get('is_cloud')) or shape_name in ('cloud', 'thought', 'fluffy')

    has_shout_punct = bool(_SHOUT_PUNCT_RE.search(vi) or _SHOUT_PUNCT_RE.search(jp))
    has_caps_shout = _is_uppercase_shout(vi)
    has_title_cue = bool(
        explicit_role == 'title_menu'
        or kind in ('title', 'title_menu', 'menu', 'banner')
        or _TITLE_MENU_VI_RE.search(vi)
        or _TITLE_MENU_JP_RE.search(jp)
        or (near_top and is_box and 0 < len(vi) <= 42 and not re.search(r'[.!?…]$', vi) and not _NARRATION_VI_RE.search(vi))
    )
    has_thought_cue = bool(
        explicit_role == 'thought'
        or is_cloud
        or kind == 'monologue'
        or _THOUGHT_WRAP_RE.match(vi)
        or _THOUGHT_WRAP_RE.match(jp)
        or 'thought' in flag_set
    )
    has_box_cue = bool(
        explicit_role == 'box'
        or is_box
        or kind in ('narration', 'caption')
        or _NARRATION_VI_RE.search(vi)
    )
    word_count = len(re.findall(r'\S+', vi))
    has_whisper_cue = bool(
        explicit_role == 'whisper'
        or 'whisper' in flag_set
        or (
            not has_shout_punct
            and not has_caps_shout
            and not is_jagged
            and (_ELLIPSIS_EDGE_RE.search(vi) or _ELLIPSIS_EDGE_RE.search(jp))
            and 0 < len(vi) <= 34
            and word_count <= 7
            and '?' not in vi
        )
    )

    reasons: list[str] = []
    if has_title_cue:
        role = 'title_menu'
        reasons.append('menu/chapter title or top plaque cue')
    elif explicit_role == 'shout' or has_shout_punct or has_caps_shout or (is_jagged and not has_whisper_cue):
        role = 'shout'
        if is_jagged:
            reasons.append('jagged bubble geometry')
        if has_shout_punct or has_caps_shout:
            reasons.append('high-energy exclamation/uppercase cue')
        if explicit_role == 'shout':
            reasons.append('explicit shout role')
    elif has_thought_cue:
        role = 'thought'
        if is_cloud:
            reasons.append('cloud bubble geometry')
        if _THOUGHT_WRAP_RE.match(vi) or _THOUGHT_WRAP_RE.match(jp):
            reasons.append('parenthetical/asterisk monologue cue')
        if explicit_role == 'thought' or kind == 'monologue':
            reasons.append('monologue/thought role')
    elif has_box_cue:
        role = 'box'
        if is_box:
            reasons.append('rectangular box geometry')
        if _NARRATION_VI_RE.search(vi):
            reasons.append('narration/time/location cue')
        if kind in ('narration', 'caption') or explicit_role == 'box':
            reasons.append('box/narration role')
    elif has_whisper_cue:
        role = 'whisper'
        reasons.append('ellipsis with short low-energy utterance')
    else:
        role = 'dialogue'
        reasons.append('calm spoken dialogue')

    core_role = 'box' if (role == 'thought' and is_box) else _CORE_ROLE_MAP[role]
    mods = dict(_DIALOGUE_MODIFIERS[role])
    font, resolved_style, font_source = _pick_font(
        role,
        available_fonts=available_fonts,
        style_profile=style_profile,
        prefer_italic=mods['italic'],
        prefer_bold=mods['bold'],
        defaults=_DIALOGUE_DEFAULTS,
    )
    if resolved_style and font_source == 'style_profile':
        mods['bold'] = mods['bold'] or bool(resolved_style.get('bold'))
        mods['italic'] = mods['italic'] or bool(resolved_style.get('italic'))

    return {
        'role': role,
        'core_role': core_role,
        'postscript_font': font,
        'italic': mods['italic'],
        'bold': mods['bold'],
        'uppercase_hint': mods['uppercase_hint'],
        'size_scale': mods['size_scale'],
        'tracking_delta': mods['tracking_delta'],
        'reason': '; '.join(reasons) + f' [{font_source}]',
    }


def recommend_sfx_font(
    sfx_region: dict | None,
    *,
    text_vi: str = '',
    text_jp: str = '',
    visual_style: str = '',
    available_fonts: tuple[str, ...] | list[str] = (),
    style_profile: dict | None = None,
) -> dict:
    """Recommend an SFX font and visual rendering parameters from region geometry and onomatopoeia cues."""
    reg = sfx_region if isinstance(sfx_region, dict) else {}
    vi = unicodedata.normalize('NFC', str(text_vi or '')).strip()
    jp = unicodedata.normalize('NFKC', str(text_jp or '')).strip()
    style_hint = reg.get('style_hint') if isinstance(reg.get('style_hint'), dict) else {}
    vis_key = str(visual_style or reg.get('visual_style') or reg.get('style') or '').strip().lower()
    explicit_role = str(reg.get('role') or reg.get('recommended_font_role') or '').strip().lower()
    explicit_role = _SFX_ROLE_ALIASES.get(explicit_role, explicit_role)

    reasons: list[str] = []
    role = ''
    if explicit_role in SFX_ROLES:
        role = explicit_role
        reasons.append(f'explicit {role}')
    elif any(k in vis_key for k in ('slash', 'cut', 'sharp', 'speed', 'slice', 'swoosh')):
        role = 'sfx_slash'
        reasons.append(f'visual_style={vis_key}')
    elif any(k in vis_key for k in ('tremble', 'shake', 'shaky', 'fear', 'jitter', 'wobble')):
        role = 'sfx_tremble'
        reasons.append(f'visual_style={vis_key}')
    elif any(k in vis_key for k in ('sizzle', 'cook', 'heat', 'boil', 'steam', 'fry')):
        role = 'sfx_sizzle'
        reasons.append(f'visual_style={vis_key}')
    elif any(k in vis_key for k in ('soft', 'gentle', 'float', 'sparkle', 'glow', 'light', 'whisper')):
        role = 'sfx_soft'
        reasons.append(f'visual_style={vis_key}')
    elif any(k in vis_key for k in ('impact', 'heavy', 'boom', 'explode', 'slam', 'burst', 'brush')):
        role = 'sfx_impact'
        reasons.append(f'visual_style={vis_key}')

    if not role:
        for cand in ('sfx_sizzle', 'sfx_slash', 'sfx_tremble', 'sfx_soft', 'sfx_impact'):
            if (jp and _SFX_JP_PATTERNS[cand].search(jp)) or (vi and _SFX_VI_PATTERNS[cand].search(vi)):
                role = cand
                reasons.append(f'onomatopoeia match for {cand}')
                break

    box = reg.get('box') if isinstance(reg.get('box'), (list, tuple)) and len(reg.get('box')) == 4 else None
    raw_angle = reg.get('angle_deg')
    if raw_angle is None:
        raw_angle = reg.get('tilt_deg')
    if raw_angle is None:
        raw_angle = style_hint.get('tilt_deg')

    if not role:
        if box is not None:
            _, _, w, h = box
            area = max(1, w * h)
            aspect = max(w, h) / max(1.0, min(w, h))
            if aspect >= 2.8 and raw_angle is not None and abs(float(raw_angle)) >= 12:
                role = 'sfx_slash'
                reasons.append('elongated tilted SFX box')
            elif area >= 18000 or '!' in vi or '！' in jp or _is_uppercase_shout(vi):
                role = 'sfx_impact'
                reasons.append('large/high-energy SFX geometry')
            else:
                role = 'sfx_soft'
                reasons.append('compact low-intensity SFX geometry')
        else:
            role = 'sfx_impact' if ('!' in vi or '！' in jp or _is_uppercase_shout(vi)) else 'sfx_soft'
            reasons.append('intensity fallback')

    spec = _SFX_STYLE_SPECS[role]
    font, resolved_style, font_source = _pick_font(
        role,
        available_fonts=available_fonts,
        style_profile=style_profile,
        prefer_italic=spec['italic'],
        prefer_bold=spec['bold'],
        defaults=_SFX_DEFAULTS,
    )

    chars = max(1, len(re.sub(r'\s+', '', vi or jp or 'SFX')))
    if box is not None:
        _, _, bw, bh = box
        short_side = max(16.0, float(min(bw, bh)))
        long_side = max(short_side, float(max(bw, bh)))
        est = min(short_side * 0.78, (long_side / max(1.4, chars * 0.65)) * 1.15) * spec['scale']
        size_px = int(round(max(16.0, min(160.0, est))))
    else:
        size_px = int(round(42 * spec['scale']))

    angle_deg = round(float(raw_angle), 1) if isinstance(raw_angle, (int, float)) and math.isfinite(raw_angle) else spec['angle_deg']

    raw_ink = reg.get('ink_rgb') or style_hint.get('ink_rgb')
    if (isinstance(raw_ink, (list, tuple)) and len(raw_ink) == 3
            and all(isinstance(v, (int, float)) and 0 <= v <= 255 for v in raw_ink)):
        fill_rgb = [int(round(v)) for v in raw_ink]
    elif resolved_style and isinstance(resolved_style.get('color'), list) and len(resolved_style['color']) == 3:
        fill_rgb = [int(v) for v in resolved_style['color']]
    else:
        fill_rgb = list(spec['fill_rgb'])

    if resolved_style and isinstance(resolved_style.get('stroke'), dict):
        stroke_px = int(round(resolved_style['stroke'].get('size', spec['stroke_px'])))
        stroke_rgb = [int(v) for v in resolved_style['stroke'].get('color', _contrast_stroke_rgb(fill_rgb))]
    else:
        stroke_px = max(1, int(round(spec['stroke_px'] * (1.25 if size_px >= 64 else 1.0))))
        stroke_rgb = _contrast_stroke_rgb(fill_rgb)

    bold = bool(spec['bold'] or (resolved_style and resolved_style.get('bold')))
    italic = bool(spec['italic'] or (resolved_style and resolved_style.get('italic')))

    return {
        'role': role,
        'postscript_font': font,
        'bold': bold,
        'italic': italic,
        'size_px': size_px,
        'tracking': spec['tracking'],
        'angle_deg': angle_deg,
        'stroke_px': stroke_px,
        'stroke_rgb': stroke_rgb,
        'fill_rgb': fill_rgb,
        'reason': '; '.join(reasons) + f' [{font_source}]',
    }
