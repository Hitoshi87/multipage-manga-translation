"""Unit tests for manga_ai.desktop_export (P1 supervisor/cancel/restart fixes + queue flow)."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from manga_ai import desktop_export
from manga_ai import photoshop_supervisor
from manga_ai.io import read_json, write_json


def _valid_render():
    return {
        'version': 1,
        'previewOnly': False,
        'pdfLayers': True,
        'formats': ['pdf'],
        'color': 0,
        'alreadyClean': False,
        'typography': {
            'fonts': {'dialogue': 'FontA', 'box': 'FontB', 'shout': 'FontC'},
        },
    }


def _make_app(root, name='Adobe Photoshop 2025.app'):
    app = root / name
    app.mkdir(parents=True, exist_ok=True)
    return app


def _make_job(root, page_ids, *, review_draft=False, app=None, extra=None):
    project = root / 'project.json'
    write_json(project, {'schema': 1})
    src_dir = root / 'raw'
    src_dir.mkdir(exist_ok=True)
    for pid in page_ids:
        (src_dir / pid).write_bytes(b'fake')
    job_dir = root / 'job'
    job_dir.mkdir(exist_ok=True)
    cfg = {
        'project': str(project),
        'run_id': 'run-1',
        'page_ids': list(page_ids),
        'render': _valid_render(),
        'source_dir': str(src_dir),
    }
    if app is not None:
        cfg['photoshop'] = str(app)
    if review_draft:
        cfg['review_draft'] = True
    if extra:
        cfg.update(extra)
    cfg_path = job_dir / 'config.json'
    write_json(cfg_path, cfg)
    return cfg_path, job_dir, project, src_dir


def _fake_dispatch(page_ids, src_dir):
    def _fn(req):
        op = req['operation']
        if op == 'translation_output_desktop_project':
            return {
                'runs': [{'id': 'run-1'}],
                'pages': [{'page_id': p, 'input': str(src_dir / p)} for p in page_ids],
            }
        if op == 'translation_output_preflight':
            return {'ok': True}
        if op == 'translation_output_inspect':
            return {'state': 'ready', 'revision': 'rev-1'}
        raise AssertionError(f'Unexpected dispatch op: {op}')
    return _fn


class DesktopExportValidateTests(unittest.TestCase):
    def test_validate_accepts_valid_and_rejects_bad_configs(self):
        good = {'render': _valid_render(), 'page_ids': ['001.jpg', '002.png']}
        desktop_export._validate(good)

        for bad in (
            None,
            {},
            {'render': {**_valid_render(), 'previewOnly': True}, 'page_ids': ['001.jpg']},
            {'render': {**_valid_render(), 'pdfLayers': False}, 'page_ids': ['001.jpg']},
            {'render': {**_valid_render(), 'formats': ['png']}, 'page_ids': ['001.jpg']},
            {'render': {**_valid_render(), 'formats': []}, 'page_ids': ['001.jpg']},
            {'render': {**_valid_render(), 'color': 3}, 'page_ids': ['001.jpg']},
            {'render': {**_valid_render(), 'alreadyClean': 1}, 'page_ids': ['001.jpg']},
            {'render': {**_valid_render(), 'typography': {'fonts': {'dialogue': 'A'}}}, 'page_ids': ['001.jpg']},
            {'render': _valid_render(), 'page_ids': ['../escape.jpg']},
            {'render': _valid_render(), 'page_ids': ['sub/001.jpg']},
            {'render': _valid_render(), 'page_ids': ['']},
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    desktop_export._validate(bad)


class DesktopExportPageTests(unittest.TestCase):
    def test_photoshop_page_uses_separate_attempt_cancel_and_preserves_user_cancel(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            user_cancel = root / 'cancel'
            seen = {}

            def fake_launch(app, wrapper, *, started, cancel, attempt_cancel=None, pid=None, **kw):
                seen['cancel'] = cancel
                seen['attempt_cancel'] = attempt_cancel
                seen['wrapper'] = wrapper.read_text(encoding='utf-8')
                seen['pid'] = pid
                self.assertIsNotNone(attempt_cancel)
                self.assertNotEqual(attempt_cancel, cancel)
                # Simulate stall touching attempt_cancel, never user cancel.
                attempt_cancel.touch()
                return SimpleNamespace(stalled=True, startup_timed_out=False, stderr='')

            with patch.object(desktop_export, 'launch_attempt', side_effect=fake_launch):
                with self.assertRaises(desktop_export._PageTimeoutError):
                    desktop_export._photoshop_page(
                        '/Applications/Adobe Photoshop 2025.app',
                        {'page_id': '001.jpg', 'cancel': str(user_cancel)},
                        root, user_cancel, pid=42,
                    )
            self.assertEqual(seen['pid'], 42)
            self.assertIn('MMT_DESKTOP_ATTEMPT_CANCEL', seen['wrapper'])
            self.assertFalse(user_cancel.exists(), 'stall must not create user cancel marker')
            self.assertTrue(seen['attempt_cancel'].exists(), 'timed-out attempt_cancel stays for late Apple Events')

    def test_supervisor_launch_attempt_touches_attempt_cancel_on_timeout_not_user_cancel(self):
        class PendingProc:
            returncode = None
            def poll(self):
                return self.returncode
            def terminate(self):
                self.returncode = -15
            def communicate(self, timeout=None):
                return '', ''

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            started = root / 'started'
            user_cancel = root / 'cancel'
            attempt_cancel = root / 'attempt_cancel'
            with (patch.object(photoshop_supervisor.subprocess, 'Popen', return_value=PendingProc()),
                  patch.object(photoshop_supervisor, 'process_alive', return_value=True),
                  patch.object(photoshop_supervisor, 'process_rss_kib', return_value=0),
                  patch.object(photoshop_supervisor, 'system_free_percent', return_value=None),
                  patch.object(photoshop_supervisor, 'system_swap_used_mib', return_value=None)):
                res = photoshop_supervisor.launch_attempt(
                    '/Photoshop.app', '/wrapper.jsx', started=started,
                    cancel=user_cancel, attempt_cancel=attempt_cancel, pid=11, startup_timeout=0,
                )
            self.assertTrue(res.startup_timed_out)
            self.assertTrue(attempt_cancel.exists())
            self.assertFalse(user_cancel.exists())


class DesktopExportRunLockedTests(unittest.TestCase):
    def _run(self, cfg_path, root, *, dispatch_fn, select_side_effect=None, start_side_effect=None,
             page_side_effect=None, max_crashes=3):
        home = root / 'home'
        home.mkdir(exist_ok=True)
        with (patch.object(desktop_export.sys, 'platform', 'darwin'),
              patch.object(desktop_export.Path, 'home', return_value=home),
              patch.object(desktop_export, 'dispatch', side_effect=dispatch_fn),
              patch.object(desktop_export, 'select_process', side_effect=select_side_effect) as m_sel,
              patch.object(desktop_export, 'start_photoshop', side_effect=start_side_effect) as m_start,
              patch.object(desktop_export, '_photoshop_page', side_effect=page_side_effect) as m_page):
            desktop_export._run_locked(cfg_path, max_crashes=max_crashes)
            return read_json(cfg_path.with_name('status.json')), m_sel, m_start, m_page

    def test_start_photoshop_int_pid_passed_and_errors_not_swallowed(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            app = _make_app(root)
            cfg, _, _, src = _make_job(root, ['001.jpg'], app=app)
            app_str = str(app.resolve())
            seen_pids = []
            state = {'pid': None}

            def sel(path=None):
                if state['pid'] is None:
                    raise RuntimeError('Cần đúng một Photoshop đang chạy; tìm thấy 0')
                return (state['pid'], app_str)

            def start(path):
                state['pid'] = 12
                return 12

            def page(a, req, d, c, *, pid=None, **kw):
                seen_pids.append(pid)
                return {'state': 'verified'}

            status, _, m_start, _ = self._run(cfg, root, dispatch_fn=_fake_dispatch(['001.jpg'], src),
                                              select_side_effect=sel, start_side_effect=start, page_side_effect=page)
            self.assertEqual(status['state'], 'complete')
            self.assertEqual(seen_pids, [12])
            m_start.assert_called_once()

            # Error from start_photoshop surfaces as failed with the real reason.
            state['pid'] = None
            cfg.with_name('status.json').unlink()
            status2, _, _, m_page2 = self._run(
                cfg, root, dispatch_fn=_fake_dispatch(['001.jpg'], src),
                select_side_effect=sel,
                start_side_effect=RuntimeError('Có Photoshop khác đang chạy; không tự mở thêm phiên bản.'),
                page_side_effect=page,
            )
            self.assertEqual(status2['state'], 'failed')
            self.assertIn('Có Photoshop khác đang chạy', status2['reason'])
            m_page2.assert_not_called()

    def test_pid_re_resolved_after_restart_and_crash_limit_marks_attention(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            app = _make_app(root)
            cfg, _, _, src = _make_job(root, ['001.jpg', '002.jpg'], app=app)
            app_str = str(app.resolve())
            current = {'pid': 100}
            seen = []

            def sel(path=None):
                if current['pid'] is None:
                    raise RuntimeError('Cần đúng một Photoshop đang chạy; tìm thấy 0')
                return (current['pid'], app_str)

            def start(path):
                current['pid'] = 200
                return 200

            def page(a, req, d, c, *, pid=None, **kw):
                seen.append((req['page_id'], pid))
                if req['page_id'] == '001.jpg':
                    # Photoshop crashes right after page 1 succeeds.
                    current['pid'] = None
                return {'state': 'verified'}

            status, _, m_start, _ = self._run(cfg, root, dispatch_fn=_fake_dispatch(['001.jpg', '002.jpg'], src),
                                              select_side_effect=sel, start_side_effect=start, page_side_effect=page)
            self.assertEqual(status['state'], 'complete')
            self.assertEqual(seen, [('001.jpg', 100), ('002.jpg', 200)])
            m_start.assert_called_once()

            # Repeated mid-page crash hits max_crashes and marks page attention with clear reason.
            cfg.with_name('status.json').unlink()
            current['pid'] = 300

            def crash_start(path):
                current['pid'] = 301
                return 301

            def crash_page(a, req, d, c, *, pid=None, **kw):
                current['pid'] = None
                raise RuntimeError('Photoshop chưa ghi phản hồi xuất trang')

            status2, _, _, _ = self._run(cfg, root, dispatch_fn=_fake_dispatch(['001.jpg', '002.jpg'], src),
                                         select_side_effect=sel, start_side_effect=crash_start,
                                         page_side_effect=crash_page, max_crashes=1)
            self.assertEqual(status2['state'], 'attention')
            self.assertEqual(status2['pages']['001.jpg']['state'], 'attention')
            self.assertIn('thoát quá 1 lần', status2['pages']['001.jpg']['reason'])

    def test_stall_marks_single_page_attention_and_continues_while_user_cancel_stops_job(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            app = _make_app(root)
            cfg, job_dir, _, src = _make_job(root, ['001.jpg', '002.jpg'], app=app)
            app_str = str(app.resolve())
            sel = lambda path=None: (55, app_str)

            def stall_first(a, req, d, c, *, pid=None, **kw):
                if req['page_id'] == '001.jpg':
                    raise desktop_export._PageTimeoutError('Photoshop bị treo quá thời gian chờ khi xuất trang')
                return {'state': 'verified'}

            status, _, _, _ = self._run(cfg, root, dispatch_fn=_fake_dispatch(['001.jpg', '002.jpg'], src),
                                        select_side_effect=sel, page_side_effect=stall_first)
            self.assertEqual(status['state'], 'attention')
            self.assertEqual(status['pages']['001.jpg']['state'], 'attention')
            self.assertEqual(status['pages']['002.jpg']['state'], 'verified')
            self.assertFalse((job_dir / 'cancel').exists())

            # Explicit user cancel stops the job with state='cancelled'.
            (job_dir / 'status.json').unlink()
            (job_dir / 'cancel').touch()
            status_c, _, _, m_page = self._run(cfg, root, dispatch_fn=_fake_dispatch(['001.jpg', '002.jpg'], src),
                                               select_side_effect=sel, page_side_effect=stall_first)
            self.assertEqual(status_c['state'], 'cancelled')
            m_page.assert_not_called()

    def test_draft_flow_writes_report_and_resumes_completed_pages(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            app = _make_app(root)
            cfg, job_dir, project, src = _make_job(root, ['001.jpg', '002.jpg'], app=app, review_draft=True)
            app_str = str(app.resolve())
            sel = lambda path=None: (77, app_str)
            draft_out = project.parent / 'Ban nhap - can sua' / job_dir.name
            draft_out.mkdir(parents=True)
            f1 = draft_out / '001.pdf'
            f2 = draft_out / '002.pdf'
            f1.write_bytes(b'%PDF')
            write_json(job_dir / 'status.json', {
                'state': 'attention',
                'pages': {'001.jpg': {'state': 'draft_review', 'files': {'pdf': str(f1)}, 'regions': []}},
            })
            called = []

            def run_draft(a, req, d, c, *, pid=None, **kw):
                called.append(req['page_id'])
                f2.write_bytes(b'%PDF')
                return {'state': 'draft_review', 'files': {'pdf': str(f2)}, 'regions': [{'id': 'B001', 'reasons': ['x']}]}

            status, _, _, _ = self._run(cfg, root, dispatch_fn=_fake_dispatch(['001.jpg', '002.jpg'], src),
                                        select_side_effect=sel, page_side_effect=run_draft)
            self.assertEqual(called, ['002.jpg'], 'already-exported draft page is skipped on resume')
            self.assertEqual(status['state'], 'complete')
            report_path = Path(status['report'])
            self.assertTrue(report_path.is_file())
            self.assertIn('002.pdf', report_path.read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
