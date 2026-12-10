import io
import json
from contextlib import redirect_stderr
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from manga_ai import cli, perf_trace, report, worker_daemon
from manga_ai.translation import providers


CANARY = 'sandbox-key-do-not-log-9182'


class CredentialDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict('os.environ', {providers.DEFAULT_KEY_ENV: CANARY})
        env.start()
        self.addCleanup(env.stop)

    def test_gateway_error_redacts_before_truncating(self):
        profile = {'key_env': providers.DEFAULT_KEY_ENV, 'base_url': 'https://invalid.example',
                   'model': 'mock', 'max_tokens': 10, 'json_mode': True, 'thinking': 'default',
                   'retries': 0, 'timeout': 5}
        payload = json.dumps({'error': {'message': 'x' * 110 + CANARY}}).encode()
        with patch.object(providers, 'urlopen', return_value=io.BytesIO(payload)):
            with self.assertRaises(providers.ProviderJSONError) as err:
                providers.call(profile, 'system', {})
        self.assertIn('[redacted]', str(err.exception))
        self.assertNotIn(CANARY[:10], str(err.exception))

    def test_worker_log_response_support_html_and_python_trace(self):
        with TemporaryDirectory() as td:
            folder = Path(td)
            request, response = folder/'request.json', folder/'response.json'
            request.write_text('{"operation":"test"}')
            log = folder/'draft.json'
            log.write_text(json.dumps({'pages': [{'page': '001.jpg', 'status': 'failed',
                                                   'error': 'upstream said '+CANARY}]}))
            stderr = io.StringIO()
            with patch.object(cli, 'dispatch', side_effect=ValueError(CANARY)), redirect_stderr(stderr):
                self.assertEqual(cli.main(['--request',str(request),'--response',str(response)]),1)
            with patch.object(report, '_report_texts', return_value={}):
                html = report.build_report(None, log)['html']
            trace = folder/'trace.jsonl'
            with perf_trace.use_trace_path(trace):
                perf_trace.record_event('draft', error_code=CANARY, response_body=CANARY)
            with patch.object(cli, 'dispatch', side_effect=ValueError(CANARY)):
                self.assertEqual(worker_daemon.run_job_files(
                    request, response, worker_daemon.MemoryBudgetTracker()), 1)
            worker_log = (folder/'worker.log').read_text()
            for content in (stderr.getvalue(), response.read_text(), Path(html).read_text(), trace.read_text(), worker_log):
                self.assertNotIn(CANARY, content)
                self.assertIn('redacted', content)
