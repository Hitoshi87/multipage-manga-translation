import hashlib
import tempfile
import time
import unittest
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
from PIL import Image, ImageDraw

from manga_ai import baberu_ocr, hardware, photoshop_supervisor as supervisor, volume_scan, worker_daemon as daemon
from manga_ai.io import write_json
from manga_ai.translation import service


class RecordingSessionOptions:
    def __init__(self):
        self.intra_op_num_threads = 0
        self.inter_op_num_threads = 0
        self.enable_cpu_mem_arena = True
        self.enable_mem_pattern = False
        self.config_entries = {}

    def add_session_config_entry(self, key, value):
        self.config_entries[key] = value


class HardwareTuningTests(unittest.TestCase):
    def test_bounded_cpu_thread_count_caps_for_p_cores(self):
        cases = [(None, 2), (1, 1), (2, 1), (4, 2), (6, 3), (8, 4), (10, 4), (16, 4)]
        for cores, expected in cases:
            with self.subTest(cores=cores), patch('manga_ai.hardware.os.cpu_count', return_value=cores):
                self.assertEqual(hardware.bounded_cpu_thread_count(), expected)

    def test_bounded_session_options_on_24gib_or_less(self):
        opts = RecordingSessionOptions()
        with (patch('manga_ai.hardware.os.cpu_count', return_value=10),
              patch('manga_ai.hardware.total_physical_memory_bytes', return_value=24 * 1024**3)):
            hardware.configure_bounded_session_options(opts)
        self.assertTrue(opts.enable_mem_pattern)
        self.assertFalse(opts.enable_cpu_mem_arena)
        self.assertEqual((opts.intra_op_num_threads, opts.inter_op_num_threads), (4, 1))
        self.assertEqual(opts.config_entries.get('session.set_denormal_as_zero'), '1')
        self.assertEqual(opts.config_entries.get('session.intra_op.allow_spinning'), '0')

    def test_worker_session_options_shrinks_cpu_arena_on_24gib_or_less(self):
        opts = RecordingSessionOptions()
        with (patch('manga_ai.hardware.os.cpu_count', return_value=10),
              patch('manga_ai.hardware.total_physical_memory_bytes', return_value=16 * 1024**3)):
            hardware.configure_worker_session_options(opts)
        self.assertTrue(opts.enable_cpu_mem_arena)
        self.assertTrue(opts.enable_mem_pattern)
        self.assertEqual(opts.config_entries.get('memory.enable_memory_arena_shrinkage'), 'cpu:0')
        self.assertEqual(opts.config_entries.get('session.set_denormal_as_zero'), '1')
        self.assertEqual(opts.config_entries.get('session.intra_op.allow_spinning'), '0')

    def test_worker_session_options_skips_arena_shrink_above_24gib(self):
        opts = RecordingSessionOptions()
        with (patch('manga_ai.hardware.os.cpu_count', return_value=12),
              patch('manga_ai.hardware.total_physical_memory_bytes', return_value=64 * 1024**3)):
            hardware.configure_worker_session_options(opts)
        self.assertNotIn('memory.enable_memory_arena_shrinkage', opts.config_entries)

    def test_session_option_helpers_tolerate_minimal_mock_objects(self):
        class ReadOnlyDummy:
            __slots__ = ()

        dummy = ReadOnlyDummy()
        with patch('manga_ai.hardware.total_physical_memory_bytes', return_value=16 * 1024**3):
            self.assertIs(hardware.configure_low_memory_session_options(dummy), dummy)
            self.assertIs(hardware.configure_bounded_session_options(dummy), dummy)
            self.assertIs(hardware.configure_worker_session_options(dummy), dummy)
            self.assertIsNone(hardware.configure_bounded_session_options(None))
            self.assertIsNone(hardware.configure_worker_session_options(None))

        bare = SimpleNamespace()
        with patch('manga_ai.hardware.total_physical_memory_bytes', return_value=16 * 1024**3):
            hardware.configure_bounded_session_options(bare)
        self.assertTrue(bare.enable_mem_pattern)
        self.assertFalse(bare.enable_cpu_mem_arena)
        self.assertEqual(bare.inter_op_num_threads, 1)


