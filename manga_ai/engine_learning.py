"""Persistent local learning & calibration store for MMT OCR and clean engines.

Quantized ONNX weights (Baberu INT4/INT8, balloon.onnx, comic_ctd.onnx, lama_manga.onnx)
are fixed at runtime, so this module implements genuine local adaptation across runs:

1. OCR confidence calibration: tracks measured ``baberu_stats`` (``max_cost``,
   ``mean_cost``) on confirmed-correct vs confirmed-error reads to tune local retry
   and Smart Vision routing thresholds.
2. OCR strategy ranking: tracks which crop-preprocessing strategies (``inner_trim``,
   ``split_cols``, ``split_strip``, ``square_pad``, ``contrast``) win empirically.
3. Context-guarded lexical & confusion memory (global + series-scoped): learns
   verified vocabulary and repeated multi-character Baberu confusions from Vision OCR
   diffs and human edits (``user_corrected`` / ``verified``), used to score multi-variant
   OCR candidates and flag known failure patterns without blind single-char swaps.
4. Clean calibration: tracks residual-ink sweep, white fallback, and art fallback
   outcomes and adapts paper-level statistics within strict safety bounds.

All state is stored atomically under ``runtime_paths.user_library_dir() / 'engine_learning.json'``
so desktop/test sandboxes remain strictly isolated via ``MMT_APP_DATA_DIR``.
"""
from __future__ import annotations

from collections import Counter
import copy
from datetime import datetime, timezone
from difflib import SequenceMatcher
import json
import math
import os
from pathlib import Path
import re
import tempfile
import threading
import unicodedata

from .runtime import paths as runtime_paths

SCHEMA_VERSION = 1
STORE_FILENAME = 'engine_learning.json'
_LOCK = threading.RLock()
_CACHE: dict[str, tuple[tuple[int, int] | None, dict]] = {}

DEFAULT_STRATEGIES = ('inner_trim', 'split_cols', 'split_strip', 'square_pad', 'contrast')
_TERM_RE = re.compile(r'[\u4e00-\u9fff]{2,8}|[\u30a1-\u30faー]{3,10}|[\u4e00-\u9fff]+[\u3041-\u3096]{1,2}[\u4e00-\u9fff]+')
_PUNCT_STRIP_RE = re.compile(r'[\s\u3000・…\.。、,!?！？ー―\-～~「」『』()（）\[\]]+')

MAX_LEXICON_GLOBAL = 2000
MAX_LEXICON_SERIES = 600
MAX_CONFUSIONS_GLOBAL = 400
MAX_CONFUSIONS_SERIES = 200
MAX_COST_SAMPLES = 1200
MAX_ARCHETYPE_SAMPLES = 200
MAX_HISTORY = 50

BUBBLE_ARCHETYPES = (
    'narrow_vertical',
    'micro_pill',
    'oval_standard',
    'starburst_shout',
    'box_caption',
    'double_conjoined',
    'cloud_thought',
    'borderless_float',
)

ARCHETYPE_DEFAULT_PRIORS: dict[str, dict] = {
    'narrow_vertical': {
        'safe_inset_ratio': 0.07,
        'ocr_pad_ratio': 0.08,
        'sfx_disambiguation_confidence': 0.85,
        'needs_micro_fit': True,
        'strip_border_strokes': True,
    },
    'micro_pill': {
        'safe_inset_ratio': 0.06,
        'ocr_pad_ratio': 0.10,
        'sfx_disambiguation_confidence': 0.78,
        'needs_micro_fit': True,
        'strip_border_strokes': True,
    },
    'oval_standard': {
        'safe_inset_ratio': 0.11,
        'ocr_pad_ratio': 0.06,
        'sfx_disambiguation_confidence': 0.90,
        'needs_micro_fit': False,
        'strip_border_strokes': True,
    },
    'starburst_shout': {
        'safe_inset_ratio': 0.18,
        'ocr_pad_ratio': 0.05,
        'sfx_disambiguation_confidence': 0.72,
        'needs_micro_fit': False,
        'strip_border_strokes': True,
    },
    'box_caption': {
        'safe_inset_ratio': 0.06,
        'ocr_pad_ratio': 0.06,
        'sfx_disambiguation_confidence': 0.88,
        'needs_micro_fit': False,
        'strip_border_strokes': False,
    },
    'double_conjoined': {
        'safe_inset_ratio': 0.12,
        'ocr_pad_ratio': 0.06,
        'sfx_disambiguation_confidence': 0.92,
        'needs_micro_fit': False,
        'strip_border_strokes': True,
    },
    'cloud_thought': {
        'safe_inset_ratio': 0.15,
        'ocr_pad_ratio': 0.06,
        'sfx_disambiguation_confidence': 0.90,
        'needs_micro_fit': False,
        'strip_border_strokes': True,
    },
    'borderless_float': {
        'safe_inset_ratio': 0.04,
        'ocr_pad_ratio': 0.08,
        'sfx_disambiguation_confidence': 0.60,
        'needs_micro_fit': False,
        'strip_border_strokes': False,
    },
}

_OUTCOME_SUCCESS = frozenset(('ok', 'success', 'pass', 'passed', 'fit', 'fit_ok', 'clean', 'verified', 'good'))
_OUTCOME_RESCUE = frozenset(('rescued', 'micro_rescued', 'tight_fit', 'retry_ok', 'retry'))
_OUTCOME_OVERFLOW = frozenset(('overflow', 'no_fit', 'fit_fail', 'khong_vua'))
_OUTCOME_BORDER = frozenset(('border_intrusion', 'clip', 'clipped', 'border_noise'))
_OUTCOME_SFX = frozenset(('sfx_confused', 'sfx_false_positive', 'no_text_evidence', 'sfx'))


def _canonical_archetype(archetype: str | None) -> str:
    key = str(archetype or '').strip().lower()
    return key if key in ARCHETYPE_DEFAULT_PRIORS else 'oval_standard'


def _empty_archetype_entry(archetype: str) -> dict:
    arch = _canonical_archetype(archetype)
    defaults = ARCHETYPE_DEFAULT_PRIORS[arch]
    return {
        'observations': 0,
        'successes': 0,
        'failures': 0,
        'rescues': 0,
        'sfx_confused': 0,
        'overflow_failures': 0,
        'border_failures': 0,
        'inset_samples': [],
        'ocr_conf_samples': [],
        'ema_inset_ratio': float(defaults['safe_inset_ratio']),
        'ema_ocr_conf': 0.85,
        'ema_sfx_rate': round(1.0 - float(defaults['sfx_disambiguation_confidence']), 4),
    }


