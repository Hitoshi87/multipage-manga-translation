"""Regression tests from the real Vol 33 run: missed and uncleaned bubbles."""
import json
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from manga_ai.engine import drop_duplicate_regions, duplicate_boxes
from manga_ai.engines import white_fallback
from manga_ai.translation.triage import classify_non_dialogue, content_outside_bubble


def _balloon_page(tmp, *, paper=252, text=True, art_inside=False):
    """A white oval balloon with a black border and glyph strokes inside."""
    root = Path(tmp)
    img = np.full((1000, 1000), 120, np.uint8)           # grey screentone page (balloon < 8% of page)
    cv2.ellipse(img, (200, 200), (150, 110), 0, 0, 360, paper, -1)
    cv2.ellipse(img, (200, 200), (150, 110), 0, 0, 360, 0, 5)  # balloon border
    if text:
        for x in (160, 200, 240):
            cv2.line(img, (x, 140), (x, 260), 0, 6)         # vertical "glyph" strokes
    if art_inside:
        cv2.rectangle(img, (90, 120), (310, 280), 30, -1)   # mostly dark: not a plain balloon
    Image.fromarray(img).convert('RGB').save(root / 'original.png')
    outline = cv2.ellipse2Poly((200, 200), (150, 110), 0, 0, 360, 10).tolist()
    manifest = {'schema': 1, 'width': 1000, 'height': 1000, 'regions': [{
        'id': 'B001', 'box': [50, 90, 300, 220], 'safe': [120, 130, 160, 140], 'outline': outline,
        'fill': [paper] * 3, 'auto_clean': False, 'detector': 'ai_balloon', 'source': 'テスト', 'warnings': []}]}
    (root / 'manifest.json').write_text(json.dumps(manifest))
    Image.fromarray(np.zeros((1000, 1000, 4), np.uint8), 'RGBA').save(root / 'ov.png')
    return root, img


class WhiteFallbackTests(unittest.TestCase):
    def _run(self, root, code):
        result = {'overlay': str(root / 'ov.png'), 'applied': [], 'skipped': ['B001'], 'review_ids': ['B001'],
                  'blocked': {'B001': 'x'}, 'skip_reason_codes': {'B001': code}, 'painted_ids': []}
        return white_fallback.apply(result, root / 'manifest.json', {'B001'})

    def test_untouched_white_balloon_text_is_painted_and_border_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, img = _balloon_page(tmp)
            res = self._run(root, '1107_HIGHRES_PROTECTED')
            self.assertEqual(res['skip_reason_codes']['B001'], white_fallback.FALLBACK_CODE)
            self.assertIn('B001', res['painted_ids'])
            self.assertEqual(res['white_fallback_ids'], ['B001'])
            ov = np.asarray(Image.open(root / 'ov.png'))
            comp = np.where(ov[:, :, 3:] > 0, ov[:, :, :3], np.stack([img] * 3, axis=2))[:, :, 0]
            self.assertTrue((comp[140:260, 155:245] > 240).all(), 'glyph strokes erased')
            self.assertLess(int(comp[200, 52]), 40, 'balloon border untouched')
            self.assertEqual(int(ov[10, 10, 3]), 0, 'nothing painted outside the balloon')

    def test_role_guard_and_dark_balloons_are_never_painted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, _ = _balloon_page(tmp)
            res = self._run(root, '1107_ROLE_GUARD_FACE')
            self.assertNotIn('white_fallback_ids', res)
        with tempfile.TemporaryDirectory() as tmp:
            root, _ = _balloon_page(tmp, art_inside=True)
            res = self._run(root, '1107_REVIEW_NO_UNIQUE_TEXT_OWNER')
            self.assertNotIn('white_fallback_ids', res)
            self.assertFalse(np.asarray(Image.open(root / 'ov.png'))[:, :, 3].any())
        with tempfile.TemporaryDirectory() as tmp:
            root, _ = _balloon_page(tmp, paper=180)
            res = self._run(root, '1107_REVIEW_NO_UNIQUE_TEXT_OWNER')
            self.assertNotIn('white_fallback_ids', res)


