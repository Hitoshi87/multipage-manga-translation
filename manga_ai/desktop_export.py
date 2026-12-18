"""Run the desktop export queue using the existing JSON and Photoshop bridges."""

import argparse
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
import uuid

from .cli import dispatch
from .io import read_json, write_json
from .photoshop_supervisor import fcntl, launch_attempt, photoshop_processes, select_process, start_photoshop

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MAX_CRASHES = 3


class _PageTimeoutError(RuntimeError):
    """Raised when a single Photoshop export attempt stalls or times out on startup."""


def _validate(config):
    if not isinstance(config, dict) or not isinstance(config.get('render'), dict):
        raise ValueError('Cấu hình xuất editable không hợp lệ')
    render = config['render']
    formats = render.get('formats')
    if (render.get('version') != 1 or render.get('previewOnly') is not False
            or render.get('pdfLayers') is not True
            or not isinstance(formats, list) or not formats
            or not all(isinstance(f, str) for f in formats)
            or not set(formats) <= {'pdf', 'psd'}
            or type(render.get('color')) is not int or render['color'] not in (0, 1, 2)
            or type(render.get('alreadyClean')) is not bool):
        raise ValueError('Cấu hình xuất editable không hợp lệ')
    typography = render.get('typography')
    fonts = typography.get('fonts') if isinstance(typography, dict) else None
    if not isinstance(fonts, dict) or not all(fonts.get(role) for role in ('dialogue', 'box', 'shout')):
        raise ValueError('Thiếu font cho các vai chữ')
    page_ids = config.get('page_ids')
    if not isinstance(page_ids, list) or not all(isinstance(p, str) and p and '/' not in p and '\\' not in p and p not in ('.', '..') for p in page_ids):
        raise ValueError('Danh sách trang xuất không hợp lệ')


def _photoshop_sort_key(app_path):
    """Sort Photoshop versions numerically (so 2025 > CC 2019)."""
    nums = [int(n) for n in re.findall(r'\d+', app_path.name)]
    return (max(nums) if nums else 0, nums, app_path.name.lower())


def _running_pid(app):
    """Return the PID of the single running Photoshop matching `app`, or None if not running."""
    try:
        return select_process(app)[0]
    except RuntimeError as exc:
        if 'tìm thấy 0' in str(exc):
            return None
        raise


def _photoshop_page(app, request, directory, cancel, *, pid=None, startup_timeout=120, stall_timeout=300):
    attempt_cancel = Path(directory) / ('.attempt-cancel-' + uuid.uuid4().hex[:12])
    timed_out_or_stalled = False
    try:
        with TemporaryDirectory(prefix='page-', dir=directory) as scratch:
            folder = Path(scratch)
            job, response, wrapper, started = (folder / name for name in ('request.json', 'response.json', 'launch.jsx', 'started'))
            page_request = {**request, 'attempt_cancel': str(attempt_cancel)}
            write_json(job, page_request, fsync=False, compact=True)
            variables = {
                'MMT_DESKTOP_REQUEST': str(job),
                'MMT_DESKTOP_RESPONSE': str(response),
                'MMT_DESKTOP_STARTED': str(started),
                'MMT_DESKTOP_CANCEL': str(cancel),
                'MMT_DESKTOP_ATTEMPT_CANCEL': str(attempt_cancel),
            }
            wrapper.write_text(''.join(
                '$.global.' + key + '=' + json.dumps(value, ensure_ascii=True) + ';\n'
                for key, value in variables.items()
            ) + (
                'if ((new File($.global.MMT_DESKTOP_CANCEL)).exists || (new File($.global.MMT_DESKTOP_ATTEMPT_CANCEL)).exists) { throw Error("Đã hủy"); }\n'
                'var _ms = new File($.global.MMT_DESKTOP_STARTED); if (_ms.open("w")) { _ms.write("ok"); _ms.close(); }\n'
            ) + '$.evalFile(new File(' + json.dumps(str(ROOT / 'scripts' / 'desktop_export.jsx'),
                                                     ensure_ascii=True) + '));\n', encoding='utf-8')
            result = launch_attempt(app, wrapper, started=started, cancel=cancel, attempt_cancel=attempt_cancel,
                                    pid=pid, startup_timeout=startup_timeout, progress=response,
                                    stall_timeout=stall_timeout)
            if getattr(result, 'startup_timed_out', False):
                timed_out_or_stalled = True
                raise _PageTimeoutError('Photoshop không phản hồi Apple Events trong thời gian chờ')
            if getattr(result, 'stalled', False):
                timed_out_or_stalled = True
                raise _PageTimeoutError('Photoshop bị treo quá thời gian chờ khi xuất trang')
            if not response.is_file():
                raise RuntimeError((getattr(result, 'stderr', '') or '').strip() or 'Photoshop chưa ghi phản hồi xuất trang')
            envelope = read_json(response)
            if not envelope['ok']:
                raise ValueError(envelope['error'])
            return envelope['result']
    finally:
        # Keep the per-attempt cancel marker if we timed out so any late-delivered
        # Apple Event or in-flight JSX script aborts cleanly without touching user cancel.
        if not timed_out_or_stalled:
            try:
                attempt_cancel.unlink(missing_ok=True)
            except OSError:
                pass


