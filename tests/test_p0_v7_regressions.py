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

            for bad_sr in ('../OtherDir', '/', 'C:\\', 'C:/Users', '../../..', '../../../../..', 'sub', 'a/..', '', '   '):
                with self.subTest(bad_series_root=bad_sr):
                    bad_settings = {'series_root': bad_sr, 'binding': 'b.json', 'database': 'd.sqlite3'}
                    with self.assertRaises(ValueError):
                        call('register', cfg=bad_settings, series='The Chef', edition='ja',
                             order_revision='v1', volume=35, chapter=1, create=True)

            # Two-level parent '../..' is allowed when staying inside a safe series folder,
            # while resolving to filesystem root, system mount, or Path.home() is blocked.
            from manga_ai.translation import series_context
            nested = root / 'Series' / 'Arc1' / 'Vol35'
            nested.mkdir(parents=True)
            self.assertEqual(series_context._storage_root(nested, {'series_root': '../..'}), (root / 'Series').resolve())
            self.assertEqual(series_context._storage_root(nested, {'series_root': '.'}), nested.resolve())
            with self.assertRaises(ValueError):
                series_context._storage_root(Path('/tmp/vol_test_sandbox'), {'series_root': '..'})
            with self.assertRaises(ValueError):
                series_context._storage_root(Path.home() / 'vol_test_sandbox', {'series_root': '..'})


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

    def test_spread_2x2_right_page_reads_row_major_not_4koma_with_and_without_banner(self):
        spread = (6000, 4320)
        # Without banner: left 2 stacked, right 2x2 grid.
        panels = {
            'L_TOP': [100, 100, 2800, 2000],
            'L_BOT': [100, 2200, 2800, 2000],
            'R_TL': [3100, 100, 1350, 2000],
            'R_TR': [4550, 100, 1350, 2000],
            'R_BL': [3100, 2200, 1350, 2000],
            'R_BR': [4550, 2200, 1350, 2000],
        }
        names = {tuple(v): k for k, v in panels.items()}
        got = [names[tuple(b)] for b in engine.panel_order(list(panels.values()), True, page_size=spread)]
        self.assertEqual(got, ['R_TR', 'R_TL', 'R_BR', 'R_BL', 'L_TOP', 'L_BOT'])

        # With full-width top banner above the same 2x2 + stacked spread layout.
        panels_b = {
            'BANNER': [100, 50, 5800, 500],
            'L_TOP': [100, 620, 2800, 1700],
            'L_BOT': [100, 2400, 2800, 1700],
            'R_TL': [3100, 620, 1350, 1700],
            'R_TR': [4550, 620, 1350, 1700],
            'R_BL': [3100, 2400, 1350, 1700],
            'R_BR': [4550, 2400, 1350, 1700],
        }
        names_b = {tuple(v): k for k, v in panels_b.items()}
        got_b = [names_b[tuple(b)] for b in engine.panel_order(
            [panels_b[k] for k in ('L_BOT', 'R_BL', 'BANNER', 'R_TR', 'L_TOP', 'R_BR', 'R_TL')],
            True, page_size=spread,
        )]
        self.assertEqual(got_b, ['BANNER', 'R_TR', 'R_TL', 'R_BR', 'R_BL', 'L_TOP', 'L_BOT'])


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


