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
