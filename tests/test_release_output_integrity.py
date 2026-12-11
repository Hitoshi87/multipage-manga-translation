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
