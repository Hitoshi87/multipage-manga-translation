"""Long-run translation driver: retries, backoff, parking, resume and a time budget.

A volume is hundreds of provider calls. Transient failures (gateway errors, rate
limits, malformed JSON from the model) are retried with backoff; a group that
keeps failing is parked in the report and the run continues with the next group.
Systemic failures (missing key, authentication) stop the run at once.

Each call is idempotent and checkpointed by service.run_group, so the driver can
be interrupted and called again, including in short slices (budget_seconds) for
callers such as the Photoshop bridge that wait a limited time per request.
"""
import time

from . import service
from .providers import is_payment_required

PERMANENT = ('Chưa có API key', 'API HTTP 4', 'Nguồn đã thay đổi', 'Nguồn hoặc profile', 'Profile đã thay đổi',
             'Đã hủy', 'Lượt cũ chưa lưu prompt', 'Payload vision vượt giới hạn', 'Payload dịch vượt giới hạn',
             'Không tìm thấy', 'Thiếu Series Memory', 'Series Memory không khả dụng',
             'finish_reason=length', 'vượt giới hạn max_tokens', 'API trả kết quả bị cắt')
SYSTEMIC = ('Chưa có API key', 'API HTTP 401', 'API HTTP 403', 'Đã hủy',
            'API trả sai model', 'Local model response does not identify',
            'API upstream temporarily unavailable', 'Upstream temporarily unavailable, please retry.')


def classify_error(message, metadata=None):
    """Return 'systemic', 'permanent' or 'transient' for an error message (and optional attempt metadata)."""
    text = str(message)
    if is_payment_required(text) or any(marker in text for marker in SYSTEMIC):
        return 'systemic'
    if isinstance(metadata, dict) and metadata.get('finish_reason') == 'length':
        return 'permanent'
    if any(marker in text for marker in PERMANENT) and 'API HTTP 429' not in text and 'API HTTP 408' not in text:
        return 'permanent'
    return 'transient'


def _classify_attempt(attempt):
    return classify_error(
        str(attempt.get('error', '')) + ' ' + str(attempt.get('response_excerpt', '')),
        metadata=attempt,
    )


def _failed_attempts(group):
    # A rejected credential is a global condition, not evidence that this
    # particular translation group has exhausted its retry budget. Keep the
    # audit history but allow the same group to run after credentials change.
    return sum(1 for a in group.get('attempts', []) if a.get('status') == 'failed'
               and _classify_attempt(a) != 'systemic')


def _has_permanent_failure(group):
    return any(a.get('status') == 'failed' and _classify_attempt(a) == 'permanent'
               for a in group.get('attempts', []))


def _is_parked(group, max_attempts):
    return group.get('status') != 'completed' and (
        _failed_attempts(group) >= max_attempts or _has_permanent_failure(group)
    )


def _recorded_failures(group):
    return sum(1 for field in ('attempts', 'prior_attempts')
               for a in group.get(field, []) if a.get('status') == 'failed')


