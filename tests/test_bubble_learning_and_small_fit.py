"""Comprehensive unit & Python<->JSX parity tests for Pillar A1:

1. Multi-archetype bubble classification & bounded continuous learning
   (``manga_ai/engine_learning.py``).
2. Safe-belly usable inner box geometry & tail/starburst protrusion trimming
   (``manga_ai/bubble_refinement.py``).
3. Tight-crop border-stroke intrusion stripping & vertical furigana side-column
   suppression (``manga_ai/ocr_adaptive.py``, ``manga_ai/ocr_refinement.py``).
4. Oval diamond / belly balance bonus & micro/narrow-bubble smart fit rescue
   with exact Python<->ExtendScript parity (``manga_ai/layout_plan.py`` <->
   ``scripts/core.jsxinc``).
"""
from __future__ import annotations

import json
import math
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

from manga_ai import bubble_refinement, engine_learning, layout_plan, ocr_adaptive, ocr_refinement

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which('node')

JS_PARITY_RUNNER = r"""
const fs = require('fs'), vm = require('vm');
const ctx = {};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync('scripts/core.jsxinc', 'utf8'), ctx);
const req = JSON.parse(fs.readFileSync(0, 'utf8'));
const u = s => s.length * 0.5;
const normPlan = p => p ? {
  size: p.size,
  lines: Array.from(p.lines),
  axis: p.axis,
  baseline: p.baseline,
  lead: p.lead,
  fill: p.fill,
  quality: p.quality,
  score: p.selectionScore,
  microRescue: !!p.microRescue,
  rescueStrategy: p.rescueStrategy || null,
  leadingRatio: p.leadingRatio || null,
} : null;
const out = {
  plans: (req.plans || []).map(c => normPlan(ctx.MTA.planLayout(c.shape, c.paragraphs, u, c.ref, c.options))),
  micro: (req.micro || []).map(c => normPlan(ctx.MTA.planMicroBubbleFit(c.shape, c.paragraphs, u, c.ref, c.options))),
  wraps: (req.wraps || []).map(c => {
    const r = ctx.MTA.wrapScored(c.paragraphs, c.widths, s => s.length, c.sourceParagraphs, null, !!c.emergencySplit);
    return r ? { cost: r.cost, lines: Array.from(r.lines) } : null;
  }),
};
console.log(JSON.stringify(out));
"""


def _ellipse_shape(cx: float, cy: float, rx: float, ry: float) -> dict:
    rows = []
    for y in range(math.ceil(cy - ry) + 1, math.floor(cy + ry)):
        t = (y - cy) / ry
        if abs(t) >= 1.0:
            continue
        k = math.sqrt(1.0 - t * t)
        rows.append([y, round(cx - rx * k, 2), round(cx + rx * k, 2)])
    return {'box': [cx - rx, cy - ry, 2 * rx, 2 * ry], 'center': [cx, cy], 'rows': rows}


def _starburst_mask(size: int = 260, r_in: float = 68.0, r_out: float = 122.0, spikes: int = 14) -> np.ndarray:
    cx = cy = size / 2.0
    pts = []
    for i in range(spikes * 2):
        angle = (math.pi * i) / spikes
        r = r_out if (i % 2 == 0) else r_in
        pts.append([int(round(cx + r * math.cos(angle))), int(round(cy + r * math.sin(angle)))])
    mask = np.zeros((size, size), dtype=np.uint8)
    cv2.fillPoly(mask, [np.array(pts, dtype=np.int32)], 255)
    return mask


