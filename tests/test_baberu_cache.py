import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from manga_ai import baberu_ocr


class BaberuCacheTests(unittest.TestCase):
    def test_eviction_reuses_validated_hashes_but_modified_weights_are_rechecked(self):
        names = list(baberu_ocr.FILES)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            checksums = {}
            for name in names:
                path = root/name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b'[]' if name.endswith('.json') else name.encode())
                checksums[name] = hashlib.sha256(path.read_bytes()).hexdigest()
            self.addCleanup(baberu_ocr.sessions.cache_clear)
            self.addCleanup(baberu_ocr._model_sha256.cache_clear)
            with patch.object(baberu_ocr, 'ROOT', root), patch.object(baberu_ocr, 'FILES', checksums), \
                 patch.object(baberu_ocr, 'sha256_file', wraps=baberu_ocr.sha256_file) as digest, \
                 patch('onnxruntime.InferenceSession') as inference:
                baberu_ocr.sessions()
                baberu_ocr.sessions.cache_clear()
                baberu_ocr.sessions()
                self.assertEqual(digest.call_count, 4)
                self.assertEqual(inference.call_count, 6)
                (root/names[0]).write_bytes(b'corrupted')
                baberu_ocr.sessions.cache_clear()
                with self.assertRaisesRegex(RuntimeError, 'Thiếu Baberu OCR'):
                    baberu_ocr.sessions()
                self.assertEqual(digest.call_count, 5)
                self.assertEqual(inference.call_count, 6)

    def test_crop_cache_miss_then_hit_populates_stats(self):
        import numpy as np
        from unittest.mock import MagicMock

        baberu_ocr.clear_crop_cache()
        self.addCleanup(baberu_ocr.clear_crop_cache)
        vis, pre, step = MagicMock(), MagicMock(), MagicMock()
        vis.run.return_value = [np.zeros((1, 10, 4), dtype=np.float32)]
        logits_a = np.full((1, 1, 6), -10.0, dtype=np.float32)
        logits_a[0, 0, 4] = 0.0
        logits_eos = np.full((1, 1, 6), -10.0, dtype=np.float32)
        logits_eos[0, 0, 2] = 0.0
        past = [np.zeros((1, 1, 1, 1), dtype=np.float32)] * len(baberu_ocr._PAST_NAMES)
        pre.run.return_value = [logits_a, *past]
        step.run.return_value = [logits_eos, *past]
        crop = np.full((24, 24, 3), 240, dtype=np.uint8)
        with patch.object(baberu_ocr, 'sessions', return_value=(vis, pre, step, ['あ', 'い'])):
            st1 = {}
            self.assertEqual(baberu_ocr.read(crop, stats=st1), 'あ')
            self.assertEqual(st1['tokens'], 1)
            self.assertEqual(vis.run.call_count, 1)
            st2 = {}
            self.assertEqual(baberu_ocr.read(crop, stats=st2), 'あ')
            self.assertEqual(st2, st1)
            self.assertEqual(vis.run.call_count, 1)
