"""Memory-bounded localhost worker daemon for Photoshop RPC jobs.

Avoids repeated Python + numpy/cv2/onnxruntime cold-start overhead across pages
while enforcing strict stage-exclusive model eviction on <=20 GiB RAM machines.
"""
from __future__ import annotations

import gc
import json
import os
import secrets
import sys
import tempfile
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .daemon_client import claim_job
from .hardware import is_low_memory_machine, performance_thread_count, windows_memory
from .io import read_json, write_json
from . import perf_trace
from .worker_heartbeat import heartbeat

SCAN_CACHES = (
    ('manga_ai.balloon_ai', 'session'),
    ('manga_ai.baberu_ocr', 'sessions'),
    ('manga_ai.magi_layout', 'model'),
)
TRANSLATION_CACHES = (
    ('manga_ai.alignment_assist', 'runtime'),
    ('manga_ai.magi_layout', '_load_roles_model'),
)
CLEAN_CACHES = (
    ('manga_ai.model_preview', '_mask_model'),
)
SHARED_CACHES = (
    ('manga_ai.comic_text_ai', 'session'),
    ('manga_ai.model_preview', 'detector_session'),
    ('manga_ai.head_protection', 'session'),
)

SCAN_OPERATIONS = frozenset((
    'scan', 'scan_and_ocr_batch', 'ocr_assist', 'translation_auto_ocr_page',
    'translation_ocr_crop', 'translation_ocr_suggest_batch', 'alignment_suggest',
))
CLEAN_OPERATIONS = frozenset((
    'run_engine', 'clean', 'clean_1107', 'model_preview', 'model_batch_clean', 'region_shadow_preview',
))
TRANSLATION_OPERATIONS = frozenset((
    'translation_run_group', 'translation_preview_group', 'translation_review_group',
    'translation_repair_quote', 'translation_repair_slip', 'translation_autopilot',
    'translation_memory', 'translation_visual_qa', 'translation_visual_qa_preview',
    'translation_address_prepare', 'translation_address_step', 'translation_cast_analyse',
    'translation_auto_shorten', 'translation_prepare', 'translation_resume_or_prepare',
    'translation_reference_propose', 'series_memory', 'memory_workbench',
    'visual_qa', 'address_review_step',
))
HEAVY_INPAINT_CACHES = (
    ('manga_ai.model_preview', 'lama_session'),
    ('manga_ai.aot_inpaint', 'session'),
)

MAX_DAEMON_RSS_KIB = int(3.0 * 1024 * 1024)
HEAVY_BATCH_OPERATIONS = frozenset(('scan_and_ocr_batch', 'run_engine', 'model_batch_clean'))
GC_TRIM_INTERVAL = 2


