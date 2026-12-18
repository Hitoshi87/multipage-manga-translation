"""Unit & regression tests for adaptive OCR, local learning store, residual sweep, art fallback, and punctuation/split fixes."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
from PIL import Image

from manga_ai import engine_learning, ocr_adaptive
from manga_ai.bubble_refinement import split_text_groups
from manga_ai.engines import art_fallback, white_fallback
from manga_ai.text_recovery import punctuation_mask
from manga_ai.translation.service import looks_like_ocr_hallucination, visual_ocr_reason


class EngineLearningTests(unittest.TestCase):
    def test_non_jis_kanji_and_repetition_loop_detectors(self):
        self.assertEqual(engine_learning.has_non_jis_kanji('東京地方検察庁'), [])
        self.assertIn('东', engine_learning.has_non_jis_kanji('果东地方校察片'))

        loop_text = '女にしろ\nここで\nここで\nここで\nここで\nここで\nここで'
        self.assertTrue(engine_learning.has_ngram_repetition_loop(loop_text))
        self.assertTrue(looks_like_ocr_hallucination(loop_text))
        self.assertFalse(engine_learning.has_ngram_repetition_loop('それはそれ、これはこれよ。'))
        self.assertFalse(engine_learning.has_ngram_repetition_loop('ハハハハハハ！！'))
        self.assertFalse(engine_learning.has_ngram_repetition_loop('………………'))

    def test_feedback_learns_contextual_confusions_lexicon_and_calibration(self):
        with tempfile.TemporaryDirectory() as tmp:
            store_file = Path(tmp) / 'engine_learning.json'
            engine_learning.clear_cache()
            # Feed 3 repeated contextual errors ('お膣に' -> 'お膳に') + cost telemetry
            for i in range(20):
                engine_learning.record_ocr_feedback(
                    'お膣に並べた料理', 'お膳に並べた料理',
                    baberu_stats={'max_cost': 1.2 + i * 0.05},
                    series='The Chef', origin='visual_ocr', path=store_file, save=False,
                )
                engine_learning.record_ocr_feedback(
                    'これは美味しい料理だ', 'これは美味しい料理だ',
                    baberu_stats={'max_cost': 0.25 + (i % 5) * 0.05},
                    series='The Chef', origin='visual_ocr', path=store_file, save=False,
                )
            engine_learning.save_store(engine_learning.load_store(store_file), store_file)

            rules = engine_learning.get_learned_confusions('The Chef', min_count=3, path=store_file)
            self.assertIn('お膣に', rules)
            self.assertEqual(rules['お膣に']['right'], 'お膳に')
            # High-confidence replacement fires only when uncertain (max_cost >= 0.45)
            fixed_low, applied_low = engine_learning.apply_high_confidence_confusions(
                'お膣に置く', baberu_stats={'max_cost': 0.10}, series='The Chef', path=store_file
            )
            self.assertEqual(fixed_low, 'お膣に置く')
            self.assertEqual(applied_low, [])

            fixed_hi, applied_hi = engine_learning.apply_high_confidence_confusions(
                'お膣に置く', baberu_stats={'max_cost': 0.85}, series='The Chef', path=store_file
            )
            self.assertEqual(fixed_hi, 'お膳に置く')
            self.assertEqual(len(applied_hi), 1)

            # Threshold calibration stays safely bounded
            self.assertTrue(0.30 <= engine_learning.get_ocr_retry_threshold(store_file) <= 0.55)
            self.assertTrue(0.45 <= engine_learning.get_vision_route_threshold(store_file) <= 0.72)

    def test_clean_audit_calibrates_paper_level_within_bounds(self):
        with tempfile.TemporaryDirectory() as tmp:
            store_file = Path(tmp) / 'engine_learning.json'
            engine_learning.record_clean_audit(
                regions=10, painted_1107=8, residual_swept=1, white_fallback=1,
                paper_medians=[236.0] * 25, path=store_file,
            )
            lvl = engine_learning.get_clean_paper_level(store_file)
            self.assertTrue(192 <= lvl <= 208)


class AdaptiveOcrTests(unittest.TestCase):
    def test_inner_trim_strips_balloon_border_and_keeps_interior_text(self):
        img = np.full((300, 260, 3), 80, np.uint8)
        cv2.ellipse(img, (130, 150), (105, 125), 0, 0, 360, (255, 255, 255), -1)
        cv2.ellipse(img, (130, 150), (105, 125), 0, 0, 360, (0, 0, 0), 6)
        cv2.line(img, (110, 90), (110, 210), (0, 0, 0), 5)
        cv2.line(img, (150, 90), (150, 210), (0, 0, 0), 5)
        outline = cv2.ellipse2Poly((130, 150), (105, 125), 0, 0, 360, 10).tolist()
        reg = {'detector': 'ai_balloon', 'box': [0, 0, 260, 300], 'outline': outline}
        trimmed = ocr_adaptive.make_inner_paper_trim(img, reg)
        self.assertIsNotNone(trimmed)
        # Border art removed & tighter than raw crop
        self.assertLess(trimmed.shape[0] * trimmed.shape[1], img.shape[0] * img.shape[1] * 0.75)
        self.assertGreater(int(np.median(trimmed[0, :])), 230)

    def test_split_strip_does_not_interleave_two_stacked_horizontal_lines(self):
        img = np.full((100, 480, 3), 255, np.uint8)
        cv2.rectangle(img, (20, 12), (450, 38), (0, 0, 0), -1)   # top line
        cv2.rectangle(img, (20, 62), (450, 88), (0, 0, 0), -1)   # bottom line
        parts = ocr_adaptive.make_split_strip(img)
        self.assertIsNotNone(parts)
        self.assertEqual(len(parts), 2)
        # Split horizontally into top/bottom strips, preserving full width (> 400px)
        self.assertGreater(parts[0].shape[1], 400)
        self.assertLess(parts[0].shape[0], 80)

    def test_split_cols_refuses_horizontal_text_and_splits_vertical_columns(self):
        # Horizontal text with clear row gaps: must NOT split RTL!
        horiz = np.full((180, 320, 3), 255, np.uint8)
        cv2.rectangle(horiz, (20, 25), (300, 55), (0, 0, 0), -1)
        cv2.rectangle(horiz, (20, 105), (300, 135), (0, 0, 0), -1)
        self.assertIsNone(ocr_adaptive.make_split_columns(horiz, vertical=True))

        # Vertical columns with clear vertical gutter: MUST split into [right, left]
        vert = np.full((300, 220, 3), 255, np.uint8)
        cv2.rectangle(vert, (30, 30), (80, 260), (0, 0, 0), -1)    # left column
        cv2.rectangle(vert, (140, 30), (190, 260), (0, 0, 0), -1)  # right column
        parts = ocr_adaptive.make_split_columns(vert, vertical=True)
        self.assertIsNotNone(parts)
        self.assertEqual(len(parts), 2)

    def test_read_adaptive_prefers_clean_inner_trim_over_box_drawing_artifact(self):
        img = np.full((300, 260, 3), 80, np.uint8)
        cv2.ellipse(img, (130, 150), (105, 125), 0, 0, 360, (255, 255, 255), -1)
        cv2.ellipse(img, (130, 150), (105, 125), 0, 0, 360, (0, 0, 0), 6)
        cv2.line(img, (120, 95), (120, 205), (0, 0, 0), 5)
        outline = cv2.ellipse2Poly((130, 150), (105, 125), 0, 0, 360, 10).tolist()
        reg = {'detector': 'ai_balloon', 'box': [0, 0, 260, 300], 'outline': outline}

        def fake_read(arr, cancel=None, stats=None):
            if arr.shape[0] < 240:
                if stats is not None:
                    stats.update(mean_cost=0.04, max_cost=0.12, tokens=4, non_jis_kanji=0, repetition_loop=False, hit_max_tokens=False)
                return '農家です'
            if stats is not None:
                stats.update(mean_cost=0.05, max_cost=0.15, tokens=4, non_jis_kanji=0, repetition_loop=False, hit_max_tokens=False)
            return '─家です'

        with tempfile.TemporaryDirectory() as tmp:
            txt, _st, trace = ocr_adaptive.read_adaptive(
                img, reg, fake_read, learning_path=Path(tmp) / 'learn.json'
            )
            self.assertEqual(txt, '農家です')
            self.assertIsNotNone(trace)
            self.assertEqual(trace['method'], 'inner_trim')

    def test_visual_ocr_reason_flags_non_jis_box_drawing_and_rep_loop(self):
        self.assertEqual(
            visual_ocr_reason({'jp': '果东地方校察片', 'baberu_stats': {'max_cost': 0.1}}),
            'non_jis_chinese_char',
        )
        self.assertEqual(
            visual_ocr_reason({'jp': '焼却─です', 'baberu_stats': {'max_cost': 0.1}}),
            'ocr_artifact_char',
        )
        self.assertEqual(
            visual_ocr_reason({'jp': '普通のセリフ', 'baberu_stats': {'max_cost': 0.1, 'repetition_loop': True}}),
            'baberu_repetition_loop',
        )


class CleanAndDetectionUpgradesTests(unittest.TestCase):
    def test_punctuation_mask_recognizes_question_bang_and_soft_ellipsis(self):
        # 1) '!?' inside white balloon
        img = np.full((120, 140, 3), 255, np.uint8)
        interior = np.zeros((120, 140), np.uint8)
        cv2.ellipse(interior, (70, 60), (62, 52), 0, 0, 360, 255, -1)
        # '!' stem + dot
        cv2.rectangle(img, (44, 28), (50, 68), (10, 10, 10), -1)
        cv2.circle(img, (47, 80), 4, (10, 10, 10), -1)
        # '?' curved hook (connected) + dot
        cv2.ellipse(img, (86, 38), (12, 10), 0, 180, 380, (10, 10, 10), 5)
        cv2.line(img, (97, 42), (86, 52), (10, 10, 10), 5)
        cv2.line(img, (86, 52), (86, 66), (10, 10, 10), 5)
        cv2.circle(img, (86, 80), 4, (10, 10, 10), -1)
        found = punctuation_mask(img, interior)
        self.assertIsNotNone(found)
        self.assertEqual(found[1], '!?')

        # 2) Soft/antialiased ellipsis dots (gray ~150) inside white balloon
        img2 = np.full((120, 100, 3), 255, np.uint8)
        int2 = np.zeros((120, 100), np.uint8)
        cv2.ellipse(int2, (50, 60), (44, 52), 0, 0, 360, 255, -1)
        for y in range(25, 95, 10):
            cv2.rectangle(img2, (48, y), (50, y + 2), (150, 150, 150), -1)
        found2 = punctuation_mask(img2, int2)
        self.assertIsNotNone(found2)
        self.assertEqual(found2[1], 'ellipsis')

    def test_split_text_groups_keeps_single_rounded_balloon_whole(self):
        # Single rounded rectangle/oval with only ~8% height taper at center must NOT be split!
        rgb = np.full((120, 240, 3), 255, np.uint8)
        interior = np.zeros((100, 220), np.uint8)
        cv2.ellipse(interior, (110, 50), (105, 48), 0, 0, 360, 255, -1)
        parent = {'box': [10, 10, 220, 100], 'interior': interior, 'detector': 'ai_balloon', 'detector_confidence': 0.96}
        ds = [
            {'box': [35, 25, 55, 50], 'kind': 'in_bubble', 'confidence': 0.95},
            {'box': [150, 25, 55, 50], 'kind': 'in_bubble', 'confidence': 0.95},
        ]
        self.assertEqual(len(split_text_groups(rgb, [parent], ds)), 1)

    def test_white_fallback_sweeps_floating_residual_glyph_and_protects_heads(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            img = np.full((1000, 1000, 3), 120, np.uint8)
            # Closed white oval balloon
            cv2.ellipse(img, (250, 250), (140, 180), 0, 0, 360, (252, 252, 252), -1)
            cv2.ellipse(img, (250, 250), (140, 180), 0, 0, 360, (0, 0, 0), 6)
            # Two glyphs inside: lower one already painted by 1107, upper one left behind!
            cv2.rectangle(img, (235, 160), (265, 195), (10, 10, 10), -1)  # residual '留'
            cv2.rectangle(img, (235, 230), (265, 290), (10, 10, 10), -1)  # painted '美'
            Image.fromarray(img).save(root / 'original.png')
            ov = np.zeros((1000, 1000, 4), np.uint8)
            ov[225:295, 230:270, :3] = 252
            ov[225:295, 230:270, 3] = 255
            Image.fromarray(ov, 'RGBA').save(root / 'ov.png')
            outline = cv2.ellipse2Poly((250, 250), (140, 180), 0, 0, 360, 10).tolist()
            manifest = {'schema': 1, 'width': 1000, 'height': 1000, 'regions': [{
                'id': 'B001', 'box': [110, 70, 280, 360], 'safe': [160, 120, 180, 260],
                'outline': outline, 'fill': [252, 252, 252], 'auto_clean': False,
                'detector': 'ai_balloon', 'source': '留美', 'warnings': [],
            }]}
            (root / 'manifest.json').write_text(json.dumps(manifest))
            result = {
                'overlay': str(root / 'ov.png'), 'applied': [], 'skipped': ['B001'],
                'review_ids': ['B001'], 'blocked': {'B001': 'x'},
                'skip_reason_codes': {'B001': '1107_REVIEW_CONTEXT_COMPONENT'},
                'painted_ids': ['B001'],
            }
            with patch.object(white_fallback, '_detect_heads_safe', return_value=[]):
                res = white_fallback.apply(result, root / 'manifest.json', {'B001'})
            self.assertEqual(res.get('residual_swept_ids'), ['B001'])
            ov_after = np.asarray(Image.open(root / 'ov.png'))
            self.assertTrue((ov_after[165:190, 240:260, 3] == 255).all(), 'residual glyph swept')
            self.assertEqual(int(ov_after[250, 112, 3]), 0, 'balloon outline untouched')

    def test_art_fallback_eligibility_blocks_banners_and_highres_conflicts(self):
        page_area = 1000 * 1000
        reg = {'id': 'B001', 'detector': 'comic_text_ai', 'box': [100, 100, 300, 120]}
        self.assertTrue(art_fallback._eligible(reg, '1107_ROLE_GUARD_FREE_TEXT', False, page_area))
        self.assertFalse(art_fallback._eligible(reg, '1107_ROLE_GUARD_BANNER_BOX', False, page_area))
        self.assertFalse(art_fallback._eligible({**reg, 'highres_conflict': True}, '1107_REVIEW_NO_SAFE_COMPONENT', False, page_area))
        self.assertFalse(art_fallback._eligible(reg, '1107_REVIEW_NO_SAFE_COMPONENT', True, page_area))


if __name__ == '__main__':
    unittest.main()