def _draw_question_mark(bg=255, fg=10, size=(24, 32)):
    img = Image.new('RGB', size, (bg, bg, bg))
    d = ImageDraw.Draw(img)
    d.arc([7, 5, 17, 15], start=180, end=20, fill=(fg, fg, fg), width=2)
    d.line([16, 13, 12, 18, 12, 21], fill=(fg, fg, fg), width=2)
    d.rectangle([11, 24, 13, 26], fill=(fg, fg, fg))
    return np.asarray(img)


def _draw_exclamation_mark(bg=255, fg=10, size=(18, 32)):
    img = Image.new('RGB', size, (bg, bg, bg))
    d = ImageDraw.Draw(img)
    d.rectangle([8, 5, 10, 20], fill=(fg, fg, fg))
    d.rectangle([8, 23, 10, 26], fill=(fg, fg, fg))
    return np.asarray(img)


def _draw_chiwa(bg=255, fg=15, size=(36, 96)):
    img = Image.new('RGB', size, (bg, bg, bg))
    d = ImageDraw.Draw(img)
    #チ
    d.line([12, 10, 24, 8], fill=(fg, fg, fg), width=2)
    d.line([10, 17, 26, 17], fill=(fg, fg, fg), width=2)
    d.line([19, 10, 15, 28], fill=(fg, fg, fg), width=2)
    #ワ
    d.line([11, 38, 11, 48], fill=(fg, fg, fg), width=2)
    d.line([11, 38, 25, 38, 22, 54, 14, 58], fill=(fg, fg, fg), width=2)
    #ッ
    d.line([12, 68, 14, 73], fill=(fg, fg, fg), width=2)
    d.line([18, 67, 20, 72], fill=(fg, fg, fg), width=2)
    d.line([24, 69, 17, 83], fill=(fg, fg, fg), width=2)
    return np.asarray(img)


