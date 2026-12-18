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
from datetime import datetime, timezone
from difflib import SequenceMatcher
import json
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
MAX_HISTORY = 50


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
    if path is None and not target.is_file():
        shared = runtime_paths.shared_library_dir()
        if shared is not None and (shared / STORE_FILENAME).is_file():
            target = shared / STORE_FILENAME
    key = str(target)
    with _LOCK:
        try:
            st = target.stat()
            sig = (st.st_mtime_ns, st.st_size)
        except OSError:
            sig = None
        cached = _CACHE.get(key)
        if cached is not None and cached[0] == sig:
            return cached[1]
        if sig is None:
            data = _empty_store()
        else:
            try:
                raw = json.loads(target.read_text(encoding='utf8'))
            except (OSError, ValueError):
                raw = None
            data = _normalize_store(raw)
        _CACHE[key] = (sig, data)
        return data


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
        'cycles_recorded': len(store.get('history') or ()),
    }
