import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from manga_ai import cli
from manga_ai.held_out import protected_pages
from manga_ai.io import read_json, write_json
from manga_ai.translation import service
from tests import test_translation_continuity as fixtures


class ReferenceReviewTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.target = self.project('target')
        self.reference = self.project('reference')
        self.run = service.prepare(self.reference)['data']
        with patch.object(service, 'call_provider', side_effect=lambda p, s, body: fixtures.ContinuityTests.answer(body)):
            group = service.run_group(self.reference, self.run['id'], self.run['groups'][0]['id'])['data']
        self.ref_id = group['results'][0]['id']
        self.request = {'operation': 'translation_reference_propose', 'project': str(self.target),
                        'reference': str(self.reference), 'series': 'Synthetic', 'target_edition': 'Raw',
                        'reference_edition': 'Draft edition', 'target_page': 'page1', 'reference_page': 'page1',
                        'authorized': True}

    def project(self, name):
        folder = self.root / name
        folder.mkdir()
        project = folder / 'project.json'
        (folder / 'original.png').write_bytes(name.encode())
        manifest = folder / 'manifest.json'
        write_json(manifest, {'schema': 1, 'width': 10, 'height': 10, 'regions': [
            {'id': 'B001', 'box': [1, 1, 8, 8], 'safe': [1, 1, 8, 8], 'fill': [255, 255, 255],
             'auto_clean': False, 'source': 'こんにちは'}]})
        service.save_profile(project, {'group_size': 1})
        service.index_page(project, manifest, 'page1', 1)
        state = service.load(project)
        state['volume'] = 999
        service.save(project, state)
        return project

    def approve_fixture(self, text='Tớ chào cậu.'):
        service.accept(self.reference, self.run['id'], [{'id': self.ref_id, 'text': text}])

    def test_draft_is_excluded_and_receipt_never_adopts_results(self):
        with self.assertRaisesRegex(ValueError, 'editor'):
            cli.dispatch(self.request)
        self.approve_fixture()
        target_before, reference_before = self.target.read_bytes(), self.reference.read_bytes()
        proposal = cli.dispatch(self.request)
        self.assertEqual(len(proposal['pairs']), 1)
        pair = proposal['pairs'][0]
        self.assertEqual(pair['target_ocr'], 'こんにちは')
        self.assertEqual(pair['translation'], 'Tớ chào cậu.')
        output = self.root / 'review.json'
        request = {**self.request, 'operation': 'translation_reference_record', 'revision': proposal['revision'],
                   'reviewer': 'Synthetic test', 'decisions': [{'target_id': pair['target_id'], 'action': 'accept',
                                                               'text': 'Chào cậu.'}], 'output': str(output)}
        cli.dispatch(request)
        receipt = read_json(output)
        self.assertEqual(receipt['kind'], 'reference_review_record_only')
        self.assertEqual(receipt['decisions'][0]['text'], 'Chào cậu.')
        self.assertEqual(self.target.read_bytes(), target_before)
        self.assertEqual(self.reference.read_bytes(), reference_before)
        with self.assertRaises(FileExistsError):
            cli.dispatch(request)

    def test_stale_semantic_edit_invalidates_review(self):
        self.approve_fixture()
        proposal = cli.dispatch(self.request)
        self.approve_fixture('Chào bạn.')
        output = self.root / 'review.json'
        with self.assertRaisesRegex(ValueError, 'đã đổi'):
            cli.dispatch({**self.request, 'operation': 'translation_reference_record',
                          'revision': proposal['revision'], 'output': str(output)})
        self.assertFalse(output.exists())

    def test_e5_is_opt_in_and_adds_evidence_to_review_only(self):
        import numpy as np
        self.approve_fixture()
        with patch('manga_ai.alignment_assist.encode', return_value=np.array([[1.0, 0.0], [1.0, 0.0]])) as encode:
            exact = cli.dispatch(self.request)
            encode.assert_not_called()
            semantic = cli.dispatch({**self.request, 'semantic': True})
        self.assertEqual(semantic['matcher'], 'ocr_e5')
        self.assertEqual(len(semantic['pairs']), 1)
        self.assertIn('embedding', semantic['pairs'][0]['evidence'])
        self.assertNotEqual(exact['revision'], semantic['revision'])

    def test_held_out_and_unknown_volume_fail_closed(self):
        volume, pages = next(iter(protected_pages().items()))
        protected = next(iter(pages))
        state = service.load(self.target)
        state['volume'] = int(volume)
        state['pages'][0]['page_id'] = protected
        service.save(self.target, state)
        with self.assertRaisesRegex(ValueError, 'held-out'):
            cli.dispatch({**self.request, 'target_page': protected})
        state.pop('volume')
        service.save(self.target, state)
        with self.assertRaisesRegex(ValueError, 'volume'):
            cli.dispatch(self.request)

    def test_blind_key_is_refused_before_project_load(self):
        key = self.root / 'key.json'
        key.touch()
        alias = self.root / 'reference-alias.json'
        alias.symlink_to(key)
        with patch.object(service, 'load', side_effect=AssertionError('Unexpected file read')):
            for path in (key, alias):
                with self.assertRaisesRegex(ValueError, 'Project JSON'):
                    cli.dispatch({**self.request, 'project': str(path)})
