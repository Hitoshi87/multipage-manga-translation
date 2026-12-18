import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from manga_ai import cli, volume_scan
from manga_ai.engine import check_cancel
from manga_ai.io import write_json
from manga_ai.project_lock import project_lock
from manga_ai.translation import service


class VolumeScanTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.project = self.root/'live.json'
        self.pages_root = self.root/'cache'
        self.settings = {'lang':'jpn_vert','rtl':True,'psm':5,'detector':'ai','layout':'opencv','detail':'standard'}
        self.entries = []
        for ordinal in range(1, 6):
            name = f'{ordinal:03}.jpg'
            path = self.root/name
            Image.new('RGB', (80,100), (ordinal*30,)*3).save(path)
            self.entries.append({'input':str(path),'page_id':name,'ordinal':ordinal})
        service.save_profile(self.project, {'group_size':2})
        for target, value in [
                ('manga_ai.volume_scan.PAGES_ROOT', self.pages_root),
                ('manga_ai.baberu_ocr.read', lambda _, **kwargs: '料理です'),
                ('manga_ai.worker_daemon.release_models', lambda **kwargs: {'released':[]})]:
            mock = patch(target, value)
            mock.start()
            self.addCleanup(mock.stop)

    def fake_analyse(self, image, folder, lang, rtl, psm, cancel, detector, layout, detail, *, skip_tesseract):
        self.assertTrue(skip_tesseract)
        check_cancel(cancel)
        with Image.open(image) as source:
            source.convert('RGB').save(folder/'original.png')
        manifest = folder/'manifest.json'
        write_json(manifest, {'schema':1,'width':80,'height':100,'layout_model':layout,
            'regions':[{'id':'B001','box':[10,10,30,40],'safe':[11,11,27,35],
                        'source':'元の文字','fill':[255,255,255],'auto_clean':False}]})
        return {'manifest':str(manifest)}

    def dispatch(self, operation, **request):
        return cli.dispatch({'operation':operation, 'project':str(self.project),
                             'worker_scope':str(self.project), **request})

    def prepare_first(self):
        with patch.object(volume_scan,'analyse',side_effect=self.fake_analyse):
            result = self.dispatch('scan_and_ocr_batch', pages=self.entries[:2], settings=self.settings)
        self.assertEqual([p['status'] for p in result['pages']], ['ready','ready'])
        self.assertEqual([p['segments'][0]['jp'] for p in service.load(self.project)['pages']], ['料理です']*2)

    @staticmethod
    def answer(payload):
        return json.dumps({'translations':[{'id':row['id'],'vi':'Món ăn đây.','flags':[]} for row in payload['segments']]}), {}

    def test_direct_jpeg_records_provenance_and_reuses_index_without_overwriting_edits(self):
        self.prepare_first()
        page = service.load(self.project)['pages'][0]
        service.edit_source(self.project,page['segments'][0]['id'],'編集者の修正',verified=True)
        self.dispatch('translation_verify_jpeg',page_id='001.jpg',input=self.entries[0]['input'])
        with patch.object(volume_scan,'analyse') as analyse:
            result = self.dispatch('scan_and_ocr_batch',pages=self.entries[:1],settings=self.settings)
        analyse.assert_not_called()
        self.assertEqual(result['pages'][0]['status'],'ready')
        self.assertEqual(service.load(self.project)['pages'][0]['segments'][0]['jp'],'編集者の修正')
        Image.new('L',(80,100),100).save(self.entries[0]['input'])
        with self.assertRaisesRegex(ValueError,'thay đổi'):
            self.dispatch('translation_verify_jpeg',page_id='001.jpg',input=self.entries[0]['input'])

    def test_prefetch_overlaps_api_but_cannot_publish_or_read_future_context_early(self):
        self.prepare_first()
        started, release = threading.Event(), threading.Event()
        calls = []
        def analyse(*args, **kwargs):
            started.set()
            self.assertTrue(release.wait(4))
            return self.fake_analyse(*args, **kwargs)
        def provider(_, __, payload):
            calls.append([row['page_id'] for row in payload['segments']])
            if len(calls)==1:
                self.assertTrue(started.wait(4))
                self.assertEqual([p['page_id'] for p in service.load(self.project)['pages']], ['001.jpg','002.jpg'])
                with self.assertRaises(TimeoutError):
                    with project_lock(self.project, timeout=0):
                        self.fail('Live project lock escaped')
                release.set()
            else:
                self.assertEqual([row['page_id'] for row in payload['context_only']],['001.jpg','002.jpg'])
            return self.answer(payload)
        with patch.object(volume_scan,'analyse',side_effect=analyse), patch.object(service,'call_provider',side_effect=provider):
            report = self.dispatch('translation_autopilot', max_page_ordinal=2, ordered=True,
                scan_ahead={'pages':self.entries[2:4],'settings':self.settings})
            self.assertEqual([row['page_id'] for row in report['scan_ahead']],['003.jpg','004.jpg'])
            self.assertEqual(len(calls),1)
            self.assertEqual(service.load(self.project)['runs'][-1]['max_page_ordinal'],2)
            self.dispatch('translation_autopilot',max_page_ordinal=4,ordered=True)
        self.assertEqual(calls,[['001.jpg','002.jpg'],['003.jpg','004.jpg']])
        self.assertEqual([group['status'] for group in service.load(self.project)['runs'][-1]['groups']],['completed','completed'])
        self.assertFalse(list(self.pages_root.glob('.jpeg-ahead-*')))

    def test_cancel_joins_scan_worker_and_releases_both_locks_without_importing(self):
        self.prepare_first()
        marker = self.root/'cancel'
        started, stopped = threading.Event(), threading.Event()

        def analyse(image, folder, lang, rtl, psm, cancel, detector, layout, detail, **kwargs):
            started.set()
            try:
                for _ in range(400):
                    check_cancel(cancel)
                    time.sleep(.01)
                self.fail('Worker did not observe cancel marker')
            finally:
                stopped.set()

        def provider(*_):
            self.assertTrue(started.wait(4))
            marker.touch()
            self.assertTrue(stopped.wait(4), 'Worker should see cancellation even in flight')
            raise ValueError('Đã hủy')

        with patch.object(volume_scan,'analyse',side_effect=analyse), patch.object(service,'call_provider',side_effect=provider):
            report = self.dispatch('translation_autopilot',max_page_ordinal=2,ordered=True,cancel=str(marker),
                scan_ahead={'pages':self.entries[2:4],'settings':self.settings})
        self.assertTrue(report['aborted'])
        self.assertTrue(stopped.is_set())
        self.assertEqual(len(service.load(self.project)['pages']),2)
        self.assertFalse(list(self.pages_root.glob('.jpeg-ahead-*')))
        with project_lock(str(self.project)+'.workers', timeout=0), project_lock(self.project, timeout=0):
            pass

    def test_prefetch_rejects_more_than_one_window(self):
        with self.assertRaisesRegex(ValueError,'1–4'):
            self.dispatch('scan_and_ocr_batch', pages=self.entries, settings=self.settings)
        with self.assertRaisesRegex(ValueError,'ngay sau'):
            self.dispatch('translation_autopilot', max_page_ordinal=1, ordered=True,
                          scan_ahead={'pages':[dict(self.entries[-1], ordinal=6)], 'settings':self.settings})

    def test_cancel_in_direct_scan_cleans_scratch_and_preserves_project(self):
        from manga_ai.engine import Cancelled

        marker = self.root/'stop-scan'
        before = self.project.read_bytes()

        def analyse(*args, **kwargs):
            marker.touch()
            check_cancel(marker)

        with patch.object(volume_scan, 'analyse', side_effect=analyse):
            with self.assertRaises(Cancelled):
                self.dispatch('scan_and_ocr_batch', pages=self.entries[:1],
                              settings=self.settings, cancel=str(marker), worker_scope=str(self.project))
        self.assertEqual(self.project.read_bytes(), before)
        self.assertFalse(list(self.pages_root.glob('.jpeg-scan-*')))
        with project_lock(str(self.project)+'.workers', timeout=0), project_lock(self.project, timeout=0):
            pass

    def test_ordered_translation_stops_at_failed_earlier_group_in_a_legacy_run(self):
        service.save_profile(self.project, {'group_size':1})
        self.prepare_first()
        service.prepare_stream(self.project,2)
        state = service.load(self.project)
        state['runs'][-1]['groups'].reverse()
        service.save(self.project,state)
        calls = []
        def provider(_, __, payload):
            calls.append(payload['segments'][0]['page_id'])
            if len(calls)==1:
                raise ValueError('API tạm thời lỗi HTTP 503')
            return self.answer(payload)
        with patch.object(service,'call_provider',side_effect=provider):
            first = self.dispatch('translation_autopilot',max_page_ordinal=2,ordered=True,max_attempts=1)
            self.assertEqual(calls,['001.jpg'])
            second = self.dispatch('translation_autopilot',max_page_ordinal=2,ordered=True,max_attempts=1,retry_parked=True)
        self.assertTrue(first['aborted'])
        self.assertTrue(second['done'])
        self.assertEqual(calls,['001.jpg','001.jpg','002.jpg'])

    def test_grayscale_jpeg_is_scanned_directly(self):
        gray = self.entries[0]
        Image.new('L', (80, 100), 100).save(gray['input'])
        self.assertTrue(volume_scan.can_scan(gray['input']))
        with patch.object(volume_scan, 'analyse', side_effect=self.fake_analyse) as analyse:
            result = self.dispatch('scan_and_ocr_batch', pages=[gray], settings=self.settings)
        self.assertEqual([p['status'] for p in result['pages']], ['ready'])
        analyse.assert_called_once()
        pages = service.load(self.project)['pages']
        self.assertEqual([p['page_id'] for p in pages], [gray['page_id']])

    def test_mixed_cmyk_and_rgb_jpeg_batch_preserves_photoshop_checkpoint(self):
        cmyk, rgb = self.entries[:2]
        Image.new('CMYK', (80, 100), (0, 0, 0, 100)).save(cmyk['input'])
        self.assertFalse(volume_scan.can_scan(cmyk['input']))
        self.assertTrue(volume_scan.can_scan(rgb['input']))

        with patch.object(volume_scan, 'analyse', side_effect=self.fake_analyse) as analyse:
            result = self.dispatch('scan_and_ocr_batch', pages=[cmyk, rgb], settings=self.settings)
        self.assertEqual([p['status'] for p in result['pages']], ['fallback', 'ready'])
        analyse.assert_called_once()
        pages = service.load(self.project)['pages']
        self.assertEqual([p['page_id'] for p in pages], [rgb['page_id']])
        self.assertEqual(pages[0]['source_jpeg']['path'], str(Path(rgb['input']).resolve()))

        # Simulate the earlier Photoshop snapshot workflow for the CMYK page.
        legacy = self.root / 'photoshop'
        legacy.mkdir()
        snapshot = legacy / 'snapshot.png'
        Image.new('RGB', (80, 100), (119, 119, 119)).save(snapshot)
        saved = self.fake_analyse(snapshot, legacy, cancel=None, skip_tesseract=True,
                                  **self.settings)
        service.index_page(self.project, saved['manifest'], cmyk['page_id'], cmyk['ordinal'])
        segment = service.load(self.project)['pages'][0]['segments'][0]
        service.edit_source(self.project, segment['id'], '編集者の修正', verified=True)
        checkpoint = self.project.read_bytes()
        with patch.object(volume_scan, 'analyse') as analyse:
            result = self.dispatch('scan_and_ocr_batch', pages=[cmyk, rgb], settings=self.settings)
        self.assertEqual([p['status'] for p in result['pages']], ['fallback', 'ready'])
        analyse.assert_not_called()
        self.assertEqual(self.project.read_bytes(), checkpoint)

    def test_rotated_rgb_jpeg_keeps_photoshop_conversion(self):
        exif = Image.Exif()
        exif[274] = 6
        Image.new('RGB',(80,100),'white').save(self.entries[0]['input'], exif=exif)
        with patch.object(volume_scan,'analyse') as analyse:
            result = self.dispatch('scan_and_ocr_batch', pages=self.entries[:1], settings=self.settings)
        self.assertEqual([page['status'] for page in result['pages']],['fallback'])
        analyse.assert_not_called()


if __name__ == '__main__':
    unittest.main()