def run_group_with_retry(path, run_id, group_id, *, max_attempts=3, deadline=None, cancel=None,
                         sleep=time.sleep, now=time.monotonic, max_slice_attempts=None,
                         fail_on_memory_unavailable=False):
    """Run one group, retrying transient failures. Never raises for provider errors."""
    state = service.load(path)
    run = next(r for r in state['runs'] if r['id'] == run_id)
    group = next(g for g in run['groups'] if g['id'] == group_id)
    if _has_permanent_failure(group):
        return {'group_id': group_id, 'status': 'failed', 'attempts': 0, 'error': _last_error(group), 'kind': 'permanent'}
    already = _failed_attempts(group)
    tries = 0
    last = ''
    kind = 'transient'
    while already + tries < max_attempts:
        if deadline is not None and now() >= deadline:
            return {'group_id': group_id, 'status': 'pending', 'attempts': tries, 'error': last, 'kind': kind}
        tries += 1
        before_attempts=_recorded_failures(next(g for r in service.load(path)['runs'] if r['id']==run_id for g in r['groups'] if g['id']==group_id))
        try:
            if fail_on_memory_unavailable:
                service.run_group(path, run_id, group_id, cancel, fail_on_memory_unavailable=True)
            else:
                service.run_group(path, run_id, group_id, cancel)
            return {'group_id': group_id, 'status': 'completed', 'attempts': tries, 'error': '', 'kind': ''}
        except Exception as exc:  # provider, schema and source errors all arrive as exceptions
            last = str(exc)
            # Validation can fail before run_group enters its own try/except.
            # Record that failure too, so a resumable slice cannot loop forever.
            latest=service.load(path)
            current=next(g for r in latest['runs'] if r['id']==run_id for g in r['groups'] if g['id']==group_id)
            if current['status']!='completed' and _recorded_failures(current)==before_attempts:
                entry = {'at': service.now(), 'status': 'failed', 'error': last[:300]}
                exc_meta = getattr(exc, 'metadata', None)
                if isinstance(exc_meta, dict) and exc_meta.get('finish_reason'):
                    entry['finish_reason'] = exc_meta['finish_reason']
                current['status']='failed';current.setdefault('attempts',[]).append(entry)
                service.save(path,latest)
            kind = classify_error(last, getattr(exc, 'metadata', None))
            if kind != 'transient':
                break
            if max_slice_attempts is not None and tries >= max_slice_attempts and already + tries < max_attempts:
                return {'group_id': group_id, 'status': 'pending', 'attempts': tries, 'error': last, 'kind': kind}
            if already + tries < max_attempts:
                delay = min(2 ** tries, 8)
                if deadline is not None:
                    delay = min(delay, max(0, deadline - now()))
                if delay:
                    sleep(delay)
    return {'group_id': group_id, 'status': 'failed', 'attempts': tries, 'error': last, 'kind': kind}