def _normalize_archetype_entry(archetype: str, raw: dict | None) -> dict:
    entry = _empty_archetype_entry(archetype)
    if not isinstance(raw, dict):
        return entry
    for key in ('observations', 'successes', 'failures', 'rescues', 'sfx_confused', 'overflow_failures', 'border_failures'):
        if isinstance(raw.get(key), (int, float)) and not isinstance(raw.get(key), bool):
            entry[key] = max(0, int(raw[key]))
    if isinstance(raw.get('inset_samples'), list):
        vals = [
            round(max(0.02, min(0.35, float(v))), 4)
            for v in raw['inset_samples']
            if isinstance(v, (int, float)) and math.isfinite(float(v))
        ]
        entry['inset_samples'] = vals[-MAX_ARCHETYPE_SAMPLES:]
    if isinstance(raw.get('ocr_conf_samples'), list):
        vals = []
        for v in raw['ocr_conf_samples']:
            if isinstance(v, (int, float)) and math.isfinite(float(v)):
                fv = float(v)
                if fv > 1.0:
                    fv = fv / 100.0
                vals.append(round(max(0.0, min(1.0, fv)), 4))
        entry['ocr_conf_samples'] = vals[-MAX_ARCHETYPE_SAMPLES:]
    if isinstance(raw.get('ema_inset_ratio'), (int, float)) and math.isfinite(float(raw['ema_inset_ratio'])):
        entry['ema_inset_ratio'] = round(max(0.02, min(0.35, float(raw['ema_inset_ratio']))), 4)
    if isinstance(raw.get('ema_ocr_conf'), (int, float)) and math.isfinite(float(raw['ema_ocr_conf'])):
        fv = float(raw['ema_ocr_conf'])
        if fv > 1.0:
            fv = fv / 100.0
        entry['ema_ocr_conf'] = round(max(0.0, min(1.0, fv)), 4)
    if isinstance(raw.get('ema_sfx_rate'), (int, float)) and math.isfinite(float(raw['ema_sfx_rate'])):
        entry['ema_sfx_rate'] = round(max(0.0, min(1.0, float(raw['ema_sfx_rate']))), 4)
    return entry


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def normalize_for_eval(text: str | None) -> str:
    s = unicodedata.normalize('NFKC', text or '')
    return _PUNCT_STRIP_RE.sub('', s)


def char_error_rate(ref: str, hyp: str) -> float:
    """Normalized Levenshtein CER on punctuation-stripped NFKC strings."""
    a = normalize_for_eval(ref)
    b = normalize_for_eval(hyp)
    if not a:
        return 0.0 if not b else 1.0
    m, n = len(a), len(b)
    dp = list(range(n + 1))
    for i in range(1, m + 1):
        prev = dp[0]
        dp[0] = i
        ai = a[i - 1]
        for j in range(1, n + 1):
            cur = dp[j]
            dp[j] = min(dp[j] + 1, dp[j - 1] + 1, prev + (0 if ai == b[j - 1] else 1))
            prev = cur
    return dp[n] / float(m)


def has_non_jis_kanji(text: str | None) -> list[str]:
    """Return CJK Unified Ideographs in ``text`` outside JIS X 0208 (typical Simplified Chinese leak)."""
    bad = []
    for ch in text or '':
        if '\u4e00' <= ch <= '\u9fff':
            try:
                ch.encode('euc_jp')
            except UnicodeEncodeError:
                bad.append(ch)
    return bad


