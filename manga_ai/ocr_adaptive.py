"""Adaptive multi-variant local OCR wrapper for Baberu.

Improves local Baberu accuracy without paid API calls by:
1. Removing balloon borders/tails/adjacent art and trimming wasted whitespace
   (``inner_trim``) so glyphs get significantly higher effective resolution in
   Baberu's 224x224 Vision Transformer input.
2. Splitting dense vertical multi-column balloons (``split_cols``) and extreme
   aspect-ratio strips (``split_strip``) along ink-free gutters so tiny kanji,
   dakuten, and handakuten (゛/゜) are no longer crushed by downsampling.
3. Aspect-preserving square padding (``square_pad``) for narrow banners/signs.
4. Selecting the best reading via calibrated Baberu token-cost scoring combined
   with repetition/hallucination/non-JIS-CJK penalties and learned lexicon/confusion
   priors from ``manga_ai.engine_learning``.

All variants are strictly guarded so already-clean reads are never degraded.
"""
from __future__ import annotations

from difflib import SequenceMatcher
import inspect
import re
import unicodedata

import cv2
import numpy as np

from . import engine_learning

_BALLOON_DETECTORS = ('ai_balloon', 'hybrid_closed_balloon', 'opencv')
_HALLUC_DEMONSTRATIVE_RE = re.compile('それ|これ|あれ|ここ|そこ|どれ')
_KANJI_RE = re.compile('[\u3400-\u9fff]')
_BOX_DRAWING_RE = re.compile('[\u2500-\u257f\ufffd]')


def _letters(text: str | None) -> str:
    return ''.join(c for c in unicodedata.normalize('NFKC', text or '') if c.isalnum())


def _is_hallucination_or_loop(text: str | None, stats: dict | None = None) -> bool:
    if isinstance(stats, dict) and (stats.get('repetition_loop') or stats.get('hit_max_tokens')):
        return True
    if engine_learning.has_ngram_repetition_loop(text):
        return True
    core = re.sub(r'[\s.。、,!?！？…ー〜~・]', '', unicodedata.normalize('NFKC', text or ''))
    if len(core) >= 14:
        kanji_share = len(_KANJI_RE.findall(core)) / len(core)
        if len(_HALLUC_DEMONSTRATIVE_RE.findall(core)) >= 3 and kanji_share <= 0.15:
            return True
    return False


def _call_read(read_fn, image, *, cancel=None, stats=None) -> str:
    kwargs: dict = {}
    try:
        params = inspect.signature(read_fn).parameters
        has_var = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
        if 'cancel' in params or has_var:
            kwargs['cancel'] = cancel
        if stats is not None and ('stats' in params or has_var):
            kwargs['stats'] = stats
    except (TypeError, ValueError):
        pass
    return (read_fn(image, **kwargs) or '').strip()


