import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
from PIL import Image

from manga_ai.clean_layers import protect_opaque_balloons
from manga_ai.engine_art_draft import render
from manga_ai.flat_ink import flat_ink_mask, refine_clipped_ink
from manga_ai.io import write_json


class FlatInkTests(unittest.TestCase):
    def setUp(self):
        self.image = np.full((320, 250, 3), 255, np.uint8)
        cv2.ellipse(self.image, (120, 155), (77, 123), 0, 0, 360, (0, 0, 0), 5)
        self.region = {
            'detector': 'ai_balloon', 'detector_confidence': .96,
            'box': [40, 30, 160, 250],
            'outline': cv2.ellipse2Poly((120, 155), (73, 119), 0, 0, 360, 8).tolist(),
        }
        # Scale page area without changing the internal geometry.
        self.image = cv2.copyMakeBorder(self.image, 0, 420, 0, 520, cv2.BORDER_CONSTANT,
                                        value=(255, 255, 255))
        self.seed = np.zeros((250, 160), np.uint8)

    def draw(self, points, *, seeded=False):
        points = np.asarray(points, np.int32)
        cv2.polylines(self.image, [points], False, (15, 15, 15), 3)
        if seeded:
            cv2.polylines(self.seed, [points - [40, 30]], False, 255, 3)

    def assert_recovered(self, points):
        mask, paper = flat_ink_mask(self.image, self.region, self.seed)
        self.assertTrue(all(mask[y-30, x-40] for x, y in points))
        self.assertTrue(np.all(paper >= 235))
        self.assertFalse(mask[125, 3])

    def test_disconnected_kana_and_punctuation_after_last_ocr_box(self):
        self.draw([(108, 106), (123, 113), (111, 124), (130, 126)], seeded=True)
        self.draw([(111, 132), (109, 143), (113, 150)])
        self.draw([(120, 134), (125, 136), (124, 140), (120, 141)])
        self.draw([(112, 156), (112, 165)])
        self.draw([(112, 172), (112, 173)])
        self.draw([(122, 155), (127, 156), (125, 161), (122, 165)])
        self.draw([(122, 172), (122, 173)])
        self.assert_recovered([(109, 143), (125, 136), (112, 172), (122, 172)])

    def test_vertical_glyph_and_long_wave_extend_past_seed_window(self):
        self.draw([(110, 105), (128, 105)])
        self.draw([(122, 98), (121, 116), (114, 120)])
        self.draw([(111, 130), (125, 136), (113, 147)], seeded=True)
        self.draw([(116, 151), (126, 159), (114, 171), (125, 186), (114, 205)],
                  seeded=True)
        self.assert_recovered([(122, 105), (126, 159), (114, 205)])

    def test_short_exclamation_is_allowed_with_independent_flat_outline(self):
        self.region['detector_confidence'] = .892
        self.draw([(108, 112), (125, 119), (112, 126)], seeded=True)
        self.draw([(117, 139), (117, 153)])
        self.draw([(117, 159), (117, 160)])
        self.assert_recovered([(117, 145), (117, 160)])

    def test_protected_head_or_connected_outline_rejects_recovery(self):
        self.draw([(108, 110), (128, 120), (113, 135)], seeded=True)
        self.assertIsNone(flat_ink_mask(self.image, self.region, self.seed,
                                        heads=[[95, 100, 46, 60]]))
        self.draw([(43, 155), (115, 155), (115, 134)])
        self.assertIsNone(flat_ink_mask(self.image, self.region, self.seed))

    def test_unseeded_region_or_screentone_is_left_for_review(self):
        self.draw([(115, 120), (113, 140)])
        self.assertIsNone(flat_ink_mask(self.image, self.region, self.seed))
        self.draw([(125, 120), (123, 140)], seeded=True)
        self.image[115:175:3, 80:150] = 200
        self.assertIsNone(flat_ink_mask(self.image, self.region, self.seed))

    def test_lettering_bounds_do_not_cut_off_proven_ink_during_layer_split(self):
        self.draw([(108, 110), (123, 190), (112, 201)], seeded=True)
        self.draw([(129, 144), (136, 149), (134, 153)])
        self.region.update(id='B001', auto_clean=True, clean_method='japanese_bubble_components')
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            Image.fromarray(self.image).save(root/'original.png')
            overlay = np.zeros((*self.image.shape[:2], 4), np.uint8)
            overlay[30:280, 40:200][self.seed > 0] = 255
            path = root/'overlay.png'
            Image.fromarray(overlay).save(path)
            result = {'applied': ['B001'], 'overlay': str(path)}
            lettering = {'rows': [[y, 85, 160] for y in range(87, 170)]}
            with (
                patch('manga_ai.shape_refine.refine_shape', return_value=lettering),
                patch('manga_ai.flat_ink.detect_heads', return_value=[]),
            ):
                protect_opaque_balloons(result, root/'manifest.json', {'B001': self.region})
            with Image.open(path) as cleaned:
                rgba = np.asarray(cleaned)
            self.assertEqual(rgba[201, 112, 3], 255)
            self.assertEqual(rgba[149, 136, 3], 255)
            self.assertEqual(rgba[155, 43, 3], 0)
            self.assertNotIn('ink_clipped_ids', result)

    def test_art_draft_recovers_proven_short_exclamation_without_ctd(self):
        self.draw([(108, 112), (125, 119), (112, 126)], seeded=True)
        self.draw([(117, 139), (117, 153)], seeded=True)
        self.draw([(117, 159), (117, 160)])
        self.region.update(id='B001', safe=[85, 85, 80, 130], auto_clean=False,
                           source='アッ', confidence=69, detector_confidence=.892,
                           clean_method='japanese_bubble_components', fill=[255]*3,
                           warnings=['OCR có độ tin cậy thấp', 'AI chưa đủ tin cậy: cần duyệt vùng'])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root/'masks').mkdir()
            Image.fromarray(self.image).save(root/'original.png')
            Image.fromarray(self.seed).save(root/'masks/B001.png')
            manifest = root/'manifest.json'
            h, w = self.image.shape[:2]
            write_json(manifest, {'schema': 1, 'width': w, 'height': h, 'lang': 'jpn',
                                  'regions': [self.region]})
            with (
                patch('manga_ai.engine_art_draft.detect_heads', return_value=[]),
                patch('manga_ai.model_preview.detailed_mask') as ctd,
            ):
                result = render(manifest, [{'id': 'B001', 'translation': 'Á!!', 'clean': True}])
            ctd.assert_not_called()
            self.assertEqual(result['applied'], ['B001'])
            self.assertEqual(result['skipped'], [])
            with Image.open(result['overlay']) as cleaned:
                self.assertEqual(cleaned.getpixel((117, 160))[3], 255)

    def test_adaptive_proof_recovers_whole_crossing_at_two_resolutions(self):
        self.draw([(109, 128), (122, 137), (109, 147)], seeded=True)
        for scale in (1, 2):
            with self.subTest(scale=scale):
                result = self.adaptive_probe(scale)
                self.assertIsNotNone(result)
                mask, paper = result
                self.assertTrue(mask[(137-30)*scale, (122-40)*scale])
                self.assertFalse(mask[(155-30)*scale, (43-40)*scale])
                self.assertTrue(np.all(paper == 255))

    def test_p5_is_opt_in_for_each_clean_request(self):
        from manga_ai.cli import dispatch
        from manga_ai.engines import _ENGINES

        self.draw([(109, 128), (122, 137), (109, 147)], seeded=True)
        self.region.update(id='B001', auto_clean=True, clean_method='model_supported_text',
                           safe=[50, 85, 65, 130])
        rgba = np.zeros((*self.image.shape[:2], 4), np.uint8)
        rgba[30:280, 40:200][self.seed > 0] = 255
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root/'masks').mkdir()
            Image.fromarray(self.seed).save(root/'masks/B001.png')
            Image.fromarray(self.image).save(root/'original.png')
            write_json(root/'manifest.json', {'regions': [self.region]})
            overlay = root/'overlay.png'

            def render_seed(*args):
                Image.fromarray(rgba).save(overlay)
                return {'overlay': str(overlay), 'applied': ['B001'], 'skipped': [], 'blocked': {}}

            request = {'operation': 'run_engine', 'engine_id': 'art_draft',
                       'manifest': str(root/'manifest.json'),
                       'mapping': [{'id': 'B001', 'translation': 'Test', 'clean': True}]}
            engine = replace(_ENGINES['art_draft'], required_models=())
            with (patch.dict(_ENGINES, art_draft=engine),
                  patch('manga_ai.engine_art_draft.render', side_effect=render_seed),
                  patch('manga_ai.clean_layers._boundary_text_support', return_value=None),
                  patch('manga_ai.flat_ink.detect_heads', return_value=[]) as detect,
                  patch('manga_ai.flat_ink.refine_clipped_ink', wraps=refine_clipped_ink) as refine):
                outputs = []
                for flag in ({}, {'experimental_p5': True}, {}, {'experimental_p5': False}):
                    detect.reset_mock()
                    refine.reset_mock()
                    result = dispatch({**request, **flag})
                    with Image.open(overlay) as image:
                        outputs.append((result, image.tobytes()))
                        alpha = image.getpixel((122, 137))[3]
                    if flag.get('experimental_p5'):
                        detect.assert_called_once()
                        refine.assert_called_once()
                        self.assertIs(result['experimental_p5'], True)
                        self.assertNotIn('ink_clipped_ids', result)
                        self.assertEqual(alpha, 255)
                    else:
                        detect.assert_not_called()
                        refine.assert_not_called()
                        self.assertNotIn('experimental_p5', result)
                        self.assertEqual(result['ink_clipped_ids'], ['B001'])
                        self.assertEqual(result['review_ids'], ['B001'])
                        self.assertEqual(alpha, 0)
                self.assertEqual(outputs[0], outputs[2])
                self.assertEqual(outputs[0], outputs[3])
                for probe in (refine, detect):
                    with self.subTest(failing_probe=probe):
                        probe.side_effect = RuntimeError('unavailable')
                        result = dispatch({**request, 'experimental_p5': True})
                        self.assertEqual(result.pop('p5_refinement_errors'), {'B001': 'RuntimeError'})
                        self.assertTrue(result.pop('experimental_p5'))
                        with Image.open(overlay) as image:
                            self.assertEqual((result, image.tobytes()), outputs[0])
                        probe.side_effect = None

    def test_clean_keeps_ctd_supported_ink_without_erasing_seeded_art(self):
        self.draw([(109, 128), (122, 137), (109, 147)], seeded=True)
        support = np.zeros(self.image.shape[:2], dtype=bool)
        support[30:280, 40:200] = self.seed > 0
        self.draw([(170, 150), (175, 157), (171, 164)], seeded=True)
        self.region.update(id='B001', auto_clean=True, clean_method='model_supported_text',
                           safe=[50, 85, 65, 130])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root/'masks').mkdir()
            Image.fromarray(self.image).save(root/'original.png')
            Image.fromarray(self.seed).save(root/'masks/B001.png')
            rgba = np.zeros((*self.image.shape[:2], 4), np.uint8)
            rgba[30:280, 40:200][self.seed > 0] = 255
            rgba[155, 43] = 255  # Painted outline without a seed remains clipped.
            path = root/'overlay.png'
            Image.fromarray(rgba).save(path)
            result = {'applied': ['B001'], 'overlay': str(path)}
            with patch('manga_ai.clean_layers._boundary_text_support', return_value=support):
                protect_opaque_balloons(result, root/'manifest.json', {'B001': self.region})
            with Image.open(path) as image:
                self.assertEqual(image.getpixel((122, 137))[3], 255)
                self.assertEqual(image.getpixel((175, 157))[3], 0)
                self.assertEqual(image.getpixel((43, 155))[3], 0)
            self.assertNotIn('ink_clipped_ids', result)

    def test_invalid_p5_requests_fail_before_render(self):
        from manga_ai.cli import dispatch

        request = {'operation': 'run_engine', 'engine_id': 'art_draft', 'mapping': [],
                   'manifest': 'unused', 'experimental_p5': True}
        variants = [{'experimental_p5': value} for value in ('true', 'false', 1, 0, None)]
        variants.extend([{'engine_id': 'baseline'}, {'engine_id': '1107'}, {'preview': True}])
        for overrides in variants:
            with self.subTest(overrides=overrides), self.assertRaisesRegex(ValueError, 'experimental_p5'):
                dispatch({**request, **overrides})

    def adaptive_probe(self, scale=1, heads=()):
        from manga_ai.shape_refine import refine_shape

        rgb = cv2.resize(self.image, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        region = {**self.region, 'box': [v*scale for v in self.region['box']],
                  'outline': (np.asarray(self.region['outline'])*scale).tolist()}
        seed = cv2.resize(self.seed, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST) > 0
        allowed = np.zeros_like(seed)
        allowed[(85-30)*scale:(215-30)*scale, (90-40)*scale:(117-40)*scale] = True
        target = np.zeros((*seed.shape, 4), np.uint8)
        target[seed] = 255
        x, y, w, h = region['box']
        lost = seed & ~allowed & (gray[y:y+h, x:x+w] < 210)
        measured = refine_shape(gray, region, None, inset=2)
        return refine_clipped_ink(rgb, gray, region, seed, target, allowed, lost, measured, heads)

    def test_adaptive_proof_rejects_ambiguous_ink_as_a_whole(self):
        for scenario in ('detached', 'border', 'screentone', 'head', 'unseeded'):
            with self.subTest(scenario=scenario):
                self.setUp()
                self.draw([(109, 128), (122, 137), (109, 147)], seeded=True)
                heads = ()
                if scenario == 'detached':
                    self.draw([(134, 135), (140, 150)], seeded=True)
                elif scenario == 'border':
                    self.draw([(122, 137), (195, 155)], seeded=True)
                elif scenario == 'screentone':
                    self.image[124:153:2, 104:127] = np.minimum(self.image[124:153:2, 104:127], 230)
                elif scenario == 'head':
                    heads = [[119, 130, 35, 40]]
                elif scenario == 'unseeded':
                    self.draw([(122, 137), (133, 150)])
                self.assertIsNone(self.adaptive_probe(heads=heads))