class DuplicateRegionTests(unittest.TestCase):
    def test_two_detections_of_one_balloon_keep_the_better_one(self):
        # Vol 33 p.011 B009/B010 and p.061 B002/B003.
        a = {'box': [2229, 3165, 489, 627], 'auto_clean': False, 'detector_confidence': .73, 'source': 'いつも'}
        b = {'box': [2187, 3165, 528, 603], 'auto_clean': False, 'detector_confidence': .79, 'source': 'いつも'}
        c = {'box': [100, 100, 200, 200], 'auto_clean': True, 'detector_confidence': .95, 'source': 'ほか'}
        self.assertTrue(duplicate_boxes(a['box'], b['box']))
        self.assertEqual(drop_duplicate_regions([a, c, b]), [c, b])
        # Side-by-side halves of one balloon are not duplicates.
        self.assertFalse(duplicate_boxes([1017, 1251, 432, 828], [264, 1251, 753, 828]))


class OutsideBubbleTriageTests(unittest.TestCase):
    W, H = 3000, 4320

    def _region(self, box):
        return {'detector': 'comic_text_ai', 'clean_method': 'review_only', 'box': box}

    def test_reader_relevant_free_text_is_kept(self):
        kept = [
            ('MENUO\n三位一体', [285, 156, 1242, 510]),
            ('冬のキリギリス', [336, 6, 2142, 492]),
            ('７時にレストランロイヤルで待っています', [2010, 2478, 744, 270]),
            ('悪徳商法ついに摘発！！', [327, 717, 2373, 624]),
            ('いいじゃん', [2604, 453, 117, 342]),
            ('このーッ', [1782, 2232, 90, 171]),
            ('はるちゃん', [1380, 1149, 756, 189]),
        ]
        for text, box in kept:
            with self.subTest(text=text):
                self.assertIsNone(classify_non_dialogue({'jp': text}, self._region(box), self.W, self.H))

    def test_headers_signs_credits_and_sfx_stay_excluded(self):
        dropped = [
            ('(熱帯魚)', [276, 189, 312, 90]),          # running header strip
            ('オスカー', [2445, 2214, 132, 330]),        # sign
            ('作★剣名 舞\n画★加藤唯史', [267, 3525, 1038, 438]),
            ('カラッ', [624, 1278, 135, 258]),          # katakana SFX
            ('[AI tìm thấy chữ — cần kiểm tra]', [256, 180, 403, 78]),
        ]
        for text, box in dropped:
            with self.subTest(text=text):
                self.assertEqual(classify_non_dialogue({'jp': text}, self._region(box), self.W, self.H), 'outside_bubble')
        self.assertFalse(content_outside_bubble('', self._region([0, 0, 10, 10])))


class OcrHallucinationTests(unittest.TestCase):
    def test_invented_filler_routes_to_vision_and_normal_dialogue_does_not(self):
        from manga_ai.translation.service import looks_like_ocr_hallucination, visual_ocr_reason
        filler = 'これはここでいいのは何でもいいんだけど、それでもないでしょうか。それでもいいんですから'
        self.assertTrue(looks_like_ocr_hallucination(filler))
        self.assertEqual(visual_ocr_reason({'jp': filler, 'raw_ocr': filler, 'baberu_stats': {'max_cost': .1}}),
                         'ocr_hallucination')
        for real in ('それがこの店を始めた目的なの', '人間変われば変わるものね数年前とはまるで別人だわ',
                     'いつもそうやって僕にプレッシャーをかけるんだッ', 'それはそれ、これはこれよ'):
            with self.subTest(real=real):
                self.assertFalse(looks_like_ocr_hallucination(real))


if __name__ == '__main__':
    unittest.main()
