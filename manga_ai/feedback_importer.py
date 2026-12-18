"""P2 — Read-only Photoshop feedback discovery, conflict triage, and explicit 3-intent import.

Strictly preserves MMT V4/H0 contracts:
- Read-only discovery over job logs and .lettering.json sidecars.
- Never auto-approves semantic meaning or lettering.
- Never auto-picks a winner when multiple jobs touch the same bubble or project differs.
- Flags held-out evaluation pages (tools/eval_pages.json) as corpus_eligible=False.
- Writes decision_id and approval mutations in the same atomic project save under lock.
- External pending receipts reconcile cleanly after a crash on either side of save.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re

from .io import read_json, write_json
from .project_lock import project_lock
from .translation import service
from .translation.qa import validate_response

from .held_out import DEFAULT_EVAL_PAGES_PATH, is_held_out, load_held_out_pages, protected_pages
_VOL_FROM_PATH_RE = re.compile(r'(?:Vol(?:ume)?\s*|第|chef)(\d{1,3})', re.I)

VALID_INTENTS = frozenset(('record_only', 'approve_semantic', 'approve_lettering'))
NON_APPROVABLE_CONFLICTS = frozenset(('ambiguous_metadata', 'layer_mismatch', 'deletion', 'missing_result'))
BLOCKING_CONFLICTS = frozenset((
    'missing_result',
    'deletion',
    'project_differs_both',
    'multi_job_same_bubble',
    'ambiguous_metadata',
    'layer_mismatch',
))


class ConflictError(ValueError):
    """Raised when optimistic concurrency, revision, or metadata verification fails."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _stable_hash(payload: dict, length: int = 20) -> str:
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(encoded).hexdigest()[:length]


def make_decision_id(candidate_id: str, intent: str, reviewer: str, source_revision: str, text: str | None) -> str:
    """Deterministic decision ID so retries of the same editor action stay idempotent."""
    return 'dec_' + _stable_hash({
        'candidate_id': str(candidate_id or '').strip(),
        'intent': str(intent or '').strip(),
        'reviewer': str(reviewer or '').strip(),
        'source_revision': str(source_revision or '').strip(),
        'text': '' if text is None else str(text),
    }, 20)


def _infer_volume(project_path: str | Path, state: dict) -> str:
    # Known Vol 31-33 project hashes
    known_by_stem = {
        'project_f0ff74fc1153db8a': '31',
        'project_505f1c4cc14f311e': '32',
        'project_ae7096fd75be6aaf': '33',
    }
    if Path(project_path).stem in known_by_stem:
        return known_by_stem[Path(project_path).stem]

    if state.get('volume') is not None and str(state.get('volume')).strip():
        return str(state.get('volume')).strip()
    m = _VOL_FROM_PATH_RE.search(str(project_path))
    if m:
        return m.group(1)
    # Fallback: check project manifest/source paths for known volume markers.
    for page in (state.get('pages') or [])[:3]:
        m2 = _VOL_FROM_PATH_RE.search(str(page.get('manifest') or ''))
        if m2:
            return m2.group(1)
    return ''


def _page_policy(exclusions, project_volume, reported_volume, page, flagged=False):
    blocked = bool(flagged or is_held_out(exclusions, project_volume, page)
                   or is_held_out(exclusions, reported_volume, page))
    # An editor may still review a page whose volume cannot be independently resolved.
    eligible = bool(project_volume and page and not blocked)
    return blocked, eligible


def classify_cached_item(item, exclusions):
    page = item.get('page_id') or item.get('page')
    volume = _infer_volume(item.get('project') or '', {})
    held, eligible = _page_policy(exclusions, volume, item.get('volume'), page, item.get('held_out'))
    return {**item, 'held_out': held, 'corpus_eligible': eligible and item.get('corpus_eligible') is True}


def _index_project(project_data: dict) -> dict:
    """Build read-only lookup maps from a project JSON without mutating it."""
    runs = project_data.get('runs') or []
    latest_run = runs[-1] if runs else None
    run_id = latest_run.get('id') if isinstance(latest_run, dict) else None
    profile_revision = latest_run.get('profile_revision') if isinstance(latest_run, dict) else None
    profiles = project_data.get('profiles') or []
    current_profile_rev = profiles[-1].get('revision') if profiles and isinstance(profiles[-1], dict) else None

    results_by_seg: dict[str, list[dict]] = {}
    if isinstance(latest_run, dict):
        for group in latest_run.get('groups') or []:
            for row in group.get('results') or []:
                sid = row.get('id')
                if sid:
                    results_by_seg.setdefault(sid, []).append(row)

    pages_by_stem: dict[str, list[dict]] = {}
    for page in project_data.get('pages') or []:
        pid = str(page.get('page_id', ''))
        stem = Path(pid).stem
        pages_by_stem.setdefault(stem, []).append(page)

    return {
        'project_id': project_data.get('id') or '',
        'run_id': run_id,
        'profile_revision': profile_revision,
        'current_profile_revision': current_profile_rev,
        'pages_by_stem': pages_by_stem,
        'results_by_seg': results_by_seg,
    }


