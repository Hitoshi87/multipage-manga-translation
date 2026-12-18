"""Run the desktop export queue using the existing JSON and Photoshop bridges."""

import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from .cli import dispatch
from .io import read_json, write_json
from .photoshop_supervisor import fcntl, launch_attempt, photoshop_processes

ROOT = Path(__file__).resolve().parents[1]


def _validate(config):
    render = config['render']
    if (render.get('version') != 1 or render.get('previewOnly') is not False
            or render.get('pdfLayers') is not True
            or not set(render['formats']) <= {'pdf', 'psd'}
            or type(render.get('color')) is not int or render['color'] not in (0, 1, 2)
            or type(render.get('alreadyClean')) is not bool):
        raise ValueError('Cấu hình xuất editable không hợp lệ')
    typography = render['typography']
    if not all(typography['fonts'].get(role) for role in ('dialogue', 'box', 'shout')):
        raise ValueError('Thiếu font cho các vai chữ')


def _photoshop_page(app, request, directory):
    with TemporaryDirectory(prefix='page-', dir=directory) as scratch:
        folder = Path(scratch)
        job, response, wrapper = (folder / name for name in ('request.json', 'response.json', 'launch.jsx'))
        write_json(job, request)
        variables = {
            'MMT_DESKTOP_REQUEST': str(job),
            'MMT_DESKTOP_RESPONSE': str(response),
        }
        wrapper.write_text(''.join(
            '$.global.' + key + '=' + json.dumps(value, ensure_ascii=True) + ';\n'
            for key, value in variables.items()
        ) + '$.evalFile(new File(' + json.dumps(str(ROOT / 'scripts' / 'desktop_export.jsx'),
                                                 ensure_ascii=True) + '));\n', encoding='utf-8')
        result = launch_attempt(app, wrapper)
        if not response.is_file():
            raise RuntimeError(result.stderr.strip() or 'Photoshop chưa ghi phản hồi xuất trang')
        envelope = read_json(response)
        if not envelope['ok']:
            raise ValueError(envelope['error'])
        return envelope['result']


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


def _run_locked(config_path):
    directory = config_path.resolve(strict=True).parent
    config = read_json(config_path)
    status_path = directory / 'status.json'
    cancel = directory / 'cancel'
    status = {'state': 'running', 'pages': {}, 'current': None}
    previous = read_json(status_path) if status_path.is_file() else {}
    status['pages'].update(previous.get('pages', {}))

    def update(state='running', **values):
        status.update(values, state=state)
        write_json(status_path, status)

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
            if config.get('photoshop'):
                app = str(Path(config['photoshop']).resolve(strict=True))
                if not app.endswith('.app'):
                    raise ValueError('Chọn đường dẫn gói ứng dụng Photoshop')
            else:
                processes = photoshop_processes()
                if len(processes) > 1:
                    raise ValueError('Chọn một bản Photoshop khi có nhiều phiên đang chạy')
                chosen = processes[0] if processes else None
                candidates = sorted(Path('/Applications').glob('Adobe Photoshop*/Adobe Photoshop*.app'))
                app = chosen[1] if chosen else str(candidates[-1]) if candidates else None
            if not app:
                raise ValueError('Chưa tìm thấy Photoshop')
            draft_dir = None
            if config.get('review_draft') is True:
                draft_dir = Path(project).parent / 'Ban nhap - can sua' / directory.name
            for page_id in config['page_ids']:
                if cancel.exists():
                    update('cancelled', current=None)
                    return
                update(current=page_id)
                try:
                    source = pages[page_id]['input']
                    if not source and config.get('source_dir'):
                        source = str(Path(config['source_dir']).resolve(strict=True) / page_id)
                    if not source:
                        raise ValueError('Cần chỉ định thư mục ảnh nguồn cho project cũ')
                    request = {**common, 'run_id': config['run_id'], 'page_id': page_id, 'input': source}
                    if config.get('allow_hidden_draft') is True:
                        request['allow_hidden_draft'] = True
                    if draft_dir is not None:
                        request['draft_dir'] = str(draft_dir)
                    result = _photoshop_page(app, request, directory)
                except (OSError, KeyError, RuntimeError, ValueError) as exc:
                    if cancel.exists():
                        update('cancelled', current=None)
                        return
                    result = {'state': 'attention', 'reason': str(exc)}
                status['pages'][page_id] = result
                if draft_dir is not None:
                    status['report'] = _draft_report(draft_dir, status['pages'])
                update()
            expected = 'draft_review' if draft_dir is not None else 'verified'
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