def make_inner_paper_trim(rgb: np.ndarray, region: dict | None = None, *, paper_level: int = 200) -> np.ndarray | None:
    """Mask out pixels outside the balloon's white paper and tightly trim around enclosed text ink.

    Strictly refuses to strip ink if enclosed holes cover < 72% of interior dark ink
    (protecting tight free-text boxes and border-touching display signs).
    """
    if rgb is None or rgb.ndim != 3:
        return None
    h, w = rgb.shape[:2]
    if min(h, w) < 24:
        return None
    region = region or {}
    detector = region.get('detector')
    is_balloon = detector in _BALLOON_DETECTORS
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)

    poly = np.zeros((h, w), np.uint8)
    outline = region.get('outline') or []
    box = region.get('box') or [0, 0, w, h]
    if len(outline) >= 3 and is_balloon:
        pts = np.asarray(outline, np.int32) - np.array([int(box[0]), int(box[1])], np.int32)
        cv2.fillPoly(poly, [pts], 1)
    else:
        poly[:, :] = 1

    poly_px = int(np.count_nonzero(poly))
    if poly_px < 100:
        return None

    bright = ((gray >= paper_level) & (poly > 0)).astype(np.uint8)
    cnt, lbl = cv2.connectedComponents(bright, connectivity=4)
    if cnt <= 1:
        return None
    inside = lbl[poly > 0]
    inside = inside[inside > 0]
    if not inside.size:
        return None
    paper_label = int(np.bincount(inside).argmax())
    paper = lbl == paper_label
    paper_px = int(np.count_nonzero(paper))
    if paper_px < (0.30 if is_balloon else 0.55) * poly_px:
        return None

    # Enclosed holes = dark ink surrounded by balloon paper (never connected to crop border).
    other = (~paper).astype(np.uint8)
    ocnt, olbl = cv2.connectedComponents(other, connectivity=8)
    border = set(np.unique(np.concatenate([olbl[0], olbl[-1], olbl[:, 0], olbl[:, -1]])).tolist())
    holes = (olbl > 0) & ~np.isin(olbl, list(border))
    hole_px = int(np.count_nonzero(holes))
    if hole_px < 16:
        return None

    # Safety check: verify enclosed holes capture most of the text ink inside the eroded polygon.
    inset = max(3, min(11, round(min(h, w) * 0.04) | 1))
    eroded = cv2.erode(poly, np.ones((inset, inset), np.uint8)) > 0
    eroded_dark = (gray < 175) & eroded
    eroded_dark_px = int(np.count_nonzero(eroded_dark))
    hole_dark_px = int(np.count_nonzero(holes & (gray < 175) & eroded))
    if eroded_dark_px >= 25 and hole_dark_px < eroded_dark_px * 0.72:
        return None

    keep = paper | holes
    paper_rgb = np.median(rgb[paper], axis=0).astype(np.uint8)
    cleaned = np.empty_like(rgb)
    cleaned[:] = paper_rgb
    cleaned[keep] = rgb[keep]

    yy, xx = np.nonzero(holes)
    th = int(yy.max() - yy.min() + 1)
    tw = int(xx.max() - xx.min() + 1)
    pad = max(6, min(28, round(0.06 * min(tw, th))))
    left = max(0, int(xx.min()) - pad)
    top = max(0, int(yy.min()) - pad)
    right = min(w, int(xx.max()) + pad + 1)
    bottom = min(h, int(yy.max()) + pad + 1)
    cw, ch = right - left, bottom - top
    if min(cw, ch) < 16:
        return None
    # Skip if trim changed neither border art nor crop size meaningfully
    removed_outside = int(np.count_nonzero(~keep & (gray < 210)))
    if cw * ch >= 0.88 * w * h and removed_outside < 40:
        return None
    return cleaned[top:bottom, left:right]


def _is_likely_vertical_text(gray: np.ndarray) -> bool:
    """Distinguish vertical Japanese columns from horizontal lines using ink-gap projections."""
    h, w = gray.shape
    ink = gray < 175
    ink_px = int(np.count_nonzero(ink))
    if ink_px < 40:
        return h >= w
    # Count ink-free interior columns vs ink-free interior rows
    col_proj = np.count_nonzero(ink, axis=0)
    row_proj = np.count_nonzero(ink, axis=1)
    # Trim empty margins
    nz_c = np.flatnonzero(col_proj > 0)
    nz_r = np.flatnonzero(row_proj > 0)
    if not nz_c.size or not nz_r.size:
        return h >= w
    c_span = col_proj[nz_c[0]:nz_c[-1] + 1]
    r_span = row_proj[nz_r[0]:nz_r[-1] + 1]
    tw, th = len(c_span), len(r_span)
    # Measure fraction of completely clear interior columns vs rows
    c_clear = float(np.mean(c_span == 0))
    r_clear = float(np.mean(r_span == 0))
    # Clear horizontal line gaps with no vertical column gaps -> horizontal!
    if r_clear >= 0.12 and c_clear < 0.04 and tw >= th * 0.9:
        return False
    if tw > th * 1.45 and c_clear < r_clear * 1.4:
        return False
    return c_clear >= 0.03 or th >= tw * 0.85


