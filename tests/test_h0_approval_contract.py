import copy
import unittest
from unittest.mock import patch

from manga_ai.translation import service
from tests import test_translation_continuity as fixtures


class H0ApprovalContractTests(unittest.TestCase):
    def setUp(self):
        fixtures.ContinuityTests.setUp(self)
        state = service.load(self.project)
        self.segment_id = state['pages'][0]['segments'][0]['id']
        service.save_profile(self.project, {
            'group_size': 2,
            'context_segments': 2,
            'dialogue_review': False,
            'max_input_chars': 32000,
        })
        run = service.prepare(self.project)['data']
        self.run_id = run['id']
        with patch.object(service, 'call_provider', side_effect=lambda _p, _s, payload: fixtures.ContinuityTests.answer(payload)):
            for group in run['groups']:
                service.run_group(self.project, self.run_id, group['id'])

    def _row(self):
        state = service.load(self.project)
        run = next(r for r in state['runs'] if r['id'] == self.run_id)
        for group in run['groups']:
            for row in group['results']:
                if row['id'] == self.segment_id:
                    return row
        raise AssertionError('Segment result missing')

    def test_lettering_approval_preserves_needs_review_and_semantic_history(self):
        before = copy.deepcopy(self._row())
        self.assertEqual(before['status'], 'needs_review')
        self.assertEqual(before.get('history', []), [])

        service.approve_lettering(self.project, self.run_id, self.segment_id, before['semantic_translation'])
        after = self._row()
        self.assertEqual(after['status'], 'needs_review')
        self.assertEqual(after['semantic_translation'], before['semantic_translation'])
        self.assertEqual(after.get('history', []), [])
        self.assertEqual(after['lettering_translation'], before['semantic_translation'])
        self.assertEqual(after['lettering_status'], 'human_approved')

    def test_semantic_approval_records_history_and_clears_prior_lettering(self):
        service.approve_lettering(self.project, self.run_id, self.segment_id, 'Rút gọn')
        before = copy.deepcopy(self._row())
        self.assertEqual(before['lettering_status'], 'human_approved')

        service.accept(self.project, self.run_id, [{'id': self.segment_id, 'text': 'Bản dịch nghĩa mới'}])
        after = self._row()
        self.assertEqual(after['status'], 'human_approved')
        self.assertEqual(after['semantic_translation'], 'Bản dịch nghĩa mới')
        self.assertEqual(len(after['history']), 1)
        self.assertEqual(after['history'][0]['status'], 'needs_review')
        self.assertNotIn('lettering_translation', after)
        self.assertNotIn('lettering_status', after)

    def test_stale_source_and_changed_profile_reject_both_explicit_approvals(self):
        before = copy.deepcopy(self._row())
        service.edit_source(self.project, self.segment_id, '別のセリフ', verified=True)

        with self.assertRaisesRegex(ValueError, 'revision nguồn'):
            service.accept(self.project, self.run_id, [{'id': self.segment_id, 'text': 'Thử duyệt nghĩa'}])
        with self.assertRaisesRegex(ValueError, 'Nguồn hoặc ngữ cảnh'):
            service.approve_lettering(self.project, self.run_id, self.segment_id, 'Thử duyệt lettering')

        after = self._row()
        self.assertEqual(after['status'], before['status'])
        self.assertEqual(after.get('history', []), before.get('history', []))
        self.assertEqual(after.get('lettering_status'), before.get('lettering_status'))

    def test_changed_profile_rejects_both_explicit_approvals(self):
        service.save_profile(self.project, {
            'group_size': 2,
            'context_segments': 2,
            'dialogue_review': False,
            'max_input_chars': 32000,
            'style_prompt': 'Đổi profile',
        })
        with self.assertRaisesRegex(ValueError, 'Profile đã thay đổi'):
            service.accept(self.project, self.run_id, [{'id': self.segment_id, 'text': 'Thử duyệt nghĩa'}])
        with self.assertRaisesRegex(ValueError, 'Profile đã thay đổi'):
            service.approve_lettering(self.project, self.run_id, self.segment_id, 'Thử duyệt lettering')


if __name__ == '__main__':
    unittest.main()
