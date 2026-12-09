import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from manga_ai import cli, magi_layout, perf_trace, worker_daemon


class P1PerfTraceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.trace_path = Path(self.tmp.name) / 'trace.jsonl'
        self._old_env = os.environ.pop('MMT_PERF_TRACE', None)
        magi_layout._load_model.cache_clear()
        magi_layout.reset_magi_stats()

    def tearDown(self):
        magi_layout._load_model.cache_clear()
        magi_layout.reset_magi_stats()
        if self._old_env is not None:
            os.environ['MMT_PERF_TRACE'] = self._old_env
        else:
            os.environ.pop('MMT_PERF_TRACE', None)
        self.tmp.cleanup()

    def test_disabled_by_default_creates_no_file(self):
        self.assertFalse(perf_trace.is_enabled())
        with perf_trace.trace_span('noop_stage'):
            pass
        self.assertIsNone(perf_trace.record_event('noop_stage', elapsed_ms=1.0))
        self.assertFalse(self.trace_path.exists())

    def test_privacy_sanitizer_drops_dialogue_images_and_secrets(self):
        with perf_trace.use_trace_path(self.trace_path):
            rec = perf_trace.record_event(
                'backend_processing',
                run_id='run_1',
                page_id='005.jpg',
                request_id='req_1',
                elapsed_ms=12.3456,
                dialogue='Bí mật thoại truyện',
                jp='秘密のセリフ',
                vi='Bản dịch bí mật',
                api_key='sk-secret-value-never-log',
                prompt='system prompt content',
            )
            self.assertIsNotNone(rec)
        raw = self.trace_path.read_text(encoding='utf-8')
        for forbidden in ('Bí mật', '秘密', 'sk-secret', 'system prompt', 'dialogue', 'api_key', 'prompt'):
            self.assertNotIn(forbidden, raw)
        parsed = json.loads(raw.strip())
        self.assertEqual(parsed['run_id'], 'run_1')
        self.assertEqual(parsed['page_id'], '005.jpg')
        self.assertEqual(parsed['request_id'], 'req_1')
        self.assertAlmostEqual(parsed['elapsed_ms'], 12.346, places=3)

    def test_magi_cold_start_vs_cache_hit_vs_reload_after_eviction(self):
        fake_net = object()
        calls = {'n': 0}

        def fake_load():
            calls['n'] += 1
            return fake_net

        # Patch underlying cached loader while keeping lru_cache semantics.
        cached_fake = magi_layout.lru_cache(maxsize=1)(fake_load)
        with patch.object(magi_layout, '_load_model', cached_fake):
            magi_layout.model.cache_info = cached_fake.cache_info
            with perf_trace.use_trace_path(self.trace_path):
                # 1st call: process cold start
                self.assertIs(magi_layout.model(), fake_net)
                # 2nd call: cache hit
                self.assertIs(magi_layout.model(), fake_net)
                # Evict via daemon stage switch (clean evicts SCAN_CACHES including magi_layout.model)
                rel = worker_daemon.release_models(keep_stage='clean')
                self.assertIn('manga_ai.magi_layout.model', rel['released'])
                # 3rd call: reload after eviction
                self.assertIs(magi_layout.model(), fake_net)

                stats = magi_layout.magi_stats()
                self.assertEqual(stats['loads'], 2)
                self.assertEqual(stats['process_cold_starts'], 1)
                self.assertEqual(stats['reloads_after_eviction'], 1)
                self.assertEqual(stats['evictions'], 1)
                self.assertEqual(stats['cache_hits'], 1)
                self.assertEqual(stats['cache_misses'], 2)
        # Restore original cache_info binding
        magi_layout.model.cache_info = magi_layout._load_model.cache_info

        summary = perf_trace.summarize_trace(self.trace_path)
        self.assertEqual(summary['magi']['process_cold_starts'], 1)
        self.assertEqual(summary['magi']['reloads_after_eviction'], 1)
        self.assertEqual(summary['magi']['cache_hits'], 1)
        self.assertEqual(summary['magi']['cache_misses'], 2)
        self.assertIn('daemon_model_eviction', summary['stages'])

    def test_cli_dispatch_records_request_correlation_and_summarize(self):
        with patch.object(cli, '_dispatch', return_value={'ok': True}):
            res = cli.dispatch({
                'operation': 'doctor',
                'request_id': 'req_test_42',
                'run_id': 'run_x',
                'page_id': '005.jpg',
                'perf_trace': str(self.trace_path),
            })
        self.assertEqual(res, {'ok': True})

        # Append matching Photoshop-side rpc_request event to verify correlation.
        with self.trace_path.open('a', encoding='utf-8') as f:
            f.write(json.dumps({
                'ts_mono_ms': 100.0,
                'process': 'photoshop',
                'event': 'span',
                'stage': 'rpc_request',
                'request_id': 'req_test_42',
                'operation': 'doctor',
                'wall_ms': 150.0,
                'wait_ms': 140.0,
                'poll_count': 2,
                'ok': True,
            }) + '\n')

        summary = perf_trace.summarize_trace(self.trace_path)
        self.assertEqual(summary['rpc_correlation']['paired_requests'], 1)
        self.assertGreater(summary['rpc_correlation']['bridge_overhead_p50_ms'], 0.0)
        self.assertEqual(summary['stages']['backend_processing']['count'], 1)


if __name__ == '__main__':
    unittest.main()