def make_split_columns(rgb: np.ndarray, *, vertical: bool = True, parts_count: int = 2) -> list[np.ndarray] | None:
    """Split a dense vertical balloon into 2 or 3 column strips (right-to-left) along ink-free gutters."""
    if not vertical or rgb is None or rgb.ndim != 3 or parts_count not in (2, 3):
        return None
    h, w = rgb.shape[:2]
    min_w = 140 if parts_count == 2 else 220
    if w < min_w or h < 140:
        return None
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    if not _is_likely_vertical_text(gray):
        return None
    ink = gray < 175
    col_ink = np.count_nonzero(ink, axis=0)
    total_ink = int(np.count_nonzero(ink))
    if total_ink < 120:
        return None

    def _find_cut(lo_f: float, hi_f: float, target_f: float) -> int | None:
        lo, hi = int(w * lo_f), int(w * hi_f)
        if hi <= lo:
            return None
        zeros = np.flatnonzero(col_ink[lo:hi] == 0)
        if not zeros.size:
            return None
        splits = np.flatnonzero(np.diff(zeros) > 1) + 1
        runs = np.split(zeros, splits)
        target_x = w * target_f
        best_run = min(runs, key=lambda r: (abs((lo + float(np.mean(r))) - target_x) - len(r) * 1.5))
        return int(lo + round(float(np.mean(best_run))))

    if parts_count == 2:
        cut = _find_cut(0.32, 0.68, 0.50)
        if cut is None:
            return None
        bounds = [(cut, w), (0, cut)]
    else:
        c1 = _find_cut(0.24, 0.44, 0.333)
        c2 = _find_cut(0.56, 0.76, 0.667)
        if c1 is None or c2 is None or c2 - c1 < 44:
            return None
        bounds = [(c2, w), (c1, c2), (0, c1)]

    min_share = 0.18 if parts_count == 2 else 0.12
    strips = []
    paper = tuple(int(v) for v in np.median(rgb[~ink], axis=0)) if np.any(~ink) else (255, 255, 255)
    pad = max(4, min(12, round(min(w, h) * 0.03)))
    for x0, x1 in bounds:
        if x1 - x0 < 36:
            return None
        p_ink = int(np.count_nonzero(ink[:, x0:x1]))
        if p_ink < max(50, int(min_share * total_ink)):
            return None
        strips.append(cv2.copyMakeBorder(rgb[:, x0:x1], pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=paper))
    return strips


def make_split_strip(rgb: np.ndarray) -> list[np.ndarray] | None:
    """Split an extreme aspect-ratio strip (>= 3.2:1) safely without interleaving multi-line banners."""
    if rgb is None or rgb.ndim != 3:
        return None
    h, w = rgb.shape[:2]
    if min(h, w) < 16:
        return None
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    med = float(np.median(gray))
    ink = (gray > med + 60) if med < 120 else (gray < 175)
    paper = tuple(int(v) for v in np.median(rgb[~ink], axis=0)) if np.any(~ink) else (255, 255, 255)
    pad = max(4, min(12, round(min(h, w) * 0.08)))
    if w >= 3.2 * h:
        # Check whether the wide banner actually contains 2 stacked horizontal lines first!
        r_lo, r_hi = int(h * 0.25), int(h * 0.75)
        h_zeros = np.flatnonzero(~ink[r_lo:r_hi, :].any(axis=1))
        if h_zeros.size:
            rcut = int(r_lo + h_zeros[np.argmin(np.abs((r_lo + h_zeros) - h / 2.0))])
            top_ink = int(np.count_nonzero(ink[:rcut, :]))
            bot_ink = int(np.count_nonzero(ink[rcut:, :]))
            if min(top_ink, bot_ink) >= max(25, int(0.18 * (top_ink + bot_ink))):
                return [
                    cv2.copyMakeBorder(rgb[:rcut, :], pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=paper),
                    cv2.copyMakeBorder(rgb[rcut:, :], pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=paper),
                ]
        # Single-line wide strip: safe to split left + right!
        lo, hi = int(w * 0.35), int(w * 0.65)
        zeros = np.flatnonzero(~ink[:, lo:hi].any(axis=0))
        if not zeros.size:
            return None
        cut = int(lo + zeros[np.argmin(np.abs((lo + zeros) - w / 2.0))])
        if min(np.count_nonzero(ink[:, :cut]), np.count_nonzero(ink[:, cut:])) < 20:
            return None
        return [
            cv2.copyMakeBorder(rgb[:, :cut], pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=paper),
            cv2.copyMakeBorder(rgb[:, cut:], pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=paper),
        ]
    if h >= 3.2 * w:
        # Check for 2 side-by-side vertical columns first (RTL)
        c_lo, c_hi = int(w * 0.25), int(w * 0.75)
        v_zeros = np.flatnonzero(~ink[:, c_lo:c_hi].any(axis=0))
        if v_zeros.size:
            ccut = int(c_lo + v_zeros[np.argmin(np.abs((c_lo + v_zeros) - w / 2.0))])
            r_ink = int(np.count_nonzero(ink[:, ccut:]))
            l_ink = int(np.count_nonzero(ink[:, :ccut]))
            if min(r_ink, l_ink) >= max(25, int(0.18 * (r_ink + l_ink))):
                return [
                    cv2.copyMakeBorder(rgb[:, ccut:], pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=paper),
                    cv2.copyMakeBorder(rgb[:, :ccut], pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=paper),
                ]
        lo, hi = int(h * 0.35), int(h * 0.65)
        zeros = np.flatnonzero(~ink[lo:hi, :].any(axis=1))
        if not zeros.size:
            return None
        cut = int(lo + zeros[np.argmin(np.abs((lo + zeros) - h / 2.0))])
        if min(np.count_nonzero(ink[:cut, :]), np.count_nonzero(ink[cut:, :])) < 20:
            return None
        return [
            cv2.copyMakeBorder(rgb[:cut, :], pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=paper),
            cv2.copyMakeBorder(rgb[cut:, :], pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=paper),
        ]
    return None