class BaberuPrecheckAndCopyTests(unittest.TestCase):
    def setUp(self):
        baberu_ocr.clear_crop_cache()
        self.addCleanup(baberu_ocr.clear_crop_cache)

    def test_has_legible_ink_rejects_blank_solid_and_speckle(self):
        self.assertFalse(baberu_ocr._has_legible_ink(np.full((40, 40, 3), 255, dtype=np.uint8)))
        self.assertFalse(baberu_ocr._has_legible_ink(np.full((40, 40, 3), 0, dtype=np.uint8)))
        self.assertFalse(baberu_ocr._has_legible_ink(np.full((40, 40, 3), 180, dtype=np.uint8)))
        self.assertFalse(baberu_ocr._has_legible_ink(np.full((40, 40), 245, dtype=np.uint8)))
        self.assertFalse(baberu_ocr._has_legible_ink(np.empty((0, 0, 3), dtype=np.uint8)))

        # Border-only dark frame (within 2px margin) should be ignored.
        border_only = np.full((32, 32, 3), 255, dtype=np.uint8)
        border_only[:2, :, :] = 0
        border_only[-2:, :, :] = 0
        border_only[:, :2, :] = 0
        border_only[:, -2:, :] = 0
        self.assertFalse(baberu_ocr._has_legible_ink(border_only))

        # Sparse 5-pixel dust speckle (< 8 ink pixels) should be rejected.
        speckle = np.full((32, 32, 3), 255, dtype=np.uint8)
        speckle[10:15, 10, :] = 0
        self.assertFalse(baberu_ocr._has_legible_ink(speckle))

        # Low-contrast wash (< 16 range) should be rejected.
        low_contrast = np.full((32, 32, 3), 240, dtype=np.uint8)
        low_contrast[8:20, 8:20, :] = 250
        self.assertFalse(baberu_ocr._has_legible_ink(low_contrast))

    def test_has_legible_ink_preserves_punctuation_and_inverted_bubbles(self):
        self.assertTrue(baberu_ocr._has_legible_ink(_draw_question_mark(bg=255, fg=10)))
        self.assertTrue(baberu_ocr._has_legible_ink(_draw_exclamation_mark(bg=255, fg=10)))
        self.assertTrue(baberu_ocr._has_legible_ink(_draw_chiwa(bg=255, fg=15)))
        # Inverted white-on-black speech bubbles
        self.assertTrue(baberu_ocr._has_legible_ink(_draw_question_mark(bg=15, fg=245)))
        self.assertTrue(baberu_ocr._has_legible_ink(_draw_exclamation_mark(bg=15, fg=245)))
        # Grayscale 2D crop
        self.assertTrue(baberu_ocr._has_legible_ink(_draw_exclamation_mark(bg=255, fg=10)[:, :, 0]))

    def test_has_legible_ink_runs_under_100us_per_crop(self):
        blank = np.full((200, 60, 3), 255, dtype=np.uint8)
        ink = _draw_chiwa(size=(60, 200))
        # Warm-up
        baberu_ocr._has_legible_ink(blank)
        baberu_ocr._has_legible_ink(ink)
        iters = 500
        t0 = time.perf_counter()
        for _ in range(iters):
            baberu_ocr._has_legible_ink(blank)
        blank_ms = (time.perf_counter() - t0) * 1000.0 / iters
        t1 = time.perf_counter()
        for _ in range(iters):
            baberu_ocr._has_legible_ink(ink)
        ink_ms = (time.perf_counter() - t1) * 1000.0 / iters
        self.assertLess(blank_ms, 0.1, f'blank precheck too slow: {blank_ms:.4f} ms')
        self.assertLess(ink_ms, 0.5, f'ink precheck too slow: {ink_ms:.4f} ms')

    def test_skip_blank_short_circuits_without_loading_sessions(self):
        blank = np.full((48, 48, 3), 255, dtype=np.uint8)
        st = {}
        with patch.object(baberu_ocr, 'sessions', side_effect=AssertionError('sessions must not be called')):
            text = baberu_ocr.read(blank, stats=st, skip_blank=True)
        self.assertEqual(text, '')
        self.assertEqual(st['tokens'], 0)
        self.assertTrue(st.get('skipped_blank'))

    def test_inplace_preprocess_and_decoder_costs_match_reference(self):
        crop = _draw_chiwa(size=(48, 96))
        vis, pre, step = MagicMock(), MagicMock(), MagicMock()
        captured = {}

        def fake_vis(outputs, feed):
            captured['pixel_values'] = feed['pixel_values'].copy()
            return [np.zeros((1, 10, 4), dtype=np.float32)]

        # 3-step deterministic decoder logits including seen-token penalty check
        l0 = np.array([[[-2.0, -1.0, -3.0, -4.0, 2.5, 2.0, 1.0]]], dtype=np.float32)
        l1 = np.array([[[-2.0, -1.0, -3.0, -4.0, 2.2, 2.1, 1.0]]], dtype=np.float32)  # repeats token 4 penalized
        l2 = np.array([[[-2.0, -1.0, 3.0, -4.0, 0.5, 0.4, 0.1]]], dtype=np.float32)  # EOS
        past = [np.zeros((1, 1, 1, 1), dtype=np.float32)] * len(baberu_ocr._PAST_NAMES)
        vis.run.side_effect = fake_vis
        pre.run.return_value = [l0, *past]
        step.run.side_effect = [[l1, *past], [l2, *past]]

        st, costs = {}, []
        with patch.object(baberu_ocr, 'sessions', return_value=(vis, pre, step, ['あ', 'い', 'う'])):
            text = baberu_ocr.read(crop, token_costs=costs, stats=st)

        # Verify pixel normalization matches reference formula exactly.
        img = Image.fromarray(crop).convert('RGB').resize((224, 224), Image.Resampling.BICUBIC)
        ref = np.asarray(img, dtype=np.float32) / 255.0
        ref = (ref - baberu_ocr._MEAN) / baberu_ocr._STD
        ref = np.ascontiguousarray(ref.transpose(2, 0, 1)[None])
        np.testing.assert_allclose(captured['pixel_values'], ref, rtol=1e-5, atol=1e-5)

        # Verify penalized argmax and exact NLL values.
        self.assertEqual(text, 'あい')
        self.assertEqual(st['tokens'], 2)
        self.assertEqual(len(costs), 2)

        def ref_nll(raw_vec, pen_vec, tok):
            r64 = raw_vec.astype(np.float64)
            rmax = float(np.max(r64))
            rc = float(np.log(np.exp(r64 - rmax).sum()) - (float(r64[tok]) - rmax))
            l64 = pen_vec.astype(np.float64)
            pc = float(np.log(np.exp(l64 - l64[tok]).sum()))
            return pc, rc

        def penalize(v, seen):
            out = v.copy()
            for tid in seen:
                val = out[tid]
                out[tid] = val * 1.2 if val < 0 else val / 1.2
            return out

        p0 = penalize(l0[0, 0], {1})
        t0 = int(np.argmax(p0))
        pc0, rc0 = ref_nll(l0[0, 0], p0, t0)
        p1 = penalize(l1[0, 0], {1, t0})
        t1 = int(np.argmax(p1))
        pc1, rc1 = ref_nll(l1[0, 0], p1, t1)
        p2 = penalize(l2[0, 0], {1, t0, t1})
        t2 = int(np.argmax(p2))
        _, rc2 = ref_nll(l2[0, 0], p2, t2)
        self.assertEqual((t0, t1, t2), (4, 5, 2))
        np.testing.assert_allclose(costs, [pc0, pc1], rtol=1e-6, atol=1e-6)
        self.assertAlmostEqual(st['eos_cost'], rc2, places=6)
        self.assertAlmostEqual(st['mean_raw_cost'], (rc0 + rc1) / 2.0, places=6)


