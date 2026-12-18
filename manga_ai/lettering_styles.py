"""Python mirror of ``scripts/lettering_styles.jsxinc`` (MTAStyles).

Manages series lettering style profiles, TypeR JSON imports (library and folder
exports), prefix-based style resolution, and font/size preparation with exact
validation parity against ExtendScript.
"""
from __future__ import annotations

import copy
import math
import re
from pathlib import Path

from .io import read_json, write_json
from .runtime import paths as runtime_paths

ROLES = ('dialogue', 'box', 'shout')
EXTENDED_ROLES = (
    'dialogue', 'box', 'shout',
    'thought', 'whisper', 'title_menu',
    'sfx_impact', 'sfx_slash', 'sfx_soft', 'sfx_tremble', 'sfx_sizzle',
)
_CONTEXT_ROLE_FALLBACKS = {
    'dialogue': ('dialogue',),
    'box': ('box', 'dialogue'),
    'shout': ('shout',),
    'thought': ('thought', 'box', 'dialogue'),
    'whisper': ('whisper', 'dialogue'),
    'title_menu': ('title_menu', 'box'),
    'sfx_impact': ('sfx_impact', 'shout'),
    'sfx_slash': ('sfx_slash', 'sfx_impact', 'shout'),
    'sfx_tremble': ('sfx_tremble', 'shout'),
    'sfx_soft': ('sfx_soft', 'shout'),
    'sfx_sizzle': ('sfx_sizzle', 'sfx_soft', 'sfx_impact', 'shout'),
}
_ROLE_LABELS = ('Thoại thường', 'Dẫn chuyện', 'Hét')
_UNIT_PX_RE = re.compile(r'^(pixelsUnit|px)$')


def _trim(value) -> str:
    return ('' if value is None else str(value)).strip()


def _number(value, low: float, high: float, label: str):
    if type(value) is bool or not isinstance(value, (int, float)) or not math.isfinite(value) or value < low or value > high:
        raise ValueError(f'{label} không hợp lệ.')
    return value


def _rgb(value) -> list:
    if not isinstance(value, list) or len(value) != 3:
        raise ValueError('Màu cần ba số RGB.')
    return [_number(value[0], 0, 255, 'RGB'), _number(value[1], 0, 255, 'RGB'), _number(value[2], 0, 255, 'RGB')]


def _color(value: dict) -> list:
    if not isinstance(value, dict):
        raise ValueError('Màu cần ba số RGB.')
    r = value['red'] if 'red' in value else value.get('r')
    g = value['green'] if 'green' in value else value.get('g')
    b = value['blue'] if 'blue' in value else value.get('b')
    return _rgb([r, g, b])


def style(s: dict) -> dict:
    if not isinstance(s, dict) or not _trim(s.get('id')) or not _trim(s.get('name')) or not _trim(s.get('font')):
        raise ValueError('Style cần ID, tên và PostScript font.')
    unit = s.get('unit') or 'px'
    if unit not in ('px', 'pt'):
        raise ValueError('Đơn vị cỡ chữ cần px hoặc pt.')
    out = {
        'id': _trim(s.get('id')),
        'name': _trim(s.get('name')),
        'font': _trim(s.get('font')),
        'size': _number(s.get('size'), 1, 1000, 'Cỡ chữ'),
        'unit': unit,
        'color': _rgb(s.get('color') if 'color' in s and s['color'] is not None else [0, 0, 0]),
        'leading': _number(s['leading'] if 'leading' in s else 1.3, 1, 2.5, 'Giãn dòng'),
        'tracking': _number(s['tracking'] if 'tracking' in s else 0, -100, 1000, 'Tracking'),
        'bold': s.get('bold') is True,
        'italic': s.get('italic') is True,
        'prefixes': [],
    }
    if 'prefixes' in s and s['prefixes'] is not None:
        if not isinstance(s['prefixes'], list):
            raise ValueError('Tiền tố style không hợp lệ.')
        for item in s['prefixes']:
            if not isinstance(item, str):
                raise ValueError('Tiền tố cần là chuỗi.')
            p = _trim(item)
            if p:
                out['prefixes'].append(p)
    stroke = s.get('stroke')
    if isinstance(stroke, dict) and stroke.get('enabled') is not False:
        sz = stroke.get('size')
        if type(sz) is not bool and isinstance(sz, (int, float)) and sz > 0:
            out['stroke'] = {
                'size': _number(sz, 0, 50, 'Viền chữ'),
                'color': _rgb(stroke['color'] if 'color' in stroke and stroke['color'] is not None else [255, 255, 255]),
            }
    return out


