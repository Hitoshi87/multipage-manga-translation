"""Opt-in monotonic performance tracing for MMT P1 instrumentation.

Disabled by default. Never records dialogue text, OCR text, manga images,
API keys, or private user content. Only structural IDs, monotonic durations,
byte sizes, cache counters, and host memory metrics are written.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time

_TRACE_PATH_VAR: ContextVar[str | None] = ContextVar('mmt_perf_trace_path', default=None)
_CONTEXT_VAR: ContextVar[dict] = ContextVar('mmt_perf_trace_context', default={})
_WRITE_LOCK = threading.Lock()
_PROC_START = time.perf_counter()

_ALLOWED_FIELDS = frozenset((
    'ts_mono_ms', 'pid', 'process', 'event', 'stage', 'operation',
    'run_id', 'page_id', 'group_id', 'request_id',
    'elapsed_ms', 'wall_ms', 'wait_ms', 'overlap_ms',
    'bytes', 'request_bytes', 'response_bytes', 'count', 'poll_count',
    'cold_start', 'reload_after_eviction', 'load_index', 'evictions',
    'cache_hit', 'cache_miss', 'cache_currsize', 'cache_stats',
    'rss_kib', 'free_percent', 'swap_used_mb', 'swap_total_mb', 'disk_free_mb',
    'ok', 'retry', 'format', 'error_type', 'error_code', 'evicted', 'stage_name',
))

_SAFE_ID_RE = re.compile(r'^[A-Za-z0-9._:@/\-]{1,128}$')
_SWAP_RE = re.compile(r'total\s*=\s*([0-9.]+)([KMG]?)\s+used\s*=\s*([0-9.]+)([KMG]?)', re.I)


def active_trace_path() -> Path | None:
    explicit = _TRACE_PATH_VAR.get()
    raw = explicit if explicit is not None else os.environ.get('MMT_PERF_TRACE', '')
    raw = str(raw or '').strip()
    if not raw or raw.lower() in ('0', 'false', 'off', 'no'):
        return None
    if raw.lower() in ('1', 'true', 'on', 'yes'):
        return Path(__file__).resolve().parent.parent / 'work' / 'perf_trace.jsonl'
    return Path(raw).expanduser()


def is_enabled() -> bool:
    return active_trace_path() is not None


def mono_ms() -> float:
    return round((time.perf_counter() - _PROC_START) * 1000.0, 3)


@contextmanager
def use_trace_path(path: str | Path | None):
    if path is None:
        yield
        return
    token = _TRACE_PATH_VAR.set(str(path))
    try:
        yield
    finally:
        _TRACE_PATH_VAR.reset(token)


@contextmanager
def trace_context(**fields):
    if not is_enabled():
        yield
        return
    current = dict(_CONTEXT_VAR.get())
    for key in ('run_id', 'page_id', 'group_id', 'request_id', 'operation'):
        if key in fields and fields[key] is not None:
            current[key] = _sanitize_id(fields[key])
    token = _CONTEXT_VAR.set(current)
    try:
        yield
    finally:
        _CONTEXT_VAR.reset(token)


def _sanitize_id(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if len(text) > 128:
        text = text[:128]
    if _SAFE_ID_RE.match(text):
        return text
    return re.sub(r'[^A-Za-z0-9._:@/\-]', '_', text)[:128]


def _to_mb(value: str, unit: str) -> float:
    num = float(value)
    u = unit.upper()
    if u == 'G':
        return round(num * 1024.0, 2)
    if u == 'K':
        return round(num / 1024.0, 2)
    return round(num, 2)


def sample_swap_mb() -> tuple[float | None, float | None]:
    if sys.platform != 'darwin':
        return None, None
    try:
        out = subprocess.check_output(['/usr/sbin/sysctl', '-n', 'vm.swapusage'], text=True, timeout=2)
        m = _SWAP_RE.search(out)
        if not m:
            return None, None
        total = _to_mb(m.group(1), m.group(2))
        used = _to_mb(m.group(3), m.group(4))
        return used, total
    except (OSError, ValueError, subprocess.SubprocessError):
        return None, None


def sample_memory(*, include_system: bool = False) -> dict:
    """Collect process RSS and optionally macOS memory pressure + swap."""
    out: dict = {}
    try:
        from .worker_daemon import current_rss_kib
        rss = current_rss_kib()
        if rss > 0:
            out['rss_kib'] = int(rss)
    except Exception:
        pass
    if include_system and sys.platform == 'darwin':
        try:
            from .photoshop_supervisor import system_free_percent
            free = system_free_percent()
            if free is not None:
                out['free_percent'] = round(float(free), 2)
        except Exception:
            pass
        used, total = sample_swap_mb()
        if used is not None:
            out['swap_used_mb'] = used
        if total is not None:
            out['swap_total_mb'] = total
    return out


def disk_free_mb(path: str | Path) -> float | None:
    try:
        p = Path(path).expanduser()
        target = p if p.exists() else p.parent
        while not target.exists() and target != target.parent:
            target = target.parent
        usage = shutil.disk_usage(target)
        return round(usage.free / (1024.0 * 1024.0), 2)
    except OSError:
        return None


def collect_cache_stats() -> dict:
    """Snapshot cache_info() for already-imported MMT model caches without importing new ones."""
    targets = (
        ('magi', 'manga_ai.magi_layout', 'model'),
        ('baberu', 'manga_ai.baberu_ocr', 'sessions'),
        ('balloon', 'manga_ai.balloon_ai', 'session'),
        ('lama', 'manga_ai.model_preview', 'lama_session'),
        ('ctd', 'manga_ai.comic_text_ai', 'session'),
        ('head', 'manga_ai.head_protection', 'session'),
    )
    stats = {}
    for label, mod_name, attr in targets:
        mod = sys.modules.get(mod_name)
        if mod is None:
            continue
        fn = getattr(mod, attr, None)
        info_fn = getattr(fn, 'cache_info', None)
        if callable(info_fn):
            info = info_fn()
            stats[label] = {
                'hits': int(info.hits),
                'misses': int(info.misses),
                'currsize': int(info.currsize),
            }
    return stats


def _sanitize_value(key: str, value):
    if key == 'error_code':
        from .translation.providers import DEFAULT_KEY_ENV, find_key, redact_diagnostic
        credential, _ = find_key(DEFAULT_KEY_ENV)
        return _sanitize_id(redact_diagnostic(value, credential)) if value is not None else None
    if value is None:
        return None
    if key in ('run_id', 'page_id', 'group_id', 'request_id', 'operation', 'stage', 'event', 'process', 'format', 'error_type', 'error_code', 'stage_name'):
        return _sanitize_id(value)
    if key in ('ok', 'retry', 'cold_start', 'reload_after_eviction', 'cache_hit', 'cache_miss'):
        return bool(value)
    if key in ('pid', 'bytes', 'request_bytes', 'response_bytes', 'count', 'poll_count', 'load_index', 'evictions', 'cache_currsize', 'rss_kib'):
        return int(value)
    if key in ('ts_mono_ms', 'elapsed_ms', 'wall_ms', 'wait_ms', 'overlap_ms', 'free_percent', 'swap_used_mb', 'swap_total_mb', 'disk_free_mb'):
        return round(float(value), 3)
    if key == 'evicted' and isinstance(value, (list, tuple)):
        return [_sanitize_id(v) for v in value[:20] if v]
    if key == 'cache_stats' and isinstance(value, dict):
        clean = {}
        for ck, cv in value.items():
            if isinstance(cv, dict):
                clean[_sanitize_id(ck) or 'cache'] = {
                    'hits': int(cv.get('hits', 0)),
                    'misses': int(cv.get('misses', 0)),
                    'currsize': int(cv.get('currsize', 0)),
                }
        return clean
    return None


def record_event(stage: str, *, event: str = 'span', **fields) -> dict | None:
    path = active_trace_path()
    if path is None:
        return None
    merged = dict(_CONTEXT_VAR.get())
    merged.update(fields)
    payload = {
        'ts_mono_ms': mono_ms(),
        'pid': os.getpid(),
        'process': 'python',
        'event': _sanitize_id(event) or 'span',
        'stage': _sanitize_id(stage) or 'unknown',
    }
    for key, value in merged.items():
        if key not in _ALLOWED_FIELDS or value is None:
            continue
        cleaned = _sanitize_value(key, value)
        if cleaned is not None:
            payload[key] = cleaned
    line = json.dumps(payload, ensure_ascii=True, separators=(',', ':')) + '\n'
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with _WRITE_LOCK:
            with path.open('a', encoding='utf-8') as handle:
                handle.write(line)
    except OSError:
        pass
    return payload


@contextmanager
def trace_span(stage: str, *, sample_mem: bool = False, include_system: bool = False, **fields):
    if not is_enabled():
        yield {}
        return
    started = time.perf_counter()
    extra = dict(fields)
    ok = True
    error_type = None
    try:
        yield extra
    except Exception as exc:
        ok = False
        error_type = type(exc).__name__
        raise
    finally:
        elapsed = (time.perf_counter() - started) * 1000.0
        extra.setdefault('elapsed_ms', elapsed)
        extra.setdefault('wall_ms', elapsed)
        extra['ok'] = ok
        if error_type:
            extra['error_type'] = error_type
        if sample_mem:
            extra.update(sample_memory(include_system=include_system))
        record_event(stage, **extra)


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return round(sorted_vals[0], 3)
    idx = (len(sorted_vals) - 1) * pct
    lo = int(idx)
    hi = min(len(sorted_vals) - 1, lo + 1)
    frac = idx - lo
    return round(sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac, 3)


def summarize_trace(path: str | Path) -> dict:
    """Aggregate a JSONL trace produced by JSX + Python into stage & resource stats."""
    events = []
    trace_file = Path(path)
    if trace_file.is_file():
        for line in trace_file.read_text(encoding='utf-8').splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                continue

    by_stage: dict[str, list[dict]] = {}
    by_request: dict[str, dict] = {}
    peak_rss_kib = 0
    min_free_percent = None
    max_swap_used_mb = None
    magi_cold_starts = 0
    magi_reloads = 0
    magi_hits = 0
    magi_misses = 0

    for ev in events:
        stage = str(ev.get('stage') or 'unknown')
        by_stage.setdefault(stage, []).append(ev)
        if 'rss_kib' in ev:
            peak_rss_kib = max(peak_rss_kib, int(ev['rss_kib']))
        if 'free_percent' in ev:
            fp = float(ev['free_percent'])
            min_free_percent = fp if min_free_percent is None else min(min_free_percent, fp)
        if 'swap_used_mb' in ev:
            sw = float(ev['swap_used_mb'])
            max_swap_used_mb = sw if max_swap_used_mb is None else max(max_swap_used_mb, sw)
        if stage == 'magi_model_load':
            if ev.get('cold_start'):
                magi_cold_starts += 1
            if ev.get('reload_after_eviction'):
                magi_reloads += 1
            if ev.get('cache_hit'):
                magi_hits += 1
            if ev.get('cache_miss'):
                magi_misses += 1
        req_id = ev.get('request_id')
        if req_id:
            entry = by_request.setdefault(req_id, {'operation': ev.get('operation')})
            if ev.get('process') == 'photoshop' and stage == 'rpc_request':
                entry['jsx_wall_ms'] = ev.get('wall_ms')
                entry['jsx_wait_ms'] = ev.get('wait_ms')
                entry['poll_count'] = ev.get('poll_count')
            elif ev.get('process') == 'python' and stage == 'backend_processing':
                entry['python_elapsed_ms'] = ev.get('elapsed_ms')
                entry['python_lock_wait_ms'] = ev.get('wait_ms')

    stages_summary = {}
    for stage, items in sorted(by_stage.items()):
        elapsed = sorted(float(i.get('elapsed_ms', i.get('wall_ms', 0.0))) for i in items if 'elapsed_ms' in i or 'wall_ms' in i)
        wait_total = round(sum(float(i.get('wait_ms', 0.0)) for i in items), 3)
        overlap_total = round(sum(float(i.get('overlap_ms', 0.0)) for i in items), 3)
        stages_summary[stage] = {
            'count': len(items),
            'errors': sum(1 for i in items if i.get('ok') is False),
            'total_ms': round(sum(elapsed), 3),
            'p50_ms': _percentile(elapsed, 0.50),
            'p95_ms': _percentile(elapsed, 0.95),
            'min_ms': round(elapsed[0], 3) if elapsed else 0.0,
            'max_ms': round(elapsed[-1], 3) if elapsed else 0.0,
            'wait_total_ms': wait_total,
            'overlap_total_ms': overlap_total,
        }

    rpc_bridge_overhead = []
    for req in by_request.values():
        if req.get('jsx_wall_ms') is not None and req.get('python_elapsed_ms') is not None:
            rpc_bridge_overhead.append(max(0.0, float(req['jsx_wall_ms']) - float(req['python_elapsed_ms'])))
    rpc_bridge_overhead.sort()

    return {
        'events_count': len(events),
        'stages': stages_summary,
        'magi': {
            'process_cold_starts': magi_cold_starts,
            'reloads_after_eviction': magi_reloads,
            'cache_hits': magi_hits,
            'cache_misses': magi_misses,
        },
        'memory': {
            'peak_rss_kib': peak_rss_kib,
            'min_free_percent': min_free_percent,
            'max_swap_used_mb': max_swap_used_mb,
        },
        'rpc_correlation': {
            'paired_requests': len(rpc_bridge_overhead),
            'bridge_overhead_p50_ms': _percentile(rpc_bridge_overhead, 0.50),
            'bridge_overhead_p95_ms': _percentile(rpc_bridge_overhead, 0.95),
            'bridge_overhead_total_ms': round(sum(rpc_bridge_overhead), 3),
        },
    }
