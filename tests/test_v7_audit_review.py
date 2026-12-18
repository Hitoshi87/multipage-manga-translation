"""Regression tests for the 5 findings from the V7 audit review."""
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from manga_ai.cli import dispatch, main
from manga_ai.io import write_json
from manga_ai.translation import autopilot, service
from manga_ai.ui_capabilities import WORKFLOW_PRESETS


class V7AuditReviewTests(unittest.TestCase):
    def _make_project(self, tmp, pages=3, group_size=1):
        root = Path(tmp)
        project = root / 'project.json'
        service.save_profile(project, {
            'group_size': group_size,
            'vision_mode': 'off',
            'dialogue_review': False,
            'input_price_per_million': 1.0,
            'output_price_per_million': 2.0,
        })
        for n in range(1, pages + 1):
            pdir = root / f'p{n}'
            pdir.mkdir()
            (pdir / 'original.png').write_bytes(b'img' + bytes([n]))
            write_json(pdir / 'manifest.json', {
                'schema': 1, 'width': 100, 'height': 100,
                'regions': [{
                    'id': 'B001', 'box': [1, 1, 20, 20], 'safe': [1, 1, 20, 20],
                    'fill': [255, 255, 255], 'auto_clean': False, 'source': f'こんにちは{n}',
                }],
            })
            service.index_page(project, pdir / 'manifest.json', f'{n:03d}.png', n)
        return project

    @staticmethod
    def _ok(profile, prompt, payload):
        rows = [{'id': x['id'], 'vi': 'Xin chào', 'flags': []} for x in payload['segments']]
        return json.dumps({'translations': rows}), {
            'usage': {'prompt_tokens': 100, 'completion_tokens': 20},
            'latency_ms': 2000,
            'model_returned': 'm',
        }

    @staticmethod
    def _last_json(text):
        dec = json.JSONDecoder()
        idx = 0
        last = None
        while idx < len(text):
            while idx < len(text) and text[idx].isspace():
                idx += 1
            if idx >= len(text):
                break
            last, idx = dec.raw_decode(text, idx)
        return last

    def test_autopilot_distinguishes_queue_done_from_all_completed_and_cli_exit_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = self._make_project(tmp, pages=3, group_size=1)

            def fail_second(profile, prompt, payload):
                if payload['segments'][0]['jp'].endswith('2'):
                    return '{', {'finish_reason': 'stop'}
                return self._ok(profile, prompt, payload)

            out, err = io.StringIO(), io.StringIO()
            with (patch.object(service, 'call_provider', side_effect=fail_second),
                  patch('manga_ai.translation.autopilot.time.sleep', lambda _: None),
                  patch('manga_ai.translation.shorten.auto_shorten') as shorten_mock,
                  patch('sys.stdout', out), patch('sys.stderr', err)):
                code = main(['translate', '--project', str(project), '--max-attempts', '2', '--no-exclude'])
            self.assertEqual(code, 4, 'CLI must not return 0 when groups are parked')
            shorten_mock.assert_not_called()
            report = self._last_json(out.getvalue())
            self.assertTrue(report['done'])
            self.assertTrue(report['queue_done'])
            self.assertFalse(report['all_completed'])
            self.assertEqual(report['status'], 'completed_with_failures')
            self.assertEqual(len(report['parked']), 1)
            self.assertIn(report['parked'][0]['group_id'], err.getvalue())
            self.assertIn('--retry-parked', err.getvalue())

            # Retry parked group -> exits 0 and marks all_completed=True.
            out2, err2 = io.StringIO(), io.StringIO()
            with (patch.object(service, 'call_provider', side_effect=self._ok),
                  patch('sys.stdout', out2), patch('sys.stderr', err2)):
                code2 = main(['translate', '--project', str(project), '--max-attempts', '2',
                              '--no-exclude', '--no-shorten', '--retry-parked'])
            self.assertEqual(code2, 0)
            rep2 = self._last_json(out2.getvalue())
            self.assertTrue(rep2['all_completed'])
            self.assertEqual(rep2['status'], 'completed')
            self.assertEqual(rep2['parked'], [])
            self.assertIn('[MMT] Cấu hình dịch thực tế:', err2.getvalue())

        # Aborted (systemic error) returns 3.
        with tempfile.TemporaryDirectory() as tmp:
            project = self._make_project(tmp, pages=1, group_size=1)
            out3, err3 = io.StringIO(), io.StringIO()
            with (patch.object(service, 'call_provider', side_effect=ValueError('API HTTP 401')),
                  patch('sys.stdout', out3), patch('sys.stderr', err3)):
                code3 = main(['translate', '--project', str(project), '--no-exclude', '--no-shorten'])
            self.assertEqual(code3, 3)
            rep3 = self._last_json(out3.getvalue())
            self.assertFalse(rep3['done'])
            self.assertFalse(rep3['all_completed'])
            self.assertEqual(rep3['status'], 'aborted')

    def test_estimate_only_with_preset_never_mutates_project_and_projects_in_memory(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = self._make_project(tmp, pages=3, group_size=1)
            with patch.object(service, 'call_provider', side_effect=self._ok):
                run = service.prepare(project)['data']
                service.run_group(project, run['id'], run['groups'][0]['id'])

            before_bytes = project.read_bytes()
            before_files = sorted(p.name for p in project.parent.iterdir())
            out, err = io.StringIO(), io.StringIO()
            with patch('sys.stdout', out), patch('sys.stderr', err):
                code = main(['translate', '--project', str(project), '--preset', 'quality', '--estimate-only'])
            self.assertEqual(code, 0)
            est = json.loads(out.getvalue())
            self.assertFalse(est['saved'])
            self.assertEqual(est['preset'], 'quality')
            self.assertEqual(est['groups'], 1)
            self.assertEqual(est['current_run']['groups'], 3)
            self.assertEqual(est['projected_profile']['group_size'], 15)
            self.assertEqual(est['projected_profile']['vision_mode'], 'page')
            self.assertTrue(est['warnings'])
            self.assertEqual(project.read_bytes(), before_bytes, 'estimate-only must not modify project.json')
            self.assertEqual(sorted(p.name for p in project.parent.iterdir()), before_files,
                             'estimate-only must not leave lock files behind')
            state = service.load(project)
            self.assertEqual(len(state['profiles']), 1)
            self.assertEqual(state['profiles'][0]['values']['group_size'], 1)

            # RPC translation_estimate with preset is also strictly read-only.
            rpc_est = dispatch({'operation': 'translation_estimate', 'project': str(project), 'preset': 'fast'})
            self.assertFalse(rpc_est['saved'])
            self.assertEqual(rpc_est['projected_profile']['group_size'], 25)
            self.assertEqual(project.read_bytes(), before_bytes)

        # Works read-only with a preset even before any run exists.
        with tempfile.TemporaryDirectory() as tmp:
            project = self._make_project(tmp, pages=2, group_size=1)
            before = project.read_bytes()
            est = autopilot.estimate(project, preset='balanced')
            self.assertFalse(est['saved'])
            self.assertEqual(est['groups'], 1)
            self.assertIsNone(est['current_run'])
            self.assertEqual(project.read_bytes(), before)

    def test_presets_scan_defaults_and_effective_config_banner(self):
        self.assertEqual(WORKFLOW_PRESETS['balanced']['engine'], '1107')
        for name in ('fast', 'balanced', 'quality'):
            self.assertEqual(WORKFLOW_PRESETS[name]['lang'], 'jpn_vert')
            self.assertEqual(WORKFLOW_PRESETS[name]['psm'], 5)

        listed = dispatch({'operation': 'list_presets'})
        self.assertIn('entrypoint_defaults', listed)
        self.assertIn('cli_scan_no_preset', listed['entrypoint_defaults'])

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            img = root / '001.png'
            img.write_bytes(b'x')

            # With --preset balanced -> jpn_vert, psm=5, ai, koharu, koharu_highres.
            out, err = io.StringIO(), io.StringIO()
            with (patch('manga_ai.engine.analyse', return_value={'manifest': 'm', 'regions': []}) as spy,
                  patch('sys.stdout', out), patch('sys.stderr', err)):
                self.assertEqual(main(['scan', str(img), '--out', str(root / 'o1'), '--preset', 'balanced']), 0)
            self.assertEqual(spy.call_args.args[2], 'jpn_vert')
            self.assertEqual(spy.call_args.args[4], 5)
            self.assertEqual(spy.call_args.kwargs['detector'], 'ai')
            self.assertEqual(spy.call_args.kwargs['layout'], 'koharu')
            self.assertEqual(spy.call_args.kwargs['detail'], 'koharu_highres')
            self.assertIn('[MMT] Cấu hình quét thực tế:', out.getvalue())
            self.assertIn('clean_engine=1107', out.getvalue())
            self.assertEqual(err.getvalue(), '')

            # With --preset balanced --lang eng -> overrides lang=eng and psm=11.
            with patch('manga_ai.engine.analyse', return_value={'manifest': 'm', 'regions': []}) as spy2:
                self.assertEqual(main(['scan', str(img), '--out', str(root / 'o2'), '--preset', 'balanced', '--lang', 'eng']), 0)
            self.assertEqual(spy2.call_args.args[2], 'eng')
            self.assertEqual(spy2.call_args.args[4], 11)

            # Without --preset -> safe lightweight fallback + explicit stderr notice.
            out3, err3 = io.StringIO(), io.StringIO()
            with (patch('manga_ai.engine.analyse', return_value={'manifest': 'm', 'regions': []}) as spy3,
                  patch('sys.stdout', out3), patch('sys.stderr', err3)):
                self.assertEqual(main(['scan', str(img), '--out', str(root / 'o3')]), 0)
            self.assertEqual(spy3.call_args.args[2], 'eng')
            self.assertEqual(spy3.call_args.args[4], 11)
            self.assertEqual(spy3.call_args.kwargs['detector'], 'opencv')
            self.assertIn('--preset balanced', err3.getvalue())

    def test_desktop_environment_reports_readiness_and_missing_font_warning(self):
        report = dispatch({'operation': 'desktop_environment', 'fonts': ['__NoSuchComicFontXYZ__']})
        self.assertIn('ready', report)
        self.assertIn('engines_ready', report)
        self.assertIn('engines_total', report)
        self.assertGreaterEqual(report['engines_total'], 3)
        if report['missing_fonts']:
            self.assertIn('__NoSuchComicFontXYZ__', report['missing_fonts'])
            self.assertTrue(any('__NoSuchComicFontXYZ__' in w for w in report['warnings']))


if __name__ == '__main__':
    unittest.main()