def make_square_pad(rgb: np.ndarray) -> np.ndarray | None:
    """Aspect-preserving square pad for tall/wide crops (>= 2.2:1) so 224x224 doesn't crush glyphs."""
    if rgb is None or rgb.ndim != 3:
        return None
    h, w = rgb.shape[:2]
    if max(h, w) < 2.2 * min(h, w) or min(h, w) < 16:
        return None
    side = max(h, w)
    border = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]], axis=0)
    bg = tuple(int(v) for v in np.median(border, axis=0))
    py = (side - h) // 2
    px = (side - w) // 2
    return cv2.copyMakeBorder(rgb, py, side - h - py, px, side - w - px, cv2.BORDER_CONSTANT, value=bg)


def _score_candidate(
    text: str,
    stats: dict,
    *,
    lexicon: dict[str, int],
    confusions: dict[str, dict],
    names: tuple[str, ...],
) -> float:
    """Lower score is better."""
    letters = _letters(text)
    if not letters:
        return 10.0
    mean_c = float(stats.get('mean_cost', 1.0))
    max_c = float(stats.get('max_cost', 1.0))
    score = mean_c + 0.12 * max_c
    if _is_hallucination_or_loop(text, stats):
        score += 2.0
    non_jis = int(stats.get('non_jis_kanji', 0))
    if not non_jis:
        non_jis = len(engine_learning.has_non_jis_kanji(text))
    score += 0.45 * non_jis
    score += 0.50 * len(_BOX_DRAWING_RE.findall(text))
    score -= engine_learning.lexicon_bonus(text, lexicon, names)
    norm_t = engine_learning.normalize_for_eval(text)
    if confusions:
        for wrong in confusions:
            if wrong in norm_t:
                score += 0.16
    return score


def _read_parts(parts: list[np.ndarray], read_fn, cancel) -> tuple[str, dict]:
    texts = []
    stats_list = []
    for part in parts:
        stp: dict = {}
        texts.append(_call_read(read_fn, part, cancel=cancel, stats=stp))
        stats_list.append(stp)
    text = ''.join(texts).strip()
    weights = [max(1, int(s.get('tokens', len(t) or 1))) for s, t in zip(stats_list, texts)]
    total_w = max(1, sum(weights))
    mean_c = sum(float(s.get('mean_cost', 0.5)) * wt for s, wt in zip(stats_list, weights)) / total_w
    mean_rc = sum(float(s.get('mean_raw_cost', 0.5)) * wt for s, wt in zip(stats_list, weights)) / total_w
    max_c = max((float(s.get('max_cost', 0.0)) for s in stats_list), default=0.0)
    max_rc = max((float(s.get('max_raw_cost', 0.0)) for s in stats_list), default=0.0)
    st = {
        'tokens': sum(int(s.get('tokens', 0)) for s in stats_list),
        'hit_max_tokens': any(bool(s.get('hit_max_tokens')) for s in stats_list),
        'repetition_loop': any(bool(s.get('repetition_loop')) for s in stats_list),
        'non_jis_kanji': sum(int(s.get('non_jis_kanji', 0)) for s in stats_list),
        'eos_cost': max((float(s.get('eos_cost') or 0.0) for s in stats_list), default=0.0),
        'max_cost': max_c,
        'mean_cost': mean_c,
        'max_raw_cost': max_rc,
        'mean_raw_cost': mean_rc,
    }
    return text, st