def autopilot(path, run_id=None, *, max_attempts=3, budget_seconds=None, max_consecutive=5, auto_exclude=True,
              cancel=None, progress=None, sleep=time.sleep, now=time.monotonic, max_page_ordinal=None,
              max_groups=None, max_slice_attempts=None, retry_parked=False, ordered=False, before_last_group=None,
              fail_on_memory_unavailable=False, force_new_run=False):
    """Translate every pending group of the latest (or given) run.

    Returns a report where `done` (`queue_done`) is True when nothing is left
    to attempt (all groups completed or parked after `max_attempts` transient
    failures or immediately on a permanent failure such as `finish_reason=length`
    or HTTP 4xx), while `all_completed` is True only when every group succeeded
    with zero pending, parked or aborted groups. `retry_parked` only unparks
    transiently parked groups. `status` distinguishes `'completed'`,
    `'completed_with_failures'`, `'incomplete'` and `'aborted'`. The time budget
    is checked between calls and cannot interrupt a provider call already in flight.
    """
    started = now()
    if max_groups is not None and (type(max_groups) is not int or max_groups < 1):
        raise ValueError('Giới hạn nhóm không hợp lệ')
    if max_slice_attempts is not None and (type(max_slice_attempts) is not int or max_slice_attempts < 1):
        raise ValueError('Giới hạn lượt thử không hợp lệ')
    deadline = started + budget_seconds if budget_seconds else None
    excluded = None
    if run_id is None:
        if auto_exclude:
            from .triage import auto_exclude as triage_exclude
            excluded = triage_exclude(path, max_page_ordinal=max_page_ordinal)
        if force_new_run:
            run = (service.prepare_stream(path, max_page_ordinal, force_new=True)
                   if max_page_ordinal is not None else service.prepare(path))['data']
        else:
            run = (service.prepare_stream(path, max_page_ordinal)
                   if max_page_ordinal is not None else service.resume_or_prepare(path))['data']
        run_id = run['id']
    state = service.load(path)
    run = next((r for r in state['runs'] if r['id'] == run_id), None)
    if not run:
        raise ValueError('Không tìm thấy run')
    if run.get('streaming') and state['profiles'][-1]['revision'] != run['profile_revision']:
        if service.refresh_stream_profile(run, service.effective_profile(state, run)):
            service.save(path, state)
    if retry_parked:
        unparked = False
        for group in run['groups']:
            if (group['status'] != 'completed' and _failed_attempts(group) >= max_attempts
                    and not _has_permanent_failure(group) and classify_error(_last_error(group)) == 'transient'):
                group.setdefault('prior_attempts', []).extend(group.get('attempts', []))
                group['attempts'] = []
                group['status'] = 'pending'
                unparked = True
        if unparked:
            service.save(path, state)
    failed, consecutive, aborted, reason = [], 0, False, ''
    visited=0
    groups = run['groups']
    if ordered:
        from .grouping import reading_order
        _, positions = reading_order(state)
        groups = sorted(groups, key=lambda group: min(positions.get(t['id'], len(positions)) for t in group['targets']))
    for index, group in enumerate(groups, 1):
        if group['status'] == 'completed':
            continue
        if _is_parked(group, max_attempts):
            failed.append({'group_id': group['id'], 'error': _last_error(group), 'attempts': _failed_attempts(group), 'parked': True})
            if ordered:
                aborted, reason = True, 'Nhóm trước chưa hoàn tất: '+_last_error(group)
                break
            continue
        if deadline is not None and now() >= deadline:
            break
        if max_groups is not None and visited >= max_groups:
            break
        if cancel and _exists(cancel):
            aborted, reason = True, 'Đã hủy'
            break
        if before_last_group:
            before_last_group()
        result = run_group_with_retry(path, run_id, group['id'], max_attempts=max_attempts, deadline=deadline,
                                      cancel=cancel, sleep=sleep, now=now, max_slice_attempts=max_slice_attempts,
                                      fail_on_memory_unavailable=fail_on_memory_unavailable)
        visited+=1
        if progress:
            progress({'index': index, 'total': len(run['groups']), **result})
        if result['status'] == 'completed':
            consecutive = 0
        elif result['status'] == 'pending' and ordered:
            break
        elif result['status'] == 'failed':
            consecutive += 1
            failed.append({'group_id': group['id'], 'error': result['error'], 'attempts': result['attempts'],
                           'parked': _is_parked_now(path, run_id, group['id'], max_attempts)})
            if result['kind'] == 'systemic':
                aborted, reason = True, result['error']
                break
            if ordered:
                aborted, reason = True, 'Nhóm trước chưa hoàn tất: '+result['error']
                break
            if consecutive >= max_consecutive:
                aborted, reason = True, 'Quá nhiều nhóm thất bại liên tiếp; kiểm tra kết nối hoặc API'
                break
    state = service.load(path)
    run = next(r for r in state['runs'] if r['id'] == run_id)
    pending = [g['id'] for g in run['groups'] if g['status'] != 'completed' and not _is_parked(g, max_attempts)]
    completed = sum(1 for g in run['groups'] if g['status'] == 'completed')
    parked = [{'group_id': g['id'], 'error': _last_error(g), 'attempts': _failed_attempts(g),
               'permanent': _has_permanent_failure(g)}
              for g in run['groups'] if _is_parked(g, max_attempts)]
    memory_fallback_groups = []
    for g in run['groups']:
        if g['status'] != 'completed':
            continue
        ok_attempts = [a for a in g.get('attempts', []) if a.get('status') == 'completed']
        sm = (ok_attempts[-1].get('series_memory') or {}) if ok_attempts else {}
        if sm.get('status') == 'fallback':
            memory_fallback_groups.append({'group_id': g['id'], 'error': sm.get('error', 'unknown')})
    queue_done = not pending and not aborted
    total = len(run['groups'])
    all_completed = queue_done and not parked and completed == total
    if aborted:
        run_status = 'aborted'
    elif all_completed:
        run_status = 'completed'
    elif queue_done and parked:
        run_status = 'completed_with_failures'
    else:
        run_status = 'incomplete'
    report = {'run_id': run_id, 'total': total, 'completed': completed, 'pending': len(pending),
              'parked': parked, 'failed': failed, 'aborted': aborted, 'abort_reason': reason,
              'done': queue_done, 'queue_done': queue_done, 'all_completed': all_completed,
              'status': run_status, 'auto_excluded': excluded,
              'memory_fallback_count': len(memory_fallback_groups),
              'memory_fallback_groups': memory_fallback_groups,
              'seconds': round(now() - started, 1)}
    if memory_fallback_groups:
        report['warnings'] = [
            f'Series Memory không khả dụng ở {len(memory_fallback_groups)} nhóm (đã fallback không dùng memory).'
        ]
    return report


