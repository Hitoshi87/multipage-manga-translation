from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import sys
import tempfile
import unittest

from manga_ai import daemon_client, worker_daemon as daemon
from manga_ai.io import read_json, write_json


class WorkerMemoryTests(unittest.TestCase):
    def setUp(self):
        self.caches = {}
        modules = {}
        for module, attr in daemon.SCAN_CACHES + daemon.CLEAN_CACHES + daemon.SHARED_CACHES + daemon.HEAVY_INPAINT_CACHES:
            factory = lru_cache(maxsize=1)(lambda: object())
            setattr(modules.setdefault(module, SimpleNamespace()), attr, factory)
            self.caches[module, attr] = factory
        context = patch.dict(sys.modules, modules)
        context.start()
        self.addCleanup(context.stop)
        for name, value in (('is_low_memory_machine', True), ('current_rss_kib', 2000),
                            ('system_memory_tight', False), ('performance_thread_count', None)):
            context = patch.object(daemon, name, return_value=value)
            setattr(self, name, context.start())
            self.addCleanup(context.stop)

    def load(self, caches):
        return [self.caches[key]() for key in caches]

    def test_scan_reuses_sessions_and_evicts_before_clean(self):
        tracker = daemon.MemoryBudgetTracker()
        tracker.before_dispatch('scan')
        first = self.load(daemon.SCAN_CACHES + daemon.SHARED_CACHES)
        tracker.after_dispatch('scan')
        tracker.before_dispatch('translation_auto_ocr_page')
        self.assertEqual(self.load(daemon.SCAN_CACHES + daemon.SHARED_CACHES), first)
        with patch.object(daemon.gc, 'collect') as collect:
            tracker.before_dispatch('run_engine')
            collect.assert_called_once()
        self.assertTrue(all(self.caches[key].cache_info().currsize == 0 for key in daemon.SCAN_CACHES))
        self.assertTrue(all(self.caches[key].cache_info().currsize == 1 for key in daemon.SHARED_CACHES))
        self.load(daemon.SHARED_CACHES)
        daemon.release_detectors_for_inpaint()
        self.assertTrue(all(self.caches[key].cache_info().currsize == 0 for key in daemon.SHARED_CACHES))
        self.load(daemon.HEAVY_INPAINT_CACHES)
        before = self.load(daemon.HEAVY_INPAINT_CACHES)
        released = tracker.after_dispatch('run_engine')
        self.assertEqual(released, [])
        tracker.before_dispatch('run_engine')
        self.assertEqual(self.load(daemon.HEAVY_INPAINT_CACHES), before)

    def test_stage_change_clears_earlier_clean_models_and_policy_changes_drop_reused_sessions(self):
        tracker = daemon.MemoryBudgetTracker()
        tracker.before_dispatch('model_batch_clean')
        self.load(daemon.CLEAN_CACHES + daemon.HEAVY_INPAINT_CACHES)
        tracker.before_dispatch('scan')
        self.assertTrue(all(self.caches[key].cache_info().currsize == 0 for key in daemon.CLEAN_CACHES + daemon.HEAVY_INPAINT_CACHES))
        self.load(daemon.SCAN_CACHES)
        tracker.before_dispatch('scan', 'cpu')
        self.assertTrue(all(self.caches[key].cache_info().currsize == 0 for key in daemon.SCAN_CACHES))

    def test_clean_uses_twenty_percent_pressure_threshold(self):
        tracker = daemon.MemoryBudgetTracker()
        tracker.before_dispatch('run_engine')
        self.load(daemon.HEAVY_INPAINT_CACHES)
        self.system_memory_tight.reset_mock()
        self.system_memory_tight.side_effect = lambda min_free=25: 22 < min_free
        self.assertEqual(tracker.after_dispatch('run_engine'), [])
        self.system_memory_tight.assert_called_once_with(20)
        self.system_memory_tight.side_effect = lambda min_free=25: 19 < min_free
        self.assertIn('manga_ai.model_preview.lama_session', tracker.after_dispatch('run_engine'))

    def test_inpaint_keeps_shared_detectors_only_within_ram_budget(self):
        self.performance_thread_count.return_value = 6
        self.load(daemon.SCAN_CACHES)
        shared = self.load(daemon.SHARED_CACHES)
        daemon.release_detectors_for_inpaint()
        self.assertTrue(all(self.caches[key].cache_info().currsize == 0 for key in daemon.SCAN_CACHES))
        self.assertEqual(self.load(daemon.SHARED_CACHES), shared)
        self.current_rss_kib.return_value = daemon.MAX_DAEMON_RSS_KIB
        daemon.release_detectors_for_inpaint()
        self.assertTrue(all(self.caches[key].cache_info().currsize == 0 for key in daemon.SHARED_CACHES))

    def test_rss_and_system_pressure_enable_eviction_even_on_large_machines(self):
        self.is_low_memory_machine.return_value = False
        self.assertFalse(daemon.should_constrain_memory())
        for rss, tight in ((daemon.MAX_DAEMON_RSS_KIB, False), (2000, True)):
            with self.subTest(rss=rss, tight=tight):
                tracker = daemon.MemoryBudgetTracker()
                self.current_rss_kib.return_value = 2000
                self.system_memory_tight.return_value = False
                tracker.before_dispatch('scan')
                self.load(daemon.SCAN_CACHES + daemon.CLEAN_CACHES)
                self.current_rss_kib.return_value = rss
                self.system_memory_tight.return_value = tight
                self.assertTrue(daemon.should_constrain_memory())
                self.assertTrue(tracker.before_dispatch('scan'))
                self.assertTrue(all(self.caches[k].cache_info().currsize == 0 for k in daemon.CLEAN_CACHES))
                self.load(daemon.HEAVY_INPAINT_CACHES)
                tracker.after_dispatch('run_engine')
                self.assertTrue(all(self.caches[k].cache_info().currsize == 0 for k in daemon.HEAVY_INPAINT_CACHES))

    def test_failed_clean_still_releases_lama_and_writes_error_response(self):
        with tempfile.TemporaryDirectory() as folder:
            req, res = Path(folder) / 'request.json', Path(folder) / 'response.json'
            write_json(req, {'operation': 'run_engine', 'accel': 'cpu'})
            def fail(payload):
                self.load(daemon.HEAVY_INPAINT_CACHES)
                raise ValueError('inpaint failed')
            with patch('manga_ai.cli.dispatch', side_effect=fail), patch.dict('os.environ'):
                self.assertEqual(daemon.run_job_files(req, res, daemon.MemoryBudgetTracker()), 1)
            self.assertIn('inpaint failed', read_json(res)['error'])
            self.assertTrue((req.parent / 'heartbeat').is_file())
            self.assertTrue(all(self.caches[k].cache_info().currsize == 0 for k in daemon.HEAVY_INPAINT_CACHES))


class DaemonClientTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.script = root / 'manga_typesetter.py'
        job = root / 'work/jobs/a'
        self.req, self.res = job / 'request.json', job / 'response.json'
        write_json(self.req, {'operation': 'list_engines'})
        self.state = root / 'work/daemon.json'

    def test_offline_fallback_claims_job_and_late_daemon_cannot_execute(self):
        with (patch.object(daemon_client, '_enqueue', return_value=False),
              patch.object(daemon_client.subprocess, 'Popen', side_effect=OSError)):
            self.assertFalse(daemon_client.offer_job(self.script, self.req, self.res))
        self.assertFalse(daemon_client.claim_job(self.req))

    def test_lost_http_acknowledgment_does_not_fallback(self):
        def accept(*args):
            self.assertTrue(daemon_client.claim_job(self.req))
            return False
        with (patch.object(daemon_client, '_enqueue', side_effect=accept),
              patch.object(daemon_client.subprocess, 'Popen') as spawn):
            self.assertTrue(daemon_client.offer_job(self.script, self.req, self.res))
        spawn.assert_not_called()

    def test_handoff_uses_fixed_loopback_and_bearer_header(self):
        token = 'a'*48
        write_json(self.state, {'schema': 2, 'host': '127.0.0.1', 'port': 8623, 'token': token,
                               'python': str(Path(sys.executable).resolve())})
        with patch.object(daemon_client.http.client, 'HTTPConnection') as connect:
            connect.return_value.getresponse.return_value.status = 202
            self.assertTrue(daemon_client._enqueue(self.state, self.req, self.res))
        connect.assert_called_once_with('127.0.0.1', 8623, timeout=1.5)
        self.assertEqual(connect.return_value.request.call_args.args[3]['Authorization'], 'Bearer ' + token)