class MultiArchetypeLearningTests(unittest.TestCase):
    def test_classify_all_eight_bubble_archetypes(self):
        self.assertEqual(
            set(engine_learning.BUBBLE_ARCHETYPES),
            {
                'narrow_vertical',
                'micro_pill',
                'oval_standard',
                'starburst_shout',
                'box_caption',
                'double_conjoined',
                'cloud_thought',
                'borderless_float',
            },
        )
        cases = [
            ('narrow_vertical', [10, 20, 58, 220], dict(mask_fill_ratio=0.76, circularity=0.65, jaggedness=0.05)),
            ('micro_pill', [10, 20, 54, 72], dict(mask_fill_ratio=0.78, circularity=0.84, text_len=4)),
            ('oval_standard', [10, 20, 160, 200], dict(mask_fill_ratio=0.78, circularity=0.88, jaggedness=0.04)),
            ('starburst_shout', [10, 20, 220, 210], dict(mask_fill_ratio=0.52, circularity=0.31, jaggedness=0.46)),
            ('box_caption', [10, 20, 210, 110], dict(mask_fill_ratio=0.95, circularity=0.72, jaggedness=0.02)),
            ('double_conjoined', [10, 20, 240, 180], dict(mask_fill_ratio=0.70, lobe_count=2)),
            ('cloud_thought', [10, 20, 200, 165], dict(mask_fill_ratio=0.74, circularity=0.58, jaggedness=0.22)),
            ('borderless_float', [10, 20, 150, 80], dict(has_border=False, text_len=12)),
        ]
        for expected, box, kwargs in cases:
            with self.subTest(expected=expected):
                got = engine_learning.classify_bubble_archetype(box, **kwargs)
                self.assertEqual(got, expected)

        # Both h/w and w/h aspect_ratio conventions classify tall vertical balloons consistently
        self.assertEqual(
            engine_learning.classify_bubble_archetype([0, 0, 60, 180], aspect_ratio=0.33),
            'narrow_vertical',
        )
        self.assertEqual(
            engine_learning.classify_bubble_archetype([0, 0, 60, 180], aspect_ratio=3.0),
            'narrow_vertical',
        )

    def test_archetype_feedback_priors_bounded_smoothed_and_v1_compatible(self):
        with tempfile.TemporaryDirectory() as tmp:
            store_file = Path(tmp) / 'engine_learning.json'
            engine_learning.clear_cache()

            # Write a legacy v1 store JSON without any 'archetypes' key
            legacy_v1 = {
                'schema_version': 1,
                'updated_at': '2026-01-01T00:00:00+00:00',
                'ocr': {'calibration': {'retry_max_cost_threshold': 0.41}},
                'clean': {'calibration': {'paper_level': 202}},
                'history': [],
            }
            store_file.write_text(json.dumps(legacy_v1), encoding='utf8')

            loaded = engine_learning.load_store(store_file)
            self.assertEqual(loaded['schema_version'], 1)
            self.assertAlmostEqual(loaded['ocr']['calibration']['retry_max_cost_threshold'], 0.41)
            self.assertEqual(loaded['clean']['calibration']['paper_level'], 202)
            self.assertEqual(set(loaded['archetypes'].keys()), set(engine_learning.BUBBLE_ARCHETYPES))

            # Defaults differ sensibly by archetype before any observations
            p_star_0 = engine_learning.recommend_archetype_priors(loaded, 'starburst_shout')
            p_box_0 = engine_learning.recommend_archetype_priors(loaded, 'box_caption')
            p_float_0 = engine_learning.recommend_archetype_priors(loaded, 'borderless_float')
            self.assertGreater(p_star_0['safe_inset_ratio'], p_box_0['safe_inset_ratio'])
            self.assertLess(p_float_0['sfx_disambiguation_confidence'], p_box_0['sfx_disambiguation_confidence'])

            # Accumulate > MAX_ARCHETYPE_SAMPLES events to verify strict size bounds + directional learning
            for i in range(engine_learning.MAX_ARCHETYPE_SAMPLES + 80):
                engine_learning.record_archetype_feedback(
                    loaded,
                    'starburst_shout',
                    outcome='border_intrusion' if i % 2 == 0 else 'ok',
                    inset_ratio=0.22,
                    ocr_conf=0.72,
                    sfx_confused=(i % 3 == 0),
                )
            for _ in range(40):
                engine_learning.record_archetype_feedback(
                    loaded,
                    'micro_pill',
                    outcome='overflow',
                    inset_ratio=0.04,
                    ocr_conf=0.68,
                    sfx_confused=False,
                )

            star_entry = loaded['archetypes']['starburst_shout']
            self.assertLessEqual(len(star_entry['inset_samples']), engine_learning.MAX_ARCHETYPE_SAMPLES)
            self.assertLessEqual(len(star_entry['ocr_conf_samples']), engine_learning.MAX_ARCHETYPE_SAMPLES)
            self.assertEqual(len(loaded['archetypes']), len(engine_learning.BUBBLE_ARCHETYPES))

            p_star_1 = engine_learning.recommend_archetype_priors(loaded, 'starburst_shout')
            p_micro_1 = engine_learning.recommend_archetype_priors(loaded, 'micro_pill')
            self.assertGreater(p_star_1['safe_inset_ratio'], p_star_0['safe_inset_ratio'])
            self.assertLess(p_star_1['sfx_disambiguation_confidence'], p_star_0['sfx_disambiguation_confidence'])
            self.assertTrue(0.03 <= p_star_1['safe_inset_ratio'] <= 0.28)
            self.assertTrue(0.03 <= p_star_1['ocr_pad_ratio'] <= 0.16)
            self.assertTrue(0.25 <= p_star_1['sfx_disambiguation_confidence'] <= 0.98)
            self.assertTrue(0.03 <= p_micro_1['safe_inset_ratio'] <= 0.28)
            self.assertLess(p_micro_1['safe_inset_ratio'], 0.08)
            self.assertTrue(p_micro_1['needs_micro_fit'])

            # Persist and reload from disk cleanly
            engine_learning.save_store(loaded, store_file)
            engine_learning.clear_cache()
            reloaded = engine_learning.load_store(store_file)
            self.assertEqual(
                engine_learning.recommend_archetype_priors(reloaded, 'starburst_shout'),
                p_star_1,
            )

    def test_learn_from_page_regions_persists_across_volumes(self):
        with tempfile.TemporaryDirectory() as tmp:
            store_file = Path(tmp) / 'vol_learning.json'
            engine_learning.clear_cache()

            star_mask = _starburst_mask(220, r_in=58, r_out=105, spikes=14)
            rect_mask = np.full((100, 180), 255, dtype=np.uint8)
            regions = [
                {'id': 'B001', 'box': [20, 20, 220, 220], 'interior': star_mask, 'detector': 'ai_balloon', 'confidence': 82},
                {'id': 'B002', 'box': [300, 20, 180, 100], 'interior': rect_mask, 'detector': 'ai_balloon', 'confidence': 95},
                {'id': 'B003', 'box': [520, 20, 56, 70], 'detector': 'ai_balloon', 'source': 'チワッ', 'confidence': 76},
                {'id': 'B004', 'box': [600, 20, 120, 70], 'detector': 'comic_text_ai', 'source': 'ドンッ', 'sfx_confused': True},
            ]
            events = [
                {'region_id': 'B003', 'outcome': 'rescued', 'inset_ratio': 0.05, 'ocr_conf': 0.88},
                {'region_id': 'B004', 'outcome': 'sfx_confused', 'sfx_confused': True, 'ocr_conf': 0.45},
            ]

            rep = engine_learning.learn_from_page_regions(regions, feedback_events=events, store_path=store_file)
            self.assertTrue(store_file.is_file())
            self.assertEqual(rep['regions_processed'], 4)
            self.assertEqual(rep['region_archetypes']['B001'], 'starburst_shout')
            self.assertEqual(rep['region_archetypes']['B002'], 'box_caption')
            self.assertEqual(rep['region_archetypes']['B003'], 'micro_pill')
            self.assertEqual(rep['region_archetypes']['B004'], 'borderless_float')

            # Second volume accumulates on top of persisted priors
            rep2 = engine_learning.learn_from_page_regions(regions, feedback_events=events, store_path=store_file)
            self.assertEqual(rep2['priors']['starburst_shout']['observations'], 2)
            self.assertEqual(rep2['priors']['borderless_float']['observations'], 2)
            self.assertLess(rep2['priors']['borderless_float']['sfx_disambiguation_confidence'], 0.60)
            s = engine_learning.summary(store_file)
            self.assertEqual(s['archetype_observations']['micro_pill'], 2)

    def test_shared_library_fallback_preserves_archetype_priors(self):
        import os
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            appdata = root / 'appdata'
            shared = root / 'shared'
            shared.mkdir(parents=True)
            shared_store = shared / engine_learning.STORE_FILENAME

            engine_learning.clear_cache()
            engine_learning.learn_from_page_regions(
                [{'id': 'B001', 'box': [0, 0, 56, 70], 'source': 'チワッ'}],
                feedback_events=[{'region_id': 'B001', 'outcome': 'rescued', 'inset_ratio': 0.05, 'ocr_conf': 0.9}],
                store_path=shared_store,
            )
            engine_learning.clear_cache()

            with patch.dict(os.environ, {
                'MMT_APP_DATA_DIR': str(appdata),
                'MMT_SHARED_LIBRARY_DIR': str(shared),
            }):
                loaded = engine_learning.load_store()
                priors = engine_learning.recommend_archetype_priors(loaded, 'micro_pill')
                self.assertEqual(priors['observations'], 1)
                self.assertTrue(priors['needs_micro_fit'])


