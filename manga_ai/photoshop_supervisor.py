"""macOS supervisor for an explicitly started, checkpointed Photoshop job.

Photoshop performs all edits. This process only launches a single scripted
attempt, restarts after a confirmed process exit, and requests clean recycling
at script-defined page boundaries. It never force-quits an open document.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path

from .io import read_json, write_json
from .hardware import default_volume_batch_size, total_physical_memory_bytes
from .translation.providers import is_payment_required

try:
    import fcntl
except ImportError:  # The rest of the application also runs on Windows.
    fcntl = None


RECYCLE_RSS_KIB = int(4.5 * 1024**2)
RECYCLE_FREE_PERCENT = 25
RECYCLE_SWAP_GROWTH_MIB = 768


def photoshop_processes():
    out = subprocess.check_output(['/bin/ps', '-axo', 'pid=,comm='], text=True)
    result = []
    for line in out.splitlines():
        match = re.match(r'^\s*(\d+)\s+(.+\.app)/Contents/MacOS/Adobe Photoshop[^/]*$', line)
        if match:
            result.append((int(match.group(1)), match.group(2)))
    return result


def process_alive(pid, app_path):
    return (pid, app_path) in photoshop_processes()


def physical_memory_limit_kib():
    """Conservative RSS warning threshold; it is not a hard memory limit."""
    size = total_physical_memory_bytes()
    return max(1024 * 1024, min(6 * 1024 * 1024, int(size * .35 / 1024))) if size else 4 * 1024 * 1024


def process_rss_kib(pid):
    try:
        output = subprocess.check_output(['/bin/ps', '-o', 'rss=', '-p', str(pid)], text=True, timeout=2)
        return max(0, int(output.strip()))
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0


def system_free_percent():
    """Return macOS's system-wide free percentage, or None if unavailable."""
    try:
        env = dict(os.environ, LC_ALL='C')
        output = subprocess.check_output(['/usr/bin/memory_pressure', '-Q'], text=True, timeout=5, env=env)
        match = re.search(r'System-wide memory free percentage:\s*(\d+(?:\.\d+)?)%', output)
        return float(match.group(1)) if match else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def system_swap_used_mib():
    try:
        output = subprocess.check_output(['/usr/sbin/sysctl', '-n', 'vm.swapusage'], text=True, timeout=2)
        match = re.search(r'\bused\s*=\s*([\d.]+)\s*([KMG])', output)
        return float(match[1]) * {'K': 1/1024, 'M': 1, 'G': 1024}[match[2]] if match else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def applescript(script, *args, timeout=None):
    return subprocess.run(['/usr/bin/osascript', '-e', script, *map(str, args)],
                          text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)


def application_literal(app_path):
    # AppleScript needs a literal application at compile time to load the
    # Photoshop dictionary; a variable target cannot compile "do javascript".
    if '\n' in app_path or '\r' in app_path:
        raise ValueError('Đường dẫn Photoshop chứa xuống dòng không được hỗ trợ.')
    return '"' + app_path.replace('\\', '\\\\').replace('"', '\\"') + '"'


