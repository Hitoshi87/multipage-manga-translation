import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from manga_ai.cli import dispatch


class TitleRedrawTests(unittest.TestCase):
    def test_dark_title_has_paths_and_preserves_header_and_nearby_art(self):
        image = np.full((235, 520), 251, np.uint8)
        cv2.putText(image, "MENU 6", (35, 60), cv2.FONT_HERSHEY_SIMPLEX, 1.4, 20, 4)
        cv2.putText(image, "TITLE", (44, 150), cv2.FONT_HERSHEY_SIMPLEX, 2.7, 20, 15, cv2.LINE_AA)
        cv2.line(image, (436, 0), (428, 235), 18, 3)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "source.png"
            Image.fromarray(image).save(path)
            result = dispatch({"operation": "title_contours", "input": str(path),
                               "bounds": [26, 79, 448, 170]})
        self.assertEqual(result["paper"], 251)
        mask = np.zeros_like(image)
        cv2.fillPoly(mask, [np.array(path, np.int32) for path in result["contours"]], 1)
        self.assertTrue(np.all(mask[85:160, :310][image[85:160, :310] < 80]))
        self.assertFalse(mask[:79].any())
        self.assertFalse(mask[:, 420:].any())

    def test_texture_at_selection_edge_requires_a_manual_selection(self):
        levels = np.indices((150, 200)).sum(axis=0) % 2
        image = (levels * 180 + 40).astype(np.uint8)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "source.png"
            Image.fromarray(image).save(path)
            request = {"operation": "title_contours", "input": str(path), "bounds": [10, 20, 170, 110]}
            self.assertEqual(dispatch(request), {"contours": [], "reason": "uncertain_background"})
            with self.assertRaises(ValueError):
                dispatch(dict(request, bounds=[-1, 20, 170, 110]))


if __name__ == "__main__":
    unittest.main()
