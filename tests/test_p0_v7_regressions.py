"""Regression tests for the 6 P0 release blockers fixed on feat/v7-upgrade."""
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import json
import os
import sys
import unittest
from unittest.mock import patch

import cv2
import numpy as np
from PIL import Image

from manga_ai import engine, worker_daemon as daemon
from manga_ai.clean_layers import protect_opaque_balloons
from manga_ai.cli import dispatch
from manga_ai.io import write_json
from manga_ai.runtime import resources
from manga_ai.translation import autopilot, providers, service, story_retrieval
from manga_ai.translation.series_memory import Position, Target


class _FakeHTTPResponse:
    def __init__(self, payload, status=200):
        self._buf = json.dumps(payload).encode('utf-8')
        self.status = status
        self._pos = 0

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read1(self, n):
        if self._pos >= len(self._buf):
            return b''
        chunk = self._buf[self._pos:self._pos + n]
        self._pos += len(chunk)
        return chunk


class MarginClipRegressionTests(unittest.TestCase):
    def test_white_margin_only_clip_stays_in_applied_while_pale_artwork_goes_to_review(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Pure white canvas outside the bubble border (white margin clip).
            gray = np.full((400, 500), 255, np.uint8)
            cv2.ellipse(gray, (280, 200), (120, 140), 0, 0, 360, 20, 3)
            Image.fromarray(gray).save(root / 'original.png')
            overlay = np.zeros((400, 500, 4), np.uint8)
            overlay[180:190, 110:120] = [255, 255, 255, 255]  # white margin outside border
            overlay[180:190, 260:270] = [255, 255, 255, 255]  # inside balloon
            Image.fromarray(overlay).save(root / 'overlay.png')
            region = {'id': 'B001', 'box': [90, 55, 315, 290], 'detector': 'ai_balloon', 'auto_clean': True}
            result = {'overlay': str(root / 'overlay.png'), 'applied': ['B001']}
            protect_opaque_balloons(result, root / 'manifest.json', {'B001': region})
            saved = np.asarray(Image.open(root / 'overlay.png'))
            self.assertEqual(int(saved[180:190, 110:120, 3].sum()), 0)
            self.assertIn('B001', result['applied'])
            self.assertNotIn('B001', result.get('review_ids', []))
            self.assertEqual(result.get('margin_clipped_ids'), ['B001'])
            self.assertNotIn('ink_clipped_ids', result)

            # Pale artwork (gray=210 < 235) outside border must still be routed to review.
            gray2 = np.full((400, 500), 210, np.uint8)
            cv2.ellipse(gray2, (280, 200), (120, 140), 0, 0, 360, 255, -1)
            cv2.ellipse(gray2, (280, 200), (120, 140), 0, 0, 360, 20, 3)
            Image.fromarray(gray2).save(root / 'original.png')
            Image.fromarray(overlay).save(root / 'overlay.png')
            result2 = {'overlay': str(root / 'overlay.png'), 'applied': ['B001']}
            protect_opaque_balloons(result2, root / 'manifest.json', {'B001': region})
            self.assertNotIn('B001', result2['applied'])
            self.assertIn('B001', result2['review_ids'])
            self.assertNotIn('margin_clipped_ids', result2)


class ProviderModelMatchRegressionTests(unittest.TestCase):
    def test_models_match_prefixes_snapshots_tags_and_rejects_downgrades(self):
        for req, ret in (
            ('openai/gpt-4o', 'gpt-4o'),
            ('gpt-4o', 'openai/gpt-4o-2024-11-20'),
            ('anthropic/claude-sonnet-4', 'vertex/claude-sonnet-4-20250514'),
            ('google/gemini-2.5-pro:free', 'gemini-2.5-pro-preview-05-06'),
            ('deepseek/deepseek-chat:nitro', 'deepseek-chat-001'),
            ('Qwen/Qwen2.5-72B:thinking', 'qwen2.5-72b-latest'),
        ):
            with self.subTest(match=(req, ret)):
                self.assertTrue(providers.models_match(req, ret))
        for req, ret in (
            ('gpt-4o', 'gpt-4o-mini'),
            ('gemini-2.5-pro', 'gemini-2.5-flash'),
            ('gemini-2.5-flash', 'gemini-2.5-flash-lite'),
            ('claude-sonnet-4', 'claude-haiku-4'),
            ('qwen2.5:72b', 'qwen2.5:7b'),
        ):
            with self.subTest(reject=(req, ret)):
                self.assertFalse(providers.models_match(req, ret))

    def test_model_mismatch_never_retries_billed_http_200_and_is_systemic(self):
        calls = 0

        def fake_urlopen(req, timeout=30):
            nonlocal calls
            calls += 1
            return _FakeHTTPResponse({
                'model': 'gpt-4o-mini',
                'choices': [{'finish_reason': 'stop', 'message': {'content': '{"translations":[]}'}}],
                'usage': {'prompt_tokens': 10, 'completion_tokens': 5},
            })

        profile = {
            'model': 'gpt-4o',
            'base_url': 'http://127.0.0.1:9999/v1',
            'key_env': 'MANGA_TRANSLATION_API_KEY',
            'max_tokens': 64,
            'json_mode': True,
            'thinking': 'default',
            'timeout': 10,
            'retries': 3,
        }
        with (patch.object(providers, 'find_key', return_value=('sk-test', 'env')),
              patch.object(providers, 'urlopen', side_effect=fake_urlopen)):
            with self.assertRaises(providers.ProviderResponseError) as ctx:
                providers.openai_compatible(profile, 'sys', {'task': {}})
        self.assertEqual(calls, 1)
        self.assertEqual(autopilot.classify_error(str(ctx.exception)), 'systemic')
        self.assertEqual(autopilot.classify_error('Local model response does not identify model'), 'systemic')


class StoryRetrievalCalibrationTests(unittest.TestCase):
    def _rows(self, count):
        pos = Position(1, 1, 1)
        return [
            dict(id=f'f{i}', kind='event', subject=f'subj{i}', object='', value=f'Fact {i}',
                 valid_from=pos.key(), valid_until=None, known_from=pos.key(), sources=[])
            for i in range(count)
        ]

    def test_rejects_flat_clustered_scores_and_short_queries_accepts_clear_peaks(self):
        pos = Position(1, 1, 1)
        rows = self._rows(12)

        # Clustered flat E5 scores in [0.78, 0.83] with tiny margin (0.005) -> reject all.
        t_long = [Target('t0', pos, 'p', '昨日の港町で起きた事件の話だ')]
        flat = np.array([[0.830, 0.825, 0.818, 0.810, 0.805, 0.800, 0.798, 0.795, 0.792, 0.790, 0.785, 0.780]])
        payload = {}
        with patch.object(story_retrieval, '_semantic', return_value=flat):
            story_retrieval.add(payload, rows, t_long, lambda _: True, semantic=True)
        self.assertNotIn('story_rag', payload)

        # Short query (< 8 alnum chars) in [0.815, 0.85) -> rejected even with big margin.
        t_short = [Target('t0', pos, 'p', 'そうか？')]
        peak = np.array([[0.840] + [0.760] * 11])
        payload = {}
        with patch.object(story_retrieval, '_semantic', return_value=peak):
            story_retrieval.add(payload, rows, t_short, lambda _: True, semantic=True)
        self.assertNotIn('story_rag', payload)

        # Long query with >= 0.815, gap_med >= 0.045, margin_2 >= 0.035 -> accepted.
        peak_ok = np.array([[0.835, 0.790] + [0.770] * 10])
        payload = {}
        with patch.object(story_retrieval, '_semantic', return_value=peak_ok):
            story_retrieval.add(payload, rows, t_long, lambda _: True, semantic=True)
        self.assertEqual([f['id'] for f in payload['story_rag']['facts']], ['f0'])

        # Single-row batch >= 0.85 -> accepted.
        payload = {}
        with patch.object(story_retrieval, '_semantic', return_value=np.array([[0.86]])):
            story_retrieval.add(payload, rows[:1], t_short, lambda _: True, semantic=True)
        self.assertEqual([f['id'] for f in payload['story_rag']['facts']], ['f0'])

    def test_semantic_encodes_single_target_without_previous_bubble_bleed(self):
        pos = Position(1, 1, 1)
        targets = [
            Target('t0', pos, 'p', 'ブイヤベースの秘密のレシピ'),
            Target('t1', pos, 'p', 'はい'),
        ]
        rows = self._rows(1)
        seen = []

        def fake_encode(texts, prefix=''):
            seen.append((prefix, list(texts)))
            return np.ones((len(texts), 4), dtype=np.float32) * 0.5

        with patch('manga_ai.alignment_assist.encode', side_effect=fake_encode):
            story_retrieval._semantic(rows, targets)
        self.assertEqual(seen[0], ('query: ', ['ブイヤベースの秘密のレシピ', 'はい']))


class SeriesRootMultiVolumeTests(unittest.TestCase):
    def test_series_root_parent_supports_register_sources_learning_and_rejects_outside(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            vol35 = root / 'Vol35'
            project = vol35 / 'project.json'
            manifest = vol35 / 'manifest.json'
            write_json(manifest, {
                'schema': 1, 'width': 10, 'height': 10,
                'regions': [{'id': 'B001', 'box': [1, 1, 8, 8], 'safe': [1, 1, 8, 8],
                             'fill': [255, 255, 255], 'auto_clean': False, 'source': '味沢さん'}],
            })
            settings = {'series_root': '..', 'binding': 'vol35.binding.json', 'database': 'shared.sqlite3'}
            service.save_profile(project, {'series_memory': settings, 'vision_mode': 'off'})
            page = service.index_page(project, manifest, '001.png', 1)['data']
            service.edit_source(project, page['segments'][0]['id'], '味沢さん', verified=True)

            def call(action, cfg=settings, **fields):
                return dispatch({'operation': 'translation_memory', 'project': str(project),
                                 'settings': cfg, 'action': action, **fields})

            reg = call('register', series='The Chef', edition='ja', order_revision='v1',
                       volume=35, chapter=1, create=True)
            self.assertTrue((root / 'shared.sqlite3').is_file())
            self.assertTrue((root / 'vol35.binding.json').is_file())
            sources = call('sources', page_id='001.png')
            self.assertEqual(len(sources), 1)
            self.assertEqual(sources[0]['page_id'], '001.png')
            preview = call('learning_preview', page_id='001.png')
            self.assertIn('revision', preview)
            with patch('manga_ai.translation.service.call_provider',
                       return_value=(json.dumps({'proposals': []}), {})):
                extracted = call('extract_chapter', page_id='001.png')
                self.assertEqual(extracted['verified'], 1)

            sibling = root / 'OtherDir'
            sibling.mkdir()
            bad_settings = {'series_root': '../OtherDir', 'binding': 'b.json', 'database': 'd.sqlite3'}
            with self.assertRaises(ValueError):
                call('register', cfg=bad_settings, series='The Chef', edition='ja',
                     order_revision='v1', volume=35, chapter=1, create=True)


class SpreadReadingOrderTests(unittest.TestCase):
    def test_tight_spine_and_banner_above_two_columns_and_panelless_spread(self):
        size = (2000, 1440)
        # (a) 0px spine gap touching at x=1000.
        rt, rb = [1000, 0, 1000, 700], [1000, 720, 1000, 720]
        lt, lb = [0, 0, 1000, 700], [0, 720, 1000, 720]
        self.assertEqual(engine.panel_order([lt, rb, lb, rt], True, page_size=size), [rt, rb, lt, lb])

        # (b) Full-width top banner above 2 right + 2 left panels.
        banner = [0, 0, 2000, 300]
        rt2, rb2 = [1010, 320, 990, 500], [1010, 840, 990, 580]
        lt2, lb2 = [0, 320, 990, 500], [0, 840, 990, 580]
        self.assertEqual(engine.panel_order([lb2, banner, lt2, rb2, rt2], True, page_size=size),
                         [banner, rt2, rb2, lt2, lb2])

        # (c) Panel-less spread bubbles must not interleave across spine.
        b_rt = {'id': 'rt', 'box': [1600, 100, 120, 120]}
        b_rb = {'id': 'rb', 'box': [1500, 600, 120, 120]}
        b_lt = {'id': 'lt', 'box': [600, 100, 120, 120]}
        b_lb = {'id': 'lb', 'box': [500, 600, 120, 120]}
        ordered = engine.reading_order([b_lt, b_rb, b_lb, b_rt], True, page_size=size)
        self.assertEqual([r['id'] for r in ordered], ['rt', 'rb', 'lt', 'lb'])


class CacheAndDaemonRamTests(unittest.TestCase):
    def test_sha256_racy_clean_and_old_file_cache_hit(self):
        resources.sha256_file.cache_clear()
        with TemporaryDirectory() as tmp:
            p = Path(tmp) / 'data.bin'
            p.write_bytes(b'aaaa')
            h1 = resources.sha256_file(p)
            p.write_bytes(b'bbbb')  # same size within 2s racy window
            h2 = resources.sha256_file(p)
            self.assertNotEqual(h1, h2)

            st = os.stat(p)
            future_ns = max(st.st_mtime_ns, st.st_ctime_ns) + 5_000_000_000
            with patch.object(resources.time, 'time_ns', return_value=future_ns):
                with patch.object(resources, '_digest_stream', wraps=resources._digest_stream) as spy:
                    self.assertEqual(resources.sha256_file(p), h2)
                    self.assertEqual(resources.sha256_file(p), h2)
                    self.assertEqual(spy.call_count, 1)

    def test_daemon_evicts_translation_on_scan_keeps_roles_on_translation_and_checks_unstaged(self):
        caches = {}
        modules = {}
        all_targets = (daemon.SCAN_CACHES + daemon.TRANSLATION_CACHES
                       + daemon.CLEAN_CACHES + daemon.SHARED_CACHES + daemon.HEAVY_INPAINT_CACHES)
        for mod, attr in all_targets:
            fn = lru_cache(maxsize=1)(lambda: object())
            setattr(modules.setdefault(mod, SimpleNamespace()), attr, fn)
            caches[mod, attr] = fn
        aux_cleared = []
        modules['manga_ai.balloon_clean'] = SimpleNamespace(
            _PAGE_EVIDENCE={'k': 1}, _REFINED_CACHE={},
            clear_caches=lambda: (modules['manga_ai.balloon_clean']._PAGE_EVIDENCE.clear(), aux_cleared.append('balloon')),
        )
        with (patch.dict(sys.modules, modules),
              patch.object(daemon, 'is_low_memory_machine', return_value=True),
              patch.object(daemon, 'current_rss_kib', return_value=2000) as rss,
              patch.object(daemon, 'system_memory_tight', return_value=False)):
            for key in all_targets:
                caches[key]()
            # Switching to scan evicts TRANSLATION_CACHES too.
            daemon.release_models('scan')
            for key in daemon.TRANSLATION_CACHES:
                self.assertEqual(caches[key].cache_info().currsize, 0)

            # Switching to translation evicts scan/clean/heavy/aux but keeps roles model.
            for key in all_targets:
                caches[key]()
            daemon.release_models('translation')
            self.assertEqual(caches['manga_ai.magi_layout', 'model'].cache_info().currsize, 0)
            self.assertEqual(caches['manga_ai.magi_layout', '_load_roles_model'].cache_info().currsize, 1)
            self.assertEqual(caches['manga_ai.alignment_assist', 'runtime'].cache_info().currsize, 1)
            self.assertIn('balloon', aux_cleared)

            # Unstaged operation still triggers pressure eviction when active_stage is None.
            tracker = daemon.MemoryBudgetTracker()
            rss.return_value = daemon.MAX_DAEMON_RSS_KIB
            released = tracker.before_dispatch('doctor')
            self.assertIn('manga_ai.magi_layout._load_roles_model', released)


if __name__ == '__main__':
    unittest.main()