def _match_project_segment(proj_index: dict, page_key: str, region_id: str, manifest_path: str | None) -> tuple[dict | None, dict | None, dict | None, list[str]]:
    """Return (page, segment, result_row, ambiguity_reasons)."""
    reasons: list[str] = []
    if not proj_index['run_id']:
        reasons.append('missing_run')
        return None, None, None, reasons

    stem = Path(str(page_key)).stem
    matching_pages = proj_index['pages_by_stem'].get(stem) or []
    if not matching_pages:
        reasons.append('page_not_found')
        return None, None, None, reasons

    if manifest_path:
        by_manifest = [p for p in matching_pages if str(p.get('manifest') or '') == str(manifest_path)]
        if len(by_manifest) == 1:
            page = by_manifest[0]
        elif len(by_manifest) == 0:
            reasons.append('manifest_mismatch')
            return None, None, None, reasons
        else:
            reasons.append('multiple_manifest_pages')
            return None, None, None, reasons
    else:
        if len(matching_pages) != 1:
            reasons.append('multiple_pages_without_manifest')
            return None, None, None, reasons
        page = matching_pages[0]

    segs = [s for s in (page.get('segments') or []) if str(s.get('region_id') or '') == str(region_id)]
    if len(segs) != 1:
        reasons.append('segment_missing' if not segs else 'multiple_segments_for_region')
        return page, None, None, reasons
    seg = segs[0]
    seg_id = seg.get('id')
    if not seg_id:
        reasons.append('missing_segment_id')
        return page, seg, None, reasons

    rows = proj_index['results_by_seg'].get(seg_id) or []
    if len(rows) != 1:
        reasons.append('result_missing' if not rows else 'multiple_results_for_segment')
        return page, seg, None, reasons
    row = rows[0]

    if not row.get('source_revision'):
        reasons.append('missing_source_revision')
    elif not service.same_source(row, seg):
        reasons.append('source_revision_mismatch')

    return page, seg, row, reasons


