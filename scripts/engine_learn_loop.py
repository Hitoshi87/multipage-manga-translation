#!/usr/bin/env python3
"""Continuous Scan -> Evaluate -> Learn -> Teach-Back -> Validate loop for MMT OCR & Clean.

Reads existing MMT project JSONs (strictly read-only!) to harvest real ground-truth
pairs (``visual_ocr`` / ``user_corrected`` / ``verified``) and real clean traces
(``1107_overlay.png``), splits Train vs Held-out Validation by volume/project,
benchmarks local OCR improvements quantitatively (CER, Exact Match, Loop/Non-JIS rate),
audits clean coverage & floating residuals, and updates the local learning store
(``engine_learning.json``) ONLY when held-out validation does not regress.

Zero external paid API calls are made.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import sys
import tempfile
import time

import cv2
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from manga_ai import baberu_ocr, engine_learning, ocr_adaptive


def _discover_projects(inputs: list[str]) -> list[Path]:
    found: list[Path] = []
    for raw in inputs:
        p = Path(raw).expanduser()
        if p.is_file() and p.suffix == '.json':
            found.append(p)
        elif p.is_dir():
            for cand in sorted(p.rglob('project_*.json')):
                if '.address_review' not in cand.name:
                    found.append(cand)
    return sorted(set(found))


def harvest_ocr_pairs(project_files: list[Path]) -> list[dict]:
    """Harvest deduplicated certain ground-truth OCR pairs whose ``original.png`` exists."""
    unique: dict[tuple, dict] = {}
    for pf in project_files:
        try:
            data = json.loads(pf.read_text(encoding='utf8'))
        except (OSError, ValueError):
            continue
        series = ''
        profiles = data.get('profiles') or []
        if profiles and isinstance(profiles[-1], dict):
            series = ((profiles[-1].get('values') or {}).get('series_name') or '').strip()
        for page in data.get('pages') or []:
            mpath = Path(page.get('manifest') or '')
            if not (mpath.is_file() and (mpath.parent / 'original.png').is_file()):
                continue
            for seg in page.get('segments') or []:
                jp = (seg.get('jp') or '').strip()
                vis = seg.get('visual_ocr')
                vtxt = (vis.get('main_text') or '').strip() if isinstance(vis, dict) else ''
                v_uncertain = bool(vis.get('uncertain')) if isinstance(vis, dict) else False
                status = seg.get('source_status')
                hist = seg.get('source_history') or []

                truth = ''
                raw_local = jp
                origin = 'visual_ocr'
                if status in ('user_corrected', 'verified') and hist:
                    prev_jp = (hist[0].get('jp') or '').strip()
                    if prev_jp and jp:
                        raw_local, truth, origin = prev_jp, jp, 'user_corrected'
                elif vtxt and not v_uncertain:
                    truth, origin = vtxt, 'visual_ocr'
                if not truth:
                    continue
                box = seg.get('box')
                if not isinstance(box, list) or len(box) != 4:
                    continue
                key = (str(mpath), seg.get('region_id'), tuple(box))
                rec = {
                    'project': str(pf),
                    'series': series,
                    'page_id': page.get('page_id'),
                    'manifest': str(mpath),
                    'region_id': seg.get('region_id'),
                    'box': box,
                    'jp': raw_local,
                    'truth': truth,
                    'origin': origin,
                    'baberu_stats': seg.get('baberu_stats'),
                }
                if key not in unique or (rec['origin'] == 'user_corrected' and unique[key]['origin'] != 'user_corrected') or (
                    rec['baberu_stats'] and not unique[key]['baberu_stats']
                ):
                    unique[key] = rec
    return list(unique.values())


def evaluate_ocr_split(records: list[dict], *, learning_path: Path, max_eval: int = 120, series: str = '') -> dict:
    """Measure raw Baberu vs adaptive+learned OCR on real manga crops."""
    if not records:
        return {'evaluated': 0, 'raw_cer': 0.0, 'new_cer': 0.0, 'raw_exact': 0, 'new_exact': 0, 'improved': 0, 'regressed': 0}

    ok = [r for r in records if engine_learning.normalize_for_eval(r['jp']) == engine_learning.normalize_for_eval(r['truth'])]
    err = [r for r in records if engine_learning.normalize_for_eval(r['jp']) != engine_learning.normalize_for_eval(r['truth']) and engine_learning.normalize_for_eval(r['truth'])]
    ok.sort(key=lambda r: (r['manifest'], r['region_id']))
    err.sort(key=lambda r: (r['manifest'], r['region_id']))

    n_ok = min(len(ok), max_eval // 3)
    n_err = min(len(err), max_eval - n_ok)
    sample = (ok[::max(1, len(ok) // max(1, n_ok))][:n_ok] if n_ok else []) + (
        err[::max(1, len(err) // max(1, n_err))][:n_err] if n_err else []
    )
    if not sample:
        sample = records[:max_eval]

    img_cache: dict[str, np.ndarray] = {}
    man_cache: dict[str, dict] = {}
    raw_cer = 0.0
    new_cer = 0.0
    raw_exact = 0
    new_exact = 0
    improved = 0
    regressed = 0
    methods: dict[str, int] = {}
    strategy_outcomes: list[tuple[str, float, float]] = []

    for r in sample:
        mpath = r['manifest']
        if mpath not in man_cache:
            man_cache[mpath] = json.loads(Path(mpath).read_text(encoding='utf8'))
            img_cache[mpath] = np.asarray(Image.open(Path(mpath).parent / 'original.png').convert('RGB'))
            # Keep memory bounded on large multi-volume audits
            if len(img_cache) > 16:
                oldest = next(iter(img_cache))
                if oldest != mpath:
                    img_cache.pop(oldest, None)
                    man_cache.pop(oldest, None)
        reg = next((x for x in man_cache[mpath].get('regions', []) if x['id'] == r['region_id']), None)
        x, y, w, h = r['box']
        crop = img_cache[mpath][y:y + h, x:x + w]
        truth = r['truth']
        n_truth = engine_learning.normalize_for_eval(truth)

        st_raw: dict = {}
        t_raw = baberu_ocr.read(crop, stats=st_raw).strip()
        c_raw = engine_learning.char_error_rate(truth, t_raw)
        raw_cer += c_raw
        raw_exact += int(engine_learning.normalize_for_eval(t_raw) == n_truth)

        txt, _st, trace = ocr_adaptive.read_adaptive(
            crop, reg, baberu_ocr.read,
            vertical=True,
            series=series or r.get('series') or '',
            base_result=(t_raw, st_raw),
            learning_path=learning_path,
        )
        c_new = engine_learning.char_error_rate(truth, txt)
        new_cer += c_new
        new_exact += int(engine_learning.normalize_for_eval(txt) == n_truth)
        if trace is not None:
            method = str(trace.get('method') or 'unknown').split('+')[0]
            methods[method] = methods.get(method, 0) + 1
            strategy_outcomes.append((method, c_raw, c_new))
            if c_new < c_raw - 1e-6:
                improved += 1
            elif c_new > c_raw + 1e-6:
                regressed += 1

    n = len(sample)
    return {
        'evaluated': n,
        'raw_cer': round(raw_cer / n, 4),
        'new_cer': round(new_cer / n, 4),
        'raw_exact': raw_exact,
        'new_exact': new_exact,
        'improved': improved,
        'regressed': regressed,
        'methods': methods,
        'strategy_outcomes': strategy_outcomes,
    }


def audit_clean_projects(project_files: list[Path], *, max_pages: int = 80) -> dict:
    """Measure real paper brightness, painted coverage, and unpainted counts from 1107 overlays."""
    regions_total = 0
    painted_1107 = 0
    unpainted = 0
    paper_medians: list[float] = []
    pages_checked = 0

    for pf in project_files:
        if pages_checked >= max_pages:
            break
        try:
            data = json.loads(pf.read_text(encoding='utf8'))
        except (OSError, ValueError):
            continue
        for page in data.get('pages') or []:
            if pages_checked >= max_pages:
                break
            mpath = Path(page.get('manifest') or '')
            ov_path = mpath.parent / '1107_overlay.png'
            orig_path = mpath.parent / 'original.png'
            if not (mpath.is_file() and ov_path.is_file() and orig_path.is_file()):
                continue
            pages_checked += 1
            m = json.loads(mpath.read_text(encoding='utf8'))
            segs = {s['region_id']: s for s in (page.get('segments') or [])}
            ov = np.asarray(Image.open(ov_path).convert('RGBA'))
            alpha = ov[:, :, 3] > 0
            for r in m.get('regions') or []:
                rid = r['id']
                if (segs.get(rid) or {}).get('exclusion'):
                    continue
                regions_total += 1
                x, y, w, h = r['box']
                if alpha[y:y + h, x:x + w].any():
                    painted_1107 += 1
                else:
                    unpainted += 1
                fill = r.get('fill') or []
                if len(fill) >= 3 and min(fill[:3]) >= 220:
                    paper_medians.append(float(sum(fill[:3]) / 3.0))

    return {
        'pages_checked': pages_checked,
        'regions': regions_total,
        'painted_1107': painted_1107,
        'unpainted': unpainted,
        'paper_medians': paper_medians,
    }


def run_loop(
    project_inputs: list[str],
    *,
    holdout_pattern: str = '第35巻',
    series: str = '',
    max_eval: int = 120,
    cycles: int = 1,
    clean_audit: bool = False,
    store_override: Path | None = None,
    dry_run: bool = False,
) -> dict:
    started = time.monotonic()
    projects = _discover_projects(project_inputs)
    if not projects:
        raise SystemExit('Không tìm thấy file project_*.json nào.')

    all_records = harvest_ocr_pairs(projects)
    train_recs = [r for r in all_records if not (holdout_pattern and holdout_pattern in r['project'])]
    val_recs = [r for r in all_records if (holdout_pattern and holdout_pattern in r['project'])]
    if not val_recs:
        # Deterministic 80/20 split by manifest if holdout pattern didn't match
        ordered = sorted(all_records, key=lambda r: (r['manifest'], r['region_id']))
        split_idx = max(1, int(len(ordered) * 0.8))
        train_recs, val_recs = ordered[:split_idx], ordered[split_idx:]

    target_store = store_override or engine_learning.store_path()
    cycle_reports = []
    accepted = False
    best_val_cer: float | None = None

    with tempfile.TemporaryDirectory(prefix='mmt_learn_loop_') as tmp:
        cand_store = Path(tmp) / 'candidate_learning.json'
        best_store = Path(tmp) / 'best_learning.json'
        if target_store.is_file():
            shutil.copy2(target_store, cand_store)

        # Ingest each unique training pair ONCE so repeated calibration cycles never
        # inflate confusion/lexicon counts by double-counting identical ground truth.
        engine_learning.clear_cache()
        for r in train_recs:
            engine_learning.record_ocr_feedback(
                r['jp'], r['truth'],
                baberu_stats=r.get('baberu_stats'),
                series=series or r.get('series') or '',
                origin=r['origin'],
                path=cand_store,
                save=False,
            )
        engine_learning.save_store(engine_learning.load_store(cand_store), cand_store)

        for cyc in range(1, max(1, cycles) + 1):
            engine_learning.clear_cache()
            # 1) Evaluate strategy outcomes on train sample to rank strategy priority
            dev_eval = evaluate_ocr_split(train_recs, learning_path=cand_store, max_eval=min(60, max_eval), series=series)
            for method, c_before, c_after in dev_eval.get('strategy_outcomes', ()):
                engine_learning.record_strategy_outcome(
                    method, cer_before=c_before, cer_after=c_after, path=cand_store, save=False
                )
            engine_learning.save_store(engine_learning.load_store(cand_store), cand_store)

            # 2) Evaluate strictly on HELD-OUT validation split!
            val_eval = evaluate_ocr_split(val_recs, learning_path=cand_store, max_eval=max_eval, series=series)
            clean_res = audit_clean_projects(projects) if (clean_audit and cyc == 1) else None
            if clean_res and clean_res['pages_checked']:
                engine_learning.record_clean_audit(
                    regions=clean_res['regions'],
                    painted_1107=clean_res['painted_1107'],
                    unpainted=clean_res['unpainted'],
                    paper_medians=clean_res['paper_medians'],
                    path=cand_store,
                    save=True,
                )

            passed_gate = val_eval['evaluated'] == 0 or val_eval['new_cer'] <= val_eval['raw_cer'] + 1e-6
            rep = {
                'cycle': cyc,
                'train_pairs': len(train_recs),
                'val_pairs': len(val_recs),
                'val_evaluated': val_eval['evaluated'],
                'val_raw_cer': val_eval['raw_cer'],
                'val_new_cer': val_eval['new_cer'],
                'val_raw_exact': val_eval['raw_exact'],
                'val_new_exact': val_eval['new_exact'],
                'val_improved': val_eval['improved'],
                'val_regressed': val_eval['regressed'],
                'val_methods': val_eval.get('methods', {}),
                'passed_validation_gate': passed_gate,
            }
            if clean_res:
                rep['clean_audit'] = {k: v for k, v in clean_res.items() if k != 'paper_medians'}
            cycle_reports.append(rep)
            if passed_gate:
                engine_learning.record_training_cycle(rep, path=cand_store)
                if best_val_cer is None or val_eval['new_cer'] < best_val_cer - 1e-6:
                    best_val_cer = val_eval['new_cer']
                    shutil.copy2(cand_store, best_store)
                    accepted = True

        if accepted and not dry_run and best_store.is_file():
            target_store.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(best_store, target_store)
            engine_learning.clear_cache()

    return {
        'projects_scanned': len(projects),
        'total_gt_pairs': len(all_records),
        'train_pairs': len(train_recs),
        'val_pairs': len(val_recs),
        'accepted': accepted,
        'persisted': bool(accepted and not dry_run),
        'store_path': str(target_store),
        'elapsed_seconds': round(time.monotonic() - started, 2),
        'cycles': cycle_reports,
        'store_summary': engine_learning.summary(target_store) if target_store.is_file() else None,
    }


def main():
    ap = argparse.ArgumentParser(description='MMT Continuous Scan-Evaluate-Learn Loop (0 API calls)')
    ap.add_argument('--projects', nargs='+', required=True, help='Project JSON files or manga directories to scan read-only')
    ap.add_argument('--holdout-pattern', default='第35巻', help='Substring to hold out for unbiased validation')
    ap.add_argument('--series', default='', help='Optional series name scope')
    ap.add_argument('--max-eval', type=int, default=120, help='Max crops per validation evaluation')
    ap.add_argument('--cycles', type=int, default=1, help='Number of learn-evaluate cycles')
    ap.add_argument('--clean-audit', action='store_true', help='Also audit 1107 clean traces & calibrate paper level')
    ap.add_argument('--store', default='', help='Override learning store path')
    ap.add_argument('--dry-run', action='store_true', help='Evaluate without saving to store')
    args = ap.parse_args()

    out = run_loop(
        args.projects,
        holdout_pattern=args.holdout_pattern,
        series=args.series,
        max_eval=args.max_eval,
        cycles=args.cycles,
        clean_audit=args.clean_audit,
        store_override=Path(args.store).expanduser() if args.store else None,
        dry_run=args.dry_run,
    )
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