def has_ngram_repetition_loop(text: str | None) -> bool:
    """Detect degenerate decoder cycles such as ``ここで\\nここで\\nここで...`` or repeated clauses."""
    raw = unicodedata.normalize('NFKC', text or '').strip()
    if len(raw) < 16:
        return False
    # 1) Line-level repeat (e.g. 'ここで\n' repeated >= 4 times)
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    if len(lines) >= 5:
        counts = Counter(lines)
        top_line, top_cnt = counts.most_common(1)[0]
        if top_cnt >= 4 and len(top_line) >= 2 and top_cnt * len(top_line) >= len(raw) * 0.25:
            return True
    # 2) Contiguous n-gram cycle (n = 2..14) repeated >= 4 consecutive times
    compact = re.sub(r'\s+', '', raw)
    n_len = len(compact)
    if n_len >= 12:
        for span in range(2, min(15, n_len // 4 + 1)):
            # Check trailing cycle (decoder stuck at end) and anywhere cycle
            for start in range(0, n_len - span * 4 + 1):
                chunk = compact[start:start + span]
                if len(set(chunk)) == 1 and chunk[0] in '.。・…ー〜~!?！？':
                    continue
                if compact[start:start + span * 4] == chunk * 4:
                    return True
    return False


def store_path() -> Path:
    return runtime_paths.user_library_dir() / STORE_FILENAME


def _empty_store() -> dict:
    return {
        'schema_version': SCHEMA_VERSION,
        'updated_at': _now_iso(),
        'ocr': {
            'calibration': {
                'retry_max_cost_threshold': 0.42,
                'vision_route_max_cost_threshold': 0.60,
                'ok_max_costs': [],
                'err_max_costs': [],
                'total_feedback': 0,
            },
            'strategy_stats': {
                name: {'trials': 0, 'wins': 0, 'losses': 0, 'cer_saved': 0.0}
                for name in DEFAULT_STRATEGIES
            },
            'lexicon': {'global': {}, 'series': {}},
            'confusions': {'global': {}, 'series': {}},
        },
        'clean': {
            'calibration': {
                'paper_level': 200,
                'residual_dark_threshold': 175,
                'paper_samples': [],
                'runs': 0,
                'totals': {
                    'regions': 0,
                    'painted_1107': 0,
                    'residual_swept': 0,
                    'white_fallback': 0,
                    'art_fallback': 0,
                    'unpainted': 0,
                },
            },
        },
        'archetypes': {
            arch: _empty_archetype_entry(arch) for arch in BUBBLE_ARCHETYPES
        },
        'history': [],
    }


def _normalize_store(data: dict | None) -> dict:
    base = _empty_store()
    if not isinstance(data, dict):
        return base
    if isinstance(data.get('ocr'), dict):
        o = data['ocr']
        if isinstance(o.get('calibration'), dict):
            base['ocr']['calibration'].update(o['calibration'])
        if isinstance(o.get('strategy_stats'), dict):
            for k, v in o['strategy_stats'].items():
                if isinstance(v, dict):
                    base['ocr']['strategy_stats'][k] = {
                        'trials': int(v.get('trials', 0)),
                        'wins': int(v.get('wins', 0)),
                        'losses': int(v.get('losses', 0)),
                        'cer_saved': float(v.get('cer_saved', 0.0)),
                    }
        if isinstance(o.get('lexicon'), dict):
            if isinstance(o['lexicon'].get('global'), dict):
                base['ocr']['lexicon']['global'] = dict(o['lexicon']['global'])
            if isinstance(o['lexicon'].get('series'), dict):
                base['ocr']['lexicon']['series'] = {
                    str(sk): dict(sv) for sk, sv in o['lexicon']['series'].items() if isinstance(sv, dict)
                }
        if isinstance(o.get('confusions'), dict):
            if isinstance(o['confusions'].get('global'), dict):
                base['ocr']['confusions']['global'] = dict(o['confusions']['global'])
            if isinstance(o['confusions'].get('series'), dict):
                base['ocr']['confusions']['series'] = {
                    str(sk): dict(sv) for sk, sv in o['confusions']['series'].items() if isinstance(sv, dict)
                }
    if isinstance(data.get('clean'), dict) and isinstance(data['clean'].get('calibration'), dict):
        c = data['clean']['calibration']
        for k in ('paper_level', 'residual_dark_threshold', 'paper_samples', 'runs'):
            if k in c:
                base['clean']['calibration'][k] = c[k]
        if isinstance(c.get('totals'), dict):
            base['clean']['calibration']['totals'].update(c['totals'])
    if isinstance(data.get('archetypes'), dict):
        for arch in BUBBLE_ARCHETYPES:
            if isinstance(data['archetypes'].get(arch), dict):
                base['archetypes'][arch] = _normalize_archetype_entry(arch, data['archetypes'][arch])
    if isinstance(data.get('history'), list):
        base['history'] = list(data['history'][-MAX_HISTORY:])
    base['updated_at'] = str(data.get('updated_at') or base['updated_at'])
    return base


def _series_key(series: str | None) -> str:
    raw = unicodedata.normalize('NFKC', (series or '').strip()).lower()
    raw = re.sub(r'\s+', ' ', raw)
    return raw[:120]


def load_store(path: Path | None = None) -> dict:
    target = Path(path) if path is not None else store_path()
    inherited_shared = False
    if path is None and not target.is_file():
        shared = runtime_paths.shared_library_dir()
        if shared is not None and (shared / STORE_FILENAME).is_file():
            target = shared / STORE_FILENAME
            inherited_shared = True
    key = str(target)
    with _LOCK:
        try:
            st = target.stat()
            sig = (st.st_mtime_ns, st.st_size)
        except OSError:
            sig = None
        cached = _CACHE.get(key)
        if cached is not None and cached[0] == sig:
            return copy.deepcopy(cached[1]) if inherited_shared else cached[1]
        if sig is None:
            data = _empty_store()
        else:
            try:
                raw = json.loads(target.read_text(encoding='utf8'))
            except (OSError, ValueError):
                raw = None
            data = _normalize_store(raw)
        _CACHE[key] = (sig, data)
        return copy.deepcopy(data) if inherited_shared else data


def save_store(data: dict, path: Path | None = None) -> Path:
    target = Path(path) if path is not None else store_path()
    normalized = _normalize_store(data)
    normalized['updated_at'] = _now_iso()
    with _LOCK:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix='.engine_learning_', suffix='.tmp', dir=str(target.parent))
        try:
            with os.fdopen(fd, 'w', encoding='utf8') as handle:
                json.dump(normalized, handle, ensure_ascii=False, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, target)
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
        try:
            st = target.stat()
            _CACHE[str(target)] = ((st.st_mtime_ns, st.st_size), normalized)
        except OSError:
            _CACHE.pop(str(target), None)
    return target


def clear_cache() -> None:
    with _LOCK:
        _CACHE.clear()


def _prune_counter(bucket: dict, limit: int) -> dict:
    if len(bucket) <= limit:
        return bucket
    items = sorted(bucket.items(), key=lambda kv: (-int(kv[1]), kv[0]))[:limit]
    return dict(items)


def _prune_confusions(bucket: dict, limit: int) -> dict:
    if len(bucket) <= limit:
        return bucket
    items = sorted(
        bucket.items(),
        key=lambda kv: (-int(kv[1].get('count', 0)) if isinstance(kv[1], dict) else 0, kv[0]),
    )[:limit]
    return dict(items)


def _extract_contextual_confusions(raw_jp: str, verified_jp: str) -> list[tuple[str, str]]:
    """Extract safe contextual (2..6 char) substitution spans from a verified OCR pair.

    Single-character mismatches are expanded by 1 character of shared context on the
    left or right so we never learn blind single-character substitutions.
    """
    a = normalize_for_eval(raw_jp)
    b = normalize_for_eval(verified_jp)
    if not a or not b or a == b:
        return []
    # Skip severe mismatches / hallucinations (they are not local glyph confusions)
    if SequenceMatcher(None, a, b, autojunk=False).ratio() < 0.55:
        return []
    pairs = []
    sm = SequenceMatcher(None, a, b, autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op != 'replace':
            continue
        w_len, r_len = i2 - i1, j2 - j1
        if w_len > 4 or r_len > 4 or abs(w_len - r_len) > 2:
            continue
        # Expand to include 1 char of identical left and/or right context so span >= 2 chars
        li1, li2, lj1, lj2 = i1, i2, j1, j2
        if li1 > 0 and lj1 > 0 and a[li1 - 1] == b[lj1 - 1]:
            li1 -= 1
            lj1 -= 1
        if li2 < len(a) and lj2 < len(b) and a[li2] == b[lj2]:
            li2 += 1
            lj2 += 1
        wrong = a[li1:li2]
        right = b[lj1:lj2]
        if 2 <= len(wrong) <= 6 and 2 <= len(right) <= 6 and wrong != right:
            # Skip pure kana-size or punctuation differences
            if unicodedata.normalize('NFKC', wrong) == unicodedata.normalize('NFKC', right):
                continue
            pairs.append((wrong, right))
    return pairs


def _recalibrate_ocr_thresholds(cal: dict) -> None:
    ok = [float(v) for v in cal.get('ok_max_costs', ()) if isinstance(v, (int, float))]
    err = [float(v) for v in cal.get('err_max_costs', ()) if isinstance(v, (int, float))]
    if len(ok) >= 15 and len(err) >= 15:
        ok_s = sorted(ok)
        err_s = sorted(err)
        err_p20 = err_s[int(0.20 * (len(err_s) - 1))]
        err_p25 = err_s[int(0.25 * (len(err_s) - 1))]
        # Vision-routed ok samples are selection-biased high (typically >= 0.60),
        # so keep retry/vision thresholds anchored safely against error quantiles.
        retry_thr = max(0.30, min(0.55, round(min(0.45, err_p20 * 0.75), 3)))
        cal['retry_max_cost_threshold'] = retry_thr
        ok_p60 = ok_s[int(0.60 * (len(ok_s) - 1))]
        vision_thr = max(0.45, min(0.72, round(min(err_p25, (ok_p60 + err_p25) * 0.5), 3)))
        cal['vision_route_max_cost_threshold'] = vision_thr


def record_ocr_feedback(
    raw_jp: str | None,
    verified_jp: str | None,
    *,
    baberu_stats: dict | None = None,
    series: str | None = None,
    origin: str = 'visual_ocr',
    strategy_winner: str | None = None,
    cer_saved: float = 0.0,
    path: Path | None = None,
    save: bool = True,
) -> dict:
    """Learn from one confirmed OCR ground-truth pair (Vision OCR or human edit)."""
    store = load_store(path)
    ocr = store['ocr']
    cal = ocr['calibration']
    raw_s = (raw_jp or '').strip()
    ver_s = (verified_jp or '').strip()
    if not ver_s:
        return store

    n_raw = normalize_for_eval(raw_s)
    n_ver = normalize_for_eval(ver_s)
    was_error = bool(n_ver and n_raw != n_ver)
    cal['total_feedback'] = int(cal.get('total_feedback', 0)) + 1

    if isinstance(baberu_stats, dict) and isinstance(baberu_stats.get('max_cost'), (int, float)):
        mc = round(float(baberu_stats['max_cost']), 4)
        bucket_key = 'err_max_costs' if was_error else 'ok_max_costs'
        arr = list(cal.get(bucket_key) or [])
        arr.append(mc)
        if len(arr) > MAX_COST_SAMPLES:
            arr = arr[-MAX_COST_SAMPLES:]
        cal[bucket_key] = arr
        _recalibrate_ocr_thresholds(cal)

    if strategy_winner and strategy_winner in ocr['strategy_stats']:
        st = ocr['strategy_stats'][strategy_winner]
        st['trials'] += 1
        if cer_saved > 1e-6:
            st['wins'] += 1
            st['cer_saved'] = round(float(st['cer_saved']) + float(cer_saved), 4)
        elif cer_saved < -1e-6:
            st['losses'] += 1

    # 1) Update verified lexicon (global + series-scoped)
    skey = _series_key(series)
    terms = set(_TERM_RE.findall(unicodedata.normalize('NFKC', ver_s)))
    g_lex = ocr['lexicon']['global']
    for term in terms:
        g_lex[term] = int(g_lex.get(term, 0)) + 1
    ocr['lexicon']['global'] = _prune_counter(g_lex, MAX_LEXICON_GLOBAL)
    if skey:
        s_lex = ocr['lexicon']['series'].setdefault(skey, {})
        for term in terms:
            s_lex[term] = int(s_lex.get(term, 0)) + 1
        ocr['lexicon']['series'][skey] = _prune_counter(s_lex, MAX_LEXICON_SERIES)

    # 2) Learn contextual confusions when raw != verified
    if was_error and n_raw:
        pairs = _extract_contextual_confusions(raw_s, ver_s)
        for wrong, right in pairs:
            for scope, limit in (
                (ocr['confusions']['global'], MAX_CONFUSIONS_GLOBAL),
                (ocr['confusions']['series'].setdefault(skey, {}) if skey else None, MAX_CONFUSIONS_SERIES),
            ):
                if scope is None:
                    continue
                entry = scope.get(wrong)
                if not isinstance(entry, dict) or entry.get('right') != right:
                    # Only replace if new or stronger; track conflict count to avoid noisy rules
                    if isinstance(entry, dict) and entry.get('right') != right:
                        entry['conflicts'] = int(entry.get('conflicts', 0)) + 1
                        if entry['conflicts'] >= entry.get('count', 1):
                            scope[wrong] = {
                                'right': right,
                                'count': 1,
                                'conflicts': int(entry['conflicts']),
                                'origin': origin,
                            }
                        continue
                    scope[wrong] = {'right': right, 'count': 1, 'conflicts': 0, 'origin': origin}
                else:
                    entry['count'] = int(entry.get('count', 0)) + 1
                    if origin == 'user_corrected':
                        entry['origin'] = 'user_corrected'
            if skey:
                ocr['confusions']['series'][skey] = _prune_confusions(
                    ocr['confusions']['series'][skey], MAX_CONFUSIONS_SERIES
                )
        ocr['confusions']['global'] = _prune_confusions(ocr['confusions']['global'], MAX_CONFUSIONS_GLOBAL)

    if save:
        save_store(store, path)
    return store


def record_strategy_outcome(strategy: str, *, cer_before: float, cer_after: float, path: Path | None = None, save: bool = True) -> dict:
    store = load_store(path)
    stats = store['ocr']['strategy_stats'].setdefault(
        strategy, {'trials': 0, 'wins': 0, 'losses': 0, 'cer_saved': 0.0}
    )
    stats['trials'] += 1
    delta = float(cer_before) - float(cer_after)
    if delta > 1e-6:
        stats['wins'] += 1
        stats['cer_saved'] = round(float(stats['cer_saved']) + delta, 4)
    elif delta < -1e-6:
        stats['losses'] += 1
    if save:
        save_store(store, path)
    return store


def record_clean_audit(
    *,
    regions: int = 0,
    painted_1107: int = 0,
    residual_swept: int = 0,
    white_fallback: int = 0,
    art_fallback: int = 0,
    unpainted: int = 0,
    paper_medians: list[float] | None = None,
    path: Path | None = None,
    save: bool = True,
) -> dict:
    store = load_store(path)
    cal = store['clean']['calibration']
    cal['runs'] = int(cal.get('runs', 0)) + 1
    totals = cal['totals']
    totals['regions'] = int(totals.get('regions', 0)) + int(regions)
    totals['painted_1107'] = int(totals.get('painted_1107', 0)) + int(painted_1107)
    totals['residual_swept'] = int(totals.get('residual_swept', 0)) + int(residual_swept)
    totals['white_fallback'] = int(totals.get('white_fallback', 0)) + int(white_fallback)
    totals['art_fallback'] = int(totals.get('art_fallback', 0)) + int(art_fallback)
    totals['unpainted'] = int(totals.get('unpainted', 0)) + int(unpainted)
    if paper_medians:
        samples = list(cal.get('paper_samples') or [])
        samples.extend(round(float(v), 1) for v in paper_medians if 180.0 <= float(v) <= 255.0)
        if len(samples) > 400:
            samples = samples[-400:]
        cal['paper_samples'] = samples
        if len(samples) >= 20:
            s = sorted(samples)
            p10 = s[int(0.10 * (len(s) - 1))]
            # Keep paper_level safely below measured bright paper (bounded 192..208)
            cal['paper_level'] = int(max(192, min(208, round(p10 - 38))))
    if save:
        save_store(store, path)
    return store


def record_training_cycle(report: dict, path: Path | None = None) -> dict:
    store = load_store(path)
    entry = dict(report)
    entry.setdefault('at', _now_iso())
    history = list(store.get('history') or [])
    history.append(entry)
    store['history'] = history[-MAX_HISTORY:]
    save_store(store, path)
    return store


def get_ocr_retry_threshold(path: Path | None = None) -> float:
    store = load_store(path)
    val = store['ocr']['calibration'].get('retry_max_cost_threshold', 0.42)
    return float(max(0.25, min(0.70, val)))


def get_vision_route_threshold(path: Path | None = None) -> float:
    store = load_store(path)
    val = store['ocr']['calibration'].get('vision_route_max_cost_threshold', 0.60)
    return float(max(0.35, min(0.90, val)))


def get_strategy_order(path: Path | None = None) -> tuple[str, ...]:
    store = load_store(path)
    stats = store['ocr'].get('strategy_stats') or {}
    def _rank(name: str) -> tuple[float, int]:
        st = stats.get(name) or {}
        trials = int(st.get('trials', 0))
        wins = int(st.get('wins', 0))
        losses = int(st.get('losses', 0))
        # Smoothed win-rate score with slight prior toward proven defaults
        score = (wins + 1.0 - losses * 0.8) / (trials + 2.0)
        return (-score, DEFAULT_STRATEGIES.index(name) if name in DEFAULT_STRATEGIES else 99)
    return tuple(sorted(DEFAULT_STRATEGIES, key=_rank))


def get_learned_lexicon(series: str | None = None, *, min_count: int = 2, path: Path | None = None) -> dict[str, int]:
    """Return learned verified vocabulary weights (series terms boosted 2x)."""
    store = load_store(path)
    lex = store['ocr']['lexicon']
    merged: dict[str, int] = {}
    for term, cnt in (lex.get('global') or {}).items():
        if int(cnt) >= min_count:
            merged[term] = int(cnt)
    skey = _series_key(series)
    if skey:
        for term, cnt in ((lex.get('series') or {}).get(skey) or {}).items():
            if int(cnt) >= min_count:
                merged[term] = merged.get(term, 0) + int(cnt) * 2
    return merged


def get_learned_confusions(
    series: str | None = None,
    *,
    min_count: int = 2,
    path: Path | None = None,
) -> dict[str, dict]:
    """Return high-precision learned contextual confusion rules (wrong -> metadata)."""
    store = load_store(path)
    conf = store['ocr']['confusions']
    rules: dict[str, dict] = {}

    def _absorb(bucket: dict, boost: int = 0) -> None:
        for wrong, meta in (bucket or {}).items():
            if not isinstance(meta, dict):
                continue
            cnt = int(meta.get('count', 0))
            conflicts = int(meta.get('conflicts', 0))
            origin = meta.get('origin')
            # Require zero-or-low conflict and either repeated observations or explicit user edit
            if conflicts > 0 and cnt < conflicts * 3:
                continue
            if cnt < min_count and origin != 'user_corrected':
                continue
            right = str(meta.get('right') or '')
            if not right or right == wrong:
                continue
            cur = rules.get(wrong)
            score = cnt + boost + (3 if origin == 'user_corrected' else 0)
            if cur is None or score > cur['score']:
                rules[wrong] = {'right': right, 'count': cnt, 'origin': origin, 'score': score}

    _absorb(conf.get('global') or {}, boost=0)
    skey = _series_key(series)
    if skey:
        _absorb((conf.get('series') or {}).get(skey) or {}, boost=2)
    return rules


def lexicon_bonus(text: str, lexicon: dict[str, int], extra_names: tuple[str, ...] = ()) -> float:
    """Compute a small bounded score bonus for candidates containing verified vocabulary/names."""
    if not text:
        return 0.0
    norm = unicodedata.normalize('NFKC', text)
    hits = 0.0
    for name in extra_names:
        if len(name) >= 2 and name in norm:
            hits += 0.05
    if lexicon:
        for term in set(_TERM_RE.findall(norm)):
            cnt = lexicon.get(term, 0)
            if cnt >= 2:
                hits += min(0.04, 0.012 * (1 + min(cnt, 5) * 0.5))
    return min(0.14, hits)


def matches_known_confusion(text: str | None, series: str | None = None, *, path: Path | None = None) -> list[tuple[str, str]]:
    """Return any learned contextual confusion patterns present in ``text``."""
    if not text:
        return []
    norm = normalize_for_eval(text)
    rules = get_learned_confusions(series=series, min_count=2, path=path)
    found = []
    for wrong, meta in rules.items():
        if wrong in norm:
            found.append((wrong, meta['right']))
    return found


def apply_high_confidence_confusions(
    text: str,
    *,
    baberu_stats: dict | None = None,
    series: str | None = None,
    path: Path | None = None,
) -> tuple[str, list[dict]]:
    """Apply ONLY ultra-high-confidence contextual confusion fixes when Baberu was uncertain.

    A rule applies only if:
    - learned from explicit ``user_corrected`` edit OR observed >= 3 times with 0 conflicts,
    - exact literal span appears in ``text`` (preserving punctuation around it),
    - and either Baberu reported ``max_cost >= 0.45`` or the rule is ``user_corrected``
      or ``wrong`` contains a non-JIS Simplified Chinese character.
    """
    if not text:
        return text, []
    rules = get_learned_confusions(series=series, min_count=3, path=path)
    if not rules:
        return text, []
    max_cost = float((baberu_stats or {}).get('max_cost') or 0.0)
    applied = []
    out = text
    # Longest spans first to avoid partial overlaps
    for wrong in sorted(rules.keys(), key=len, reverse=True):
        meta = rules[wrong]
        if wrong not in out:
            continue
        is_user = meta.get('origin') == 'user_corrected'
        has_bad_cjk = bool(has_non_jis_kanji(wrong))
        if not (is_user or has_bad_cjk or max_cost >= 0.45):
            continue
        right = meta['right']
        out = out.replace(wrong, right)
        applied.append({'wrong': wrong, 'right': right, 'count': meta['count'], 'origin': meta['origin']})
    return out, applied


def classify_bubble_archetype(
    box,
    *,
    mask_fill_ratio: float | None = None,
    aspect_ratio: float | None = None,
    circularity: float | None = None,
    jaggedness: float | None = None,
    lobe_count: int = 1,
    has_border: bool = True,
    text_len: int = 0,
) -> str:
    """Classify a manga text region into one of ``BUBBLE_ARCHETYPES``.

    Accepts minimal box-only geometry or rich mask/contour descriptors so both
    fast heuristics and mask-backed detection share one consistent taxonomy.
    """
    if not has_border:
        return 'borderless_float'
    if lobe_count is not None and int(lobe_count) >= 2:
        return 'double_conjoined'

    try:
        w = max(1.0, float(box[2]))
        h = max(1.0, float(box[3]))
    except (TypeError, IndexError, ValueError):
        return 'oval_standard'

    minor = min(w, h)
    major = max(w, h)
    area = w * h

    # Normalize aspect_ratio to vertical height/width ratio while honoring both
    # h/w and w/h caller conventions when box dimensions specify orientation.
    if aspect_ratio is None or not math.isfinite(float(aspect_ratio)) or float(aspect_ratio) <= 0.0:
        hw_ratio = h / w
    else:
        ar = float(aspect_ratio)
        if h > w:
            hw_ratio = (1.0 / max(ar, 1e-6)) if ar < 1.0 else ar
        elif w > h:
            hw_ratio = (1.0 / ar) if ar > 1.0 else ar
        else:
            hw_ratio = ar if ar >= 1.0 else (1.0 / max(ar, 1e-6))

    fill = float(mask_fill_ratio) if (mask_fill_ratio is not None and math.isfinite(float(mask_fill_ratio))) else None
    circ = float(circularity) if (circularity is not None and math.isfinite(float(circularity))) else None
    jag = float(jaggedness) if (jaggedness is not None and math.isfinite(float(jaggedness))) else None
    tlen = max(0, int(text_len or 0))

    # 1) Starburst / shout bubbles: pronounced sharp spikes and low circularity.
    if jag is not None and jag >= 0.35:
        return 'starburst_shout'
    if jag is not None and jag >= 0.25 and circ is not None and circ < 0.55:
        return 'starburst_shout'
    if circ is not None and circ < 0.42 and (fill is None or fill < 0.65):
        return 'starburst_shout'

    # 2) Box / rectangular narration captions (aligned with >= 0.88-0.90 fill convention).
    if fill is not None and fill >= 0.88 and (jag is None or jag < 0.14):
        return 'box_caption'

    # 3) Cloud / thought bubbles: scalloped perimeter (moderate jaggedness / lower circularity).
    if jag is not None and 0.14 <= jag < 0.35 and (circ is None or circ < 0.82):
        return 'cloud_thought'
    if jag is None and circ is not None and 0.42 <= circ < 0.68 and (fill is None or 0.55 <= fill < 0.88):
        return 'cloud_thought'

    # 4) Micro pill: compact tiny balloon (not a tall narrow vertical column).
    if hw_ratio < 2.2:
        if (minor <= 72.0 and major <= 135.0) or (area <= 6400.0 and minor <= 78.0):
            return 'micro_pill'
        if minor <= 62.0 and 0 < tlen <= 10:
            return 'micro_pill'

    # 5) Narrow vertical Japanese speech column.
    if hw_ratio >= 2.15 and (w <= 130.0 or hw_ratio >= 2.5):
        return 'narrow_vertical'

    return 'oval_standard'


def record_archetype_feedback(
    store: dict,
    archetype: str,
    *,
    outcome,
    inset_ratio: float | None = None,
    ocr_conf: float | None = None,
    sfx_confused: bool = False,
) -> dict:
    """Accumulate one bounded, smoothed feedback observation for a bubble archetype."""
    if not isinstance(store, dict):
        store = _empty_store()
    archetypes = store.setdefault('archetypes', {})
    arch = _canonical_archetype(archetype)
    entry = _normalize_archetype_entry(arch, archetypes.get(arch))

    entry['observations'] += 1
    obs = entry['observations']
    alpha = max(0.06, min(0.25, 2.0 / (obs + 5.0)))

    if isinstance(outcome, bool):
        is_ok = outcome
        is_rescue = False
        is_overflow = False
        is_border = False
        is_sfx_out = False
    else:
        out_s = str(outcome or '').strip().lower()
        is_ok = out_s in _OUTCOME_SUCCESS
        is_rescue = out_s in _OUTCOME_RESCUE
        is_overflow = out_s in _OUTCOME_OVERFLOW
        is_border = out_s in _OUTCOME_BORDER
        is_sfx_out = out_s in _OUTCOME_SFX

    sfx_flag = bool(sfx_confused) or is_sfx_out
    if is_ok:
        entry['successes'] += 1
    elif is_rescue:
        entry['rescues'] += 1
        entry['successes'] += 1
    else:
        entry['failures'] += 1
    if is_overflow:
        entry['overflow_failures'] += 1
    if is_border:
        entry['border_failures'] += 1
    if sfx_flag:
        entry['sfx_confused'] += 1

    entry['ema_sfx_rate'] = round(
        (1.0 - alpha) * float(entry['ema_sfx_rate']) + alpha * (1.0 if sfx_flag else 0.0),
        4,
    )

    if inset_ratio is not None and isinstance(inset_ratio, (int, float)) and math.isfinite(float(inset_ratio)):
        ir = round(max(0.02, min(0.35, float(inset_ratio))), 4)
        samples = list(entry.get('inset_samples') or [])
        samples.append(ir)
        entry['inset_samples'] = samples[-MAX_ARCHETYPE_SAMPLES:]
        # Successful observations steer the inset prior directly; border/overflow outcomes nudge safely.
        target_ir = ir
        if is_border:
            target_ir = min(0.28, ir + 0.02)
        elif is_overflow:
            target_ir = max(0.03, ir - 0.015)
        entry['ema_inset_ratio'] = round(
            (1.0 - alpha) * float(entry['ema_inset_ratio']) + alpha * target_ir,
            4,
        )
    elif is_border:
        entry['ema_inset_ratio'] = round(min(0.28, float(entry['ema_inset_ratio']) + 0.008), 4)
    elif is_overflow:
        entry['ema_inset_ratio'] = round(max(0.03, float(entry['ema_inset_ratio']) - 0.006), 4)

    if ocr_conf is not None and isinstance(ocr_conf, (int, float)) and math.isfinite(float(ocr_conf)):
        oc = float(ocr_conf)
        if oc > 1.0:
            oc = oc / 100.0
        oc = round(max(0.0, min(1.0, oc)), 4)
        c_samples = list(entry.get('ocr_conf_samples') or [])
        c_samples.append(oc)
        entry['ocr_conf_samples'] = c_samples[-MAX_ARCHETYPE_SAMPLES:]
        entry['ema_ocr_conf'] = round(
            (1.0 - alpha) * float(entry['ema_ocr_conf']) + alpha * oc,
            4,
        )

    archetypes[arch] = entry
    return store


def recommend_archetype_priors(store: dict | None, archetype: str) -> dict:
    """Return bounded, empirical-Bayes smoothed priors for ``archetype``."""
    data = store if isinstance(store, dict) else load_store()
    arch = _canonical_archetype(archetype)
    defaults = ARCHETYPE_DEFAULT_PRIORS[arch]
    raw_entry = (data.get('archetypes') or {}).get(arch) if isinstance(data.get('archetypes'), dict) else None
    entry = _normalize_archetype_entry(arch, raw_entry)

    obs = int(entry['observations'])
    prior_n = 6.0

    # 1) Safe inset ratio prior: shrink observed inset + failure direction toward archetype default.
    base_inset = float(defaults['safe_inset_ratio'])
    inset_samples = entry['inset_samples']
    if inset_samples:
        ordered = sorted(inset_samples)
        med_inset = ordered[len(ordered) // 2]
        obs_inset = 0.5 * med_inset + 0.5 * float(entry['ema_inset_ratio'])
        w_inset = len(inset_samples) / (len(inset_samples) + prior_n)
        safe_inset = (1.0 - w_inset) * base_inset + w_inset * obs_inset
    elif obs > 0:
        w_obs = obs / (obs + prior_n)
        safe_inset = (1.0 - w_obs) * base_inset + w_obs * float(entry['ema_inset_ratio'])
    else:
        safe_inset = base_inset

    if obs > 0:
        border_rate = entry['border_failures'] / (obs + prior_n)
        overflow_rate = entry['overflow_failures'] / (obs + prior_n)
        safe_inset += 0.04 * border_rate - 0.03 * overflow_rate
    safe_inset = round(max(0.03, min(0.28, safe_inset)), 4)

    # 2) OCR confidence & padding prior: widen OCR pad slightly if low OCR confidence suggests tight clipping,
    #    tighten slightly if border intrusion failures dominate.
    c_samples = entry['ocr_conf_samples']
    if c_samples:
        mean_conf = sum(c_samples) / len(c_samples)
        w_conf = len(c_samples) / (len(c_samples) + prior_n)
        smoothed_conf = (1.0 - w_conf) * 0.85 + w_conf * (0.5 * mean_conf + 0.5 * float(entry['ema_ocr_conf']))
    else:
        smoothed_conf = 0.85

    base_pad = float(defaults['ocr_pad_ratio'])
    pad_adj = 0.0
    if obs > 0:
        if smoothed_conf < 0.78:
            pad_adj += min(0.035, (0.78 - smoothed_conf) * 0.12)
        border_rate = entry['border_failures'] / (obs + prior_n)
        pad_adj -= min(0.025, border_rate * 0.06)
    ocr_pad = round(max(0.03, min(0.16, base_pad + pad_adj)), 4)

    # 3) SFX-vs-bubble disambiguation confidence: Bayesian posterior combining default prior & observed confusion.
    prior_sfx_rate = 1.0 - float(defaults['sfx_disambiguation_confidence'])
    post_sfx_rate = (entry['sfx_confused'] + prior_n * prior_sfx_rate) / (obs + prior_n)
    if obs > 0:
        post_sfx_rate = 0.65 * post_sfx_rate + 0.35 * float(entry['ema_sfx_rate'])
    sfx_conf = round(max(0.25, min(0.98, 1.0 - post_sfx_rate)), 4)

    success_rate = round((entry['successes'] + prior_n * 0.85) / (obs + prior_n), 4)
    needs_micro = bool(defaults['needs_micro_fit'] or (obs >= 3 and (entry['overflow_failures'] + entry['rescues']) / (obs + prior_n) >= 0.25))
    strip_borders = bool(defaults['strip_border_strokes'] or (obs >= 2 and entry['border_failures'] >= 1))

    return {
        'archetype': arch,
        'safe_inset_ratio': safe_inset,
        'ocr_pad_ratio': ocr_pad,
        'sfx_disambiguation_confidence': sfx_conf,
        'observations': obs,
        'success_rate': success_rate,
        'mean_ocr_conf': round(max(0.0, min(1.0, smoothed_conf)), 4),
        'sfx_confusion_rate': round(max(0.0, min(1.0, post_sfx_rate)), 4),
        'needs_micro_fit': needs_micro,
        'strip_border_strokes': strip_borders,
    }


def _extract_region_geometry(region: dict) -> dict:
    """Derive archetype classification kwargs from a region dict (box + optional mask/outline)."""
    box = region.get('box') or region.get('safe') or [0, 0, 100, 100]
    bw = max(1.0, float(box[2])) if len(box) >= 4 else 100.0
    bh = max(1.0, float(box[3])) if len(box) >= 4 else 100.0

    fill = region.get('mask_fill_ratio')
    circ = region.get('circularity')
    jag = region.get('jaggedness')
    lobe_count = region.get('lobe_count')
    if lobe_count is None:
        lobe_count = 2 if region.get('merged_suspect') else 1
    has_border = region.get('has_border')
    if has_border is None:
        det = str(region.get('detector') or '')
        has_border = det not in ('comic_text_ai', 'free_text', 'borderless')

    mask = region.get('interior')
    if mask is None:
        mask = region.get('mask')
    outline = region.get('outline')

    if fill is None or circ is None or jag is None:
        try:
            import cv2
            import numpy as np

            contour = None
            area = 0.0
            if mask is not None and hasattr(mask, 'shape') and getattr(mask, 'ndim', 0) == 2 and mask.size > 0:
                bin_m = (mask > 0).astype(np.uint8)
                area = float(np.count_nonzero(bin_m))
                if fill is None:
                    fill = area / max(1.0, float(bin_m.shape[0] * bin_m.shape[1]))
                contours, _ = cv2.findContours(bin_m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                if contours:
                    contour = max(contours, key=cv2.contourArea)
            elif isinstance(outline, list) and len(outline) >= 3:
                pts = np.asarray(outline, dtype=np.float32).reshape(-1, 1, 2)
                contour = pts
                area = abs(float(cv2.contourArea(pts)))
                if fill is None:
                    fill = area / max(1.0, bw * bh)

            if contour is not None and area > 0.0:
                perim = float(cv2.arcLength(contour, True))
                if circ is None and perim > 1e-6:
                    circ = min(1.0, (4.0 * math.pi * area) / (perim * perim))
                if jag is None and perim > 1e-6:
                    hull = cv2.convexHull(contour)
                    hull_perim = float(cv2.arcLength(hull, True))
                    hull_area = abs(float(cv2.contourArea(hull)))
                    perim_excess = max(0.0, (perim / max(1e-6, hull_perim)) - 1.0)
                    solidity_loss = max(0.0, 1.0 - (area / max(1e-6, hull_area)))
                    jag = min(1.0, 0.7 * perim_excess + 0.6 * solidity_loss)
        except Exception:
            pass

    source_txt = region.get('source') or region.get('jp') or ''
    tlen = int(region.get('text_len')) if isinstance(region.get('text_len'), int) else len(normalize_for_eval(source_txt))
    return {
        'box': box,
        'mask_fill_ratio': fill,
        'aspect_ratio': region.get('aspect_ratio'),
        'circularity': circ,
        'jaggedness': jag,
        'lobe_count': int(lobe_count or 1),
        'has_border': bool(has_border),
        'text_len': tlen,
    }


def learn_from_page_regions(
    regions: list[dict] | tuple[dict, ...] | None,
    feedback_events: list[dict] | tuple[dict, ...] | None = None,
    store_path: Path | str | None = None,
) -> dict:
    """Classify page regions, absorb passive & explicit feedback, and persist bounded priors."""
    explicit_path = Path(store_path) if store_path is not None else None
    store = load_store(explicit_path)

    region_archetypes: dict[str, str] = {}
    archetype_counts: Counter[str] = Counter()
    explicit_region_ids = {
        str(ev['region_id'])
        for ev in (feedback_events or ())
        if isinstance(ev, dict) and ev.get('region_id') is not None
    }
    events_recorded = 0

    for idx, reg in enumerate(regions or ()):
        if not isinstance(reg, dict):
            continue
        rid = str(reg.get('id') or f'R{idx}')
        explicit_arch = reg.get('archetype')
        if explicit_arch in ARCHETYPE_DEFAULT_PRIORS:
            arch = str(explicit_arch)
        else:
            geom = _extract_region_geometry(reg)
            arch = classify_bubble_archetype(
                geom['box'],
                mask_fill_ratio=geom['mask_fill_ratio'],
                aspect_ratio=geom['aspect_ratio'],
                circularity=geom['circularity'],
                jaggedness=geom['jaggedness'],
                lobe_count=geom['lobe_count'],
                has_border=geom['has_border'],
                text_len=geom['text_len'],
            )
        region_archetypes[rid] = arch
        archetype_counts[arch] += 1

        if rid in explicit_region_ids:
            continue

        # Passive telemetry inference when explicit feedback is not provided for this region
        inset_val = reg.get('inset_ratio')
        if inset_val is None and isinstance(reg.get('box'), (list, tuple)) and isinstance(reg.get('safe'), (list, tuple)):
            bx = reg['box']
            sf = reg['safe']
            if len(bx) == 4 and len(sf) == 4 and bx[2] > 0 and bx[3] > 0:
                dx = max(0.0, (float(bx[2]) - float(sf[2])) * 0.5)
                dy = max(0.0, (float(bx[3]) - float(sf[3])) * 0.5)
                minor = max(1.0, min(float(bx[2]), float(bx[3])))
                inset_val = max(0.02, min(0.35, min(dx, dy) / minor))

        ocr_conf = reg.get('ocr_conf')
        if ocr_conf is None:
            if isinstance(reg.get('confidence'), (int, float)):
                ocr_conf = float(reg['confidence'])
            elif isinstance(reg.get('baberu_stats'), dict) and isinstance(reg['baberu_stats'].get('mean_cost'), (int, float)):
                ocr_conf = max(0.0, min(1.0, 1.0 - float(reg['baberu_stats']['mean_cost'])))

        sfx_flag = bool(reg.get('sfx_confused', False))
        if isinstance(reg.get('ocr_review'), dict) and reg['ocr_review'].get('reason') == 'no_text_evidence':
            sfx_flag = True

        outcome = reg.get('layout_outcome') or reg.get('outcome')
        if outcome is None:
            warnings = reg.get('warnings') or ()
            if sfx_flag:
                outcome = 'sfx_confused'
            elif any('sát viền' in str(w).lower() for w in warnings):
                outcome = 'border_intrusion'
            elif reg.get('ocr_status') == 'unconfirmed':
                outcome = 'fail'
            else:
                outcome = 'ok'

        record_archetype_feedback(
            store,
            arch,
            outcome=outcome,
            inset_ratio=inset_val,
            ocr_conf=ocr_conf,
            sfx_confused=sfx_flag,
        )
        events_recorded += 1

    for ev in (feedback_events or ()):
        if not isinstance(ev, dict):
            continue
        rid = str(ev['region_id']) if ev.get('region_id') is not None else None
        if ev.get('archetype') in ARCHETYPE_DEFAULT_PRIORS:
            arch = str(ev['archetype'])
        elif rid and rid in region_archetypes:
            arch = region_archetypes[rid]
        elif isinstance(ev.get('box'), (list, tuple)) and len(ev['box']) == 4:
            arch = classify_bubble_archetype(ev['box'])
        else:
            arch = 'oval_standard'
        if arch not in archetype_counts:
            archetype_counts[arch] += 0
        record_archetype_feedback(
            store,
            arch,
            outcome=ev.get('outcome', 'ok'),
            inset_ratio=ev.get('inset_ratio'),
            ocr_conf=ev.get('ocr_conf'),
            sfx_confused=bool(ev.get('sfx_confused', False)),
        )
        events_recorded += 1

    saved = save_store(store, explicit_path)
    return {
        'regions_processed': len(region_archetypes),
        'events_recorded': events_recorded,
        'region_archetypes': region_archetypes,
        'archetype_counts': dict(archetype_counts),
        'priors': {arch: recommend_archetype_priors(store, arch) for arch in archetype_counts},
        'store_path': str(saved),
    }


def get_clean_paper_level(path: Path | None = None) -> int:
    store = load_store(path)
    val = int(store['clean']['calibration'].get('paper_level', 200))
    return max(190, min(215, val))


def summary(path: Path | None = None) -> dict:
    store = load_store(path)
    ocr = store['ocr']
    clean = store['clean']['calibration']
    return {
        'schema_version': store['schema_version'],
        'updated_at': store['updated_at'],
        'store_path': str(path or store_path()),
        'ocr_feedback_count': int(ocr['calibration'].get('total_feedback', 0)),
        'retry_max_cost_threshold': get_ocr_retry_threshold(path),
        'vision_route_max_cost_threshold': get_vision_route_threshold(path),
        'strategy_order': list(get_strategy_order(path)),
        'global_lexicon_terms': len(ocr['lexicon']['global']),
        'series_lexicons': len(ocr['lexicon']['series']),
        'global_confusions': len(ocr['confusions']['global']),
        'series_confusions': len(ocr['confusions']['series']),
        'clean_runs': int(clean.get('runs', 0)),
        'clean_paper_level': get_clean_paper_level(path),
        'clean_totals': dict(clean.get('totals') or {}),
        'archetype_observations': {
            arch: int((store.get('archetypes') or {}).get(arch, {}).get('observations', 0))
            for arch in BUBBLE_ARCHETYPES
        },
        'cycles_recorded': len(store.get('history') or ()),
    }