def _measured_stats(run):
    latencies, tokens_in, tokens_out = [], [], []
    if not run:
        return None, None, None
    for g in run['groups']:
        if g['status'] != 'completed':
            continue
        ok = [a for a in g.get('attempts', []) if a.get('status') == 'completed']
        if not ok:
            continue
        a = ok[-1]
        if a.get('latency_ms'):
            latencies.append(a['latency_ms'] / 1000)
        usage = a.get('usage') or {}
        if usage.get('prompt_tokens') is not None:
            tokens_in.append(usage['prompt_tokens'])
        if usage.get('completion_tokens') is not None:
            tokens_out.append(usage['completion_tokens'])
    avg = lambda values: sum(values) / len(values) if values else None
    return avg(latencies), avg(tokens_in), avg(tokens_out)


def estimate(path, run_id=None, *, preset=None, profile_override=None):
    """Work left, time and (if prices are configured) cost, strictly read-only.

    When `preset` or `profile_override` is supplied, builds a temporary group plan
    in memory without writing to the project file or creating a new profile revision.
    """
    state = service.load(path)
    run = next((r for r in state['runs'] if r['id'] == run_id), None) if run_id else (state['runs'][-1] if state['runs'] else None)
    if preset is not None or profile_override is not None:
        from ..ui_capabilities import PROFILE_PRESET_KEYS, apply_preset_to_profile
        from .grouping import build_groups
        if not state.get('pages'):
            raise ValueError('Chưa index trang nào để ước tính')
        base = dict(state['profiles'][-1]['values']) if state.get('profiles') else {
            'series_name': '', 'general_prompt': '', 'style_prompt': 'Tự nhiên, sát nghĩa.',
            'localization_policy': 'Việt hóa kính ngữ theo ngữ cảnh.', 'glossary': '',
            'group_size': 20, 'context_segments': 6, 'max_input_chars': 24000,
            'vision_mode': 'off', 'dialogue_review': False, 'strip_honorifics': True,
        }
        if preset is not None:
            sim_profile = apply_preset_to_profile(preset, profile_override, base_profile=base)
        else:
            sim_profile = {**base, **dict(profile_override)}
        sim_profile = service.chef_profile(sim_profile)
        system = service.compose(sim_profile)
        segments = [s for p in state['pages'] for s in p['segments']]
        ready = [s for s in segments if s.get('jp') and s.get('source_status') != 'excluded']
        pages_by_id = {p['page_id']: p for p in state['pages']}
        sim_groups = build_groups(
            ready, version=service.segment_version, system=system,
            group_size=int(sim_profile.get('group_size', 20)),
            context_segments=int(sim_profile.get('context_segments', 2)),
            max_input_chars=int(sim_profile.get('max_input_chars', 24000)),
            max_pages=4, pages_by_id=pages_by_id,
        )
        sec, t_in, t_out = _measured_stats(run)
        measured_profile = (next((p['values'] for p in state['profiles'] if p['revision'] == run['profile_revision']), {})
                            if run else {})
        p_in = sim_profile.get('input_price_per_million', measured_profile.get('input_price_per_million'))
        p_out = sim_profile.get('output_price_per_million', measured_profile.get('output_price_per_million'))
        projected_groups = len(sim_groups)
        cost = None
        if t_in is not None and t_out is not None and p_in is not None and p_out is not None:
            cost = projected_groups * (t_in * p_in + t_out * p_out) / 1_000_000
        warnings = []
        if run and (sec is not None or t_in is not None):
            changed = [k for k in ('group_size', 'vision_mode', 'dialogue_review')
                       if measured_profile.get(k) != sim_profile.get(k)]
            if changed:
                warnings.append(
                    'Số đo thời gian/token lấy từ run cũ khác cấu hình ('
                    + ', '.join(f"{k}: {measured_profile.get(k)} → {sim_profile.get(k)}" for k in changed)
                    + '); chi phí và ETA chỉ mang tính tham khảo.'
                )
        pending_old = [g for g in run['groups'] if g['status'] != 'completed'] if run else []
        return {
            'run_id': run['id'] if run else None,
            'preset': preset,
            'saved': False,
            'groups': projected_groups,
            'completed': 0,
            'pending': projected_groups,
            'pending_input_chars': sum(g.get('input_chars', 0) for g in sim_groups),
            'avg_seconds_per_group': round(sec, 1) if sec is not None else None,
            'eta_seconds': round(sec * projected_groups) if sec is not None else None,
            'avg_prompt_tokens': round(t_in) if t_in is not None else None,
            'avg_completion_tokens': round(t_out) if t_out is not None else None,
            'estimated_cost': round(cost, 6) if cost is not None else None,
            'projected_profile': {k: sim_profile[k] for k in sorted(PROFILE_PRESET_KEYS) if k in sim_profile},
            'current_run': ({
                'run_id': run['id'], 'groups': len(run['groups']),
                'completed': len(run['groups']) - len(pending_old), 'pending': len(pending_old),
            } if run else None),
            'basis': ('projected in-memory from temporary profile using measured run averages (not saved)'
                      if (sec is not None or t_in is not None)
                      else 'projected in-memory from temporary profile; no completed group yet (not saved)'),
            'warnings': warnings,
        }
    if not run:
        raise ValueError('Chưa có run; tạo lượt dịch trước')
    profile = next(p for p in state['profiles'] if p['revision'] == run['profile_revision'])['values']
    pending = [g for g in run['groups'] if g['status'] != 'completed']
    sec, t_in, t_out = _measured_stats(run)
    cost = None
    p_in, p_out = profile.get('input_price_per_million'), profile.get('output_price_per_million')
    if t_in is not None and t_out is not None and p_in is not None and p_out is not None:
        cost = len(pending) * (t_in * p_in + t_out * p_out) / 1_000_000
    return {'run_id': run['id'], 'groups': len(run['groups']), 'completed': len(run['groups']) - len(pending),
            'pending': len(pending), 'pending_input_chars': sum(g.get('input_chars', 0) for g in pending),
            'avg_seconds_per_group': round(sec, 1) if sec is not None else None,
            'eta_seconds': round(sec * len(pending)) if sec is not None else None,
            'avg_prompt_tokens': round(t_in) if t_in is not None else None,
            'avg_completion_tokens': round(t_out) if t_out is not None else None,
            'estimated_cost': round(cost, 6) if cost is not None else None,
            'basis': 'measured from completed groups' if sec is not None else 'no completed group yet'}


def _last_error(group):
    for attempt in reversed(group.get('attempts', [])):
        if attempt.get('status') == 'failed':
            return attempt.get('error', '')
    return ''


def _failed_attempts_now(path, run_id, group_id):
    run = next(r for r in service.load(path)['runs'] if r['id'] == run_id)
    return _failed_attempts(next(g for g in run['groups'] if g['id'] == group_id))


def _is_parked_now(path, run_id, group_id, max_attempts):
    run = next(r for r in service.load(path)['runs'] if r['id'] == run_id)
    return _is_parked(next(g for g in run['groups'] if g['id'] == group_id), max_attempts)


def _exists(path):
    from pathlib import Path
    return Path(path).exists()
