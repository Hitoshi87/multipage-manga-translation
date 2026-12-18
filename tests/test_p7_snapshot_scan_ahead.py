import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from manga_ai import cli, input_memory, perf_trace, volume_scan, worker_daemon
from manga_ai.engine import check_cancel
from manga_ai.io import write_json
from manga_ai.project_lock import project_lock
from manga_ai.translation import service


class P7SnapshotScanAheadTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.project = self.root / 'live.json'
        self.pages_root = self.root / 'cache'
        self.snap_dir = self.root / 'snaps'
        self.snap_dir.mkdir()
        self.settings = {
            'lang': 'jpn_vert',
            'rtl': True,
            'psm': 5,
            'detector': 'ai',
            'layout': 'opencv',
            'detail': 'standard',
            'engine': {'id': 'art_draft'},
            'ui_version': '1107-ui.7',
        }
        # Pages 1-2: RGB (initial window). Pages 3-4: Grayscale L (upcoming window). Page 5: RGB.
        self.entries = []
        for ordinal in range(1, 6):
            name = f'{ordinal:03}.jpg'
            path = self.root / name
            if ordinal in (3, 4):
                Image.new('L', (80, 100), ordinal * 30).save(path)
            else:
                Image.new('RGB', (80, 100), (ordinal * 30,) * 3).save(path)
            self.entries.append({'input': str(path), 'page_id': name, 'ordinal': ordinal})

        service.save_profile(self.project, {'group_size': 2})
        for target, value in [
            ('manga_ai.volume_scan.PAGES_ROOT', self.pages_root),
            ('manga_ai.baberu_ocr.read', lambda _, **kwargs: '料理です'),
            ('manga_ai.worker_daemon.release_models', lambda **kwargs: {'released': []}),
            ('manga_ai.worker_daemon.system_memory_tight', lambda min_free=25: False),
            ('manga_ai.worker_daemon.current_rss_kib', lambda: 100_000),
        ]:
            mock = patch(target, value)
            mock.start()
            self.addCleanup(mock.stop)

    def make_snapshot_entry(self, base_entry, *, size=(80, 100), orientation=1, color_mode='GRAYSCALE',
                            color_profile='Dot Gain 20%', snap_name=None, corrupt=False):
        snap_path = self.snap_dir / (snap_name or f"snap_{base_entry['ordinal']:03}.png")
        Image.new('RGB', size, (120, 120, 120)).save(snap_path)
        if corrupt:
            raw = bytearray(snap_path.read_bytes())
            # Keep PNG signature + IHDR intact so header check passes,
            # but corrupt IDAT payload bytes so full decode fails in worker stage().
            idat_idx = raw.find(b'IDAT')
            if idat_idx > 0 and idat_idx + 12 < len(raw):
                for idx in range(idat_idx + 6, min(idat_idx + 24, len(raw))):
                    raw[idx] ^= 0xFF
                snap_path.write_bytes(bytes(raw))
            else:
                snap_path.write_bytes(bytes(raw[:40]))
        return {
            **base_entry,
            'input_kind': 'snapshot',
            'snapshot': str(snap_path),
            'size': [size[0], size[1]],
            'orientation': orientation,
            'color_mode': color_mode,
            'color_profile': color_profile,
        }

    def fake_analyse(self, image, folder, lang, rtl, psm, cancel, detector, layout, detail, *, skip_tesseract):
        self.assertTrue(skip_tesseract)
        check_cancel(cancel)
        with Image.open(image) as source:
            w, h = source.size
            source.convert('RGB').save(folder / 'original.png')
        manifest = folder / 'manifest.json'
        write_json(manifest, {
            'schema': 1,
            'width': w,
            'height': h,
            'layout_model': layout,
            'regions': [{
                'id': 'B001',
                'box': [10, 10, 30, 40],
                'safe': [11, 11, 27, 35],
                'source': '元の文字',
                'fill': [255, 255, 255],
                'auto_clean': False,
            }],
        })
        return {'manifest': str(manifest)}

    def dispatch(self, operation, **request):
        return cli.dispatch({
            'operation': operation,
            'project': str(self.project),
            'worker_scope': str(self.project),
            **request,
        })

    def prepare_first_window(self):
        with patch.object(volume_scan, 'analyse', side_effect=self.fake_analyse):
            result = self.dispatch('scan_and_ocr_batch', pages=self.entries[:2], settings=self.settings)
        self.assertEqual([p['status'] for p in result['pages']], ['ready', 'ready'])

    @staticmethod
    def answer(payload):
        return json.dumps({
            'translations': [{'id': row['id'], 'vi': 'Món ăn đây.', 'flags': []} for row in payload['segments']]
        }), {}

    def test_snapshot_never_mislabeled_as_source_jpeg_and_reused_on_next_batch(self):
        self.prepare_first_window()
        Image.new('CMYK', (80, 100), (0, 0, 0, 90)).save(self.entries[2]['input'])
        Image.new('CMYK', (80, 100), (0, 0, 0, 120)).save(self.entries[3]['input'])
        snap3 = self.make_snapshot_entry(self.entries[2], color_mode='CMYK')
        snap4 = self.make_snapshot_entry(self.entries[3], color_mode='CMYK')
        self.assertFalse(volume_scan.can_scan(snap3['input']))
        self.assertTrue(volume_scan.can_scan_entry(snap3))

        calls = []
        def provider(_, __, payload):
            calls.append([row['page_id'] for row in payload['segments']])
            return self.answer(payload)

        with patch.object(volume_scan, 'analyse', side_effect=self.fake_analyse), \
                patch.object(service, 'call_provider', side_effect=provider):
            # Default max_items for snapshot plan is strictly 1 even if 2 snapshots are offered.
            report = self.dispatch(
                'translation_autopilot',
                max_page_ordinal=2,
                ordered=True,
                scan_ahead={'pages': [snap3, snap4], 'settings': self.settings},
            )
        self.assertEqual(len(report['scan_ahead']), 1)
        self.assertEqual(report['scan_ahead'][0]['page_id'], '003.jpg')
        self.assertEqual(report['scan_ahead'][0]['status'], 'ready')
        self.assertEqual(report['scan_ahead'][0]['input_kind'], 'snapshot')

        state = service.load(self.project)
        page3 = next(p for p in state['pages'] if p['page_id'] == '003.jpg')
        self.assertNotIn('source_jpeg', page3)
        self.assertIn('source_snapshot', page3)
        snap_meta = page3['source_snapshot']
        self.assertEqual(snap_meta['kind'], 'photoshop_snapshot')
        self.assertEqual(snap_meta['size'], [80, 100])
        self.assertEqual(snap_meta['orientation'], 1)
        self.assertEqual(snap_meta['color_mode'], 'CMYK')
        self.assertEqual(snap_meta['color_profile'], 'Dot Gain 20%')
        self.assertEqual(snap_meta['ordinal'], 3)
        self.assertTrue(snap_meta['settings_digest'])

        # Editor edits OCR on page 3; next batch scan_and_ocr_batch must reuse verified snapshot without overwriting.
        service.edit_source(self.project, page3['segments'][0]['id'], '編集者の修正', verified=True)
        with patch.object(volume_scan, 'analyse') as analyse:
            reused = self.dispatch('scan_and_ocr_batch', pages=[self.entries[2], self.entries[3]], settings=self.settings)
        analyse.assert_not_called()
        self.assertEqual(reused['pages'][0]['status'], 'ready')
        self.assertEqual(reused['pages'][0]['input_kind'], 'snapshot')
        self.assertEqual(reused['pages'][1]['status'], 'fallback')
        refreshed = next(p for p in service.load(self.project)['pages'] if p['page_id'] == '003.jpg')
        self.assertEqual(refreshed['segments'][0]['jp'], '編集者の修正')

        # Verify export_mapping separates source_snapshot from source_jpeg and verify_snapshot enforces integrity.
        run_id = state['runs'][-1]['id']
        mapping = self.dispatch('translation_draft_mapping', run_id=run_id, page_ids=['001.jpg', '003.jpg'])['data']['pages']
        by_id = {p['page_id']: p for p in mapping}
        self.assertTrue(by_id['001.jpg'].get('source_jpeg'))
        self.assertFalse(by_id['001.jpg'].get('source_snapshot'))
        self.assertTrue(by_id['003.jpg'].get('source_snapshot'))
        self.assertFalse(by_id['003.jpg'].get('source_jpeg'))
        self.assertEqual(
            self.dispatch('translation_verify_snapshot', page_id='003.jpg', input=self.entries[2]['input']),
            {'verified': True},
        )
        with self.assertRaisesRegex(ValueError, 'Không tìm thấy JPEG'):
            self.dispatch('translation_verify_jpeg', page_id='003.jpg', input=self.entries[2]['input'])

    def test_mixed_gray_snapshot_and_rgb_jpeg_with_max_items_2(self):
        self.prepare_first_window()
        snap3 = self.make_snapshot_entry(self.entries[2])
        rgb5 = dict(self.entries[4], ordinal=4)
        # Rename rgb5 file to 004.jpg (RGB) so ordinal/page_id match cleanly.
        rgb4_path = self.root / '004.jpg'
        Image.new('RGB', (80, 100), (140, 140, 140)).save(rgb4_path)
        rgb4 = {'input': str(rgb4_path), 'page_id': '004.jpg', 'ordinal': 4}

        with patch.object(volume_scan, 'analyse', side_effect=self.fake_analyse), \
                patch.object(service, 'call_provider', side_effect=lambda _, __, p: self.answer(p)):
            report = self.dispatch(
                'translation_autopilot',
                max_page_ordinal=2,
                ordered=True,
                scan_ahead={'pages': [snap3, rgb4], 'settings': self.settings, 'max_items': 2},
            )
        self.assertEqual([r['page_id'] for r in report['scan_ahead']], ['003.jpg', '004.jpg'])
        pages = {p['page_id']: p for p in service.load(self.project)['pages']}
        self.assertIn('source_snapshot', pages['003.jpg'])
        self.assertNotIn('source_jpeg', pages['003.jpg'])
        self.assertIn('source_jpeg', pages['004.jpg'])
        self.assertNotIn('source_snapshot', pages['004.jpg'])

    def test_exif_rotated_jpeg_uses_snapshot_with_rotated_dimensions_and_rejects_unrotated(self):
        self.prepare_first_window()
        rot_path = Path(self.entries[2]['input'])
        exif = Image.Exif()
        exif[274] = 6
        Image.new('RGB', (80, 100), 'white').save(rot_path, exif=exif)

        meta = input_memory.inspect_inputs([str(rot_path)], requested_channels=3)[0]
        self.assertFalse(meta['direct_jpeg'])
        self.assertEqual(meta['orientation'], 6)
        self.assertFalse(volume_scan.can_scan(str(rot_path)))

        # Unrotated [80, 100] snapshot for EXIF=6 must fail staging cleanly (never published).
        bad_snap = self.make_snapshot_entry(self.entries[2], size=(80, 100), orientation=6, snap_name='bad_rot.png')
        with patch.object(volume_scan, 'analyse', side_effect=self.fake_analyse), \
                patch.object(service, 'call_provider', side_effect=lambda _, __, p: self.answer(p)):
            report_bad = self.dispatch(
                'translation_autopilot',
                max_page_ordinal=2,
                ordered=True,
                scan_ahead={'pages': [bad_snap], 'settings': self.settings},
            )
        self.assertEqual(report_bad['scan_ahead'][0]['status'], 'failed')
        self.assertIn('EXIF', report_bad['scan_ahead'][0]['error'])
        self.assertEqual(len(service.load(self.project)['pages']), 2)

        # Properly rotated [100, 80] Photoshop snapshot succeeds!
        good_snap = self.make_snapshot_entry(self.entries[2], size=(100, 80), orientation=6, snap_name='good_rot.png')
        with patch.object(volume_scan, 'analyse', side_effect=self.fake_analyse):
            res = self.dispatch('scan_and_ocr_batch', pages=[good_snap], settings=self.settings)
        self.assertEqual(res['pages'][0]['status'], 'ready')
        page3 = next(p for p in service.load(self.project)['pages'] if p['page_id'] == '003.jpg')
        self.assertEqual(page3['source_snapshot']['orientation'], 6)
        self.assertEqual(page3['source_snapshot']['size'], [100, 80])
        self.assertEqual(page3['source_snapshot']['source_size'], [80, 100])

    def test_source_jpeg_changed_while_worker_staging_is_rejected_at_publish(self):
        self.prepare_first_window()
        snap3 = self.make_snapshot_entry(self.entries[2])
        staged_done = threading.Event()
        real_fake = self.fake_analyse

        def slow_analyse(*args, **kwargs):
            out = real_fake(*args, **kwargs)
            staged_done.set()
            return out

        def provider(_, __, payload):
            self.assertTrue(staged_done.wait(4))
            # Mutate the source JPEG on disk while worker finished staging!
            Image.new('L', (80, 100), 222).save(snap3['input'])
            return self.answer(payload)

        with patch.object(volume_scan, 'analyse', side_effect=slow_analyse), \
                patch.object(service, 'call_provider', side_effect=provider):
            report = self.dispatch(
                'translation_autopilot',
                max_page_ordinal=2,
                ordered=True,
                scan_ahead={'pages': [snap3], 'settings': self.settings},
            )
        self.assertTrue(report['done'])
        self.assertIn('scan_ahead_error', report)
        self.assertIn('thay đổi', report['scan_ahead_error'])
        self.assertEqual([p['page_id'] for p in service.load(self.project)['pages']], ['001.jpg', '002.jpg'])
        self.assertFalse(list(self.pages_root.glob('snap_*')))

    def test_corrupted_or_missing_scratch_snapshot_does_not_publish_or_crash_translation(self):
        self.prepare_first_window()
        corrupt_snap = self.make_snapshot_entry(self.entries[2], corrupt=True, snap_name='corrupt.png')
        missing_snap = dict(corrupt_snap, snapshot=str(self.snap_dir / 'does_not_exist.png'))
        self.assertFalse(volume_scan.can_scan_entry(missing_snap))

        with patch.object(volume_scan, 'analyse', side_effect=self.fake_analyse) as analyse, \
                patch.object(service, 'call_provider', side_effect=lambda _, __, p: self.answer(p)):
            report = self.dispatch(
                'translation_autopilot',
                max_page_ordinal=2,
                ordered=True,
                scan_ahead={'pages': [corrupt_snap], 'settings': self.settings},
            )
        self.assertTrue(report['done'])
        self.assertEqual(report['scan_ahead'][0]['status'], 'failed')
        self.assertIn('hỏng', report['scan_ahead'][0]['error'])
        analyse.assert_not_called()
        self.assertEqual(len(service.load(self.project)['pages']), 2)
        self.assertFalse(list(self.pages_root.glob('snap_*')))

    def test_http_402_abort_discards_staged_snapshot_and_preserves_checkpoint(self):
        self.prepare_first_window()
        snap3 = self.make_snapshot_entry(self.entries[2])
        started, finished = threading.Event(), threading.Event()

        def analyse(*args, **kwargs):
            started.set()
            try:
                return self.fake_analyse(*args, **kwargs)
            finally:
                finished.set()

        def provider(_, __, payload):
            self.assertTrue(started.wait(4))
            raise ValueError('API HTTP 402 Payment Required')

        with patch.object(volume_scan, 'analyse', side_effect=analyse), \
                patch.object(service, 'call_provider', side_effect=provider):
            report = self.dispatch(
                'translation_autopilot',
                max_page_ordinal=2,
                ordered=True,
                scan_ahead={'pages': [snap3], 'settings': self.settings},
            )
        self.assertTrue(report['aborted'])
        self.assertIn('402', report['abort_reason'])
        self.assertTrue(finished.is_set())
        self.assertEqual(len(service.load(self.project)['pages']), 2)
        self.assertFalse(list(self.pages_root.glob('snap_*')))
        self.assertFalse(list(self.pages_root.glob('.jpeg-ahead-*')))
        with project_lock(self.project, timeout=0):
            pass

    def test_cancel_mid_flight_stops_snapshot_worker_cleanly(self):
        self.prepare_first_window()
        snap3 = self.make_snapshot_entry(self.entries[2])
        marker = self.root / 'cancel'
        started, stopped = threading.Event(), threading.Event()

        def slow_analyse(image, folder, lang, rtl, psm, cancel, detector, layout, detail, **kwargs):
            started.set()
            try:
                for _ in range(400):
                    check_cancel(cancel)
                    time.sleep(0.01)
                self.fail('Worker did not see cancel')
            finally:
                stopped.set()

        def provider(*_):
            self.assertTrue(started.wait(4))
            marker.touch()
            self.assertTrue(stopped.wait(4))
            raise ValueError('Đã hủy')

        with patch.object(volume_scan, 'analyse', side_effect=slow_analyse), \
                patch.object(service, 'call_provider', side_effect=provider):
            report = self.dispatch(
                'translation_autopilot',
                max_page_ordinal=2,
                ordered=True,
                cancel=str(marker),
                scan_ahead={'pages': [snap3], 'settings': self.settings},
            )
        self.assertTrue(report['aborted'])
        self.assertTrue(stopped.is_set())
        self.assertEqual(len(service.load(self.project)['pages']), 2)
        self.assertFalse(list(self.pages_root.glob('.jpeg-ahead-*')))

    def test_memory_pressure_and_decoded_byte_budget_skip_prefetch_before_decode(self):
        self.prepare_first_window()
        snap3 = self.make_snapshot_entry(self.entries[2])

        # 1) Pressure file present -> skip prefetch completely
        pressure = self.root / 'pressure'
        pressure.touch()
        with patch.object(volume_scan, 'analyse') as analyse, \
                patch.object(service, 'call_provider', side_effect=lambda _, __, p: self.answer(p)):
            report = self.dispatch(
                'translation_autopilot',
                max_page_ordinal=2,
                ordered=True,
                scan_ahead={'pages': [snap3], 'settings': self.settings, 'pressure': str(pressure)},
            )
        self.assertTrue(report['done'])
        self.assertNotIn('scan_ahead', report)
        analyse.assert_not_called()
        pressure.unlink()

        # 2) Decoded byte budget smaller than 80*100*4 (=32,000 bytes) -> skip before decode
        # Reset runs so translation executes a fresh group.
        state = service.load(self.project)
        state['runs'] = []
        service.save(self.project, state)
        with patch.object(volume_scan, 'analyse') as analyse, \
                patch.object(service, 'call_provider', side_effect=lambda _, __, p: self.answer(p)):
            report2 = self.dispatch(
                'translation_autopilot',
                max_page_ordinal=2,
                ordered=True,
                scan_ahead={
                    'pages': [snap3],
                    'settings': self.settings,
                    'max_decoded_bytes': 16_000,
                },
            )
        self.assertTrue(report2['done'])
        self.assertNotIn('scan_ahead', report2)
        analyse.assert_not_called()

        # 3) System memory tight -> skip prefetch cleanly
        state = service.load(self.project)
        state['runs'] = []
        service.save(self.project, state)
        with patch.object(worker_daemon, 'system_memory_tight', return_value=True), \
                patch.object(volume_scan, 'analyse') as analyse, \
                patch.object(service, 'call_provider', side_effect=lambda _, __, p: self.answer(p)):
            report3 = self.dispatch(
                'translation_autopilot',
                max_page_ordinal=2,
                ordered=True,
                scan_ahead={'pages': [snap3], 'settings': self.settings},
            )
        self.assertTrue(report3['done'])
        self.assertNotIn('scan_ahead', report3)
        analyse.assert_not_called()

    def test_perf_trace_records_scan_ahead_overlap_with_decoded_bytes(self):
        self.prepare_first_window()
        snap3 = self.make_snapshot_entry(self.entries[2])
        trace_file = self.root / 'trace.jsonl'
        with patch.dict('os.environ', {'MMT_PERF_TRACE': str(trace_file)}), \
                patch.object(volume_scan, 'analyse', side_effect=self.fake_analyse), \
                patch.object(service, 'call_provider', side_effect=lambda _, __, p: self.answer(p)):
            report = self.dispatch(
                'translation_autopilot',
                max_page_ordinal=2,
                ordered=True,
                scan_ahead={'pages': [snap3], 'settings': self.settings},
            )
        self.assertEqual(report['scan_ahead'][0]['status'], 'ready')
        events = [json.loads(line) for line in trace_file.read_text(encoding='utf-8').splitlines() if line.strip()]
        ov = [e for e in events if e.get('stage') == 'scan_ahead_overlap']
        self.assertEqual(len(ov), 1)
        self.assertEqual(ov[0]['bytes'], 80 * 100 * 4)
        self.assertEqual(ov[0]['count'], 1)


if __name__ == '__main__':
    unittest.main()