def current_rss_kib() -> int:
    try:
        from .photoshop_supervisor import process_rss_kib
        if sys.platform == 'darwin':
            return process_rss_kib(os.getpid())
    except Exception:
        pass
    if Path('/proc/self/statm').is_file():
        try:
            pages = int(Path('/proc/self/statm').read_text(encoding='ascii').split()[1])
            return pages * (os.sysconf('SC_PAGE_SIZE') // 1024)
        except Exception:
            return 0
    if sys.platform == 'win32':
        return windows_memory()[2] // 1024
    return 0


def system_memory_tight(min_free=25) -> bool:
    try:
        if sys.platform == 'darwin':
            from .photoshop_supervisor import system_free_percent
            free = system_free_percent()
            return free is not None and free < min_free
        if sys.platform == 'win32':
            total, available, _ = windows_memory()
        else:
            info = dict(line.split(':', 1) for line in Path('/proc/meminfo').read_text().splitlines() if ':' in line)
            total, available = (int(info[key].split()[0]) for key in ('MemTotal', 'MemAvailable'))
        return total > 0 and available / total < min_free / 100
    except (OSError, ValueError, KeyError, AttributeError):
        return False
    return False


def should_constrain_memory() -> bool:
    return (
        is_low_memory_machine(20)
        or current_rss_kib() >= MAX_DAEMON_RSS_KIB
        or system_memory_tight()
    )


def _clear_targets(targets) -> list[str]:
    cleared = []
    for mod_name, attr_name in targets:
        module = sys.modules.get(mod_name)
        if module is None:
            continue
        fn = getattr(module, attr_name, None)
        cache_clear = getattr(fn, 'cache_clear', None)
        if callable(cache_clear):
            info = fn.cache_info() if hasattr(fn, 'cache_info') else None
            cache_clear()
            if info is None or info.currsize > 0:
                cleared.append(f'{mod_name}.{attr_name}')
    return cleared


def _clear_aux_caches(*, include_all: bool = False) -> list[str]:
    cleared = []
    balloon = sys.modules.get('manga_ai.balloon_clean')
    if balloon is not None and callable(getattr(balloon, 'clear_caches', None)):
        had = bool(getattr(balloon, '_PAGE_EVIDENCE', None) or getattr(balloon, '_REFINED_CACHE', None))
        balloon.clear_caches()
        if had:
            cleared.append('manga_ai.balloon_clean.caches')
    baberu = sys.modules.get('manga_ai.baberu_ocr')
    if baberu is not None and callable(getattr(baberu, 'clear_crop_cache', None)):
        crop_cache = getattr(baberu, '_CROP_CACHE', None)
        had = bool(crop_cache)
        baberu.clear_crop_cache()
        if had:
            cleared.append('manga_ai.baberu_ocr.crop_cache')
    if not include_all:
        return cleared
    engine = sys.modules.get('manga_ai.engine')
    if engine is not None:
        for attr in ('_OCR_EVIDENCE', '_TESS_LANG_CACHE'):
            cache = getattr(engine, attr, None)
            if isinstance(cache, dict) and cache:
                cache.clear()
                cleared.append(f'manga_ai.engine.{attr}')
    resources = sys.modules.get('manga_ai.runtime.resources')
    sha_fn = getattr(resources, 'sha256_file', None) if resources is not None else None
    sha_clear = getattr(sha_fn, 'cache_clear', None)
    if callable(sha_clear):
        sha_clear()
        cleared.append('manga_ai.runtime.resources.sha256_file')
    providers = sys.modules.get('manga_ai.translation.providers')
    probe = getattr(providers, '_HYBRID_PROBE_CACHE', None) if providers is not None else None
    if isinstance(probe, dict) and probe:
        probe.clear()
        cleared.append('manga_ai.translation.providers._HYBRID_PROBE_CACHE')
    return cleared


def _empty_torch_cache():
    torch = sys.modules.get('torch')
    if torch is None:
        return
    for backend in ('mps', 'cuda'):
        sub = getattr(torch, backend, None)
        empty = getattr(sub, 'empty_cache', None) if sub is not None else None
        avail = getattr(sub, 'is_available', None) if sub is not None else None
        if callable(empty) and (not callable(avail) or avail()):
            try:
                empty()
            except Exception:
                pass


def release_models(keep_stage: str | None = None, *, release_heavy_inpaint: bool = False) -> dict:
    """Evict cached model sessions according to stage or full release."""
    cleared = []
    highres = sys.modules.get('manga_ai.koharu_highres')
    if keep_stage != 'scan' and highres and highres.release_worker():
        cleared.append('manga_ai.koharu_highres.worker')
    if keep_stage is None:
        cleared.extend(_clear_targets(SCAN_CACHES + TRANSLATION_CACHES + CLEAN_CACHES + SHARED_CACHES + HEAVY_INPAINT_CACHES))
        cleared.extend(_clear_aux_caches(include_all=True))
    elif keep_stage == 'scan':
        # Keep SHARED_CACHES (ctd/comic_text/head) warm across scan <-> clean unless under RAM pressure.
        cleared.extend(_clear_targets(CLEAN_CACHES + HEAVY_INPAINT_CACHES + TRANSLATION_CACHES))
    elif keep_stage == 'clean':
        cleared.extend(_clear_targets(SCAN_CACHES + TRANSLATION_CACHES))
    elif keep_stage == 'translation':
        cleared.extend(_clear_targets(SCAN_CACHES + CLEAN_CACHES + HEAVY_INPAINT_CACHES))
        cleared.extend(_clear_aux_caches(include_all=False))
    if keep_stage in ('scan', 'clean', 'translation') and (current_rss_kib() >= MAX_DAEMON_RSS_KIB or system_memory_tight(20)):
        cleared.extend(_clear_targets(SHARED_CACHES))
    if release_heavy_inpaint:
        for name in _clear_targets(HEAVY_INPAINT_CACHES):
            if name not in cleared:
                cleared.append(name)
    if cleared:
        gc.collect()
        _empty_torch_cache()
        if perf_trace.is_enabled():
            perf_trace.record_event(
                'daemon_model_eviction',
                stage_name=keep_stage or 'all',
                evicted=cleared,
                count=len(cleared),
                ok=True,
                **perf_trace.sample_memory(include_system=False),
            )
    return {'released': cleared, 'keep_stage': keep_stage}


def release_detectors_for_inpaint():
    if not should_constrain_memory():
        return
    targets = SCAN_CACHES + CLEAN_CACHES
    if performance_thread_count() is None or current_rss_kib() >= MAX_DAEMON_RSS_KIB or system_memory_tight(20):
        targets += SHARED_CACHES
    if _clear_targets(targets):
        gc.collect()


def stage_for_operation(operation: str | None) -> str | None:
    if not isinstance(operation, str):
        return None
    if operation in SCAN_OPERATIONS:
        return 'scan'
    if operation in CLEAN_OPERATIONS:
        return 'clean'
    if operation in TRANSLATION_OPERATIONS or operation.startswith('series_memory'):
        return 'translation'
    return None


class MemoryBudgetTracker:
    """Tracks the active model stage inside the daemon and evicts opposing stages."""

    def __init__(self):
        self.active_stage: str | None = None
        self.constrained = False
        self.accel = None
        self.last_pressure_check = -float('inf')
        self.heavy_jobs_since_gc = 0

    def _release_under_pressure(self):
        if time.monotonic() - self.last_pressure_check < 2:
            return []
        self.last_pressure_check = time.monotonic()
        if current_rss_kib() >= MAX_DAEMON_RSS_KIB or system_memory_tight(20):
            self.active_stage = None
            return release_models()['released']
        return []

    def before_dispatch(self, operation: str | None, accel='auto') -> list[str]:
        released = []
        if self.accel is not None and self.accel != accel:
            released = release_models()['released']
            self.active_stage = None
        self.accel = accel
        if operation == 'release_models':
            self.active_stage = None
            return released
        stage = stage_for_operation(operation)
        if stage is None:
            return released + self._release_under_pressure()
        constrained = should_constrain_memory()
        if self.active_stage != stage or (constrained and not self.constrained):
            evicted = release_models(keep_stage=stage)['released']
            released.extend(evicted)
            if evicted:
                self.heavy_jobs_since_gc = 0
        self.constrained = constrained
        self.active_stage = stage
        return released

    def after_dispatch(self, operation: str | None, *, failed=False) -> list[str]:
        stage = stage_for_operation(operation)
        if stage is None:
            return self._release_under_pressure()
        if current_rss_kib() >= MAX_DAEMON_RSS_KIB or system_memory_tight(20):
            self.active_stage = None
            self.heavy_jobs_since_gc = 0
            return release_models(None)['released']
        if stage == 'clean' and failed:
            released = _clear_targets(HEAVY_INPAINT_CACHES)
            if released:
                gc.collect()
                self.heavy_jobs_since_gc = 0
            return released
        if operation in HEAVY_BATCH_OPERATIONS:
            self.heavy_jobs_since_gc += 1
            if self.heavy_jobs_since_gc >= GC_TRIM_INTERVAL:
                gc.collect()
                _empty_torch_cache()
                self.heavy_jobs_since_gc = 0
        return []


def _release_highres_worker() -> bool:
    highres = sys.modules.get('manga_ai.koharu_highres')
    fn = getattr(highres, 'release_worker', None) if highres is not None else None
    if callable(fn):
        try:
            return bool(fn())
        except Exception:
            return False
    return False


def scan_and_ocr_batch(project, entries, settings, cancel=None):
    from . import volume_scan

    entries = volume_scan.batch_entries(entries)
    known = volume_scan.existing_replies(project, entries)
    todo = [entry for entry in entries if entry['page_id'] not in known]
    if todo:
        volume_scan.PAGES_ROOT.mkdir(parents=True, exist_ok=True)
        try:
            with tempfile.TemporaryDirectory(prefix='.jpeg-scan-', dir=volume_scan.PAGES_ROOT) as scratch:
                staged = volume_scan.stage(todo, settings, Path(scratch), cancel)
                volume_scan.publish(project, staged, cancel)
                known.update((reply['page_id'], reply) for reply in staged)
        finally:
            # Release Koharu HighRes child (~750 MiB) immediately after the scan
            # batch so it does not linger in RAM alongside Clean/Export/Photoshop.
            _release_highres_worker()
    return {'pages':volume_scan.public_replies([known[entry['page_id']] for entry in entries])}


def _scan_ahead_memory_blocked(pressure, *, check_memory_pressure: bool = True) -> str | None:
    if pressure and Path(pressure).exists():
        return 'pressure_file'
    if check_memory_pressure:
        if current_rss_kib() >= MAX_DAEMON_RSS_KIB:
            return 'daemon_rss'
        if system_memory_tight(15):
            return 'system_memory'
    return None


def with_scan_ahead(project, plan, window_end, cancel, translate):
    """Overlap one private bounded scan with the last API group, then join before releasing the lock."""
    from concurrent.futures import ThreadPoolExecutor
    from . import volume_scan
    from .engine import Cancelled
    from .translation import service

    entries = volume_scan.batch_entries(plan['pages'])
    if type(window_end) is not int or any(not window_end < e['ordinal'] <= window_end+4 for e in entries):
        raise ValueError('Chỉ được chuẩn bị tối đa bốn trang ngay sau cửa sổ dịch hiện tại')
    pressure = plan.get('pressure')
    check_memory = plan.get('check_memory_pressure', True) is not False
    blocked_reason = _scan_ahead_memory_blocked(pressure, check_memory_pressure=check_memory)
    if blocked_reason is not None:
        if perf_trace.is_enabled():
            perf_trace.record_event('scan_ahead_skipped', stage_name=blocked_reason, count=0, ok=True)
        return translate(None)

    has_snapshot = any(entry.get('input_kind') == 'snapshot' for entry in entries)
    default_max_items = volume_scan.DEFAULT_SCAN_AHEAD_MAX_ITEMS if has_snapshot else 4
    max_items = plan.get('max_items', default_max_items)
    if type(max_items) is not int or not 1 <= max_items <= 4:
        raise ValueError('Giới hạn hàng đợi scan-ahead không hợp lệ')
    byte_budget = plan.get('max_decoded_bytes', volume_scan.DEFAULT_SCAN_AHEAD_BYTE_BUDGET)
    if type(byte_budget) is not int or byte_budget < 1:
        raise ValueError('Ngân sách byte giải mã scan-ahead không hợp lệ')

    known = {p['page_id'] for p in service.load(project)['pages']}
    admitted = []
    queued_bytes = 0
    budget_skipped = 0
    for entry in entries:
        if len(admitted) >= max_items:
            break
        if entry['page_id'] in known:
            continue
        if not volume_scan.can_scan_entry(entry):
            continue
        probe_path = entry['snapshot'] if entry.get('input_kind') == 'snapshot' else entry['input']
        info = volume_scan.estimate_decoded_bytes(probe_path, channels=4)
        if info is None:
            continue
        if queued_bytes + info['decoded_bytes'] > byte_budget:
            budget_skipped += 1
            break
        admitted.append(entry)
        queued_bytes += info['decoded_bytes']
    entries = admitted
    if not entries:
        if perf_trace.is_enabled() and budget_skipped:
            perf_trace.record_event('scan_ahead_skipped', stage_name='byte_budget', count=budget_skipped, ok=True)
        return translate(None)
    stop = threading.Event()

    def cancelled():
        return stop.is_set() or (cancel and Path(cancel).exists()) or (pressure and Path(pressure).exists())

    volume_scan.PAGES_ROOT.mkdir(parents=True, exist_ok=True)
    future = None
    try:
        with (tempfile.TemporaryDirectory(prefix='.jpeg-ahead-', dir=volume_scan.PAGES_ROOT) as scratch,
              ThreadPoolExecutor(max_workers=1, thread_name_prefix='manga-scan-ahead') as pool):
            bg_timing = {'started': None, 'ended': None}
            fg_started = time.perf_counter() if perf_trace.is_enabled() else 0.0

            def _run_bg_stage():
                bg_timing['started'] = time.perf_counter()
                try:
                    return volume_scan.stage(entries, plan['settings'], Path(scratch), cancelled)
                finally:
                    bg_timing['ended'] = time.perf_counter()

            def start():
                nonlocal future
                if future is None and not cancelled():
                    if _scan_ahead_memory_blocked(pressure, check_memory_pressure=check_memory) is not None:
                        return
                    # The API is the only foreground work during prefetch.
                    # Release clean/inpaint models before the private scan.
                    release_models(keep_stage='scan')
                    future = pool.submit(_run_bg_stage)

            try:
                report = translate(start)
                fg_ended = time.perf_counter() if perf_trace.is_enabled() else 0.0
                if future is None:
                    return report
                if not report['done'] or report['aborted'] or cancelled():
                    stop.set()
                    return report
                try:
                    join_started = time.perf_counter() if perf_trace.is_enabled() else 0.0
                    staged = future.result()
                    join_wait_ms = (time.perf_counter() - join_started) * 1000.0 if perf_trace.is_enabled() else 0.0
                    volume_scan.publish(project, staged, cancelled)
                    report['scan_ahead'] = volume_scan.public_replies(staged)
                    if perf_trace.is_enabled() and bg_timing['started'] is not None:
                        bg_end = bg_timing['ended'] or time.perf_counter()
                        ov_start = max(fg_started, bg_timing['started'])
                        ov_end = min(fg_ended, bg_end)
                        overlap_ms = max(0.0, (ov_end - ov_start) * 1000.0)
                        perf_trace.record_event(
                            'scan_ahead_overlap',
                            wall_ms=(time.perf_counter() - fg_started) * 1000.0,
                            elapsed_ms=(bg_end - bg_timing['started']) * 1000.0,
                            wait_ms=join_wait_ms,
                            overlap_ms=overlap_ms,
                            bytes=queued_bytes,
                            count=len(staged),
                            ok=True,
                        )
                except Cancelled:
                    pass
                except (OSError, ValueError, RuntimeError) as exc:
                    report['scan_ahead_error'] = str(exc)
                return report
            finally:
                stop.set()
    finally:
        # Pool has joined the background scan thread; release HighRes worker before export.
        if future is not None:
            _release_highres_worker()


def run_job_files(request_path: Path, response_path: Path, tracker: MemoryBudgetTracker, *, emit_heartbeat: bool = True) -> int:
    from .cli import dispatch
    from contextlib import nullcontext
    started = time.monotonic()
    log_path = request_path.parent / 'worker.log'
    prev_accel = os.environ.get('MANGA_ACCEL')

    def worker_log(message: str):
        try:
            with log_path.open('a', encoding='utf-8') as log:
                log.write(message + '\n')
        except OSError:
            pass

    beat_ctx = heartbeat(request_path.parent / 'heartbeat') if emit_heartbeat else nullcontext()
    with beat_ctx:
        operation = 'unknown'
        code = 1
        request = None
        try:
            request = read_json(request_path)
            request['cancel'] = str(request_path.with_name('cancel'))
            operation = str(request.get('operation', 'unknown'))[:80]
            worker_log('Daemon worker bắt đầu: ' + operation)
            if request_path.with_name('cancel').exists():
                raise ValueError('Đã hủy')
            accel = str(request.get('accel') or 'auto').lower()
            os.environ['MANGA_ACCEL'] = accel
            tracker.before_dispatch(operation, accel)
            result = dispatch(request)
            response = {'ok': True, 'result': result}
            code = 0
        except Exception as exc:
            from .translation.providers import collect_request_keys, redact_diagnostic
            keys = collect_request_keys(request)
            worker_log(redact_diagnostic(traceback.format_exc(), keys))
            response = {'ok': False, 'error': redact_diagnostic(exc, keys), 'type': type(exc).__name__}
            code = 1
        finally:
            if prev_accel is None:
                os.environ.pop('MANGA_ACCEL', None)
            else:
                os.environ['MANGA_ACCEL'] = prev_accel
            try:
                tracker.after_dispatch(operation, failed=code != 0)
            except Exception:
                pass
        worker_log('Daemon worker kết thúc: ' + str(code) + '; thời gian ' + str(round(time.monotonic() - started, 1)) + ' giây')
    if request_path.parent.is_dir():
        write_json(response_path, response, fsync=False, compact=True)
    return code


def serve_daemon(state_path: Path, *, host: str = '127.0.0.1', port: int = 0, idle_timeout: float = 120.0, ready_event: threading.Event | None = None) -> int:
    if host != '127.0.0.1':
        raise ValueError('Worker daemon chỉ được phép lắng nghe trên 127.0.0.1')
    state_path = Path(state_path).resolve()
    jobs_root = (state_path.parent / 'jobs').resolve()
    token = secrets.token_hex(24)
    tracker = MemoryBudgetTracker()
    exec_lock = threading.Lock()
    meta_lock = threading.Lock()
    state = {'last_activity': time.monotonic(), 'active_jobs': 0, 'stopping': False}

    def touch():
        with meta_lock:
            state['last_activity'] = time.monotonic()

    class Handler(BaseHTTPRequestHandler):
        timeout = 3

        def log_message(self, fmt, *args):
            return

        def _send_json(self, status: int, body: dict):
            raw = json.dumps(body, ensure_ascii=False).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(raw)))
            self.send_header('Connection', 'close')
            self.end_headers()
            self.wfile.write(raw)

        def _authorized(self) -> bool:
            auth = self.headers.get('Authorization', '')
            return secrets.compare_digest(auth, f'Bearer {token}')

        def do_GET(self):
            if not self._authorized():
                self._send_json(403, {'ok': False, 'error': 'Forbidden'})
                return
            if self.path == '/health':
                touch()
                self._send_json(200, {'ok': True, 'pid': os.getpid()})
                return
            self._send_json(404, {'ok': False, 'error': 'Not found'})

        def do_POST(self):
            if not self._authorized():
                self._send_json(403, {'ok': False, 'error': 'Forbidden'})
                return
            if self.path == '/shutdown':
                with meta_lock:
                    if state['active_jobs']:
                        self._send_json(409, {'ok': False, 'error': 'Worker đang xử lý'})
                        return
                    state['stopping'] = True
                self._send_json(200, {'ok': True, 'stopping': True})
                threading.Thread(target=server.shutdown, daemon=True).start()
                return
            if self.path != '/enqueue':
                self._send_json(404, {'ok': False, 'error': 'Not found'})
                return
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if length <= 0 or length > 65536:
                    self._send_json(413, {'ok': False, 'error': 'Payload không hợp lệ'})
                    return
                payload = json.loads(self.rfile.read(length).decode('utf-8'))
                req_file = Path(payload['request']).resolve()
                res_file = Path(payload['response']).resolve()
                job = req_file.parent
                if (job.parent != jobs_root or req_file.name != 'request.json' or
                        res_file != job / 'response.json' or not req_file.is_file()):
                    self._send_json(422, {'ok': False, 'error': 'Đường dẫn job không hợp lệ'})
                    return
            except Exception as exc:
                self._send_json(400, {'ok': False, 'error': str(exc)})
                return

            with meta_lock:
                if state['stopping']:
                    self._send_json(503, {'ok': False, 'error': 'Daemon đang dừng'})
                    return
                if not claim_job(req_file):
                    self._send_json(409, {'ok': False, 'error': 'Job đã có worker'})
                    return
                state['active_jobs'] += 1
                state['last_activity'] = time.monotonic()

            def runner():
                try:
                    # Emit heartbeat while queued so a job waiting behind a long
                    # task does not trip the caller's 180s inactivity timeout.
                    with heartbeat(req_file.parent / 'heartbeat'):
                        with exec_lock:
                            touch()
                            run_job_files(req_file, res_file, tracker, emit_heartbeat=False)
                finally:
                    with meta_lock:
                        state['active_jobs'] = max(0, state['active_jobs'] - 1)
                        state['last_activity'] = time.monotonic()

            threading.Thread(target=runner, name='manga-daemon-job', daemon=True).start()
            self._send_json(202, {'ok': True, 'accepted': True})

    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    server.daemon_threads = True
    actual_port = server.server_address[1]
    state_path.parent.mkdir(parents=True, exist_ok=True)
    write_json(state_path, {
        'schema': 2,
        'pid': os.getpid(),
        'host': '127.0.0.1',
        'port': actual_port,
        'token': token,
        'python': str(Path(sys.executable).resolve()),
        'started_at': time.time(),
    })
    try:
        os.chmod(state_path, 0o600)
    except OSError:
        pass
    if ready_event is not None:
        ready_event.set()

    def watchdog():
        while True:
            time.sleep(min(1.0, max(0.05, idle_timeout / 4.0)))
            with meta_lock:
                if state['stopping']:
                    return
                idle = time.monotonic() - state['last_activity']
                busy = state['active_jobs'] > 0
            if not busy and idle >= idle_timeout:
                with meta_lock:
                    if state['active_jobs'] == 0 and time.monotonic() - state['last_activity'] >= idle_timeout:
                        state['stopping'] = True
                        server.shutdown()
                        return

    threading.Thread(target=watchdog, name='manga-daemon-watchdog', daemon=True).start()
    try:
        server.serve_forever(poll_interval=0.2)
    finally:
        server.server_close()
        try:
            release_models(None)
        except Exception:
            pass
        try:
            if state_path.is_file():
                saved = read_json(state_path)
                if saved.get('token') == token:
                    state_path.unlink(missing_ok=True)
        except Exception:
            pass
    return 0
