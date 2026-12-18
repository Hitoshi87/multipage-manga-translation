import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
from PIL import Image

from manga_ai.engine_art_draft import render
from manga_ai.io import write_json

from manga_ai.tone_screentone import restore_gradient, restore_screentone


class ToneScreentoneTests(unittest.TestCase):
    def setUp(self):
        self.y, self.x = np.indices((125, 143))
        self.mask = np.zeros(self.x.shape, np.uint8)
        cv2.putText(self.mask, "AB", (49, 76), cv2.FONT_HERSHEY_SIMPLEX, 1.25, 255, 5)
        level = 110 + self.x * .43 + self.y * .21
        self.gradient = np.stack([level, level + 9, level - 8], axis=2).astype(np.uint8)

    def restore(self, method, expected):
        image = expected.copy()
        image[self.mask > 0] = 10
        damaged = image.copy()
        result = method(image, self.mask)
        self.assertIsNotNone(result)
        np.testing.assert_array_equal(image, damaged)
        np.testing.assert_array_equal(result[self.mask == 0], expected[self.mask == 0])
        return result

    def test_linear_rgb_gradient(self):
        result = self.restore(restore_gradient, self.gradient)
        self.assertLessEqual(np.abs(result.astype(int) - self.gradient).max(), 1)

    def test_phase_correct_dot_grid(self):
        for skew in (0, 2):
            with self.subTest(skew=skew):
                dx = (self.x - (self.y // 9) * skew + 3) % 8 - 4
                dy = self.y % 9 - 4
                tone = np.repeat(np.where(dx**2 + dy**2 <= 5, 73, 219)[..., None], 3, axis=2).astype(np.uint8)
                np.testing.assert_array_equal(self.restore(restore_screentone, tone), tone)

    @staticmethod
    def jpeg(rgb, quality):
        ok, data = cv2.imencode('.jpg', rgb, [cv2.IMWRITE_JPEG_QUALITY, quality])
        if not ok:
            raise ValueError('Could not encode test JPEG')
        return cv2.imdecode(data, cv2.IMREAD_COLOR)

    def test_jpeg_train_residual_recovers_dot_phase_and_gradient(self):
        grid = ((self.x + 3) % 7 - 3)**2 + ((self.y + 4) % 9 - 4)**2
        dots = np.repeat(np.where(grid <= 5, 87, 207)[..., None], 3, axis=2).astype(np.uint8)
        slopes = [[.275210, .873870, .606509], [-.604544, -.439634, .821818]]
        coords = np.stack([self.x - 71, self.y - 62], axis=2)
        gradient = np.uint8(np.rint(128 + coords @ slopes).clip(0,255))
        for method, reference, quality in ((restore_screentone, dots, 84), (restore_gradient, gradient, 25)):
            with self.subTest(method=method.__name__):
                compressed = self.jpeg(reference, quality)
                result = self.restore(method, compressed)
                error = np.abs(result[self.mask > 0].astype(float) - reference[self.mask > 0])
                self.assertLess(error.mean(), 2)
                damaged = compressed.copy()
                damaged[self.mask > 0] = 10
                with patch('manga_ai.tone_screentone._noise_floor', return_value=0):
                    self.assertIsNone(method(damaged, self.mask))
                artwork = reference.copy()
                artwork[72:74, 18:126] = 15
                self.assertIsNone(method(self.jpeg(artwork, quality), self.mask))

    def test_reject_line_crossing_mask_and_unknown_texture(self):
        gradient = self.gradient.copy()
        gradient[72, 20:123] = 0
        self.assertIsNone(restore_gradient(gradient, self.mask))
        level = np.where((self.x % 8 - 4)**2 + (self.y % 9 - 4)**2 <= 5, 73, 219)
        tone = np.repeat(level[..., None], 3, axis=2).astype(np.uint8)
        tone[72, 20:123] = 0
        self.assertIsNone(restore_screentone(tone, self.mask))
        noise = np.random.default_rng(17).integers(0, 256, self.gradient.shape, dtype=np.uint8)
        self.assertIsNone(restore_gradient(noise, self.mask))
        self.assertIsNone(restore_screentone(noise, self.mask))

    def test_art_draft_uses_validated_tone_before_lama(self):
        image = self.gradient.copy()
        image[self.mask > 0] = 10
        box = [12, 12, 120, 100]
        region = {"box": box, "safe": box, "outline": [[12, 12], [131, 12], [131, 111], [12, 111]],
                  "id": "B001", "detector": "ai_balloon", "auto_clean": False,
                  "fill": [255, 255, 255]}
        detections = [{"box": [44, 43, 59, 40], "kind": "in_bubble", "confidence": .99}]
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            manifest = folder / "manifest.json"
            write_json(manifest, {"schema": 1, "width": image.shape[1], "height": image.shape[0],
                                  "regions": [region]})
            Image.fromarray(image).save(folder / "original.png")
            with (patch("manga_ai.engine_art_draft.detect_heads", return_value=[]),
                  patch("manga_ai.model_preview.detailed_mask", return_value=(self.mask, detections)),
                  patch("manga_ai.model_preview.lama_clean") as lama):
                result = render(manifest, [{"id": "B001", "translation": "A", "clean": True}])
            lama.assert_not_called()
            self.assertEqual(result["tone_restore_ids"], ["B001"])
            self.assertEqual(result["applied"], ["B001"])
            self.assertEqual(result["skipped"], [])
            with Image.open(result["overlay"]) as overlay:
                pixels = np.asarray(overlay)
            repaired = pixels[:, :, 3] != 0
            self.assertTrue(repaired[self.mask > 0].all())
            self.assertLessEqual(np.abs(pixels[repaired, :3].astype(int) - self.gradient[repaired]).max(), 1)

    def test_art_draft_does_not_clean_unconfirmed_artwork_labels(self):
        image = self.gradient.copy()
        image[self.mask > 0] = 10
        region = {"box": [12, 12, 120, 100], "safe": [25, 25, 60, 40],
                  "id": "B001", "detector": "ai_balloon", "auto_clean": False,
                  "clean_method": "review_only", "ocr_status": "unconfirmed", "fill": [255, 255, 255]}
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            manifest = folder / "manifest.json"
            write_json(manifest, {"schema": 1, "width": image.shape[1], "height": image.shape[0],
                                  "regions": [region]})
            Image.fromarray(image).save(folder / "original.png")
            with patch("manga_ai.model_preview.detailed_mask") as detector:
                result = render(manifest, [{"id": "B001", "translation": "A", "clean": True}])
            detector.assert_not_called()
            self.assertEqual(result["skipped"], ["B001"])
            with Image.open(result["overlay"]) as overlay:
                self.assertFalse(np.asarray(overlay)[..., 3].any())

    def test_requires_room_inside_balloon(self):
        interior = np.zeros_like(self.mask)
        interior[:, :75] = 1
        self.assertIsNone(restore_gradient(self.gradient, self.mask, interior))
        self.assertIsNone(restore_screentone(self.gradient, self.mask, interior))