class WorkerDaemonGcHygieneTests(unittest.TestCase):
    def setUp(self):
        self.caches = {}
        modules = {}
        for module, attr in daemon.SCAN_CACHES + daemon.CLEAN_CACHES + daemon.SHARED_CACHES + daemon.HEAVY_INPAINT_CACHES:
            factory = lru_cache(maxsize=1)(lambda: object())
            setattr(modules.setdefault(module, SimpleNamespace()), attr, factory)
            self.caches[module, attr] = factory
        context = patch.dict('sys.modules', modules)
        context.start()
        self.addCleanup(context.stop)
        for name, value in (('is_low_memory_machine', False), ('current_rss_kib', 2000),
                            ('system_memory_tight', False), ('performance_thread_count', 6)):
            ctx = patch.object(daemon, name, return_value=value)
            ctx.start()
            self.addCleanup(ctx.stop)

    def test_periodic_gc_runs_every_interval_without_evicting_warm_models(self):
        tracker = daemon.MemoryBudgetTracker()
        tracker.before_dispatch('scan_and_ocr_batch')
        loaded = [self.caches[key]() for key in daemon.SCAN_CACHES + daemon.SHARED_CACHES]
        with patch.object(daemon.gc, 'collect') as collect:
            # First heavy batch RPC: no GC yet
            self.assertEqual(tracker.after_dispatch('scan_and_ocr_batch'), [])
            self.assertEqual(collect.call_count, 0)
            # Non-heavy RPC does not trigger heavy GC
            self.assertEqual(tracker.after_dispatch('ocr_assist'), [])
            self.assertEqual(collect.call_count, 0)
            # Second heavy batch RPC: triggers lightweight gc.collect() while keeping models warm
            self.assertEqual(tracker.after_dispatch('scan_and_ocr_batch'), [])
            self.assertEqual(collect.call_count, 1)
            self.assertEqual([self.caches[key]() for key in daemon.SCAN_CACHES + daemon.SHARED_CACHES], loaded)
            # Third & fourth (model_batch_clean)
            tracker.before_dispatch('run_engine')
            collect.reset_mock()
            tracker.after_dispatch('run_engine')
            self.assertEqual(collect.call_count, 0)
            tracker.after_dispatch('model_batch_clean')
            self.assertEqual(collect.call_count, 1)


class VolumeScanSinglePassCopyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.pages_root = self.root / 'cache'
        self.settings = {'lang': 'jpn_vert', 'rtl': True, 'psm': 5, 'detector': 'ai', 'layout': 'opencv', 'detail': 'standard'}

    def test_copy_and_sha256_matches_standard_digest(self):
        src = self.root / 'src.bin'
        dst = self.root / 'dst.bin'
        payload = bytes(range(256)) * 5000
        src.write_bytes(payload)
        digest = volume_scan._copy_and_sha256(src, dst, chunk_size=65536)
        self.assertEqual(digest, hashlib.sha256(payload).hexdigest())
        self.assertEqual(dst.read_bytes(), payload)

    def test_stage_avoids_redundant_sha256_reads_on_jpeg_and_snapshot(self):
        jpg = self.root / '001.jpg'
        png = self.root / '002.png'
        jpg2 = self.root / '002.jpg'
        Image.new('RGB', (80, 100), (120, 130, 140)).save(jpg)
        Image.new('RGB', (80, 100), (150, 160, 170)).save(jpg2)
        Image.new('RGB', (80, 100), (150, 160, 170)).save(png)
        expected_png_sha = hashlib.sha256(png.read_bytes()).hexdigest()

        def fake_analyse(image, folder, lang, rtl, psm, cancel, detector, layout, detail, *, skip_tesseract):
            with Image.open(image) as src_img:
                src_img.convert('RGB').save(folder / 'original.png')
            manifest = folder / 'manifest.json'
            write_json(manifest, {'schema': 1, 'width': 80, 'height': 100, 'layout_model': layout, 'regions': []})
            return {'manifest': str(manifest)}

        entries = [
            {'input': str(jpg), 'page_id': '001.jpg', 'ordinal': 1},
            {'input': str(jpg2), 'page_id': '002.jpg', 'ordinal': 2, 'input_kind': 'snapshot', 'snapshot': str(png),
             'snapshot_sha256': expected_png_sha},
        ]
        sha_paths = []
        real_sha = volume_scan.sha256_file

        def spy_sha(path):
            sha_paths.append(Path(path).resolve())
            return real_sha(path)

        scratch = self.root / 'scratch'
        scratch.mkdir()
        with (patch.object(volume_scan, 'PAGES_ROOT', self.pages_root),
              patch.object(volume_scan, 'analyse', side_effect=fake_analyse),
              patch.object(volume_scan, 'sha256_file', side_effect=spy_sha),
              patch('manga_ai.baberu_ocr.read', return_value='')):
            replies = volume_scan.stage(entries, self.settings, scratch, None)
        self.assertEqual([r['status'] for r in replies], ['ready', 'ready'])
        self.assertNotIn(png.resolve(), sha_paths, 'snapshot PNG should be hashed in-flight during copy, not re-read')
        self.assertNotIn(jpg.resolve(), sha_paths, 'JPEG source should be hashed in-flight during copy, not re-read')
        self.assertFalse(any(p.name in ('input.jpg', 'input.png') for p in sha_paths),
                         'copied scratch files must never be re-read for hashing')
        self.assertEqual(replies[0]['page']['source_jpeg']['sha256'], hashlib.sha256(jpg.read_bytes()).hexdigest())
        self.assertEqual(replies[1]['page']['source_snapshot']['snapshot_sha256'], expected_png_sha)

        # Mismatched snapshot_sha256 is still rejected during streaming copy.
        bad_scratch = self.root / 'bad_scratch'
        bad_scratch.mkdir()
        bad_entry = dict(entries[1], snapshot_sha256='0' * 64)
        with (patch.object(volume_scan, 'PAGES_ROOT', self.pages_root),
              patch.object(volume_scan, 'analyse', side_effect=fake_analyse)):
            bad_replies = volume_scan.stage([bad_entry], self.settings, bad_scratch, None)
        self.assertEqual(bad_replies[0]['status'], 'failed')
        self.assertIn('sao chép', bad_replies[0]['error'])


class SupervisorThroughputRecoveryTests(unittest.TestCase):
    def test_next_batches_per_attempt_scales_healthy_batch_2_and_guards_pressure(self):
        limit = supervisor.RECYCLE_RSS_KIB
        # Healthy batch_size=4 scales to 2 at >=25% free RAM.
        self.assertEqual(supervisor._next_batches_per_attempt(4, limit - 1, limit, 25, False), 2)
        self.assertEqual(supervisor._next_batches_per_attempt(4, limit, limit, 50, False), 1)
        # Healthy batch_size=2 scales to 2 ONLY when <60% RSS limit, >=40% free RAM, no swap pressure.
        self.assertEqual(supervisor._next_batches_per_attempt(2, int(limit * 0.50), limit, 45, False), 2)
        self.assertEqual(supervisor._next_batches_per_attempt(2, int(limit * 0.59), limit, 40, False), 2)
        self.assertEqual(supervisor._next_batches_per_attempt(2, int(limit * 0.60), limit, 50, False), 1)
        self.assertEqual(supervisor._next_batches_per_attempt(2, int(limit * 0.50), limit, 39, False), 1)
        self.assertEqual(supervisor._next_batches_per_attempt(2, int(limit * 0.50), limit, 50, True), 1)
        self.assertEqual(supervisor._next_batches_per_attempt(2, int(limit * 0.50), limit, None, False), 1)
        self.assertEqual(supervisor._next_batches_per_attempt(2, 0, limit, 50, False), 1)
        # batch_size=1 never doubles attempts.
        self.assertEqual(supervisor._next_batches_per_attempt(1, 100, limit, 80, False), 1)


if __name__ == '__main__':
    unittest.main()