def discover_job_candidates(
    job_specs: list[dict],
    projects_by_volume: dict,
    *,
    series: str = 'The Chef',
    edition: str = 'default',
    held_out_pages: dict[str, set[str]] | None = None,
) -> dict:
    """Read-only discovery across one or more Photoshop batch edit jobs.

    Each item in job_specs has:
      {'volume': 31, 'job': 'image_compare', 'job_edit': Path, 'result': Path}
    projects_by_volume maps volume (int or str) -> Path to project JSON.
    """
    held_out = protected_pages(held_out_pages)
    loaded_projects: dict[str, dict] = {}
    project_volumes = {}
    project_paths: dict[str, str] = {}
    for vol_key, p_path in projects_by_volume.items():
        p = Path(p_path)
        project_paths[str(vol_key)] = str(p)
        state = read_json(p)
        project_volumes[str(vol_key)] = _infer_volume(p, state)
        loaded_projects[str(vol_key)] = _index_project(state)

    raw_items: list[dict] = []
    bubble_jobs: dict[tuple[str, str, str], set[str]] = {}
    per_job_stats: dict[str, dict] = {}

    for spec in job_specs:
        vol_str = str(spec['volume'])
        job_name = str(spec['job'])
        job_key = f'vol{vol_str}:{job_name}'
        je_path = Path(spec['job_edit'])
        rs_path = Path(spec['result'])
        job_pages = read_json(je_path)
        result_map = read_json(rs_path) if rs_path.is_file() else {}
        proj_idx = loaded_projects.get(vol_str)

        job_stat = {
            'volume': spec['volume'],
            'job': job_name,
            'pages': len(job_pages),
            'requested': 0,
            'matched': 0,
            'missing_result': 0,
            'project_matches_old': 0,
            'project_matches_after': 0,
            'project_differs_both': 0,
            'deletions': 0,
            'held_out': 0,
            'ambiguous': 0,
        }
        per_job_stats[job_key] = job_stat

        for page_entry in job_pages:
            page_id = str(page_entry.get('page', ''))
            manifest = page_entry.get('manifest')
            source_pdf = page_entry.get('source')
            page_res = result_map.get(page_id) if isinstance(result_map, dict) else None
            res_edits = list((page_res or {}).get('edits') or [])
            res_skipped = list((page_res or {}).get('skipped') or [])
            output_pdf = (page_res or {}).get('output')

            # Track matched result slots so duplicate edits on same page consume 1-to-1.
            used_res_indices: set[int] = set()

            for edit in page_entry.get('edits') or []:
                old_text = str(edit.get('old', ''))
                after_text = str(edit.get('after', ''))
                if old_text == after_text:
                    continue
                region_id = str(edit.get('id', ''))
                reason = str(edit.get('reason', ''))
                job_stat['requested'] += 1

                # Find matching applied result in result.json[page].edits
                matched_res = None
                for r_idx, re_item in enumerate(res_edits):
                    if r_idx in used_res_indices:
                        continue
                    if str(re_item.get('id', '')) == region_id and str(re_item.get('after', '')) == after_text:
                        matched_res = re_item
                        used_res_indices.add(r_idx)
                        break

                conflicts: list[str] = []
                ambiguity_reasons: list[str] = []
                if matched_res is None:
                    conflicts.append('missing_result')
                    job_stat['missing_result'] += 1
                else:
                    job_stat['matched'] += 1
                    bubble_jobs.setdefault((vol_str, page_id, region_id), set()).add(job_key)
                    if after_text == '':
                        conflicts.append('deletion')
                        job_stat['deletions'] += 1

                if proj_idx is None:
                    page_obj, seg_obj, row_obj, ambiguity_reasons = None, None, None, ['project_not_loaded']
                else:
                    page_obj, seg_obj, row_obj, ambiguity_reasons = _match_project_segment(
                        proj_idx, page_id, region_id, manifest
                    )

                if ambiguity_reasons:
                    conflicts.append('ambiguous_metadata')
                    job_stat['ambiguous'] += 1

                project_semantic = row_obj.get('semantic_translation') if row_obj else None
                project_lettering = row_obj.get('lettering_translation') if row_obj else None
                project_status = row_obj.get('status') if row_obj else None
                project_lettering_status = row_obj.get('lettering_status') if row_obj else None

                if matched_res is None:
                    status_bucket = 'missing_result'
                elif row_obj is None:
                    status_bucket = 'ambiguous_metadata'
                elif project_semantic == old_text:
                    status_bucket = 'project_matches_old'
                    job_stat['project_matches_old'] += 1
                elif project_semantic == after_text:
                    status_bucket = 'project_matches_after'
                    job_stat['project_matches_after'] += 1
                else:
                    status_bucket = 'project_differs_both'
                    conflicts.append('project_differs_both')
                    job_stat['project_differs_both'] += 1

                held_out_flag, eligible = _page_policy(held_out, project_volumes.get(vol_str), vol_str, page_id)
                if held_out_flag:
                    conflicts.append('held_out_page')
                    job_stat['held_out'] += 1

                seg_id = seg_obj.get('id') if seg_obj else None
                source_rev = row_obj.get('source_revision') if row_obj else None
                run_id = proj_idx['run_id'] if proj_idx else None
                project_id = proj_idx['project_id'] if proj_idx else ''

                cand_key = {
                    'series': series,
                    'volume': vol_str,
                    'edition': edition,
                    'project_id': project_id,
                    'run_id': run_id,
                    'page': page_id,
                    'region_id': region_id,
                    'segment_id': seg_id,
                    'source_revision': source_rev,
                    'origin_kind': 'edit_job',
                    'origin_id': job_key,
                    'old': old_text,
                    'after': after_text,
                }
                evidence_payload = {
                    'job': job_key,
                    'page': page_id,
                    'region_id': region_id,
                    'manifest': manifest,
                    'source_pdf': source_pdf,
                    'output_pdf': output_pdf,
                    'old': old_text,
                    'after': after_text,
                    'reason': reason,
                    'font': (matched_res or {}).get('font'),
                    'old_size': (matched_res or {}).get('oldSize'),
                    'size': (matched_res or {}).get('size'),
                }

                raw_items.append({
                    'candidate_id': 'cand_' + _stable_hash(cand_key, 20),
                    'evidence_hash': _stable_hash(evidence_payload, 32),
                    'series': series,
                    'volume': spec['volume'],
                    'edition': edition,
                    'origin_kind': 'edit_job',
                    'origin_id': job_key,
                    'project': project_paths.get(vol_str),
                    'project_id': project_id,
                    'run_id': run_id,
                    'profile_revision': proj_idx['profile_revision'] if proj_idx else None,
                    'page': page_id,
                    'page_id': page_obj.get('page_id') if page_obj else f'{page_id}.jpg',
                    'region_id': region_id,
                    'segment_id': seg_id,
                    'source_revision': source_rev,
                    'manifest': manifest,
                    'source_pdf': source_pdf,
                    'output_pdf': output_pdf,
                    'jp': seg_obj.get('jp') if seg_obj else None,
                    'raw_ocr': seg_obj.get('raw_ocr') if seg_obj else None,
                    'project_semantic': project_semantic,
                    'project_lettering': project_lettering,
                    'project_status': project_status,
                    'project_lettering_status': project_lettering_status,
                    'old': old_text,
                    'after': after_text,
                    'reason': reason,
                    'font': (matched_res or {}).get('font'),
                    'old_size': (matched_res or {}).get('oldSize'),
                    'new_size': (matched_res or {}).get('size'),
                    'result_matched': matched_res is not None,
                    'page_skipped_regions': res_skipped,
                    'status_bucket': status_bucket,
                    'held_out': held_out_flag,
                    'corpus_eligible': eligible and bool(seg_id and source_rev),
                    'ambiguity_reasons': ambiguity_reasons,
                    'conflicts': conflicts,
                    'human_approved': False,
                })

    # Second pass: flag multi-job overlap on the same bubble (never auto-pick last edit!).
    multi_job_bubbles = {k for k, jobs in bubble_jobs.items() if len(jobs) > 1}
    candidates: list[dict] = []
    conflicts_queue: list[dict] = []

    for item in raw_items:
        bkey = (str(item['volume']), str(item['page']), str(item['region_id']))
        if item['result_matched'] and bkey in multi_job_bubbles:
            if 'multi_job_same_bubble' not in item['conflicts']:
                item['conflicts'].append('multi_job_same_bubble')
        blocking = [c for c in item['conflicts'] if c in BLOCKING_CONFLICTS]
        item['blocking_conflicts'] = blocking
        item['queue'] = 'conflict' if blocking else 'candidate'
        if item['queue'] == 'conflict':
            conflicts_queue.append(item)
        else:
            candidates.append(item)

    req_bubbles = {(str(i['volume']), str(i['page']), str(i['region_id'])) for i in raw_items}
    matched_bubbles = {(str(i['volume']), str(i['page']), str(i['region_id'])) for i in raw_items if i['result_matched']}
    conflict_counts = Counter(c for i in raw_items for c in i['conflicts'])

    return {
        'schema': 1,
        'series': series,
        'edition': edition,
        'summary': {
            'requested': len(raw_items),
            'matched': sum(1 for i in raw_items if i['result_matched']),
            'missing_result': sum(1 for i in raw_items if not i['result_matched']),
            'unique_bubbles_requested': len(req_bubbles),
            'unique_bubbles_matched': len(matched_bubbles),
            'project_matches_old': sum(1 for i in raw_items if i['status_bucket'] == 'project_matches_old'),
            'project_matches_after': sum(1 for i in raw_items if i['status_bucket'] == 'project_matches_after'),
            'project_differs_both': sum(1 for i in raw_items if i['status_bucket'] == 'project_differs_both'),
            'deletions': sum(1 for i in raw_items if 'deletion' in i['conflicts']),
            'multi_job_bubbles': len(multi_job_bubbles),
            'held_out_items': sum(1 for i in raw_items if i['held_out']),
            'candidate_queue': len(candidates),
            'conflict_queue': len(conflicts_queue),
            'conflict_breakdown': dict(sorted(conflict_counts.items())),
        },
        'per_job': per_job_stats,
        'candidates': candidates,
        'conflicts': conflicts_queue,
        'items': raw_items,
    }