def _draft_report(folder, pages):
    output = ['BẢN NHÁP GIỮ LAYER',
              'Vùng có chữ ẩn cần clean tay trước khi bật layer.', '']
    for page, row in pages.items():
        files = ', '.join(Path(path).name for path in row.get('files', {}).values())
        output.append(f"{page} · {files or row.get('reason', 'Chưa có file')}")
        regions = row.get('regions')
        if regions == []:
            output.append('  Không có vùng bị đánh dấu.')
        for region in regions or ():
            output.append(f"  {region['id']} · " + ' / '.join(region['reasons']))
    folder.mkdir(parents=True, exist_ok=True)
    report = folder / 'BAO_CAO_NHAP.txt'
    report.write_text('\n'.join(output) + '\n', encoding='utf-8')
    return str(report)


def _run_locked(config_path, *, max_crashes=DEFAULT_MAX_CRASHES):
    directory = config_path.resolve(strict=True).parent
    config = read_json(config_path)
    status_path = directory / 'status.json'
    cancel = directory / 'cancel'
    status = {'state': 'running', 'pages': {}, 'current': None}
    previous = read_json(status_path) if status_path.is_file() else {}
    status['pages'].update(previous.get('pages', {}))

    def update(state='running', **values):
        status.update(values, state=state)
        write_json(status_path, status, fsync=False, compact=True)

    try:
        _validate(config)
        if sys.platform != 'darwin' or fcntl is None:
            raise RuntimeError('Cầu nối xuất Photoshop hiện hỗ trợ macOS')
        lock_path = Path.home() / '.manga_typesetter' / 'photoshop_supervisor.lock'
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        with lock_path.open('a+b') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError('Photoshop đang được một lượt xuất khác sử dụng') from None
            update()
            project = str(Path(config['project']).resolve(strict=True))
            common = {'project': project, 'render': config['render'], 'editable_only': True,
                      'cancel': str(cancel)}
            info = dispatch({'operation': 'translation_output_desktop_project', 'project': project})
            pages = {page['page_id']: page for page in info['pages']}
            if not {config['run_id']} <= {run['id'] for run in info['runs']}:
                raise ValueError('Lượt dịch không thuộc project')
            dispatch({**common, 'operation': 'translation_output_preflight', 'page_ids': config['page_ids']})
            pid = None
            if config.get('photoshop'):
                app_p = Path(config['photoshop']).resolve(strict=True)
                app = str(app_p)
                if not app_p.is_dir() or app_p.suffix != '.app' or 'photoshop' not in app_p.name.lower():
                    raise ValueError('Chọn đường dẫn gói ứng dụng Adobe Photoshop (.app)')
                pid = _running_pid(app)
            else:
                processes = photoshop_processes()
                if len(processes) > 1:
                    raise ValueError('Chọn một bản Photoshop khi có nhiều phiên đang chạy')
                chosen = processes[0] if processes else None
                candidates = sorted(Path('/Applications').glob('Adobe Photoshop*/Adobe Photoshop*.app'),
                                    key=_photoshop_sort_key)
                app = chosen[1] if chosen else str(candidates[-1]) if candidates else None
                pid = chosen[0] if chosen else None
            if not app:
                raise ValueError('Chưa tìm thấy Photoshop')
            if pid is None:
                pid = start_photoshop(app)
                if type(pid) is not int or pid <= 0:
                    raise RuntimeError('Không lấy được PID hợp lệ khi khởi động Photoshop')
            crashes = 0
            draft_dir = None
            if config.get('review_draft') is True:
                draft_dir = Path(project).parent / 'Ban nhap - can sua' / directory.name
            expected = 'draft_review' if draft_dir is not None else 'verified'
            allow_hidden = config.get('allow_hidden_draft', True) is not False
            for page_id in config['page_ids']:
                if cancel.exists():
                    update('cancelled', current=None)
                    return
                prev_row = status['pages'].get(page_id)
                if draft_dir is not None and isinstance(prev_row, dict) and prev_row.get('state') == 'draft_review':
                    files = prev_row.get('files') or {}
                    if files and all(Path(fp).is_file() for fp in files.values()):
                        continue
                update(current=page_id)
                try:
                    source = pages[page_id]['input']
                    if not source and config.get('source_dir'):
                        src_root = Path(config['source_dir']).resolve(strict=True)
                        candidate_src = (src_root / page_id).resolve()
                        if not candidate_src.is_relative_to(src_root):
                            raise ValueError('Tên trang vượt khỏi thư mục ảnh nguồn')
                        source = str(candidate_src)
                    if not source:
                        raise ValueError('Cần chỉ định thư mục ảnh nguồn cho project cũ')
                    if draft_dir is None:
                        inspect_res = dispatch({**common, 'operation': 'translation_output_inspect',
                                                'run_id': config['run_id'], 'page_id': page_id, 'input': source})
                        if inspect_res.get('state') == 'verified':
                            cp = dispatch({**common, 'operation': 'translation_output_checkpoint',
                                           'run_id': config['run_id'], 'page_id': page_id,
                                           'input': source, 'revision': inspect_res['revision']})
                            inspect_res['checkpoint'] = cp['path']
                            status['pages'][page_id] = inspect_res
                            update()
                            continue
                        if inspect_res.get('state') in ('attention', 'incomplete'):
                            status['pages'][page_id] = inspect_res
                            update()
                            continue
                    request = {**common, 'run_id': config['run_id'], 'page_id': page_id, 'input': source}
                    if allow_hidden:
                        request['allow_hidden_draft'] = True
                    if draft_dir is not None:
                        request['draft_dir'] = str(draft_dir)
                    while True:
                        if cancel.exists():
                            update('cancelled', current=None)
                            return
                        live_pid = _running_pid(app)
                        if live_pid is None:
                            if crashes >= max_crashes:
                                raise RuntimeError(f'Photoshop thoát quá {max_crashes} lần liên tiếp; dừng phục hồi cho trang này')
                            crashes += 1
                            live_pid = start_photoshop(app)
                        pid = live_pid
                        try:
                            result = _photoshop_page(app, request, directory, cancel, pid=pid)
                            crashes = 0
                            break
                        except _PageTimeoutError:
                            raise
                        except RuntimeError:
                            if cancel.exists():
                                raise
                            # Retry only when Photoshop actually exited mid-page.
                            if _running_pid(app) is not None:
                                raise
                            if crashes >= max_crashes:
                                raise RuntimeError(f'Photoshop thoát quá {max_crashes} lần liên tiếp; dừng phục hồi cho trang này') from None
                            crashes += 1
                            pid = start_photoshop(app)
                except _PageTimeoutError as exc:
                    result = {'state': 'attention', 'reason': str(exc)}
                except (OSError, KeyError, RuntimeError, ValueError) as exc:
                    if cancel.exists():
                        update('cancelled', current=None)
                        return
                    result = {'state': 'attention', 'reason': str(exc)}
                status['pages'][page_id] = result
                if draft_dir is not None:
                    status['report'] = _draft_report(draft_dir, status['pages'])
                update()
            all_verified = all(status['pages'].get(page, {}).get('state') == expected for page in config['page_ids'])
            update('complete' if all_verified else 'attention', current=None)
    except Exception as exc:
        update('cancelled' if cancel.exists() else 'failed', current=None, reason=str(exc))


def run_job(config_path):
    if fcntl is None:
        write_json(config_path.resolve().parent / 'status.json', {
            'state': 'failed', 'reason': 'Cầu nối xuất Photoshop hiện hỗ trợ macOS',
        })
        return
    with config_path.resolve().with_name('job.lock').open('a+b') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        _run_locked(config_path)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('job', type=Path)
    run_job(parser.parse_args().job)


if __name__ == '__main__':
    main()
