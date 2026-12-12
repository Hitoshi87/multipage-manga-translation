import errno
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from manga_ai.cli import dispatch
from manga_ai.io import read_json, write_json
from manga_ai.translation import service


class OutputIntegrityTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        output = self.root / 'output'
        output.mkdir()
        self.project = output / 'project.json'
        self.source = self.root / '001.jpg'
        self.source.write_bytes(b'synthetic input')
        manifest = self.root / 'manifest.json'
        (self.root / 'original.png').write_bytes(b'synthetic snapshot')
        region = {'id': 'B001', 'box': [1, 1, 8, 8], 'safe': [1, 1, 8, 8],
                  'fill': [255, 255, 255], 'auto_clean': False, 'source': 'こんにちは'}
        write_json(manifest, {'schema': 1, 'width': 10, 'height': 10, 'regions': [region]})
        service.save_profile(self.project, {'vision_mode': 'off'})
        service.index_page(self.project, manifest, self.source.name, 1)
        self.run = service.prepare(self.project)['data']['id']
        self.request = {'project': str(self.project), 'page_id': self.source.name,
                        'input': str(self.source), 'run_id': self.run,
                        'render': {'formats': ['pdf'], 'version': 1}}
        self.stage = output / '.mmt-export-synthetic'
        self.stage.mkdir()
        self.staged_pdf = self.stage / '001.pdf'
        self.staged_sidecar = self.stage / '001.pdf.lettering.json'
        self.pdf = output / self.staged_pdf.name
        self.sidecar = output / self.staged_sidecar.name

    def call(self, action, **kwargs):
        return dispatch({**self.request, 'operation': 'translation_output_' + action, **kwargs})

    def fixture(self, text='Xin chào'):
        state = service.load(self.project)
        group = state['runs'][0]['groups'][0]
        target = group['targets'][0]
        group.update(status='completed', results=[
            {**target, 'semantic_translation': text, 'flags': [], 'status': 'needs_review'},
        ])
        service.save(self.project, state)
        mapping = service.export_mapping(self.project, self.run, draft=True)['data']['pages'][0]
        display = mapping['mapping'][0]['display']
        write_json(self.staged_sidecar, {'schema': 1, 'regions': {
            '$B001': {'text': display, 'renderedText': display},
        }})
        self.staged_pdf.write_bytes(b'%PDF-1.7\nSynthetic fixture, native verification mocked\n%%EOF\n')

    def commit(self):
        status = self.call('inspect')
        self.assertEqual(status['state'], 'ready')
        return self.call('publish', revision=status['revision'], stage=str(self.stage),
                         native_verified=['pdf'])

    def dual_export(self, editable=True):
        self.fixture()
        self.request['render'].update(formats=['pdf', 'psd'], pdfLayers=editable)
        staged_psd = self.stage / '001.psd'
        staged_psd.write_bytes(b'8BPS synthetic PSD')
        shutil.copyfile(self.staged_sidecar, self.stage / '001.psd.lettering.json')
        layers = {'$B001': {'visible': True, 'text': 'Xin chào'}}
        proofs = {
            'pdf': {'editable': editable, 'width': 10, 'height': 10, 'bytes': self.staged_pdf.stat().st_size,
                    'layers': layers if editable else {}},
            'psd': {'editable': True, 'width': 10, 'height': 10, 'bytes': staged_psd.stat().st_size,
                    'layers': layers},
        }
        return {'revision': self.call('inspect')['revision'], 'stage': str(self.stage), 'native_verified': proofs}

    def test_preflight_detects_collisions_and_unsupported_destination(self):
        for names in (['001.png', '001.jpg'], ['Á.png', 'a\u0301.jpg'], ['a:b.jpg', 'a_b.jpg']):
            with self.subTest(names=names), self.assertRaisesRegex(ValueError, 'Trùng tên'):
                self.call('preflight', page_ids=names)
        with patch('manga_ai.translation.output_integrity.os.link', side_effect=OSError(errno.EPERM, 'denied')):
            with self.assertRaisesRegex(ValueError, 'hard link'):
                self.call('preflight', page_ids=['001.jpg'])
            self.call('preflight', page_ids=['001.jpg'], render={'formats': ['pdf'], 'previewOnly': True})
        self.assertFalse(list(self.project.parent.glob('.mmt-probe-*')))

    def test_dual_export_checks_each_format_before_publishing(self):
        request = self.dual_export()
        proofs = request['native_verified']
        pdf = proofs['pdf']
        for invalid in ({'editable': False}, {'width': 99}, {'bytes': 1}, {'layers': {}},
                        {'layers': {'$B001': {'visible': False, 'text': 'Xin chào'}}},
                        {'layers': {'$B001': {'visible': True, 'text': 'Sai chữ'}}}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                proofs['pdf'] = {**pdf, **invalid}
                self.call('publish', **request)
            self.assertFalse(self.pdf.exists())
            self.assertFalse((self.project.parent / '001.psd').exists())
        proofs['pdf'] = pdf
        result = self.call('publish', **request)
        self.assertEqual(result['native_checks']['pdf']['verified_regions'], ['B001'])
        self.assertEqual(self.call('inspect')['native_checks'], result['native_checks'])
        data = read_json(self.sidecar)
        data['native_check']['verified_regions'] = []
        write_json(self.sidecar, data)
        self.assertEqual(self.call('inspect')['state'], 'attention')

    def test_flat_companion_pdf_is_only_verified_for_dimensions(self):
        result = self.call('publish', **self.dual_export(editable=False))
        self.assertEqual(result['native_checks']['pdf']['mode'], 'dimensions_only')
        self.assertEqual(result['native_checks']['pdf']['verified_regions'], [])
        self.assertEqual(result['native_checks']['psd']['mode'], 'type_layers')
        with self.assertRaisesRegex(ValueError, 'PDF giữ layer'):
            self.call('inspect', editable_only=True)

    def test_editable_export_reads_saved_mapping_and_requires_layer_evidence(self):
        self.fixture()
        self.request['render']['pdfLayers'] = True
        stale = self.call('inspect', run_id='run_0000', include_mapping=True)
        self.assertEqual(stale['state'], 'attention')
        self.assertIn('lượt dịch', stale['reason'])
        result = self.call('inspect', editable_only=True, include_mapping=True)
        self.assertEqual(result['page']['mapping'][0]['display'], 'Xin chào')
        self.assertEqual(result['page']['integrity_revision'], result['mapping_revision'])
        with self.assertRaisesRegex(ValueError, 'biên nhận layer'):
            self.call('publish', editable_only=True, revision=result['revision'],
                      native_verified=['pdf'], stage=str(self.stage))
        self.commit()
        self.assertEqual(self.call('inspect')['native_checks']['pdf']['mode'], 'legacy')
        self.assertEqual(self.call('inspect', editable_only=True)['state'], 'attention')

    def test_review_warnings_survive_lost_checkpoint_and_conflicts_block_publication(self):
        request = self.dual_export()
        payload = read_json(self.staged_sidecar)
        warnings = {'layout_review': [{'id': 'B001', 'flags': ['at_min_size']}],
                    'art_inpaint_review': ['B001'], 'clean_layers': 1}
        payload['export_review'] = warnings
        write_json(self.staged_sidecar, payload)
        with self.assertRaisesRegex(ValueError, 'giữa các định dạng'):
            self.call('publish', **request)
        self.assertFalse(self.pdf.exists())
        shutil.copyfile(self.staged_sidecar, self.stage / '001.psd.lettering.json')
        self.call('publish', **request)
        self.assertEqual(self.call('inspect', editable_only=True)['export_review'], warnings)

    def test_resume_dual_export_before_first_public_file_and_between_formats(self):
        real_link = os.link
        for boundary in ('001.pdf', '001.psd', '001.pdf.lettering.json', '001.psd.lettering.json'):
            with self.subTest(boundary=boundary):
                output = self.root.resolve() / ('stop-before-' + boundary)
                output.mkdir()
                shutil.copyfile(self.root / 'output' / 'project.json', output / 'project.json')
                self.project = output / 'project.json'
                self.request['project'] = str(self.project)
                self.stage = output / '.mmt-export-test'
                self.stage.mkdir()
                self.staged_pdf = self.stage / '001.pdf'
                self.staged_sidecar = self.stage / '001.pdf.lettering.json'
                request = self.dual_export()

                def crash(source, target):
                    if target == output / boundary:
                        raise SystemExit(33)
                    real_link(source, target)

                with patch('manga_ai.translation.output_integrity.os.link', side_effect=crash):
                    with self.assertRaises(SystemExit):
                        self.call('publish', **request)
                shutil.rmtree(self.stage)
                self.assertEqual(self.call('preflight', page_ids=['001.jpg'])['recoverable'], ['001.jpg'])
                restored = self.call('inspect')
                self.assertEqual(restored['state'], 'verified')
                self.assertEqual(set(restored['native_checks']), {'pdf', 'psd'})
                self.assertEqual(self.call('inspect'), restored)
                self.assertEqual(self.call('preflight', page_ids=['001.jpg'])['recoverable'], [])

    def test_revision_hashes_registered_source_once_and_detects_replacement(self):
        from manga_ai.runtime.resources import sha256_file
        self.fixture()
        state = service.load(self.project)
        page = state['pages'][0]
        for key in ('source_jpeg', 'source_snapshot'):
            with self.subTest(key=key):
                self.source.write_bytes(b'synthetic input')
                page[key] = {'path': str(self.source.resolve()), 'sha256': sha256_file(self.source)}
                service.save(self.project, state)
                with patch('manga_ai.volume_scan.sha256_file', wraps=sha256_file) as provenance, \
                        patch('manga_ai.translation.output_integrity.sha256_file', wraps=sha256_file) as publisher:
                    self.assertEqual(self.call('inspect')['state'], 'ready')
                reads = provenance.call_args_list + publisher.call_args_list
                self.assertEqual(sum(Path(call.args[0]) == self.source.resolve() for call in reads), 1)
                self.source.write_bytes(b'replaced input')
                self.assertEqual(self.call('inspect')['state'], 'attention')
                del page[key]

    def test_missing_and_wrong_region(self):
        self.assertEqual(self.call('inspect')['state'], 'incomplete')
        self.fixture()
        status = self.call('inspect')
        write_json(self.staged_sidecar, {'schema': 1, 'regions': {'$B002': {}}})
        with self.assertRaisesRegex(ValueError, 'vùng bắt buộc'):
            self.call('publish', revision=status['revision'], stage=str(self.stage), native_verified=['pdf'])
        self.assertFalse(self.pdf.exists())

    def test_manual_edit_and_same_count_translation_change_are_stale(self):
        self.fixture()
        self.commit()
        self.assertEqual(self.call('inspect')['state'], 'verified')
        saved = self.pdf.read_bytes()
        self.pdf.write_bytes(saved.replace(b'fixture', b'edited!'))
        self.assertEqual(self.call('inspect')['state'], 'attention')
        self.pdf.write_bytes(saved)
        self.fixture('Nội dung mới')
        self.assertEqual(self.call('inspect')['state'], 'attention')
        self.assertEqual(self.pdf.read_bytes(), saved)

    def test_missing_sidecar_and_bad_revision(self):
        self.fixture()
        self.pdf.write_bytes(self.staged_pdf.read_bytes())
        self.assertEqual(self.call('inspect')['state'], 'attention')
        self.pdf.unlink()
        self.commit()
        data = read_json(self.sidecar)
        data['integrity']['revision'] = 'different'
        write_json(self.sidecar, data)
        self.assertEqual(self.call('inspect')['state'], 'attention')

    def test_save_failure_and_crash_before_receipt(self):
        self.fixture()
        before = self.call('inspect')
        self.staged_pdf.unlink()
        with self.assertRaises(FileNotFoundError):
            self.call('publish', revision=before['revision'], stage=str(self.stage), native_verified=['pdf'])
        self.assertFalse(self.pdf.exists())
        self.fixture()
        self.pdf.write_bytes(self.staged_pdf.read_bytes())  # crash after PDF publication
        self.assertEqual(self.call('inspect')['state'], 'attention')
        with self.assertRaisesRegex(ValueError, 'đã tồn tại'):
            self.call('publish', revision=before['revision'], stage=str(self.stage), native_verified=['pdf'])
        self.assertEqual(list(self.pdf.parent.glob('*.pdf')), [self.pdf])

    def test_disk_full_writing_receipt_leaves_checkpoint_and_output_unpublished(self):
        self.fixture()
        status = self.call('inspect')
        checkpoint = self.call('checkpoint', value={'run_id': self.run, 'project': str(self.project), 'pages': []})
        original = Path(checkpoint['path']).read_bytes()
        with patch('manga_ai.translation.output_integrity.write_json',
                   side_effect=OSError(errno.ENOSPC, 'synthetic disk full')):
            with self.assertRaises(OSError) as error:
                self.call('publish', revision=status['revision'], stage=str(self.stage), native_verified=['pdf'])
        self.assertEqual(error.exception.errno, errno.ENOSPC)
        self.assertFalse(self.pdf.exists())
        self.assertFalse(self.sidecar.exists())
        self.assertEqual(Path(checkpoint['path']).read_bytes(), original)

    def test_crash_after_receipt_is_adopted_without_checkpoint(self):
        self.fixture()
        receipt = self.commit()
        self.assertEqual(self.call('inspect')['files'], receipt['files'])
        self.assertEqual(self.call('inspect')['state'], 'verified')
        log = self.call('checkpoint', value={'run_id': self.run, 'project': str(self.project), 'pages': []})
        first = read_json(log['path'])
        self.call('checkpoint', value={**first, 'pages': [{'page': '001.jpg'}]})
        self.assertEqual(read_json(log['path'] + '.bak'), first)

    def test_crash_between_pdf_and_sidecar_recovers_after_photoshop_cleans_stage(self):
        self.fixture()
        real_link = os.link

        def interrupted_link(source, target):
            if target.resolve() == self.sidecar.resolve():
                raise SystemExit(33)
            real_link(source, target)

        with patch('manga_ai.translation.output_integrity.os.link', side_effect=interrupted_link):
            with self.assertRaises(SystemExit):
                self.commit()
        self.assertTrue(self.pdf.exists())
        self.assertFalse(self.sidecar.exists())
        saved = self.pdf.read_bytes(), self.pdf.stat().st_ino
        shutil.rmtree(self.stage)
        for _ in range(2):
            self.assertEqual(self.call('inspect')['state'], 'verified')
            self.assertEqual((self.pdf.read_bytes(), self.pdf.stat().st_ino), saved)
        self.assertTrue(self.sidecar.exists())
        self.assertEqual(list(self.pdf.parent.glob('*.pdf')), [self.pdf])

    def test_resume_leaves_a_manually_replaced_artifact_untouched(self):
        self.fixture()
        real_link = os.link

        def interrupted_link(source, target):
            if target.resolve() == self.sidecar.resolve():
                raise SystemExit(33)
            real_link(source, target)

        with patch('manga_ai.translation.output_integrity.os.link', side_effect=interrupted_link):
            with self.assertRaises(SystemExit):
                self.commit()
        edited = self.root / 'manual.pdf'
        edited.write_bytes(b'manual correction')
        edited.replace(self.pdf)
        self.assertEqual(self.call('inspect')['state'], 'attention')
        self.assertEqual(self.pdf.read_bytes(), b'manual correction')
        self.assertFalse(self.sidecar.exists())

    def test_retried_publish_after_lost_ack_does_not_replace_verified_output(self):
        self.fixture()
        receipt = self.commit()
        saved = self.pdf.read_bytes(), self.sidecar.read_bytes()
        with self.assertRaisesRegex(ValueError, 'đã tồn tại'):
            self.call('publish', revision=receipt['revision'], stage=str(self.stage), native_verified=['pdf'])
        self.assertEqual((self.pdf.read_bytes(), self.sidecar.read_bytes()), saved)
        self.assertEqual(self.call('inspect')['state'], 'verified')
        self.assertEqual(list(self.pdf.parent.glob('*.pdf')), [self.pdf])

    def test_publication_failure_preserves_conflicting_file_and_cleans_own_link(self):
        self.fixture()
        before = self.call('inspect')
        real_link = os.link
        def conflict(source, target):
            if target.resolve() == self.sidecar.resolve():
                target.write_text('user edit', encoding='utf8')
            real_link(source, target)
        with patch('manga_ai.translation.output_integrity.os.link', side_effect=conflict):
            with self.assertRaises(FileExistsError):
                self.call('publish', revision=before['revision'], stage=str(self.stage), native_verified=['pdf'])
        self.assertFalse(self.pdf.exists())
        self.assertEqual(self.sidecar.read_text(), 'user edit')

    def test_explicit_exclusion_allows_empty_editable_page(self):
        state = service.load(self.project)
        segment = state['pages'][0]['segments'][0]
        service.exclude_source(self.project, segment['id'], excluded=True)
        write_json(self.staged_sidecar, {'schema': 1, 'regions': {}})
        self.staged_pdf.write_bytes(b'%PDF-1.7\nSynthetic blank\n%%EOF\n')
        self.commit()
        self.assertEqual(self.call('inspect')['required'], 0)

    def test_legacy_sidecar_and_changed_source_are_not_adopted(self):
        self.fixture()
        self.pdf.write_bytes(self.staged_pdf.read_bytes())
        self.sidecar.write_bytes(self.staged_sidecar.read_bytes())
        self.assertEqual(self.call('inspect')['state'], 'attention')
        self.pdf.unlink()
        self.sidecar.unlink()
        self.commit()
        self.source.write_bytes(b'new source with same page id')
        self.assertEqual(self.call('inspect')['state'], 'attention')


if __name__ == '__main__':
    unittest.main()