class AuditRound2RegressionTests(unittest.TestCase):
    def test_visual_prescan_multivolume_series_root_loads_prior_volume_aliases(self):
        from manga_ai.translation import visual_roles as vr
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / 'TheChef'
            vol31, vol32 = root / 'Vol31', root / 'Vol32'
            p31, p32 = vol31 / 'project.json', vol32 / 'project.json'

            def make_page(vdir, text):
                pg = vdir / '001'
                pg.mkdir(parents=True)
                Image.new('RGB', (100, 90), (200, 200, 200)).save(pg / 'original.png')
                mp = pg / 'manifest.json'
                write_json(mp, {'schema': 1, 'width': 100, 'height': 90, 'regions': [
                    {'id': 'B001', 'box': [4, 5, 36, 29], 'safe': [5, 6, 32, 22],
                     'fill': [255, 255, 255], 'auto_clean': False, 'source': text}]})
                return mp

            cfg31 = {'series_root': '..', 'binding': 'vol31.binding.json', 'database': 'chef.sqlite3'}
            cfg32 = {'series_root': '..', 'binding': 'vol32.binding.json', 'database': 'chef.sqlite3'}
            service.save_profile(p31, {'series_memory': cfg31, 'vision_mode': 'off'})
            service.save_profile(p32, {'series_memory': cfg32, 'vision_mode': 'off'})
            service.index_page(p31, make_page(vol31, '味沢匠だ'), '001.png', 1)
            page32 = service.index_page(p32, make_page(vol32, 'いいか味沢さん'), '001.png', 1)['data']
            write_json(vr.cache_file(vol32, page32), {
                'characters': [[4, 40, 33, 80], [55, 35, 80, 80]],
                'panels': [[0, 0, 100, 90]],
                'texts': [[4, 5, 40, 34]],
                'links': [[0.94, 0.06]],
                'features': [[1.0, 0.0], [0.0, 1.0]],
                'image_digest': page32['image_digest'],
            })

            r31 = dispatch({'operation': 'translation_memory', 'project': str(p31), 'settings': cfg31,
                            'action': 'register', 'series': 'TestChef', 'edition': 'ja', 'order_revision': 'v1',
                            'volume': 31, 'chapter': 1, 'create': True})
            s31, = dispatch({'operation': 'translation_memory', 'project': str(p31), 'settings': cfg31,
                             'action': 'sources', 'page_id': '001.png'})
            f = dispatch({'operation': 'translation_memory', 'project': str(p31), 'settings': cfg31,
                          'action': 'propose', 'revision': r31['revision'], 'editor': 'ed',
                          'source_ref': s31['reference'], 'source_revision': s31['revision'],
                          'kind': 'alias', 'subject': 'aji', 'object': '味沢', 'value': 'Ajisawa',
                          'valid_from': [31, 1, 1]})
            dispatch({'operation': 'translation_memory', 'project': str(p31), 'settings': cfg31,
                      'action': 'approved', 'fact_id': f['fact_id'], 'revision': f['revision'], 'editor': 'ed'})

            r32 = dispatch({'operation': 'translation_memory', 'project': str(p32), 'settings': cfg32,
                            'action': 'register', 'series': 'TestChef', 'edition': 'ja', 'order_revision': 'v1',
                            'volume': 32, 'chapter': 1})
            self.assertEqual(r32['auto_link'], {'source_count': 1, 'volumes': [31]})
            scan = dispatch({'operation': 'translation_memory', 'project': str(p32), 'settings': cfg32,
                             'action': 'visual_prescan', 'page_id': '001.png'})
            row = scan['rows'][0]
            self.assertEqual((row['hints'].get('addressee') or {}).get('id'), 'aji')
            # Cache/preview stays inside project.parent (Vol32), not series_root.
            self.assertTrue(Path(scan['preview']).resolve().is_relative_to(vol32.resolve()))

    def test_context_qa_enables_v6_turn_context_without_require_context(self):
        cfg = {'binding': 'b.json', 'database': 'd.sqlite3', 'context_qa': True, 'story_mode': 'exact'}
        self.assertEqual(service._context_version({'series_memory': cfg})['context_qa_version'], 6)

    def test_chapter_learning_workbench_reads_service_accepted_translations(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / 'Series'
            project = root / 'p.json'
            m = root / 'm.json'
            write_json(m, {'schema': 1, 'width': 100, 'height': 100, 'regions': [
                {'id': 'B001', 'box': [1, 1, 40, 20], 'safe': [1, 1, 40, 20],
                 'fill': [255, 255, 255], 'auto_clean': False, 'source': '味沢さん！'}]})
            cfg = {'binding': 'b.json', 'database': 'd.sqlite3'}
            service.save_profile(project, {'series_memory': cfg, 'vision_mode': 'off'})
            page = service.index_page(project, m, '001.png', 1)['data']
            sid = page['segments'][0]['id']
            dispatch({'operation': 'translation_memory', 'project': str(project), 'settings': cfg,
                      'action': 'register', 'series': 'S', 'edition': 'ja', 'order_revision': 'v1',
                      'volume': 1, 'chapter': 1, 'create': True})
            run = service.prepare(project)['data']
            with patch('manga_ai.translation.service.call_provider',
                       return_value=(json.dumps({'translations': [{'id': sid, 'vi': 'Anh Ajisawa!', 'flags': []}]}), {})):
                service.run_group(project, run['id'], run['groups'][0]['id'])
            service.accept(project, run['id'], [{'id': sid, 'text': 'Ajisawa ơi!'}])
            preview = dispatch({'operation': 'translation_memory', 'project': str(project), 'settings': cfg,
                                'action': 'learning_preview', 'page_id': '001.png'})
            self.assertEqual(preview['semantic'], 1)

    def test_hardware_mps_policy_and_non_retryable_ops(self):
        from manga_ai.hardware import select_providers
        import manga_typesetter
        got = select_providers('Darwin', 'arm64', ['CoreMLExecutionProvider', 'CPUExecutionProvider'], 'balloon', 'mps')
        self.assertEqual(got[0][0], 'CoreMLExecutionProvider')
        self.assertEqual(select_providers('Linux', 'x86_64', ['CPUExecutionProvider'], 'ctd', 'mps'),
                         ['CPUExecutionProvider'])
        for op in ('translation_memory', 'translation_cast_analyse', 'translation_visual_qa_preview',
                   'translation_repair_quote', 'translation_repair_slip', 'translation_verify_sources'):
            self.assertIn(op, manga_typesetter._NON_RETRYABLE_OPS)

    def test_visual_qa_passes_allow_unverified_to_turn_context_and_warnings(self):
        from manga_ai.translation import visual_qa
        with TemporaryDirectory() as tmp:
            project = Path(tmp) / 'p.json'
            write_json(project, {'schema_version': 1, 'profiles': [{'revision': 'r1', 'values': {
                'base_url': 'https://api.example.com/v1', 'model': 'gpt-4o',
                'series_memory': {'binding': 'b.json', 'database': 'd.sqlite3'},
            }}], 'pages': [{'page_id': '001.png', 'ordinal': 1, 'image_digest': 'dig', 'segments': []}], 'runs': []})
            seg = {'id': 's1', 'region_id': 'B001', 'jp': '私は行く', 'source_status': 'unreviewed',
                   'source_revision': 'sr1', 'box': [0, 0, 10, 10]}
            page = {'page_id': '001.png', 'ordinal': 1, 'image_digest': 'dig', 'segments': [seg]}
            profile = {'base_url': 'https://api.example.com/v1', 'model': 'gpt-4o',
                       'series_memory': {'binding': 'b.json', 'database': 'd.sqlite3'}}
            facts = {'series_memory': [{'kind': 'address', 'subject': 'a', 'object': 'b',
                                        'value': 'tôi → anh', 'target_ids': ['s1']}]}
            with (patch.object(visual_qa, '_inputs', return_value=(profile, page, [seg], [{'id': 1, 'jp': '私は行く', 'vi': 'Em đi đây.'}])),
                  patch.object(visual_qa, '_context', return_value=({'s1': {'speaker': 'a', 'addressee': 'b'}}, {}, facts)),
                  patch.object(visual_qa, '_sheet', return_value=b'jpegbytes'),
                  patch.object(visual_qa, 'ocr_conflict', return_value=''),
                  patch.object(visual_qa, 'project_turn', wraps=visual_qa.project_turn) as pt_spy,
                  patch.object(visual_qa, 'turn_warnings', wraps=visual_qa.turn_warnings) as tw_spy):
                res = visual_qa.review({'operation': 'translation_visual_qa_preview',
                                        'project': str(project), 'run_id': 'run1', 'segment_id': 's1'})
            self.assertEqual(res['status'], 'completed')
            self.assertTrue(pt_spy.call_args.kwargs['allow_unverified'])
            self.assertTrue(tw_spy.call_args.kwargs['allow_unverified'])


class BubbleDetectionAndFittingUpgradeTests(unittest.TestCase):
    def test_split_closed_balloons_drops_unbacked_face_pocket_when_siblings_have_text(self):
        from manga_ai.bubble_refinement import split_closed_balloons
        # Synthetic canvas with two stacked enclosed white ovals inside one merged candidate box:
        # top oval has real dialogue text detection; bottom oval is an enclosed white face/collar pocket.
        rgb = np.full((520, 360, 3), 255, dtype=np.uint8)
        interior = np.zeros((445, 250), dtype=np.uint8)
        cv2.ellipse(rgb, (180, 140), (105, 90), 0, 0, 360, (10, 10, 10), 4)
        cv2.ellipse(interior, (180 - 55, 140 - 30), (100, 85), 0, 0, 360, 255, -1)
        cv2.ellipse(rgb, (180, 365), (100, 85), 0, 0, 360, (10, 10, 10), 4)
        cv2.ellipse(interior, (180 - 55, 365 - 30), (95, 80), 0, 0, 360, 255, -1)
        # Simulate Japanese glyph strokes inside the top oval only
        cv2.putText(rgb, 'ABC', (155, 145), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (10, 10, 10), 2)

        merged_candidate = {
            'box': [55, 30, 250, 445],
            'interior': interior,
            'detector': 'ai_balloon',
            'detector_confidence': 0.88,
        }
        detections = [{'box': [150, 95, 60, 95], 'kind': 'in_bubble', 'confidence': 0.92}]

        # Without detections, both closed chambers split as before (backwards compatible)
        self.assertEqual(len(split_closed_balloons(rgb, [merged_candidate])), 2)
        # With detections showing text only in the top balloon, the unbacked lower pocket is dropped
        kept = split_closed_balloons(rgb, [merged_candidate], detections)
        self.assertEqual(len(kept), 1, f'Expected only text-backed chamber, got: {kept}')
        self.assertLess(kept[0]['box'][1] + kept[0]['box'][3] / 2.0, 250)

    def test_analyse_unread_guard_filters_unbacked_face_or_ghost_and_keeps_backed_unread(self):
        rgb = np.full((600, 600, 3), 255, dtype=np.uint8)
        mask_a = np.zeros((160, 160), dtype=np.uint8)
        cv2.ellipse(mask_a, (80, 80), (70, 70), 0, 0, 360, 255, -1)
        cv2.ellipse(rgb, (120, 120), (72, 72), 0, 0, 360, (0, 0, 0), 3)
        cv2.ellipse(rgb, (420, 120), (72, 72), 0, 0, 360, (0, 0, 0), 3)
        cv2.ellipse(rgb, (120, 420), (72, 72), 0, 0, 360, (0, 0, 0), 3)

        proposals = [
            # 1) Ghost hybrid_closed_balloon without text detection -> must be dropped when unread
            {'box': [40, 40, 160, 160], 'interior': mask_a.copy(), 'detector': 'hybrid_closed_balloon', 'detector_confidence': 0.90},
            # 2) Unbacked unread ai_balloon overlapping a detected character head -> must be dropped
            {'box': [340, 40, 160, 160], 'interior': mask_a.copy(), 'detector': 'ai_balloon', 'detector_confidence': 0.91},
            # 3) Text-backed unread ai_balloon (e.g. difficult calligraphy) -> must be retained as unread
            {'box': [40, 340, 160, 160], 'interior': mask_a.copy(), 'detector': 'ai_balloon', 'detector_confidence': 0.91},
        ]
        detections = [{'box': [95, 395, 50, 50], 'kind': 'in_bubble', 'confidence': 0.92}]

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            Image.fromarray(rgb).save(root / 'input.png')
            with (patch('manga_ai.balloon_ai.detect', return_value=proposals),
                  patch('manga_ai.comic_text_ai.detect', return_value=detections),
                  patch('manga_ai.head_protection.detect', return_value=[[335, 35, 170, 170]]),
                  patch('manga_ai.model_preview.ctd_mask', side_effect=lambda im: np.zeros(im.shape[:2], np.uint8)),
                  patch('manga_ai.engine.region_ocr', return_value=[]),
                  patch('manga_ai.engine.tesseract_path'),
                  patch('manga_ai.engine.pytesseract.get_languages', return_value=['jpn_vert'])):
                res = engine.analyse(root / 'input.png', root / 'out', lang='jpn_vert', detector='ai')
        self.assertEqual(len(res['regions']), 1)
        self.assertGreater(res['regions'][0]['box'][1], 300)
        self.assertEqual(res['regions'][0]['ocr_status'], 'unconfirmed')

    def test_shorten_shape_prefers_room_shape_when_safe_limit_absent(self):
        from manga_ai.translation import shorten
        region = {
            'safe': [10, 10, 100, 100],
            'shape': {'box': [10, 10, 100, 100], 'center': [60, 60], 'rows': [[60, 10, 110]]},
            'room_shape': {'box': [14, 14, 90, 92], 'center': [59, 60], 'rows': [[60, 14, 104]]},
        }
        self.assertEqual(shorten._shape(region, None)['box'], [14, 14, 90, 92])
        region_with_limit = dict(region, safe=[20, 20, 60, 60], safe_limit=True)
        self.assertEqual(shorten._shape(region_with_limit, None)['box'], [20, 20, 60, 60])


if __name__ == '__main__':
    unittest.main()