def profile(p: dict) -> dict:
    if (not isinstance(p, dict) or not _trim(p.get('id')) or not _trim(p.get('name'))
            or not isinstance(p.get('styles'), list) or len(p['styles']) > 500):
        raise ValueError('Bộ style không hợp lệ (tối đa 500 style).')
    out = {'id': _trim(p.get('id')), 'name': _trim(p.get('name')), 'styles': [], 'roles': {}}
    ids = set()
    for item in p['styles']:
        st = style(item)
        if st['id'] in ids:
            raise ValueError('ID style bị lặp: ' + st['id'])
        ids.add(st['id'])
        out['styles'].append(st)
    raw_roles = p.get('roles') if isinstance(p.get('roles'), dict) else {}
    for role in EXTENDED_ROLES:
        rid = raw_roles.get(role)
        if rid:
            if rid not in ids:
                raise ValueError('Vai trò tham chiếu style không tồn tại.')
            out['roles'][role] = rid
    return out


def library(data: dict) -> dict:
    if not isinstance(data, dict) or data.get('schema') != 1 or not isinstance(data.get('profiles'), list):
        raise ValueError('Thư viện style không hợp lệ.')
    out = {'schema': 1, 'profiles': []}
    ids, names = set(), set()
    for item in data['profiles']:
        prof = profile(item)
        if prof['id'] in ids or prof['name'].lower() in names:
            raise ValueError('Bộ truyện bị lặp.')
        ids.add(prof['id'])
        names.add(prof['name'].lower())
        out['profiles'].append(prof)
    return out


def find(p: dict | None, style_id: str | None) -> dict | None:
    if not isinstance(p, dict) or not style_id:
        return None
    for st in p.get('styles') or ():
        if st.get('id') == style_id:
            return st
    return None


def missing_fonts(p: dict, fonts: list[str] | set[str]) -> list[str]:
    available = set(fonts)
    out, seen = [], set()
    for st in p.get('styles') or ():
        font = st.get('font')
        if font not in available and font not in seen:
            out.append(font)
            seen.add(font)
    return out


def defaults(name: str, profile_id: str, options: dict) -> dict:
    fonts = (options or {}).get('fonts') or {}
    std_size = (options or {}).get('standardSize') or 18
    p = {'id': profile_id, 'name': name, 'styles': [], 'roles': {}}
    for role, label in zip(ROLES, _ROLE_LABELS):
        p['styles'].append(style({'id': role, 'name': label, 'font': fonts.get(role, ''), 'size': std_size}))
        p['roles'][role] = role
    return p


def _scalar(v):
    return v.get('_value') if isinstance(v, dict) else v