class BubbleSafeBellyGeometryTests(unittest.TestCase):
    def test_compute_usable_inner_box_trims_bottom_and_side_tails(self):
        # 1) Oval belly (y=20..180, center y=100) + 80px narrow bottom speech tail (y=180..260)
        mask = np.zeros((240, 140), dtype=np.uint8)
        cv2.ellipse(mask, (70, 80), (65, 78), 0, 0, 360, 255, -1)
        cv2.fillPoly(mask, [np.array([[58, 145], [82, 145], [70, 238]], dtype=np.int32)], 255)
        box = [50, 20, 140, 240]
        ux, uy, uw, uh = bubble_refinement.compute_usable_inner_box(box, mask)
        self.assertGreaterEqual(ux, box[0])
        self.assertGreaterEqual(uy, box[1])
        self.assertLessEqual(ux + uw, box[0] + box[2])
        self.assertLessEqual(uy + uh, box[1] + box[3])
        # Tail (local y > 165 -> page y > 185) must be trimmed off
        self.assertLessEqual(uy + uh, 192)
        belly_cy = uy + uh / 2.0
        self.assertLess(abs(belly_cy - 100.0), 12.0, f'Tail pulled belly center to {belly_cy}')

        # 2) Oval belly + long narrow left pointer on a full-page mask
        page_mask = np.zeros((400, 400), dtype=np.uint8)
        cv2.ellipse(page_mask, (210, 150), (65, 75), 0, 0, 360, 255, -1)
        cv2.fillPoly(page_mask, [np.array([[155, 138], [155, 162], [65, 150]], dtype=np.int32)], 255)
        full_box = [65, 75, 210, 150]
        fx, fy, fw, fh = bubble_refinement.compute_usable_inner_box(full_box, page_mask)
        self.assertGreaterEqual(fx, 140, f'Left pointer was not trimmed: fx={fx}')
        self.assertLessEqual(fw, 135)
        belly_cx = fx + fw / 2.0
        self.assertLess(abs(belly_cx - 210.0), 12.0)

    def test_compute_usable_inner_box_trims_starburst_spikes_and_preserves_rect(self):
        star = _starburst_mask(260, r_in=68, r_out=122, spikes=14)
        box = [100, 100, 260, 260]
        ux, uy, uw, uh = bubble_refinement.compute_usable_inner_box(box, star)
        # Spikes extend to diameter 244, inner belly diameter is ~136; usable box must stay inside belly
        self.assertLess(uw, 175)
        self.assertLess(uh, 175)
        self.assertGreater(uw, 90)
        self.assertGreater(uh, 90)
        local_fill = float(np.mean(star[uy - 100:uy - 100 + uh, ux - 100:ux - 100 + uw] > 0))
        self.assertGreaterEqual(local_fill, 0.84, f'Starburst usable box leaked into spike notches: fill={local_fill}')

        # Plain caption rectangle keeps nearly full usable dimensions
        rect = np.full((110, 200), 255, dtype=np.uint8)
        rx, ry, rw, rh = bubble_refinement.compute_usable_inner_box([10, 20, 200, 110], rect)
        self.assertGreaterEqual(rw, 190)
        self.assertGreaterEqual(rh, 104)

        # Box-only fallback (mask=None) stays strictly inside box
        bx, by, bw, bh = bubble_refinement.compute_usable_inner_box([10, 20, 100, 80], None)
        self.assertEqual([bx, by, bw, bh], [18, 26, 84, 68])

        # Geometry analyzer classifies starburst accurately
        geom = bubble_refinement.analyze_bubble_geometry(box, star)
        self.assertEqual(geom['archetype'], 'starburst_shout')
        self.assertGreater(geom['tail_trimmed_ratio'], 0.45)