def read_adaptive(
    crop: np.ndarray,
    region: dict | None,
    read_fn,
    *,
    cancel=None,
    vertical: bool = True,
    names: tuple[str, ...] = (),
    series: str | None = None,
    base_result: tuple[str, dict] | None = None,
    learning_path=None,
    always_try_trim: bool = False,
) -> tuple[str, dict, dict | None]:
    """Run Baberu OCR with confidence-guided multi-variant recovery and learned priors.

    Returns ``(text, stats, trace)`` where ``trace`` is ``None`` when the base read
    won unchanged.
    """
    if base_result is not None:
        raw_text, raw_stats = base_result[0], dict(base_result[1] or {})
    else:
        raw_stats = {}
        raw_text = _call_read(read_fn, crop, cancel=cancel, stats=raw_stats)

    # Check if raw read needs multi-variant retry
    retry_thr = engine_learning.get_ocr_retry_threshold(learning_path)
    raw_letters = _letters(raw_text)
    max_cost = float(raw_stats.get('max_cost', 0.0))
    mean_cost = float(raw_stats.get('mean_cost', 0.0))
    non_jis = int(raw_stats.get('non_jis_kanji', 0)) or len(engine_learning.has_non_jis_kanji(raw_text))
    box_draw = len(_BOX_DRAWING_RE.findall(raw_text))
    raw_bad = (
        not raw_letters
        or _is_hallucination_or_loop(raw_text, raw_stats)
        or non_jis > 0
        or box_draw > 0
    )
    h, w = crop.shape[:2]
    extreme_ar = max(h, w) >= 2.8 * max(1, min(h, w))
    dense_vertical = vertical and len(raw_letters) >= 22 and w >= 180 and h >= 180
    confusions = engine_learning.get_learned_confusions(series=series, min_count=2, path=learning_path)
    hit_known_conf = any(wrong in engine_learning.normalize_for_eval(raw_text) for wrong in confusions)

    should_retry = (
        always_try_trim
        or raw_bad
        or max_cost >= retry_thr
        or mean_cost >= 0.12
        or extreme_ar
        or dense_vertical
        or hit_known_conf
    )
    if not should_retry:
        return raw_text, raw_stats, None

    lexicon = engine_learning.get_learned_lexicon(series=series, min_count=2, path=learning_path)
    paper_level = engine_learning.get_clean_paper_level(learning_path)

    raw_score = _score_candidate(raw_text, raw_stats, lexicon=lexicon, confusions=confusions, names=names)
    candidates: list[tuple[str, str, dict, float]] = [('raw', raw_text, raw_stats, raw_score)]

    # 1) Always build inner_trim first (proven biggest CER reduction, also cleans input for splits!)
    trimmed = make_inner_paper_trim(crop, region, paper_level=paper_level)
    if trimmed is not None:
        st_t: dict = {}
        txt_t = _call_read(read_fn, trimmed, cancel=cancel, stats=st_t)
        sc_t = _score_candidate(txt_t, st_t, lexicon=lexicon, confusions=confusions, names=names)
        candidates.append(('inner_trim', txt_t, st_t, sc_t))

    # Best clean image for splitting strategies
    work_img = trimmed if trimmed is not None else crop

    # 2) Column split for dense vertical balloons (require >=18 chars unless raw was broken
    #    to avoid reordering short horizontal/2-word lines)
    best_so_far_cost = min(float(c[2].get('max_cost', 9.9)) for c in candidates)
    if vertical and (raw_bad or len(raw_letters) >= 18) and (raw_bad or dense_vertical or best_so_far_cost >= max(0.55, retry_thr)):
        cols = make_split_columns(work_img, vertical=True, parts_count=2)
        if cols is not None:
            txt_c, st_c = _read_parts(cols, read_fn, cancel)
            if _letters(txt_c):
                sc_c = _score_candidate(txt_c, st_c, lexicon=lexicon, confusions=confusions, names=names)
                candidates.append(('split_cols', txt_c, st_c, sc_c))
        # Very dense multi-column vertical balloons (>=44 chars or still uncertain) benefit from 3-way split
        if len(raw_letters) >= 44 or (raw_bad and work_img.shape[1] >= 260):
            cols3 = make_split_columns(work_img, vertical=True, parts_count=3)
            if cols3 is not None:
                txt_c3, st_c3 = _read_parts(cols3, read_fn, cancel)
                if _letters(txt_c3):
                    sc_c3 = _score_candidate(txt_c3, st_c3, lexicon=lexicon, confusions=confusions, names=names)
                    candidates.append(('split_cols3', txt_c3, st_c3, sc_c3))

    # 3) Strip split & square pad for extreme aspect-ratio crops
    if extreme_ar:
        strip = make_split_strip(work_img)
        if strip is not None:
            txt_s, st_s = _read_parts(strip, read_fn, cancel)
            sc_s = _score_candidate(txt_s, st_s, lexicon=lexicon, confusions=confusions, names=names)
            candidates.append(('split_strip', txt_s, st_s, sc_s))
        sq = make_square_pad(work_img)
        if sq is not None:
            st_q: dict = {}
            txt_q = _call_read(read_fn, sq, cancel=cancel, stats=st_q)
            sc_q = _score_candidate(txt_q, st_q, lexicon=lexicon, confusions=confusions, names=names)
            candidates.append(('square_pad', txt_q, st_q, sc_q))

    # Select best candidate with strict anti-regression guards
    best = candidates[0]
    for cand in candidates[1:]:
        cname, ctxt, cst, cscore = cand
        clen = len(_letters(ctxt))
        if clen == 0 or _is_hallucination_or_loop(ctxt, cst):
            continue
        # Never allow a non-bad raw reading to lose >30% of characters or diverge wildly unless raw was broken
        if not raw_bad and raw_letters:
            if clen < len(raw_letters) * 0.72:
                continue
            if clen > len(raw_letters) * 1.45 and max_cost < 1.0:
                continue
            sim = SequenceMatcher(None, raw_letters, _letters(ctxt), autojunk=False).ratio()
            # inner_trim can legitimately drop invented border prefixes or fix 1-2 short chars
            min_sim = 0.45 if (max_cost >= 1.2 or len(raw_letters) <= 6) else 0.62
            if sim < min_sim:
                continue
            # split_cols must improve clearly to guard against column-order errors
            margin = 0.05 if cname in ('split_cols', 'split_cols3') else (0.015 if cname == 'inner_trim' else 0.03)
        else:
            margin = 0.0
        if cscore + margin < best[3]:
            best = cand

    chosen_name, chosen_text, chosen_stats, chosen_score = best
    # Apply ultra-high-confidence learned contextual confusion rules (strictly gated)
    conf_applied = []
    if chosen_text:
        fixed_text, conf_applied = engine_learning.apply_high_confidence_confusions(
            chosen_text, baberu_stats=chosen_stats, series=series, path=learning_path
        )
        if fixed_text != chosen_text:
            chosen_text = fixed_text

    if chosen_name == 'raw' and not conf_applied:
        return raw_text, raw_stats, None

    trace = {
        'method': chosen_name if not conf_applied else (chosen_name + '+learned_confusion'),
        'raw_candidate': raw_text,
        'raw_score': round(raw_score, 4),
        'chosen_score': round(chosen_score, 4),
        'variants_tried': len(candidates) - 1,
    }
    if conf_applied:
        trace['learned_confusions'] = conf_applied
    return chosen_text, chosen_stats, trace
