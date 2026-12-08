import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from manga_ai.cli import dispatch
from manga_ai.engine import Cancelled


class CoverRedrawTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.request = {"operation": "cover_redraw", "input": str(self.root / "input.png"),
                        "out": str(self.root / "result"), "bounds": [25, 20, 152, 101]}
        self.background = np.full((120, 180, 3), (38, 66, 72), np.uint8)

    def test_rpc_cleans_white_and_color_with_transparent_surroundings(self):
        for color in [(255, 255, 255), (240, 104, 115), (39, 141, 249)]:
            with self.subTest(color=color):
                image = self.background.copy()
                cv2.putText(image, "AB", (42, 78), cv2.FONT_HERSHEY_SIMPLEX, 1.5, color, 4, cv2.LINE_AA)
                image[12:110, 30] = color  # Lettering-like stroke clipped by the selection.
                Image.fromarray(image).save(self.request["input"])
                result = dispatch(self.request)
                self.assertGreater(result["changed_pixels"], 0)
                self.assertTrue(Path(result["preview"]).is_file())
                with Image.open(result["overlay"]) as overlay:
                    patch = np.asarray(overlay)
                area = np.zeros(image.shape[:2], bool)
                area[20:101, 25:152] = True
                ink = (image == color).all(axis=2)
                ink[:, 30] = False
                self.assertTrue(np.all(patch[ink, 3] == 255))
                self.assertFalse(np.any(patch[~area, 3]))
                self.assertFalse(np.any(patch[:, 30, 3]))
                self.assertLess(np.abs(patch[ink, :3].astype(int) - self.background[ink]).mean(), 10)

    def test_thick_print_lettering_includes_core_and_dark_outline(self):
        image = np.full((490, 960, 3), 253, np.uint8)
        color = (255, 226, 35)
        cv2.putText(image, "VOL", (165, 345), cv2.FONT_HERSHEY_SIMPLEX, 10, (8, 30, 70), 62)
        cv2.putText(image, "VOL", (165, 345), cv2.FONT_HERSHEY_SIMPLEX, 10, color, 48)
        Image.fromarray(image).save(self.request["input"])
        result = dispatch(dict(self.request, bounds=[80, 60, 830, 420]))
        with Image.open(result["overlay"]) as overlay:
            patch = np.asarray(overlay)
        ink = (image != 253).any(axis=2)
        self.assertTrue((patch[ink, 3] == 255).all())
        self.assertGreater(patch[ink, :3].min(), 242)

    def test_rejects_unsupported_marquees_and_honors_cancellation(self):
        Image.fromarray(self.background).save(self.request["input"])
        self.assertEqual(dispatch(self.request)["changed_pixels"], 0)
        self.assertFalse(Path(self.request["out"]).exists())
        for bounds in ([3, 2, 7, 10], [-1, 20, 152, 101], [25.1, 20, 152, 101]):
            with self.assertRaises(ValueError):
                dispatch(dict(self.request, bounds=bounds))
        marker = self.root / "cancel"
        marker.touch()
        with self.assertRaises(Cancelled):
            dispatch(dict(self.request, cancel=str(marker)))