def discover_sidecar_candidates(
    project_path: str | Path,
    sidecar_paths: list[str | Path],
    *,
    series: str = '',
    volume: str | int = '',
    edition: str = 'default',
    held_out_pages: dict[str, set[str]] | None = None,
) -> dict:
    """Read-only discovery from .lettering.json sidecars paired against a project JSON."""
    p_path = Path(project_path)
    state = read_json(p_path)
    project_volume = _infer_volume(p_path, state)
    proj_idx = _index_project(state)
    held_out = protected_pages(held_out_pages)
    items: list[dict] = []
    candidates: list[dict] = []
    conflicts_queue: list[dict] = []

    for sc in sidecar_paths:
        sc_path = Path(sc)
        if not sc_path.is_file():
            continue
        data = read_json(sc_path)
        if not isinstance(data, dict) or data.get('schema') != 1 or not isinstance(data.get('regions'), dict):
            items.append({
                'candidate_id': 'cand_' + _stable_hash({'sidecar': str(sc_path), 'err': 'invalid_schema'}, 20),
                'origin_kind': 'sidecar',
                'origin_id': sc_path.name,
                'queue': 'conflict',
                'conflicts': ['ambiguous_metadata'],
                'ambiguity_reasons': ['invalid_sidecar_schema'],
                'human_approved': False,
            })
            conflicts_queue.append(items[-1])
            continue

        # Sidecar name is e.g. 005.pdf.lettering.json -> page stem '005'
        base_name = sc_path.name
        if base_name.endswith('.lettering.json'):
            base_name = base_name[:-len('.lettering.json')]
        page_stem = Path(base_name).stem

        for raw_key, reg_info in sorted(data['regions'].items()):
            region_id = raw_key[1:] if raw_key.startswith('$') else raw_key
            if not isinstance(reg_info, dict):
                continue
            after_text = str(reg_info.get('text') or '')
            page_obj, seg_obj, row_obj, ambiguity = _match_project_segment(proj_idx, page_stem, region_id, None)
            conflicts: list[str] = []
            if ambiguity:
                conflicts.append('ambiguous_metadata')
            if after_text == '':
                conflicts.append('deletion')
            project_semantic = row_obj.get('semantic_translation') if row_obj else None
            if row_obj is not None and project_semantic == after_text:
                status_bucket = 'project_matches_after'
            elif row_obj is not None:
                status_bucket = 'project_matches_old'
            else:
                status_bucket = 'ambiguous_metadata'

            held_out_flag, eligible = _page_policy(held_out, project_volume, volume, page_stem)
            if held_out_flag:
                conflicts.append('held_out_page')

            seg_id = seg_obj.get('id') if seg_obj else None
            source_rev = row_obj.get('source_revision') if row_obj else None
            cand_key = {
                'series': series,
                'volume': str(volume),
                'edition': edition,
                'project_id': proj_idx['project_id'],
                'run_id': proj_idx['run_id'],
                'page': page_stem,
                'region_id': region_id,
                'segment_id': seg_id,
                'source_revision': source_rev,
                'origin_kind': 'sidecar',
                'origin_id': sc_path.name,
                'after': after_text,
            }
            ev_hash = _stable_hash({
                'sidecar': sc_path.name,
                'region_id': region_id,
                'text': after_text,
                'styleId': reg_info.get('styleId'),
                'lineCount': reg_info.get('lineCount'),
            }, 32)
            blocking = [c for c in conflicts if c in BLOCKING_CONFLICTS]
            item = {
                'candidate_id': 'cand_' + _stable_hash(cand_key, 20),
                'evidence_hash': ev_hash,
                'series': series,
                'volume': volume,
                'edition': edition,
                'origin_kind': 'sidecar',
                'origin_id': sc_path.name,
                'project': str(p_path),
                'project_id': proj_idx['project_id'],
                'run_id': proj_idx['run_id'],
                'profile_revision': proj_idx['profile_revision'],
                'page': page_stem,
                'page_id': page_obj.get('page_id') if page_obj else f'{page_stem}.jpg',
                'region_id': region_id,
                'segment_id': seg_id,
                'source_revision': source_rev,
                'jp': seg_obj.get('jp') if seg_obj else None,
                'project_semantic': project_semantic,
                'project_lettering': row_obj.get('lettering_translation') if row_obj else None,
                'project_status': row_obj.get('status') if row_obj else None,
                'project_lettering_status': row_obj.get('lettering_status') if row_obj else None,
                'old': project_semantic,
                'after': after_text,
                'style_id': reg_info.get('styleId'),
                'line_count': reg_info.get('lineCount'),
                'status_bucket': status_bucket,
                'held_out': held_out_flag,
                'corpus_eligible': eligible and bool(seg_id and source_rev),
                'ambiguity_reasons': ambiguity,
                'conflicts': conflicts,
                'blocking_conflicts': blocking,
                'queue': 'conflict' if blocking else 'candidate',
                'human_approved': False,
            }
            items.append(item)
            if item['queue'] == 'conflict':
                conflicts_queue.append(item)
            else:
                candidates.append(item)

    return {
        'schema': 1,
        'series': series,
        'edition': edition,
        'summary': {
            'total': len(items),
            'candidate_queue': len(candidates),
            'conflict_queue': len(conflicts_queue),
            'held_out_items': sum(1 for i in items if i.get('held_out')),
        },
        'candidates': candidates,
        'conflicts': conflicts_queue,
        'items': items,
    }