def import_typer(data: dict, stamp: str | int = '1') -> dict:
    """Import TypeR library/folder JSON exports or native MMT schema-1 style profile."""
    if isinstance(data, dict) and data.get('schema') == 1 and data.get('styles') is not None and data.get('roles') is not None:
        native = profile(data)
        return {'styles': native['styles'], 'warnings': [], 'roles': native['roles']}
    raw_list = data.get('styles') if isinstance(data, dict) and data.get('styles') is not None else (
        data.get('exportedStyles') if isinstance(data, dict) else None
    )
    if not isinstance(raw_list, list) or not raw_list or len(raw_list) > 500:
        raise ValueError('Chọn JSON xuất thư viện hoặc thư mục style của TypeR (1–500 style).')
    out, warnings = [], []
    for idx, source in enumerate(raw_list):
        props = source.get('textProps') if isinstance(source, dict) else None
        layer = props.get('layerText') if isinstance(props, dict) else None
        ranges = layer.get('textStyleRange') if isinstance(layer, dict) else None
        paragraphs = layer.get('paragraphStyleRange') if isinstance(layer, dict) else None
        t = ranges[0].get('textStyle') if isinstance(ranges, list) and ranges and isinstance(ranges[0], dict) else None
        par = (paragraphs[0].get('paragraphStyle')
               if isinstance(paragraphs, list) and paragraphs and isinstance(paragraphs[0], dict) else None)
        if not isinstance(t, dict) or not t.get('fontPostScriptName'):
            src_name = (source.get('name') if isinstance(source, dict) else None) or (idx + 1)
            raise ValueError(f'Style {src_name} thiếu textProps.layerText hoặc PostScript font.')
        raw_size = t['size'] if 'size' in t else t.get('impliedFontSize')
        size = _scalar(raw_size)
        unit = (t['size'].get('_unit') if isinstance(t.get('size'), dict) else None) or props.get('typeUnit') or 'pointsUnit'
        if unit not in ('pointsUnit', 'pixelsUnit', 'pt', 'px'):
            raise ValueError('Đơn vị TypeR chưa hỗ trợ: ' + str(unit))
        lead = 0 if t.get('autoLeading') is True else _scalar(t.get('leading'))
        ratio = (lead / size) if (lead and size) else ((par.get('autoLeadingPercentage') if isinstance(par, dict) else None) or 1.3)
        if ratio < 1 or ratio > 2.5:
            warnings.append(f"{source.get('name')}: giãn dòng ngoài 1–2.5; dùng 1.3.")
            ratio = 1.3
        s = {
            'id': f'import_{stamp}_{idx}',
            'name': _trim(source.get('name')) or f'Style {idx + 1}',
            'font': t['fontPostScriptName'],
            'size': size,
            'unit': 'px' if _UNIT_PX_RE.match(unit) else 'pt',
            'color': _color(t['color']) if t.get('color') else [0, 0, 0],
            'leading': ratio,
            'tracking': t['tracking'] if 'tracking' in t else 0,
            'bold': t.get('syntheticBold') is True,
            'italic': t.get('syntheticItalic') is True,
            'prefixes': [] if source.get('prefixesDisabled') else (source.get('prefixes') or []),
        }
        src_stroke = source.get('stroke')
        if isinstance(src_stroke, dict) and src_stroke.get('enabled') is not False and (src_stroke.get('size') or 0) > 0:
            s['stroke'] = {
                'size': src_stroke['size'],
                'color': _color(src_stroke.get('color') or {'r': 255, 'g': 255, 'b': 255}),
            }
        out.append(style(s))
        if (len(ranges) > 1 or source.get('autoSizeByPageWidth')
                or (source.get('punctuationOnlyScale') or 0) > 1
                or ('horizontalScale' in t and t['horizontalScale'] != 100)
                or ('verticalScale' in t and t['verticalScale'] != 100)
                or t.get('baselineShift')
                or (t.get('underline') and t['underline'] != 'underlineOff')
                or (t.get('strikethrough') and t['strikethrough'] != 'strikethroughOff')
                or (isinstance(src_stroke, dict) and (
                    (src_stroke.get('position') and src_stroke['position'] != 'outer')
                    or ('opacity' in src_stroke and src_stroke['opacity'] != 100)))):
            warnings.append(
                f"{s['name']}: bỏ qua scale/baseline/trang trí, nhiều text run, viền đặc biệt hoặc quy tắc cỡ nâng cao."
            )
    warnings.append(
        'Nhập font, cỡ, RGB, giãn dòng, tracking, đậm/nghiêng giả, tiền tố và viền ngoài. '
        'Căn giữa và khung chữ ngang do bộ dàn chữ quản lý; các thuộc tính TypeR khác không được nhập.'
    )
    return {'styles': out, 'warnings': warnings}


def resolve_context_role(style_profile: dict | None, context_role: str) -> dict | None:
    """Resolve an extended context role to a style in ``style_profile`` with graceful fallback."""
    if not isinstance(style_profile, dict) or not context_role:
        return None
    roles_map = style_profile.get('roles') or {}
    if not isinstance(roles_map, dict):
        return None
    role = _trim(context_role)
    candidates = _CONTEXT_ROLE_FALLBACKS.get(role)
    if candidates is None:
        candidates = (role, 'shout') if role.startswith('sfx_') else (role, 'dialogue')
    for cand in candidates:
        st = find(style_profile, roles_map.get(cand))
        if st:
            return st
    return None


def resolve_with_prefix(p: dict | None, text: str, role: str = 'dialogue', explicit: str | None = None) -> dict:
    """Resolve style + stripped text + matched TypeR prefix (empty string if none)."""
    selected = find(p, explicit) if explicit else None
    if explicit and not selected:
        raise ValueError('Style đã chọn không còn tồn tại.')
    text_str = '' if text is None else str(text)
    prefix = ''
    if isinstance(p, dict):
        for st in p.get('styles') or ():
            for candidate in st.get('prefixes') or ():
                if text_str.startswith(candidate) and len(candidate) > len(prefix):
                    if not explicit:
                        selected = st
                    prefix = candidate
        if not selected:
            roles_map = p.get('roles') or {}
            selected = find(p, roles_map.get(role))
            if not selected and role and role not in ROLES:
                selected = resolve_context_role(p, role)
    stripped = _trim(text_str[len(prefix):]) if prefix else text_str
    return {'style': selected, 'text': stripped, 'prefix': prefix}


