import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
import numpy as np
from manga_ai.engine import _cached_ocr_reader, _OCR_EVIDENCE, region_ocr

class RegionalOCRTests(unittest.TestCase):
    def test_vertical_coordinates_roundtrip(self):
        image=np.full((100,120,3),255,np.uint8)
        candidate={'box':[20,30,40,50],'interior':np.full((50,40),255,np.uint8)}
        with patch('manga_ai.engine.ocr_words',return_value=[{'text':'太','confidence':90,'box':[22,32,20,24]}]) as ocr:
            result=region_ocr(image,candidate,'jpn_vert')
        self.assertEqual(result[0]['box'],[25,40,10,12])
        self.assertEqual(ocr.call_args.args[2:],(5,8))
        self.assertEqual(ocr.call_args.args[0].shape,(124,104,3))

    def test_horizontal_mode_and_outside_interior_whitened(self):
        image=np.zeros((100,100,3),np.uint8)
        candidate={'box':[10,10,40,40],'interior':np.zeros((40,40),np.uint8)}
        with patch('manga_ai.engine.ocr_words',return_value=[]) as ocr:
            region_ocr(image,candidate,'kor')
        self.assertTrue(np.all(ocr.call_args.args[0]==255))
        self.assertEqual(ocr.call_args.args[2:],(6,8))

    def test_auto_reuse_keeps_exact_word_boxes_and_invalidates_when_models_change(self):
        self.addCleanup(_OCR_EVIDENCE.clear)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            executable = root/'tesseract'
            executable.write_bytes(b'tesseract')
            traineddata = root/'jpn_vert.traineddata'
            traineddata.write_bytes(b'first')
            (root/'jpn.traineddata').write_bytes(b'other')
            crop = np.zeros((12, 12, 3), dtype=np.uint8)
            with patch.dict('os.environ', {'TESSDATA_PREFIX':directory}), \
                 patch('manga_ai.engine.ocr_words', side_effect=lambda *_: [{'text':'太','confidence':90,'box':[0,1,2,3]}]) as ocr:
                reader = _cached_ocr_reader(executable, 'jpn_vert')
                reader(crop, 'jpn_vert', 5, 8)[0]['box'][0] = 100
                self.assertEqual(reader(crop, 'jpn_vert', 5, 8)[0]['box'], [0,1,2,3])
                ocr.assert_called_once()
                reader(crop, 'jpn_vert', 6, 8)
                reader(crop+1, 'jpn_vert', 5, 8)
                reader(crop, 'jpn', 6, 8)
                reader(crop, 'jpn', 6, 8)
                traineddata.write_bytes(b'replaced traineddata')
                _cached_ocr_reader(executable, 'jpn_vert')(crop, 'jpn_vert', 5, 8)
                self.assertEqual(ocr.call_count, 5)