def select_pilot_batch(discovery_report: dict, *, size: int = 25) -> dict:
    """Select a bounded 20-30 item non-held-out pilot batch for editor workflow validation."""
    size = max(1, min(30, int(size)))
    exclusions = protected_pages()
    def eligible(queue):
        checked = (classify_cached_item(c, exclusions) for c in discovery_report.get(queue, []))
        return [c for c in checked if c['corpus_eligible']]
    eligible_cands = eligible('candidates')
    eligible_confs = eligible('conflicts')

    # Stratify across origins/volumes evenly: ~80% clean candidates, ~20% conflicts to test triage UX.
    conf_target = min(len(eligible_confs), max(3, size // 5))
    cand_target = min(len(eligible_cands), size - conf_target)

    def _round_robin(pool: list[dict], limit: int) -> list[dict]:
        by_origin: dict[str, list[dict]] = {}
        for item in pool:
            by_origin.setdefault(str(item.get('origin_id', '')), []).append(item)
        keys = sorted(by_origin)
        picked: list[dict] = []
        idx = 0
        while len(picked) < limit and keys:
            progressed = False
            for k in list(keys):
                if idx < len(by_origin[k]):
                    picked.append(by_origin[k][idx])
                    progressed = True
                    if len(picked) >= limit:
                        break
            if not progressed:
                break
            idx += 1
        return picked

    pilot_cands = _round_robin(eligible_cands, cand_target)
    pilot_confs = _round_robin(eligible_confs, conf_target)
    return {
        'pilot_size': len(pilot_cands) + len(pilot_confs),
        'candidate_count': len(pilot_cands),
        'conflict_count': len(pilot_confs),
        'held_out_excluded': True,
        'candidates': pilot_cands,
        'conflicts': pilot_confs,
    }


def _find_segment_and_row(state: dict, run_id: str, segment_id: str):
    runs = state.get('runs') or []
    run = next((r for r in runs if r.get('id') == run_id), None)
    if not run:
        raise ConflictError(f'Không tìm thấy lượt dịch {run_id}')
    profiles = state.get('profiles') or []
    if not profiles or profiles[-1].get('revision') != run.get('profile_revision'):
        raise ConflictError('Profile đã thay đổi; cần tạo lượt dịch mới')

    current_segs = {}
    seg_page = {}
    for page in state.get('pages') or []:
        for seg in page.get('segments') or []:
            current_segs[seg['id']] = seg
            seg_page[seg['id']] = page

    segment = current_segs.get(segment_id)
    if not segment:
        raise ConflictError(f'Không tìm thấy segment {segment_id}')

    group = next((g for g in (run.get('groups') or []) if any(r.get('id') == segment_id for r in (g.get('results') or []))), None)
    if not group:
        raise ConflictError(f'Không tìm thấy kết quả dịch cho {segment_id}')
    row = next(r for r in group['results'] if r.get('id') == segment_id)
    return run, group, row, segment, seg_page[segment_id], current_segs


def current_semantic_approvals(state):
    """Return only the latest live semantic approval per segment, never layout receipts."""
    live = {s['id']: s for p in state['pages'] for s in p['segments']}
    results = {(run['id'], row['id']): (run, group, row)
               for run in state.get('runs', []) for group in run.get('groups', [])
               for row in group.get('results', [])}
    latest = {}
    for key, item in state.get('feedback_decisions', {}).items():
        if item.get('intent') == 'approve_semantic':
            latest[item['segment_id']] = (key, item)
    approved = {}
    for sid, (key, item) in latest.items():
        seg = live.get(sid)
        match = results.get((item['run_id'], sid))
        if (not match or not seg or seg.get('source_status') != 'verified' or seg.get('exclusion')
                or item.get('decision_id') != key or not item.get('reviewer')
                or item.get('held_out') or item.get('corpus_eligible') is not True
                or item.get('source_revision') != seg['source_revision']
                or item.get('region_id') != seg['region_id'] or item.get('page_id') != seg['page_id']):
            continue
        run, group, row = match
        if (item.get('profile_revision') != run.get('profile_revision')
                or row.get('status') != 'human_approved' or not item.get('text')
                or row.get('semantic_translation') != item['text'] or not service.same_source(row, seg)
                or any(not service.same_source(c, live.get(c['id']), allow_model_exclusion=True)
                       for c in group.get('context', []))):
            continue
        before = next((h.get('text') for h in reversed(row.get('history', []))
                       if h.get('decision_id') == key), None)
        changed = bool(before and item.get('text_overwritten') is True and
                       ''.join(before.split()) != ''.join(item['text'].split()))
        approved[sid] = dict(id=key, text=item['text'], changed=changed, before=before,
                             volume=item.get('volume'))
    return approved


def apply_decision(
    project_path: str | Path,
    decision: dict,
    *,
    use_lock: bool = True,
    cancel=None,
    held_out_pages: dict[str, set[str]] | None = None,
    held_out_path: str | Path | None = None,
) -> dict:
    """Apply a single explicit editor feedback decision atomically inside project JSON.

    Required decision keys:
      candidate_id, run_id, segment_id, region_id, intent, reviewer
      (decision_id optional: derived deterministically via make_decision_id if omitted)
    For approve_semantic / approve_lettering, backend also requires verified non-empty
    source_revision (expected_source_revision), region_id, manifest, and non-empty text,
    and authoritatively computes held_out / corpus_eligible server-side.
    """
    intent = decision.get('intent')
    if intent not in VALID_INTENTS:
        raise ValueError(f'Ý định duyệt không hợp lệ: {intent}')
    candidate_id = str(decision.get('candidate_id') or '').strip()
    run_id = str(decision.get('run_id') or '').strip()
    segment_id = str(decision.get('segment_id') or '').strip()
    region_id = str(decision.get('region_id') or '').strip()
    reviewer = str(decision.get('reviewer') or '').strip()
    if not all((candidate_id, run_id, segment_id, region_id, reviewer)):
        raise ConflictError('Thiếu metadata bắt buộc (candidate_id, run_id, segment_id, region_id, reviewer)')

    expected_layer_region = decision.get('expected_layer_region')
    if expected_layer_region is not None and str(expected_layer_region) != region_id:
        raise ConflictError(f'Lệch vùng layer: layer={expected_layer_region} khác region={region_id}')

    text = decision.get('text')
    if intent in ('approve_semantic', 'approve_lettering'):
        if text is None or not str(text).strip():
            raise ConflictError('Không thể duyệt câu rỗng hoặc thao tác xóa vào bản dịch/lettering')
        text = str(text)
        expected_src_rev = str(decision.get('expected_source_revision') or '').strip()
        if not expected_src_rev:
            raise ConflictError('Thiếu expected_source_revision: không cấp human_approved khi chưa xác minh revision nguồn')
        client_conflicts = set(decision.get('conflicts') or ())
        blocked_client = sorted(client_conflicts & NON_APPROVABLE_CONFLICTS)
        if blocked_client:
            raise ConflictError(f'Không thể duyệt ứng viên có xung đột mơ hồ/không hợp lệ: {", ".join(blocked_client)}')
    else:
        expected_src_rev = str(decision.get('expected_source_revision') or '').strip()

    decision_id = str(decision.get('decision_id') or '').strip()
    if not decision_id:
        decision_id = make_decision_id(candidate_id, intent, reviewer, expected_src_rev, text)

    effective_held_out = protected_pages(held_out_pages, held_out_path)

    def _execute() -> dict:
        state = service.load(project_path)
        decisions_log = state.setdefault('feedback_decisions', {})
        vol_str = _infer_volume(project_path, state)
        existing = decisions_log.get(decision_id)
        if existing is not None:
            if (
                existing.get('candidate_id') == candidate_id
                and existing.get('intent') == intent
                and existing.get('segment_id') == segment_id
                and existing.get('text') == text
            ):
                blocked, eligible = _page_policy(effective_held_out, vol_str, existing.get('volume'),
                                                 existing.get('page_id'), existing.get('held_out'))
                return {
                    'applied': False,
                    'idempotent': True,
                    'decision_id': decision_id,
                    'intent': intent,
                    'held_out': blocked,
                    'corpus_eligible': eligible and existing.get('corpus_eligible') is True,
                    'status': 'already_committed',
                }
            raise ConflictError(f'Decision ID {decision_id} đã tồn tại với nội dung khác')

        run, group, row, segment, page_obj, current_segs = _find_segment_and_row(state, run_id, segment_id)
        is_held_out, corpus_eligible = _page_policy(effective_held_out, vol_str, decision.get('volume'),
                                                   page_obj.get('page_id'), decision.get('held_out'))
        # Guard against legacy projects missing verified region/manifest/source_revision metadata.
        if not str(segment.get('region_id') or '').strip() or str(segment.get('region_id') or '') != region_id:
            raise ConflictError(
                f'Nhầm vùng/layer: segment {segment_id} thuộc {segment.get("region_id")}, không phải {region_id}'
            )
        if not str(page_obj.get('manifest') or '').strip():
            raise ConflictError('Project thiếu đường dẫn manifest nguồn; không thể xác minh ứng viên legacy')
        if decision.get('expected_manifest') and str(page_obj.get('manifest')) != str(decision['expected_manifest']):
            raise ConflictError('Đường dẫn manifest nguồn không khớp giữa ứng viên và project')
        if decision.get('expected_profile_revision') is not None and run.get('profile_revision') != decision['expected_profile_revision']:
            raise ConflictError('Profile revision không khớp với bản editor đang xem')

        row_src_rev = str(row.get('source_revision') or '').strip()
        seg_src_rev = str(segment.get('source_revision') or '').strip()
        if not row_src_rev or not seg_src_rev:
            raise ConflictError('Thiếu source_revision trên segment/kết quả legacy; không thể cấp phê duyệt')

        # Verify source revision + group context revision (exact H0 / service.accept contract).
        if not service.same_source(row, segment):
            raise ConflictError('Bản dịch không khớp revision nguồn')
        if expected_src_rev and row_src_rev != expected_src_rev:
            raise ConflictError('Source revision đã thay đổi so với lúc editor xem')
        if any(not service.same_source(c, current_segs.get(c['id']), allow_model_exclusion=True) for c in (group.get('context') or [])):
            raise ConflictError('Ngữ cảnh nguồn đã thay đổi; cần dịch lại nhóm')

        # Optimistic concurrency guards (catch two editors modifying the same bubble concurrently).
        if 'expected_semantic' in decision and decision['expected_semantic'] is not None:
            if row.get('semantic_translation') != decision['expected_semantic']:
                raise ConflictError('Xung đột đồng thời: bản dịch nghĩa trong project đã thay đổi trước khi ghi')
        if 'expected_status' in decision and decision['expected_status'] is not None:
            if row.get('status') != decision['expected_status']:
                raise ConflictError('Xung đột đồng thời: trạng thái duyệt trong project đã thay đổi trước khi ghi')
        if 'expected_lettering' in decision and decision['expected_lettering'] is not None:
            if (row.get('lettering_translation') or '') != decision['expected_lettering']:
                raise ConflictError('Xung đột đồng thời: bản lettering trong project đã thay đổi trước khi ghi')
        if 'expected_lettering_status' in decision and decision['expected_lettering_status'] is not None:
            if (row.get('lettering_status') or '') != decision['expected_lettering_status']:
                raise ConflictError('Xung đột đồng thời: trạng thái lettering đã thay đổi trước khi ghi')

        now_ts = _now()
        text_overwritten = False

        if intent == 'approve_semantic':
            score = decision.get('quality_score')
            if score is not None and (type(score) is not int or not 1 <= score <= 5):
                raise ValueError('Điểm chất lượng cần từ 1 đến 5')
            flags = [flag for flag in (row.get('flags') or []) if flag != 'no_dialogue']
            validate_response(
                json.dumps({'translations': [{'id': row['id'], 'vi': text, 'flags': flags}]}),
                [{'id': row['id'], 'jp': segment['jp']}],
            )
            prev_text = row.get('semantic_translation')
            prev_status = row.get('status')
            if prev_text != text:
                row.setdefault('history', []).append({
                    'text': prev_text,
                    'status': prev_status,
                    'at': now_ts,
                    'decision_id': decision_id,
                })
                row['semantic_translation'] = text
                text_overwritten = True
            elif prev_status != 'human_approved':
                row.setdefault('history', []).append({
                    'text': prev_text,
                    'status': prev_status,
                    'at': now_ts,
                    'decision_id': decision_id,
                })
            row['flags'] = flags
            row['status'] = 'human_approved'
            row['approved_at'] = now_ts
            row.pop('lettering_translation', None)
            row.pop('lettering_status', None)
            row['qa_warnings'] = [w for w in row.get('qa_warnings', []) if w != 'lettering_needs_review']
            if score is not None:
                row['manual_quality_score'] = score

        elif intent == 'approve_lettering':
            validate_response(
                json.dumps({'translations': [{'id': segment_id, 'vi': text, 'flags': []}]}),
                [{'id': segment_id, 'jp': segment['jp']}],
            )
            text_overwritten = (row.get('lettering_translation') != text)
            row['lettering_translation'] = text
            row['lettering_status'] = 'human_approved'
            row['lettering_approved_at'] = now_ts
            row['qa_warnings'] = [w for w in row.get('qa_warnings', []) if w != 'lettering_needs_review']

        # intent == 'record_only' intentionally makes zero edits to row/status/history.
        decisions_log[decision_id] = {
            'decision_id': decision_id,
            'candidate_id': candidate_id,
            'run_id': run_id,
            'segment_id': segment_id,
            'region_id': region_id,
            'page_id': page_obj.get('page_id'),
            'volume': vol_str or None,
            'intent': intent,
            'reviewer': reviewer,
            'decided_at': now_ts,
            'evidence_hash': decision.get('evidence_hash'),
            'source_revision': row_src_rev,
            'profile_revision': run.get('profile_revision'),
            'held_out': is_held_out,
            'corpus_eligible': corpus_eligible,
            'text': text,
            'text_overwritten': text_overwritten,
            'note': decision.get('note'),
        }
        service.save(project_path, state)
        if not is_held_out:
            try:
                from . import engine_learning
                learn_region = None
                mpath_str = page_obj.get('manifest')
                if isinstance(mpath_str, str) and mpath_str.strip() and Path(mpath_str).is_file():
                    mdata = read_json(mpath_str)
                    learn_region = next(
                        (r for r in (mdata.get('regions') or ()) if isinstance(r, dict) and r.get('id') == region_id),
                        None,
                    )
                if learn_region is None:
                    learn_region = {
                        'id': region_id,
                        'box': segment.get('box') or [0, 0, 100, 100],
                        'source': segment.get('jp') or '',
                    }
                fb_outcome = 'rescue' if intent == 'approve_lettering' else 'ok'
                engine_learning.learn_from_page_regions(
                    [learn_region],
                    feedback_events=[{'region_id': region_id, 'outcome': fb_outcome}],
                )
            except Exception:
                pass
        return {
            'applied': True,
            'idempotent': False,
            'decision_id': decision_id,
            'intent': intent,
            'text_overwritten': text_overwritten,
            'held_out': is_held_out,
            'corpus_eligible': corpus_eligible,
            'status': 'committed',
        }

    if use_lock:
        with project_lock(project_path, cancel):
            return _execute()
    return _execute()


def apply_decision_with_receipt(
    project_path: str | Path,
    decision: dict,
    receipt_path: str | Path,
    *,
    use_lock: bool = True,
    cancel=None,
    held_out_pages: dict[str, set[str]] | None = None,
    held_out_path: str | Path | None = None,
    simulate_crash_after_project_save: bool = False,
) -> dict:
    """Write a pending receipt, commit decision in project JSON, then finalize receipt.

    If a crash occurs between project save and receipt finalization, reconcile_receipts()
    or retrying with the same decision_id recovers cleanly with zero duplicate history.
    """
    protected_pages(held_out_pages, held_out_path)  # Validate before publishing pending intent.
    r_path = Path(receipt_path)
    r_path.parent.mkdir(parents=True, exist_ok=True)
    dec_id = str(decision.get('decision_id') or '').strip()
    if not dec_id:
        dec_id = make_decision_id(
            decision.get('candidate_id', ''),
            decision.get('intent', ''),
            decision.get('reviewer', ''),
            decision.get('expected_source_revision', ''),
            decision.get('text'),
        )
        decision = {**decision, 'decision_id': dec_id}
    receipt = {
        'schema': 1,
        'status': 'pending',
        'decision_id': dec_id,
        'candidate_id': decision.get('candidate_id'),
        'project': str(project_path),
        'run_id': decision.get('run_id'),
        'segment_id': decision.get('segment_id'),
        'region_id': decision.get('region_id'),
        'intent': decision.get('intent'),
        'evidence_hash': decision.get('evidence_hash'),
        'created_at': _now(),
    }
    write_json(r_path, receipt)

    result = apply_decision(
        project_path,
        decision,
        use_lock=use_lock,
        cancel=cancel,
        held_out_pages=held_out_pages,
        held_out_path=held_out_path,
    )
    if simulate_crash_after_project_save:
        raise RuntimeError('Simulated crash after project save before receipt commit')

    receipt['status'] = 'committed'
    receipt['committed_at'] = _now()
    receipt['idempotent'] = bool(result.get('idempotent'))
    receipt['held_out'] = bool(result.get('held_out', False))
    receipt['corpus_eligible'] = result.get('corpus_eligible') is True
    write_json(r_path, receipt)
    return {**result, 'receipt': str(r_path)}


def reconcile_receipts(project_path: str | Path, receipt_paths: list[str | Path]) -> dict:
    """Reconcile pending external receipts against committed decision IDs in project JSON."""
    state = service.load(project_path)
    exclusions = protected_pages()
    project_volume = _infer_volume(project_path, state)
    committed_map = state.get('feedback_decisions') or {}
    reconciled = []
    still_pending = []
    mismatched = []

    for rp in receipt_paths:
        p = Path(rp)
        if not p.is_file():
            continue
        rec = read_json(p)
        if rec.get('status') == 'committed':
            continue
        did = rec.get('decision_id')
        saved = committed_map.get(did)
        if saved is None:
            still_pending.append({'receipt': str(p), 'decision_id': did, 'action': 'retry_safe'})
            continue
        if saved.get('candidate_id') != rec.get('candidate_id') or saved.get('evidence_hash') != rec.get('evidence_hash'):
            mismatched.append({'receipt': str(p), 'decision_id': did, 'reason': 'evidence_mismatch'})
            continue
        blocked, eligible = _page_policy(exclusions, project_volume, saved.get('volume'),
                                         saved.get('page_id'), saved.get('held_out'))
        rec.update(held_out=blocked, corpus_eligible=eligible and saved.get('corpus_eligible') is True)
        rec['status'] = 'committed'
        rec['reconciled_at'] = _now()
        write_json(p, rec)
        reconciled.append({'receipt': str(p), 'decision_id': did})

    return {
        'reconciled': reconciled,
        'still_pending': still_pending,
        'mismatched': mismatched,
    }