def resolve(p: dict | None, text: str, role: str = 'dialogue', explicit: str | None = None) -> dict:
    res = resolve_with_prefix(p, text, role, explicit)
    return {'style': res['style'], 'text': res['text']}


def prepare(options: dict, region: dict | None, text: str, resolution: float = 72.0) -> dict:
    out = copy.deepcopy(options) if isinstance(options, dict) else {}
    sp = out.get('styleProfile')
    if not sp:
        return {'options': out, 'text': text}
    res = resolve_with_prefix(sp, text, out.get('fontRole') or 'dialogue', out.get('styleId'))
    s = res['style']
    if s:
        out['font'] = s['font']
        out['textColor'] = list(s['color'])
        out['tracking'] = s['tracking']
        out['fauxBold'] = s['bold']
        out['fauxItalic'] = s['italic']
        out['leading'] = s['leading']
        out['autoLeading'] = False
        out['styleStroke'] = copy.deepcopy(s['stroke']) if s.get('stroke') else None
        out['appliedStyleId'] = s['id']
        size = s['size'] * (resolution / 72.0 if s['unit'] == 'pt' else (out.get('styleScale') or 1))
        out['targetSize'] = size
        out['max'] = size
        policy = out.get('sizePolicy')
        out['min'] = size * (1 if policy == 'fixed' else (.9 if policy == 'uniform' else .75))
        if policy == 'uniform' and out.get('fitMinScale') == .65:
            out['min'] = size * .65
        out['sparseBoost'] = 1
        out['maxCap'] = size
    return {'options': out, 'text': res['text']}


def default_library_path() -> Path:
    return runtime_paths.user_library_dir() / 'series_styles.json'


def _candidate_library_paths() -> list[Path]:
    user_dir = runtime_paths.user_library_dir()
    raw = [user_dir / 'series_styles.json', user_dir / 'lettering_styles.json']
    shared_dir = runtime_paths.shared_library_dir()
    if shared_dir is not None:
        raw.extend([shared_dir / 'series_styles.json', shared_dir / 'lettering_styles.json'])
    seen: set[Path] = set()
    ordered: list[Path] = []
    for cand in raw:
        key = cand.resolve() if cand.exists() else cand.expanduser()
        if key not in seen:
            seen.add(key)
            ordered.append(cand)
    return ordered


def load_library(path: Path | str | None = None) -> dict:
    if path is not None:
        target = Path(path)
        if not target.is_file():
            return {'schema': 1, 'profiles': []}
        return library(read_json(target))
    merged: list[dict] = []
    seen_ids: set[str] = set()
    seen_names: set[str] = set()
    for idx, cand in enumerate(_candidate_library_paths()):
        if not cand.is_file():
            continue
        try:
            loaded = library(read_json(cand))
        except (OSError, ValueError):
            if idx == 0:
                raise
            continue
        for prof in loaded['profiles']:
            name_key = prof['name'].lower()
            if prof['id'] in seen_ids or name_key in seen_names:
                continue
            seen_ids.add(prof['id'])
            seen_names.add(name_key)
            merged.append(prof)
    return {'schema': 1, 'profiles': merged}


def save_library(data: dict, path: Path | str | None = None) -> dict:
    cleaned = library(data)
    target = Path(path) if path is not None else default_library_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    write_json(target, cleaned)
    return cleaned


def upsert_profile(value: dict, path: Path | str | None = None) -> tuple[dict, dict]:
    prof = profile(value)
    data = load_library(path)
    replaced = False
    for idx, item in enumerate(data['profiles']):
        if item['id'] == prof['id']:
            data['profiles'][idx] = prof
            replaced = True
            break
    if not replaced:
        data['profiles'].append(prof)
    return prof, save_library(data, path)


def delete_profile(profile_id: str, path: Path | str | None = None) -> tuple[bool, dict]:
    data = load_library(path)
    kept = [item for item in data['profiles'] if item['id'] != profile_id]
    removed = len(kept) != len(data['profiles'])
    if removed:
        data['profiles'] = kept
        save_library(data, path)
    return removed, data