class OcrBorderAndFuriganaTests(unittest.TestCase):
    def test_strip_border_strokes_removes_ring_and_preserves_small_katakana_and_punct(self):
        # 1) Tight oval bubble crop with dark ring touching all 4 edges + small interior strokes ('チワッ' / '？！')
        crop = np.full((120, 96, 3), 252, dtype=np.uint8)
        cv2.ellipse(crop, (48, 60), (47, 59), 0, 0, 360, (12, 12, 12), 5)
        # Interior glyph cluster: 3 small katakana-sized strokes + 2 tiny dakuten/punctuation dots
        interior_coords = [
            (38, 24, 58, 30),   # 'チ' top bar
            (46, 22, 50, 44),   # 'チ' stem
            (38, 52, 58, 68),   # 'ワ'
            (41, 78, 45, 86),   # 'ッ' left stroke
            (48, 78, 52, 86),   # 'ッ' mid stroke
            (54, 78, 58, 92),   # 'ッ' right stroke
        ]
        for x0, y0, x1, y1 in interior_coords:
            cv2.rectangle(crop, (x0, y0), (x1, y1), (10, 10, 10), -1)

        cleaned, meta = ocr_adaptive.strip_border_stroke_intrusions(crop, return_meta=True)
        self.assertTrue(meta['changed'])
        self.assertGreaterEqual(meta['removed_components'], 1)
        # Border ring pixels must now be white paper
        self.assertGreater(int(cleaned[60, 1, 0]), 230)
        self.assertGreater(int(cleaned[1, 48, 0]), 230)
        # Every interior stroke must be preserved intact
        for x0, y0, x1, y1 in interior_coords:
            patch = cleaned[y0:y1, x0:x1, 0]
            self.assertLess(int(patch.min()), 20, f'Interior stroke {(x0, y0, x1, y1)} was damaged!')

        # 2) Tiny ellipsis ('…', 3 small 3x3 dots) inside a thick dark bubble ring
        ell_crop = np.full((64, 52, 3), 250, dtype=np.uint8)
        cv2.ellipse(ell_crop, (26, 32), (25, 31), 0, 0, 360, (8, 8, 8), 4)
        for dy in (20, 31, 42):
            cv2.rectangle(ell_crop, (24, dy), (27, dy + 3), (10, 10, 10), -1)
        ell_clean, ell_meta = ocr_adaptive.strip_border_stroke_intrusions(ell_crop, return_meta=True)
        self.assertTrue(ell_meta['changed'])
        self.assertGreater(int(ell_clean[32, 1, 0]), 230)
        for dy in (20, 31, 42):
            self.assertLess(int(ell_clean[dy + 1, 25, 0]), 25, 'Ellipsis dot lost!')

        # 3) Interior-aligned glyph lightly grazing the top edge is PROTECTED, while starburst edge tooth is stripped
        graze_crop = np.full((110, 100, 3), 252, dtype=np.uint8)
        # Main vertical interior glyphs at x=40..60
        cv2.rectangle(graze_crop, (42, 34), (58, 56), (12, 12, 12), -1)
        cv2.rectangle(graze_crop, (42, 66), (58, 90), (12, 12, 12), -1)
        # Compact top character lightly touching y=0 (small contact width 4px out of 22px height)
        cv2.rectangle(graze_crop, (48, 0), (52, 4), (12, 12, 12), -1)
        cv2.rectangle(graze_crop, (42, 4), (58, 22), (12, 12, 12), -1)
        # Wide-base dark starburst tooth on the right edge (outside interior text bbox)
        cv2.fillPoly(graze_crop, [np.array([[99, 30], [99, 62], [87, 46]], dtype=np.int32)], (10, 10, 10))
        graze_clean, graze_meta = ocr_adaptive.strip_border_stroke_intrusions(graze_crop, return_meta=True)
        self.assertTrue(graze_meta['changed'])
        self.assertGreater(int(graze_clean[46, 95, 0]), 230, 'Right starburst edge tooth must be stripped')
        self.assertLess(int(graze_clean[12, 50, 0]), 30, 'Interior-aligned top glyph grazing y=0 must be preserved')

        # 4) Dark/inverted bubble (white text on black) must NEVER be altered
        inv = np.full((80, 80, 3), 15, dtype=np.uint8)
        cv2.rectangle(inv, (30, 20), (50, 60), (250, 250, 250), -1)
        inv_out, inv_meta = ocr_adaptive.strip_border_stroke_intrusions(inv, return_meta=True)
        self.assertFalse(inv_meta['changed'])
        self.assertTrue(np.array_equal(inv, inv_out))

    def test_suppress_vertical_furigana_removes_ruby_column_and_falls_back_safely(self):
        # 1) Dominant vertical main kanji column + narrow high-frequency ruby column on its RIGHT
        crop = np.full((200, 130, 3), 254, dtype=np.uint8)
        # Main column x=34..68 (width 34), 4 dense kanji blocks
        for y0 in (18, 60, 102, 144):
            cv2.rectangle(crop, (34, y0), (67, y0 + 30), (15, 15, 15), 3)
            cv2.line(crop, (50, y0), (50, y0 + 30), (15, 15, 15), 3)
            cv2.line(crop, (34, y0 + 15), (67, y0 + 15), (15, 15, 15), 3)
        # Narrow ruby column x=74..84 (width 11, ratio 0.32), 7 small stacked kana blocks
        for y0 in (20, 42, 64, 86, 108, 130, 152):
            cv2.rectangle(crop, (74, y0), (84, y0 + 10), (20, 20, 20), 2)

        cleaned, meta = ocr_adaptive.suppress_vertical_furigana_noise(crop, return_meta=True)
        self.assertTrue(meta['changed'])
        self.assertEqual(len(meta['suppressed_columns']), 1)
        # Ruby region should now be paper-white
        self.assertGreater(int(cleaned[20:165, 74:85, 0].min()), 230)
        # Main kanji column must be 100% preserved
        self.assertTrue(np.array_equal(cleaned[:, 34:68], crop[:, 34:68]))

        # 2) Two equal-width normal dialogue columns MUST NOT be suppressed (safe fallback)
        two_col = np.full((200, 140, 3), 254, dtype=np.uint8)
        for cx0 in (24, 82):
            for y0 in (20, 65, 110, 155):
                cv2.rectangle(two_col, (cx0, y0), (cx0 + 30, y0 + 28), (15, 15, 15), 3)
        two_out, two_meta = ocr_adaptive.suppress_vertical_furigana_noise(two_col, return_meta=True)
        self.assertFalse(two_meta['changed'])
        self.assertTrue(np.array_equal(two_out, two_col))

        # 3) Main column + ellipsis dots ('…') on the right MUST NOT be suppressed
        with_ell = np.full((200, 120, 3), 254, dtype=np.uint8)
        for y0 in (20, 65, 110, 155):
            cv2.rectangle(with_ell, (34, y0), (66, y0 + 28), (15, 15, 15), 3)
        for y0 in (30, 50, 70, 90, 110):
            cv2.rectangle(with_ell, (74, y0), (76, y0 + 2), (15, 15, 15), -1)
        ell_out, ell_meta = ocr_adaptive.suppress_vertical_furigana_noise(with_ell, return_meta=True)
        self.assertFalse(ell_meta['changed'])
        self.assertTrue(np.array_equal(ell_out, with_ell))

        # 4) ocr_refinement.refine_tight_crop composes border stripping + furigana suppression
        combo = np.full((220, 140, 3), 254, dtype=np.uint8)
        cv2.ellipse(combo, (70, 110), (69, 109), 0, 0, 360, (10, 10, 10), 4)
        for y0 in (32, 72, 112, 152):
            cv2.rectangle(combo, (38, y0), (70, y0 + 28), (15, 15, 15), 3)
            cv2.line(combo, (54, y0), (54, y0 + 28), (15, 15, 15), 3)
        for y0 in (34, 56, 78, 100, 122, 144, 166):
            cv2.rectangle(combo, (77, y0), (87, y0 + 10), (20, 20, 20), 2)
        ref_out, ref_meta = ocr_refinement.refine_tight_crop(combo, vertical=True, return_meta=True)
        self.assertTrue(ref_meta['border_stripped'])
        self.assertTrue(ref_meta['furigana_suppressed'])
        self.assertGreater(int(ref_out[110, 1, 0]), 230)
        self.assertGreater(int(ref_out[34:176, 77:88, 0].min()), 230)
        self.assertTrue(np.array_equal(ref_out[30:182, 36:72], combo[30:182, 36:72]))

    def test_read_adaptive_uses_border_strip_and_furigana_suppress_candidates(self):
        with tempfile.TemporaryDirectory() as tmp:
            learn_file = Path(tmp) / 'learn.json'

            # 1) Tight crop with partial corner border arcs: border_strip removes arcs and fixes artifact read
            tight_crop = np.full((90, 80, 3), 252, dtype=np.uint8)
            # Partial dark bubble arcs intruding at top-left and bottom-right corners
            cv2.circle(tight_crop, (0, 0), 18, (10, 10, 10), 4)
            cv2.circle(tight_crop, (79, 89), 18, (10, 10, 10), 4)
            cv2.rectangle(tight_crop, (28, 22), (52, 68), (12, 12, 12), 3)

            def fake_border_read(arr, cancel=None, stats=None):
                has_corner_arc = int(arr[2, 16, 0]) < 100 or int(arr[-3, -17, 0]) < 100
                if not has_corner_arc:
                    if stats is not None:
                        stats.update(mean_cost=0.05, max_cost=0.14, tokens=3, non_jis_kanji=0, repetition_loop=False, hit_max_tokens=False)
                    return 'チワッ'
                if stats is not None:
                    stats.update(mean_cost=0.22, max_cost=0.80, tokens=4, non_jis_kanji=0, repetition_loop=False, hit_max_tokens=False)
                return '─チワッ'

            txt_b, _stb, trace_b = ocr_adaptive.read_adaptive(
                tight_crop, {'box': [0, 0, 80, 90]}, fake_border_read,
                vertical=True, learning_path=learn_file,
            )
            self.assertEqual(txt_b, 'チワッ')
            self.assertIsNotNone(trace_b)
            self.assertIn(trace_b['method'], ('border_strip', 'inner_trim'))

            # 2) Vertical kanji + furigana side-column: furigana_suppress drops interleaved ruby kana
            furi_crop = np.full((180, 120, 3), 254, dtype=np.uint8)
            for y0 in (24, 64, 104):
                cv2.rectangle(furi_crop, (32, y0), (62, y0 + 26), (15, 15, 15), 3)
            for y0 in (26, 48, 70, 92, 114):
                cv2.rectangle(furi_crop, (69, y0), (78, y0 + 10), (15, 15, 15), 2)

            def fake_furi_read(arr, cancel=None, stats=None):
                gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
                col_ink = np.count_nonzero(gray < 175, axis=0)
                nz = np.flatnonzero(col_ink > 0)
                runs = np.split(nz, np.flatnonzero(np.diff(nz) > 1) + 1) if nz.size else []
                has_ruby = any(3 <= (r[-1] - r[0] + 1) <= 13 for r in runs)
                if not has_ruby:
                    if stats is not None:
                        stats.update(mean_cost=0.04, max_cost=0.14, tokens=4, non_jis_kanji=0, repetition_loop=False, hit_max_tokens=False)
                    return '東京料理'
                if stats is not None:
                    stats.update(mean_cost=0.35, max_cost=0.92, tokens=6, non_jis_kanji=0, repetition_loop=False, hit_max_tokens=False)
                return '東と京う料理'

            txt_f, _stf, trace_f = ocr_adaptive.read_adaptive(
                furi_crop, {'box': [0, 0, 120, 180]}, fake_furi_read,
                vertical=True, learning_path=learn_file,
            )
            self.assertEqual(txt_f, '東京料理')
            self.assertIsNotNone(trace_f)
            self.assertEqual(trace_f['method'], 'furigana_suppress')