def launch_attempt(app_path, wrapper, *, started=None, cancel=None, attempt_cancel=None, pid=None, startup_timeout=120,
                   pressure=None, memory_limit_kib=None, progress=None, stall_timeout=600):
    script = '''on run argv
    with timeout of 2147483647 seconds
        tell application APP_LITERAL to do javascript (item 1 of argv)
    end timeout
end run'''.replace('APP_LITERAL', application_literal(app_path))
    code = '$.evalFile(new File(' + json.dumps(str(wrapper), ensure_ascii=True) + '));'
    if started is None:
        return applescript(script, code)
    command = ['/usr/bin/osascript', '-e', script, code]
    process = subprocess.Popen(command, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    deadline = time.monotonic() + startup_timeout
    timed_out = False
    stalled = False
    peak_rss_kib, next_sample, next_system_sample = 0, 0, 0
    min_system_free_percent = None
    start_swap = peak_swap = None
    progress_path = Path(progress) if progress else None
    last_progress_mtime = progress_path.stat().st_mtime if progress_path and progress_path.exists() else None
    last_progress_at = time.monotonic()
    was_started = False
    low_free_streak = 0
    while process.poll() is None:
        now = time.monotonic()
        if pid is not None and now >= next_sample:
            peak_rss_kib = max(peak_rss_kib, process_rss_kib(pid))
            next_sample = now + 2
        if now >= next_system_sample:
            free = system_free_percent()
            if free is not None:
                min_system_free_percent = free if min_system_free_percent is None else min(min_system_free_percent, free)
                low_free_streak = low_free_streak + 1 if free < RECYCLE_FREE_PERCENT else 0
            swap = system_swap_used_mib()
            if swap is not None:
                if start_swap is None:
                    start_swap = peak_swap = swap
                peak_swap = max(peak_swap, swap)
            next_system_sample = now + 10
        if progress_path is not None and progress_path.exists():
            try:
                mtime = progress_path.stat().st_mtime
                if last_progress_mtime is None or mtime > last_progress_mtime:
                    last_progress_mtime = mtime
                    last_progress_at = now
            except OSError:
                pass
        swap_growth = peak_swap - start_swap if start_swap is not None else 0
        if pressure is not None and not pressure.exists() and (
                (memory_limit_kib and peak_rss_kib >= memory_limit_kib)
                or (min_system_free_percent is not None and min_system_free_percent < 18)
                or low_free_streak >= 2
                or swap_growth >= RECYCLE_SWAP_GROWTH_MIB):
            try:
                pressure.touch()
            except OSError:
                pass  # The next batch still shrinks from the measured peak.
        has_started = started.exists()
        if has_started and not was_started:
            was_started = True
            last_progress_at = now
        cancel_hit = ((cancel is not None and cancel.exists())
                      or (attempt_cancel is not None and attempt_cancel.exists()))
        if (not has_started and cancel_hit) or (pid is not None and not process_alive(pid, app_path)):
            process.terminate()
            break
        timeout_marker = attempt_cancel if attempt_cancel is not None else cancel
        if has_started and stall_timeout and (now - last_progress_at) >= stall_timeout:
            if timeout_marker is not None:
                try:
                    timeout_marker.touch()
                except OSError:
                    pass
            stalled = True
            process.terminate()
            break
        if not has_started and time.monotonic() >= deadline:
            # The queued Apple event may still be delivered later. The wrapper
            # checks this marker before touching the project.
            if timeout_marker is not None:
                timeout_marker.touch()
            timed_out = True
            process.terminate()
            break
        time.sleep(.5)
    try:
        stdout, stderr = process.communicate(timeout=5)
    except subprocess.TimeoutExpired:
        # Only terminate the AppleScript client, never Photoshop or a document.
        process.kill()
        stdout, stderr = process.communicate()
    result = subprocess.CompletedProcess(command, process.returncode, stdout, stderr)
    result.startup_timed_out = timed_out
    result.stalled = stalled
    result.peak_rss_kib = peak_rss_kib
    result.min_system_free_percent = min_system_free_percent
    result.swap_growth_mib = round(peak_swap - start_swap, 2) if start_swap is not None else None
    return result


def quit_empty(app_path):
    script = '''on run argv
    tell application APP_LITERAL
        if (count of documents) is not 0 then error "Photoshop has open documents; automatic restart stopped."
        quit
    end tell
end run'''.replace('APP_LITERAL', application_literal(app_path))
    try:
        result = applescript(script, timeout=60)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError('Photoshop chưa thoát; có thể đang chờ hộp thoại. Đã dừng giám sát.') from exc
    if result.returncode:
        raise RuntimeError('Không thể khởi động lại Photoshop an toàn: ' + result.stderr.strip())


def javascript_barrier(app_path, timeout=20):
    """Wait behind any previously delivered JavaScript before retrying an event."""
    script = ('tell application ' + application_literal(app_path) +
              ' to do javascript "\'MTA_READY\'"')
    try:
        result = applescript(script, timeout=timeout)
        return result.returncode == 0 and result.stdout.strip() == 'MTA_READY'
    except (OSError, subprocess.SubprocessError):
        return False


def select_process(app_path=None):
    processes = photoshop_processes()
    if app_path:
        processes = [p for p in processes if p[1] == app_path]
    if len(processes) != 1:
        raise RuntimeError('Cần đúng một Photoshop đang chạy; tìm thấy ' + str(len(processes)))
    return processes[0]


def start_photoshop(app_path, timeout=120):
    others = [p for p in photoshop_processes() if p[1] != app_path]
    if others:
        raise RuntimeError('Có Photoshop khác đang chạy; không tự mở thêm phiên bản.')
    opened = None
    for attempt in range(4):
        opened = subprocess.run(['/usr/bin/open', '-a', app_path], capture_output=True, text=True)
        if opened.returncode == 0:
            break
        # macOS LaunchServices can return -600 (procNotFound) immediately after
        # Photoshop exits while the previous instance is still unregistering.
        if attempt < 3:
            time.sleep(2 * (attempt + 1))
    if opened is None or opened.returncode:
        raise RuntimeError('Không mở được Photoshop: ' + (opened.stderr.strip() if opened else ''))
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        processes = [p for p in photoshop_processes() if p[1] == app_path]
        if len(processes) == 1:
            script = 'tell application ' + application_literal(app_path) + ' to get name'
            try:
                ready = subprocess.run(['/usr/bin/osascript', '-e', script], capture_output=True, text=True, timeout=10)
                if ready.returncode == 0:
                    return processes[0][0]
            except subprocess.TimeoutExpired:
                pass
        if len(processes) > 1:
            raise RuntimeError('Có nhiều Photoshop cùng phiên bản; dừng phục hồi.')
        time.sleep(1)
    raise RuntimeError('Photoshop không khởi động trong thời gian cho phép.')


def notify_user(state):
    messages = {
        'complete': 'Đã xử lý xong. Xem báo cáo trong thư mục kết quả.',
        'needs_attention': 'Còn trang chưa hoàn tất. Xem supervisor_status.json để xử lý.',
        'cancelled': 'Tác vụ đã dừng tại checkpoint.',
        'failed': 'Tác vụ đã dừng vì lỗi. Xem supervisor_status.json để tiếp tục.',
        'waiting_memory': 'Máy đang thiếu bộ nhớ; tác vụ chờ tại checkpoint.',
        'waiting_auth': 'API đang chờ xử lý. Xem supervisor_status.json để tiếp tục.',
    }
    if sys.platform != 'darwin' or state not in messages:
        return
    script = '''on run argv
    display notification (item 1 of argv) with title "Manga Typesetter"
end run'''
    try:
        applescript(script, messages[state], timeout=5)
    except (OSError, subprocess.SubprocessError):
        pass  # The durable status file is authoritative even without permission.


def credential_version(key_env):
    """Track the source and file metadata only; never expose the credential."""
    if not isinstance(key_env, str) or not key_env.isidentifier():
        raise ValueError('Tên biến API key không hợp lệ')
    if os.environ.get(key_env):
        return ('environment', None)
    from .translation.providers import key_file
    try:
        stat = key_file(key_env).stat()
        return ('file', (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns))
    except FileNotFoundError:
        return ('missing', None)


def wait_for_auth_repair(job, directory, state, status_path, before, *, sleep=time.sleep,
                         now=time.monotonic, timeout=12*60*60, payment_required=False):
    """Wait for changed key metadata or an explicit retry, without API polling."""
    key_env = job.get('profile', {}).get('key_env', 'MANGA_TRANSLATION_API_KEY')
    cancel, retry = directory/'cancel', directory/'resume'
    message = ('API HTTP 402. Kiểm tra thanh toán hoặc số dư, rồi mở Tiep_tuc.command để tiếp tục.'
               if payment_required else 'API từ chối xác thực. Cập nhật key/quyền hoặc mở Tiep_tuc.command.')
    state.update(state='waiting_auth', credential_source=before[0], message=message+' Dung.command để dừng.')
    write_json(status_path, state)
    if job.get('progress'):
        # Replace the last page message so a paused API request does not look
        # like repeated processing of that page in the progress viewer.
        write_json(Path(job['progress']), {'message': state['message'],
                   'state': 'waiting_auth', 'at': int(time.time() * 1000)})
    notify_user('waiting_auth')
    deadline = now() + timeout
    while now() < deadline:
        if cancel.exists():
            return False
        if retry.exists():
            retry.unlink()
            return True
        if credential_version(key_env) != before:
            return True
        sleep(5)
    raise RuntimeError('Chờ xử lý lỗi API quá 12 giờ; checkpoint vẫn được giữ.')


def _next_batches_per_attempt(batch_size, peak, recycle_rss_limit, min_free, swap_pressure):
    """Allow 2 consecutive batches per Photoshop launch when memory has clear headroom."""
    if swap_pressure or peak <= 0 or min_free is None:
        return 1
    if batch_size == 4 and peak < recycle_rss_limit and min_free >= RECYCLE_FREE_PERCENT:
        return 2
    if batch_size == 2 and peak < int(recycle_rss_limit * 0.60) and min_free >= 40:
        return 2
    return 1


def run_job(job_path, *, sleep=time.sleep, max_crashes=3):
    job_path = Path(job_path).resolve()
    job = read_json(job_path)
    directory = job_path.parent
    if job.get('schema') != 1 or not Path(job['script']).is_file():
        raise ValueError('Cấu hình giám sát không hợp lệ.')
    ready = directory / 'ready'
    deadline = time.monotonic() + 60
    while not ready.exists():
        if time.monotonic() >= deadline:
            raise RuntimeError('Giao diện Photoshop chưa đóng; không thể bắt đầu tác vụ giám sát.')
        sleep(.2)
    pid, app_path = select_process()
    status_path = directory / 'supervisor_status.json'
    cancel_path = directory / 'cancel'
    batch_cap = default_volume_batch_size()
    state = {'state': 'starting', 'cursor': 0, 'crashes': 0, 'total_crashes': 0, 'app': app_path,
             'batch_size': batch_cap, 'memory_limit_kib': physical_memory_limit_kib(),
             'batches_per_attempt': 1,
             'peak_photoshop_rss_kib': 0}
    recycle_rss_limit = min(RECYCLE_RSS_KIB, state['memory_limit_kib'])
    low_memory_batches = 0
    launch_failures = 0
    upstream_failures = 0
    write_json(status_path, state)

    def wait_for_memory():
        free = system_free_percent()
        if free is None or free >= RECYCLE_FREE_PERCENT:
            state['system_free_percent'] = free
            return not cancel_path.exists()
        deadline = time.monotonic() + 300
        notified = False
        while free is not None and free < RECYCLE_FREE_PERCENT:
            if cancel_path.exists():
                return False
            state.update(state='waiting_memory', system_free_percent=free,
                         message='Máy còn ít bộ nhớ; đang chờ trước khi mở trang tiếp theo.')
            write_json(status_path, state)
            if not notified:
                notify_user('waiting_memory')
                notified = True
            if time.monotonic() >= deadline:
                raise RuntimeError('Máy vẫn thiếu bộ nhớ sau 5 phút; đã dừng tại checkpoint. Hãy giải phóng RAM và chạy lại.')
            sleep(5)
            free = system_free_percent()
        state['system_free_percent'] = free
        return not cancel_path.exists()

    while True:
        if cancel_path.exists():
            state.update(state='cancelled')
            break
        if not wait_for_memory():
            state.update(state='cancelled')
            break
        attempt = uuid.uuid4().hex
        attempt_path = directory / ('attempt_' + attempt + '.json')
        started = directory / ('attempt_' + attempt + '.started')
        revoked = directory / ('attempt_' + attempt + '.revoked')
        pressure = directory / ('attempt_' + attempt + '.pressure')
        bootstrap = directory / ('attempt_' + attempt + '.jsx')
        # Explicit string literals; no secrets in the bootstrap or job settings.
        bootstrap.write_text('if (!(new File('+json.dumps(str(cancel_path), ensure_ascii=True)+')).exists && !(new File('+json.dumps(str(revoked), ensure_ascii=True)+')).exists) {'+
                             'var started=new File('+json.dumps(str(started), ensure_ascii=True)+');'+
                             'if(!started.open("w"))throw Error("Cannot write start marker");started.write("started");started.close();'+
                             'if (!(new File('+json.dumps(str(cancel_path), ensure_ascii=True)+')).exists && !(new File('+json.dumps(str(revoked), ensure_ascii=True)+')).exists) {'+
                             '$.global.MTA_SUPERVISED_JOB=' + json.dumps(str(job_path), ensure_ascii=True) +
                             ';$.global.MTA_SUPERVISED_SCOPE=' + json.dumps(str(job.get('project', job_path)), ensure_ascii=True) +
                             ';$.global.MTA_SUPERVISED_RESULT=' + json.dumps(str(attempt_path), ensure_ascii=True) +
                             ';$.global.MTA_SUPERVISED_CURSOR=' + str(state['cursor']) +
                             ';$.global.MTA_SUPERVISED_BATCH_SIZE=' + str(state['batch_size']) +
                             ';$.global.MTA_SUPERVISED_MAX_BATCHES=' + str(state['batches_per_attempt']) +
                             ';$.global.MTA_SUPERVISED_PRESSURE=' + json.dumps(str(pressure), ensure_ascii=True) +
                             ';try{$.evalFile(new File(' + json.dumps(job['script'], ensure_ascii=True) + '));}'+
                             'finally{$.global.MTA_SUPERVISED_JOB=null;$.global.MTA_SUPERVISED_SCOPE=null;'+
                             '$.global.MTA_SUPERVISED_RESULT=null;$.global.MTA_SUPERVISED_CURSOR=null;'+
                             '$.global.MTA_SUPERVISED_BATCH_SIZE=null;$.global.MTA_SUPERVISED_MAX_BATCHES=null;$.global.MTA_SUPERVISED_PRESSURE=null;}}}', encoding='utf-8')
        state.update(state='running', pid=pid, attempt=attempt, message='')
        write_json(status_path, state)
        credential_before = credential_version(job.get('profile', {}).get('key_env', 'MANGA_TRANSLATION_API_KEY'))
        # A startup timeout revokes only this wrapper (never the whole job), so a
        # slow Photoshop relaunch can be fenced and retried at the same cursor.
        result = launch_attempt(app_path, bootstrap, started=started, cancel=cancel_path, pid=pid,
                                attempt_cancel=revoked,
                                pressure=pressure, memory_limit_kib=recycle_rss_limit,
                                progress=job.get('progress'))
        peak = max(0, int(getattr(result, 'peak_rss_kib', 0) or 0))
        min_free = getattr(result, 'min_system_free_percent', None)
        swap_growth = getattr(result, 'swap_growth_mib', None)
        swap_pressure = swap_growth is not None and swap_growth >= RECYCLE_SWAP_GROWTH_MIB
        state['last_photoshop_rss_kib'] = peak
        state['peak_photoshop_rss_kib'] = max(state['peak_photoshop_rss_kib'], peak)
        state['last_min_system_free_percent'] = min_free
        state['last_swap_growth_mib'] = swap_growth
        if swap_growth is not None:
            state['peak_attempt_swap_growth_mib'] = max(state.get('peak_attempt_swap_growth_mib', 0), swap_growth)
        if min_free is not None:
            previous_min = state.get('min_system_free_percent')
            state['min_system_free_percent'] = min_free if previous_min is None else min(previous_min, min_free)
        write_json(status_path, state)
        startup_timeout = bool(getattr(result, 'startup_timed_out', False))
        if startup_timeout and (started.exists() or not process_alive(pid, app_path)):
            if started.exists():
                raise RuntimeError('Photoshop bắt đầu script đúng lúc hết thời gian chờ; đã dừng để không chạy trùng. '
                                   'Kiểm tra checkpoint rồi bấm Tiếp tục.')
            startup_timeout = False  # Photoshop exited while launching: use the crash recovery path below.
        if getattr(result, 'stalled', False):
            try:
                cancel_path.touch()  # stop the running script at its next page checkpoint
            except OSError:
                pass
            raise RuntimeError('Photoshop không có tiến độ mới trong 10 phút; có thể bị treo hoặc chờ hộp thoại. Đã dừng an toàn tại checkpoint để bạn kiểm tra và chạy tiếp.')
        response = None
        if attempt_path.exists():
            try:
                response = read_json(attempt_path)
            except (OSError, ValueError):
                pass
        message = response.get('message', '') if response else ''
        payment_required = is_payment_required(message)
        if response and response.get('state') == 'failed' and (
                payment_required or re.search(r'API HTTP (401|403)|Chưa có API key', str(message))):
            if not wait_for_auth_repair(job, directory, state, status_path, credential_before,
                                        sleep=sleep, payment_required=payment_required):
                state.update(state='cancelled')
                break
            continue
        if response and response.get('state') == 'failed' and 'API upstream temporarily unavailable' in str(response.get('message', '')):
            upstream_failures += 1
            delay = min(300, 30 * 2 ** min(upstream_failures - 1, 4))
            state.update(state='waiting_api', api_retries=upstream_failures,
                         message='Dịch vụ API tạm ngừng; giữ checkpoint và tự thử lại sau '+str(delay)+' giây.')
            write_json(status_path, state)
            if job.get('progress'):
                write_json(Path(job['progress']), {'state': 'waiting_api', 'message': state['message'], 'at': int(time.time()*1000)})
            for _ in range(delay):
                if cancel_path.exists():
                    break
                sleep(1)
            continue
        if response and response.get('state') in ('complete', 'needs_attention', 'failed', 'cancelled'):
            state.update(state=response['state'], message=response.get('message', ''))
            if 'summary' in response:
                state['summary'] = response['summary']
            if 'report' in response:
                state['report'] = response['report']
            if 'pending_pages' in response:
                state['pending_pages'] = response['pending_pages']
            break
        if response and response.get('state') == 'recycle':
            next_cursor = response.get('next_cursor')
            if type(next_cursor) is not int or next_cursor <= state['cursor']:
                raise RuntimeError('Checkpoint giám sát không tiến triển; đã dừng.')
            state['cursor'] = next_cursor
            launch_failures = 0
            upstream_failures = 0
            state['crashes'] = 0
            if peak >= state['memory_limit_kib'] or (min_free is not None and min_free < 20):
                state['batch_size'] = 1
                low_memory_batches = 0
            elif swap_pressure or peak >= recycle_rss_limit or (min_free is not None and min_free < RECYCLE_FREE_PERCENT):
                state['batch_size'] = min(state['batch_size'], 2)
                low_memory_batches = 0
            elif peak and state['batch_size'] < batch_cap:
                low_memory_batches += 1
                if low_memory_batches >= 2:
                    state['batch_size'] = min(batch_cap, state['batch_size'] * 2)
                    low_memory_batches = 0
            else:
                low_memory_batches = 0
            # A live pressure marker can still stop a longer attempt at a page checkpoint.
            state['batches_per_attempt'] = _next_batches_per_attempt(
                state['batch_size'], peak, recycle_rss_limit, min_free, swap_pressure
            )
            state.update(state='restarting')
            write_json(status_path, state)
            recycle_started = time.monotonic()
            recycle = {'cursor': next_cursor, 'seconds': 0}
            state.setdefault('timings', {}).setdefault('ps_recycle', []).append(recycle)
            if process_alive(pid, app_path):
                quit_empty(app_path)
                deadline = time.monotonic() + 25
                alive = process_alive(pid, app_path)
                while alive and time.monotonic() < deadline:
                    sleep(1)
                    alive = process_alive(pid, app_path)
                if alive:
                    quit_empty(app_path)
                    deadline = time.monotonic() + 35
                    alive = process_alive(pid, app_path)
                    while alive and time.monotonic() < deadline:
                        sleep(1)
                        alive = process_alive(pid, app_path)
                if alive:
                    if peak < state['memory_limit_kib'] and (min_free is None or min_free >= 25) and javascript_barrier(app_path):
                        recycle['seconds'] = round(time.monotonic()-recycle_started, 3)
                        continue
                    raise RuntimeError('Photoshop chưa thoát; không khởi chạy bản thứ hai.')
            recycle['seconds'] = time.monotonic()-recycle_started
            if cancel_path.exists():
                state.update(state='cancelled')
                break
            if not wait_for_memory():
                state.update(state='cancelled')
                break
            restart_started = time.monotonic()
            try:
                pid = start_photoshop(app_path)
            finally:
                recycle['seconds'] = round(recycle['seconds'] + time.monotonic()-restart_started, 3)
                write_json(status_path, state)
            continue
        if cancel_path.exists():
            state.update(state='cancelled')
            break
        # An Apple Event can fail before delivery or time out while queued.
        # Retry only when our script has not started. Revoke this wrapper,
        # then send a harmless JS barrier; if the old event was queued or active,
        # the barrier cannot pass it unnoticed. Never replay an active script.
        error_text = str(getattr(result, 'stderr', '') or '')
        apple_event_timeout = '(-1712)' in error_text
        if (startup_timeout or apple_event_timeout or '(-600)' in error_text) and not started.exists() and process_alive(pid, app_path):
            revoked.touch()
            launch_failures += 1
            if launch_failures > 3:
                raise RuntimeError(('Photoshop chưa bắt đầu script sau 3 lần chờ; có thể đang mở hộp thoại. '
                                    if startup_timeout else 'Photoshop chưa sẵn sàng nhận lệnh sau 3 lần thử; ')
                                   + 'checkpoint vẫn được giữ.')
            state.update(state='waiting_photoshop', launch_retries=launch_failures,
                         message=('Photoshop khởi động chậm; đang xác minh lệnh cũ rồi thử lại cùng trang.' if startup_timeout
                                  else 'Apple Events hết thời gian phản hồi; đang kiểm tra lệnh cũ.' if apple_event_timeout
                                  else 'Photoshop đang khởi động; chờ kết nối lại an toàn.'))
            write_json(status_path, state)
            sleep(3 * launch_failures)
            if cancel_path.exists():
                state.update(state='cancelled')
                break
            fenced = False
            for probe in range(3):
                if cancel_path.exists() or started.exists() or not process_alive(pid, app_path):
                    break
                if javascript_barrier(app_path):
                    fenced = True
                    break
                sleep(3 * (probe + 1))
            if cancel_path.exists():
                state.update(state='cancelled')
                break
            if fenced and not started.exists() and process_alive(pid, app_path):
                continue
            if startup_timeout and not started.exists():
                raise RuntimeError('Photoshop chưa bắt đầu script sau 120 giây; có thể đang chờ hộp thoại. Đã dừng và giữ checkpoint.')
            raise RuntimeError('Không xác minh được lệnh trước đã dừng; đã giữ checkpoint và không chạy trùng.')
        # Never replay a possibly running AppleScript against a live Photoshop.
        if process_alive(pid, app_path):
            if apple_event_timeout:
                raise RuntimeError('Apple Events hết thời gian phản hồi sau khi script đã bắt đầu. '
                                   'Hãy kiểm tra Photoshop, checkpoint và biên nhận trước khi chạy lại.')
            raise RuntimeError('Photoshop còn chạy nhưng tác vụ không trả checkpoint: ' + result.stderr.strip())
        state['crashes'] += 1
        state['total_crashes'] += 1
        # Retry only one page at a time after a crash to reduce peak pressure
        # and avoid repeating the entire four-page scan group.
        state['batch_size'] = 1
        state['batches_per_attempt'] = 1
        low_memory_batches = 0
        if state['crashes'] > max_crashes:
            raise RuntimeError('Photoshop thoát nhiều lần tại cùng một nhóm; đã dừng để tránh lặp vô hạn.')
        state.update(state='recovering', message=result.stderr.strip())
        write_json(status_path, state)
        sleep(min(30, 5 * state['crashes']))
        if cancel_path.exists():
            state.update(state='cancelled')
            break
        if not wait_for_memory():
            state.update(state='cancelled')
            break
        pid = start_photoshop(app_path)
    write_json(status_path, state)
    return state


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('job', type=Path)
    args = parser.parse_args(argv)
    directory = args.job.resolve().parent
    if sys.platform != 'darwin' or fcntl is None:
        write_json(directory / 'supervisor_status.json', {'state': 'failed', 'message': 'Chế độ giám sát hiện chỉ hỗ trợ macOS.'})
        return 1
    # One supervisor may control this application at a time, even for different volumes.
    from .runtime.paths import photoshop_lock_path
    lock_path = photoshop_lock_path()
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open('a+b') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            write_json(directory / 'supervisor_status.json', {'state': 'failed', 'message': 'Đã có một tác vụ giám sát Photoshop đang chạy.'})
            notify_user('failed')
            return 1
        try:
            result = run_job(args.job)
            notify_user(result['state'])
            return 0 if result['state'] in ('complete', 'cancelled') else 1
        except Exception as exc:
            status_path = directory / 'supervisor_status.json'
            try:
                status = read_json(status_path) if status_path.exists() else {}
                if not isinstance(status, dict):
                    status = {}
            except (OSError, ValueError):
                status = {}
            status.update(state='failed', message=str(exc))
            write_json(status_path, status)
            notify_user('failed')
            print(str(exc), file=sys.stderr, flush=True)
            return 1


if __name__ == '__main__':
    sys.exit(main())