class BalloonHarmonyAndMicroFitParityTests(unittest.TestCase):
    def _run_js(self, payload: dict) -> dict:
        self.assertIsNotNone(NODE, 'Node.js is required for Python<->JS parity verification')
        res = subprocess.run(
            [NODE, '-e', JS_PARITY_RUNNER],
            input=json.dumps(payload, ensure_ascii=False),
            capture_output=True,
            text=True,
            cwd=ROOT,
            check=True,
        )
        return json.loads(res.stdout)

    def test_oval_diamond_belly_balance_and_golden_fixture_preservation_with_js_parity(self):
        # 1) Golden break fixture in test_lettering_planner.js MUST remain unbroken
        golden_shape = _ellipse_shape(150, 110, 95, 100)
        golden_opts = {'min': 10, 'max': 56, 'leading': 1.1}
        golden_py = layout_plan.plan_layout(golden_shape, ['…và nói “Em yêu anh” đi.'], lambda s: len(s) * 0.5, 1.0, dict(golden_opts))
        self.assertIsNotNone(golden_py)
        self.assertEqual(golden_py['lines'], ['…và nói', '“Em yêu', 'anh” đi.'])

        # 2) Oval diamond bonus rewards a symmetric wider-middle belly over a flat wrap in tapered ovals,
        #    while rectangular boxes remain unaffected (bonus strictly gated on oval taper).
        oval = _ellipse_shape(120, 110, 92, 95)
        diamond_text = ['Đừng nói dối mọi người nữa nhé']
        diamond_opts = {'min': 14, 'max': 44, 'leading': 1.12, 'autoLayout': True}
        diamond_py = layout_plan.plan_layout(oval, diamond_text, lambda s: len(s) * 0.5, 1.15, dict(diamond_opts))
        self.assertIsNotNone(diamond_py)
        if len(diamond_py['lines']) == 3:
            w0, w1, w2 = [len(ln) for ln in diamond_py['lines']]
            self.assertGreaterEqual(w1, min(w0, w2), f'Expected balanced oval belly: {diamond_py["lines"]}')

        # Direct diamond vs flat comparison on a 3-line tapered oval (identical total width 33, realistic fill ~42%)
        taper_oval = _ellipse_shape(100, 90, 88, 60)
        diamond_str = 'aaaa aaaa bbbbbb bbbbbb cccc cccc'
        flat_str = 'aaaaa aaaaa bbbbb bbbbb ccccc ccccc'
        p_diamond = layout_plan.plan_layout(
            taper_oval, [diamond_str], lambda s: len(s) * 0.5, 1.1,
            {'min': 20, 'max': 20, 'leading': 1.15, 'lineCount': 3},
        )
        p_flat = layout_plan.plan_layout(
            taper_oval, [flat_str], lambda s: len(s) * 0.5, 1.1,
            {'min': 20, 'max': 20, 'leading': 1.15, 'lineCount': 3},
        )
        self.assertIsNotNone(p_diamond)
        self.assertIsNotNone(p_flat)
        self.assertEqual(p_diamond['lines'], ['aaaa aaaa', 'bbbbbb bbbbbb', 'cccc cccc'])
        self.assertEqual(p_flat['lines'], ['aaaaa aaaaa', 'bbbbb bbbbb', 'ccccc ccccc'])
        self.assertLess(p_diamond['quality'], p_flat['quality'])

        # Verify exact Python<->JS parity on all oval diamond cases
        js = self._run_js({
            'plans': [
                {'shape': golden_shape, 'paragraphs': ['…và nói “Em yêu anh” đi.'], 'ref': 1.0, 'options': golden_opts},
                {'shape': oval, 'paragraphs': diamond_text, 'ref': 1.15, 'options': diamond_opts},
                {'shape': taper_oval, 'paragraphs': [diamond_str], 'ref': 1.1,
                 'options': {'min': 20, 'max': 20, 'leading': 1.15, 'lineCount': 3}},
                {'shape': taper_oval, 'paragraphs': [flat_str], 'ref': 1.1,
                 'options': {'min': 20, 'max': 20, 'leading': 1.15, 'lineCount': 3}},
            ]
        })['plans']
        for py_p, js_p in zip((golden_py, diamond_py, p_diamond, p_flat), js):
            self.assertEqual(py_p['lines'], js_p['lines'])
            self.assertAlmostEqual(py_p['size'], js_p['size'], places=6)
            self.assertAlmostEqual(py_p['axis'], js_p['axis'], places=6)
            self.assertAlmostEqual(py_p['baseline'], js_p['baseline'], places=6)
            self.assertAlmostEqual(py_p['quality'], js_p['quality'], places=6)

    def test_micro_bubble_fit_rescue_and_exact_python_jsx_parity(self):
        unit = lambda s: len(s) * 0.5

        # Case A: Tight horizontal padding rescues a micro pill (< 75px) where normal pad overflows by 2px
        # Width 52px, size 24, 'Bình' = 4*0.5*24 = 48px. Normal pad = 2.08*2 = 4.16 -> 47.84 < 48 (FAIL).
        # Compact pad = 1.04*2 = 2.08 -> 49.92 >= 48 (PASS!).
        micro_pad_shape = layout_plan.rect_shape([0, 0, 52, 68])
        micro_pad_opts = {'min': 24, 'max': 24, 'leading': 1.30}
        self.assertIsNone(layout_plan.plan_layout(micro_pad_shape, ['Bình'], unit, 1.15, dict(micro_pad_opts, microRescue=False)))
        res_pad = layout_plan.plan_micro_bubble_fit(micro_pad_shape, ['Bình'], unit, 1.15, dict(micro_pad_opts))
        self.assertIsNotNone(res_pad)
        self.assertTrue(res_pad.get('microRescue'))
        self.assertEqual(res_pad['rescueStrategy'], 'compact_pad')
        self.assertGreaterEqual(res_pad['lead'] / res_pad['size'], layout_plan.SAFE_MICRO_LEADING_FLOOR)

        # Case B: Leading floor (>= 1.12) rescues a short micro bubble where leading=1.42 overflows height
        # Short 36px-tall rect with 2 lines at size 14: ref_ratio=1.15 -> rh=16.1.
        # At leading 1.42: 2 lines need 16.1 + 19.88 = 35.98 (~36..37px rounded -> FAIL in 35px height).
        # At leading 1.12: 2 lines need 16.1 + 15.68 = 31.78 <= 35px (PASS!).
        micro_lead_shape = layout_plan.rect_shape([0, 0, 56, 35])
        micro_lead_opts = {'min': 14, 'max': 24, 'leading': 1.42}
        self.assertIsNone(layout_plan.plan_layout(micro_lead_shape, ['Không sao'], unit, 1.15, dict(micro_lead_opts, microRescue=False)))
        res_lead = layout_plan.plan_micro_bubble_fit(micro_lead_shape, ['Không sao'], unit, 1.15, dict(micro_lead_opts))
        self.assertIsNotNone(res_lead)
        self.assertTrue(res_lead.get('microRescue'))
        self.assertIn(res_lead['rescueStrategy'], ('compact_pad_leading_mid', 'compact_pad_leading'))
        self.assertGreaterEqual(res_lead['lead'] / res_lead['size'], 1.12 - 1e-9)

        # Case C: Multi-hyphen / slash / internal-ellipsis emergency token split rescues narrow vertical bubbles
        narrow_shape = layout_plan.rect_shape([0, 0, 56, 170])
        narrow_opts = {'min': 14, 'max': 26, 'leading': 1.30}
        emergency_cases = [
            (['Ha-ha-ha!'], 'Ha-ha-ha!'),
            (['Jean-Luc-Picard'], 'Jean-Luc-Picard'),
            (['bếp/quầy'], 'bếp/quầy'),
            (['Không…đâu'], 'Không…đâu'),
        ]
        py_emerg = []
        for paras, joined_expected in emergency_cases:
            # Must fail when microRescue is disabled (normal _HYPHEN_SPLIT cannot split 2-hyphen / slash / ellipsis)
            self.assertIsNone(layout_plan.plan_layout(narrow_shape, paras, unit, 1.15, dict(narrow_opts, microRescue=False)))
            # Automatic rescue via plan_layout AND direct plan_micro_bubble_fit both succeed identically
            auto_res = layout_plan.plan_layout(narrow_shape, paras, unit, 1.15, dict(narrow_opts))
            direct_res = layout_plan.plan_micro_bubble_fit(narrow_shape, paras, unit, 1.15, dict(narrow_opts))
            self.assertIsNotNone(auto_res, f'Failed to rescue {paras}')
            self.assertEqual(auto_res['lines'], direct_res['lines'])
            self.assertAlmostEqual(auto_res['size'], direct_res['size'], places=6)
            self.assertTrue(auto_res.get('microRescue'))
            self.assertGreaterEqual(auto_res['lead'] / auto_res['size'], 1.12 - 1e-9)
            # Rejoining lines without spaces recovers exact original token text (no characters lost!)
            self.assertEqual(''.join(auto_res['lines']), joined_expected)
            py_emerg.append(auto_res)

        # Case D: Safety guards — NEVER split trailing punctuation ('không?'), NEVER violate sizePolicy='fixed',
        # and ALWAYS enforce safe leading floor >= 1.12 even when caller passes smaller leading (< 1.12)
        res_low_lead = layout_plan.plan_micro_bubble_fit(
            micro_pad_shape,
            ['Bình'],
            unit,
            1.15,
            {'min': 24, 'max': 24, 'leading': 1.02},
        )
        self.assertIsNotNone(res_low_lead)
        self.assertGreaterEqual(res_low_lead['lead'] / res_low_lead['size'], 1.12 - 1e-9)

        self.assertIsNone(
            layout_plan.plan_micro_bubble_fit(
                layout_plan.rect_shape([0, 0, 80, 180]),
                ['không?'],
                unit,
                1.15,
                {'min': 27, 'max': 33, 'leading': 1.18},
            )
        )
        self.assertIsNone(
            layout_plan.plan_micro_bubble_fit(
                micro_pad_shape,
                ['Bình'],
                unit,
                1.15,
                {'min': 24, 'max': 24, 'leading': 1.30, 'sizePolicy': 'fixed'},
            )
        )

        # Case E: Exact Python <-> ExtendScript parity on ALL micro-bubble rescues & emergency wraps!
        js_payload = {
            'micro': [
                {'shape': micro_pad_shape, 'paragraphs': ['Bình'], 'ref': 1.15, 'options': micro_pad_opts},
                {'shape': micro_lead_shape, 'paragraphs': ['Không sao'], 'ref': 1.15, 'options': micro_lead_opts},
                *[
                    {'shape': narrow_shape, 'paragraphs': paras, 'ref': 1.15, 'options': narrow_opts}
                    for paras, _ in emergency_cases
                ],
                {'shape': layout_plan.rect_shape([0, 0, 80, 180]), 'paragraphs': ['không?'], 'ref': 1.15,
                 'options': {'min': 27, 'max': 33, 'leading': 1.18}},
                {'shape': micro_pad_shape, 'paragraphs': ['Bình'], 'ref': 1.15,
                 'options': {'min': 24, 'max': 24, 'leading': 1.30, 'sizePolicy': 'fixed'}},
            ],
            'plans': [
                {'shape': narrow_shape, 'paragraphs': ['Jean-Luc-Picard'], 'ref': 1.15, 'options': dict(narrow_opts, autoLayout=True)},
                {'shape': micro_lead_shape, 'paragraphs': ['Không sao'], 'ref': 1.15, 'options': dict(micro_lead_opts, autoLayout=True)},
            ],
            'wraps': [
                {'paragraphs': ['Jean-Luc-Picard'], 'widths': [7, 7, 7], 'emergencySplit': True},
                {'paragraphs': ['Không…đâu'], 'widths': [6, 6], 'emergencySplit': True},
                {'paragraphs': ['không?'], 'widths': [5, 5], 'emergencySplit': True},
            ],
        }
        js = self._run_js(js_payload)

        expected_micro = [res_pad, res_lead, *py_emerg, None, None]
        for py_m, js_m in zip(expected_micro, js['micro']):
            if py_m is None:
                self.assertIsNone(js_m)
                continue
            self.assertIsNotNone(js_m)
            self.assertEqual(py_m['lines'], js_m['lines'])
            self.assertAlmostEqual(py_m['size'], js_m['size'], places=6)
            self.assertAlmostEqual(py_m['axis'], js_m['axis'], places=6)
            self.assertAlmostEqual(py_m['baseline'], js_m['baseline'], places=6)
            self.assertAlmostEqual(py_m['lead'], js_m['lead'], places=6)
            self.assertEqual(py_m.get('microRescue', False), js_m['microRescue'])
            self.assertEqual(py_m.get('rescueStrategy'), js_m['rescueStrategy'])

        for req_p, js_p in zip(js_payload['plans'], js['plans']):
            py_p = layout_plan.plan_layout(req_p['shape'], req_p['paragraphs'], unit, req_p['ref'], dict(req_p['options']))
            self.assertIsNotNone(py_p)
            self.assertIsNotNone(js_p)
            self.assertEqual(py_p['lines'], js_p['lines'])
            self.assertAlmostEqual(py_p['size'], js_p['size'], places=6)
            self.assertAlmostEqual(py_p['selectionScore'], js_p['score'], places=6)

        for req_w, js_w in zip(js_payload['wraps'], js['wraps']):
            py_w = layout_plan.wrap_scored(req_w['paragraphs'], req_w['widths'], len, emergency_split=req_w['emergencySplit'])
            if py_w is None:
                self.assertIsNone(js_w)
            else:
                self.assertEqual(py_w[1], js_w['lines'])
                self.assertAlmostEqual(py_w[0], js_w['cost'], places=6)


if __name__ == '__main__':
    unittest.main()
