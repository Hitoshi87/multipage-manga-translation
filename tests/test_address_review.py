import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from manga_ai.cli import dispatch
from manga_ai.io import read_json, write_json
from manga_ai.translation import address_review as review, service


class AddressReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name); self.project = self.root / 'project.json'
        service.save_profile(self.project, {'group_size': 1, 'context_segments': 0})
        for n in range(1, 7):
            folder = self.root / str(n); folder.mkdir()
            (folder / 'original.png').write_bytes(('image' + str(n)).encode())
            write_json(folder / 'manifest.json', {'schema': 1, 'width': 10, 'height': 10,
                'regions': [{'id': 'B001', 'box': [1, 1, 8, 8], 'safe': [1, 1, 8, 8],
                             'fill': [255, 255, 255], 'auto_clean': False, 'source': 'あなたですか？'}]})
            service.index_page(self.project, folder / 'manifest.json', 'page' + str(n), n)
        self.run = service.prepare(self.project)['data']
        def answer(profile, system, payload):
            return json.dumps({'translations': [{'id': r['id'], 'vi': 'Là anh sao?', 'flags': []}
                                                for r in payload['segments']]}), {}
        with patch.object(service, 'call_provider', side_effect=answer):
            for group in self.run['groups']:
                service.run_group(self.project, self.run['id'], group['id'])
        self.original = self.project.read_bytes()

    def prepare(self, **kwargs):
        return review.prepare(self.project, self.run['id'], rules={'address_policy': 'A → B: tôi / ông.'}, **kwargs)

    @staticmethod
    def answer(profile, system, payload):
        return json.dumps({'changes': [{'id': payload['targets'][0]['id'], 'vi': 'Là ông sao?',
                            'reason': 'A nói với B theo quy tắc đã xác nhận.', 'confidence': 'high'}]}), {
                                'usage': {'prompt_tokens': 100, 'completion_tokens': 20, 'total_tokens': 120}}

    def test_prepare_bounds_pages_and_includes_future_context_without_mutation(self):
        result = self.prepare()
        self.assertEqual(result['total'], 2)
        audit = read_json(review._file(self.project))
        self.assertEqual(len(audit['groups'][0]['ids']), 4)
        self.assertEqual(len(audit['groups'][0]['context']), 2)
        self.assertEqual(self.project.read_bytes(), self.original)

    def test_resume_no_rebilling_and_accounting(self):
        self.prepare()
        with patch.object(service, 'call_provider', side_effect=self.answer) as call:
            review.step(self.project); review.step(self.project)
            result = review.step(self.project)
        self.assertEqual(call.call_count, 2)
        self.assertEqual(result['usage']['total_tokens'], 240)
        self.assertEqual(result['completed'], result['total'])
        self.assertEqual(len(result['changes']), 2)
        self.assertEqual(self.project.read_bytes(), self.original)

    def test_invalid_id_is_not_checkpointed_and_can_retry(self):
        self.prepare()
        bad = json.dumps({'changes': [{'id': 'context-or-unknown', 'vi': 'Sai', 'reason': 'Sai', 'confidence': 'high'}]})
        with patch.object(service, 'call_provider', return_value=(bad, {'usage': {'total_tokens': 15}})):
            with self.assertRaises(ValueError): review.step(self.project)
        self.assertEqual(review.status(self.project)['completed'], 0)
        self.assertEqual(review.status(self.project)['usage']['total_tokens'], 15)
        with patch.object(service, 'call_provider', side_effect=self.answer): review.step(self.project)
        self.assertEqual(review.status(self.project)['completed'], 1)

    def test_stale_translation_rejected_before_paid_call(self):
        self.prepare()
        state = service.load(self.project)
        state['runs'][-1]['groups'][0]['results'][0]['semantic_translation'] = 'Đã sửa tay'
        service.save(self.project, state)
        with patch.object(service, 'call_provider') as call:
            with self.assertRaisesRegex(ValueError, 'đã đổi'): review.step(self.project)
        call.assert_not_called()

    def test_stale_during_call_keeps_original_and_rejects_proposal(self):
        self.prepare()
        def answer(*args):
            state = service.load(self.project)
            state['runs'][-1]['groups'][0]['results'][0]['semantic_translation'] = 'Sửa đồng thời'
            service.save(self.project, state)
            return self.answer(*args)
        with patch.object(service, 'call_provider', side_effect=answer):
            with self.assertRaisesRegex(ValueError, 'đã đổi'): review.step(self.project)
        self.assertEqual(review.status(self.project)['completed'], 0)

    def test_uncertain_issue_is_visible_but_cannot_be_accepted(self):
        self.prepare()
        def answer(profile, system, payload):
            return json.dumps({'changes': [{'id': payload['targets'][0]['id'], 'vi': None,
                                'reason': 'Chưa rõ người nói.', 'confidence': 'low'}]}), {}
        with patch.object(service, 'call_provider', side_effect=answer): result = review.step(self.project)
        with self.assertRaises(ValueError): review.decide(self.project, result['changes'][0]['id'], 'accepted')
        review.decide(self.project, result['changes'][0]['id'], 'rejected')

    def test_export_only_accepted_new_project_preserves_history_and_invalidates_lettering(self):
        state = service.load(self.project)
        row = state['runs'][-1]['groups'][0]['results'][0]
        row.update(lettering_translation='Câu rút gọn cũ', lettering_status='human_approved')
        service.save(self.project, state); original = self.project.read_bytes()
        self.prepare()
        with patch.object(service, 'call_provider', side_effect=self.answer): result = review.step(self.project)
        review.decide(self.project, result['changes'][0]['id'], 'accepted')
        out = review.export(self.project)
        self.assertEqual(out['changes'], 1); self.assertEqual(out['pages'], 1)
        new = service.load(out['project'])['runs'][0]['groups'][0]['results'][0]
        self.assertEqual(new['semantic_translation'], 'Là ông sao?')
        self.assertEqual(new['status'], 'human_approved')
        self.assertNotIn('lettering_translation', new)
        self.assertEqual(new['history'][-1]['text'], 'Là anh sao?')
        self.assertEqual(self.project.read_bytes(), original)
        self.assertNotEqual(review.export(self.project)['project'], out['project'])

    def test_new_rules_allowed_for_frozen_run_and_original_profile_unchanged(self):
        result = self.prepare()
        self.assertEqual(result['rules']['address_policy'], 'A → B: tôi / ông.')
        self.assertEqual(service.load(self.project)['profiles'][-1]['values']['address_policy'], '')
        self.prepare()
        self.assertEqual(len(list(self.root.glob('project.address_review.address_*.json'))), 1)

    def test_cancellation_before_request_and_stop_after_response_preserves_paid_result(self):
        self.prepare(); cancel = self.root / 'cancel'; cancel.touch()
        with patch.object(service, 'call_provider') as call:
            with self.assertRaisesRegex(ValueError, 'hủy'): review.step(self.project, cancel)
        call.assert_not_called(); cancel.unlink()
        def answer(*args): cancel.touch(); return self.answer(*args)
        with patch.object(service, 'call_provider', side_effect=answer): review.step(self.project, cancel)
        self.assertEqual(review.status(self.project)['completed'], 1)

    def test_duplicate_or_context_ids_and_missing_placeholders_rejected(self):
        self.prepare(); audit = read_json(review._file(self.project)); group = audit['groups'][0]
        good = json.loads(self.answer({}, '', review._payload(audit, group))[0])
        duplicate = copy.deepcopy(good); duplicate['changes'] *= 2
        with self.assertRaises(ValueError): review._validate(json.dumps(duplicate), audit, group)
        good['changes'][0]['id'] = group['context'][0]
        with self.assertRaises(ValueError): review._validate(json.dumps(good), audit, group)
        source = audit['segments'][0]; source['vi'] += ' {name}'
        good['changes'][0]['id'] = source['id']
        with self.assertRaisesRegex(ValueError, 'placeholder'): review._validate(json.dumps(good), audit, group)

    def test_api_failure_keeps_progress_and_provider_does_not_retry_silently(self):
        self.prepare()
        def fail(profile, system, payload):
            self.assertEqual(profile['retries'], 0)
            raise ValueError('Gateway lỗi')
        with patch.object(service, 'call_provider', side_effect=fail) as call:
            with self.assertRaisesRegex(ValueError, 'Gateway'): review.step(self.project)
        self.assertEqual(call.call_count, 1)
        self.assertEqual(review.status(self.project)['completed'], 0)

    def test_dispatch_and_invalid_profile(self):
        result = dispatch({'operation': 'translation_address_prepare', 'project': str(self.project), 'run_id': self.run['id']})
        self.assertTrue(result['exists'])
        self.assertEqual(dispatch({'operation': 'translation_address_status', 'project': str(self.project)})['total'], 2)
        with self.assertRaises(ValueError): self.prepare(group_size=1000)
        with self.assertRaises(ValueError): self.prepare(profile={'base_url': 'file:///etc/passwd'})

    def test_bulk_decision_is_atomic_when_one_id_is_invalid(self):
        self.prepare()
        with patch.object(service, 'call_provider', side_effect=self.answer): result = review.step(self.project)
        sid = result['changes'][0]['id']
        with self.assertRaises(ValueError): review.decide_many(self.project, [sid, 'missing'], 'accepted')
        self.assertEqual(review.status(self.project)['changes'][0]['decision'], 'pending')
        review.decide_many(self.project, [sid], 'accepted')
        self.assertEqual(review.status(self.project)['changes'][0]['decision'], 'accepted')

    def test_new_markdown_is_not_available_for_bulk_apply(self):
        self.prepare(); audit = read_json(review._file(self.project)); group = audit['groups'][0]
        raw = json.dumps({'changes': [{'id': group['ids'][0], 'vi': '*Xoẹt*',
                                      'reason': 'Tiếng động', 'confidence': 'high'}]})
        result = review._validate(raw, audit, group)
        self.assertIsNone(result[0]['vi']); self.assertEqual(result[0]['confidence'], 'low')

    def test_pdf_job_requires_exact_manifest_and_existing_export(self):
        self.prepare()
        with patch.object(service, 'call_provider', side_effect=self.answer): result = review.step(self.project)
        review.decide(self.project, result['changes'][0]['id'], 'accepted')
        out = review.export(self.project)
        with self.assertRaises(ValueError): review.pdf_job(out['project'], self.root)
        state = service.load(out['project']); page = state['pages'][0]
        pdf = self.root / '001.pdf'; pdf.write_bytes(b'editable PDF')
        write_json(self.root / 'draft_test.json', {'pages': [{'manifest': page['manifest'], 'files': {'pdf': str(pdf)}}]})
        job = review.pdf_job(out['project'], self.root)
        saved = read_json(job['job'])
        self.assertEqual(job['pages'], 1)
        self.assertEqual(saved['pages']['$' + str(pdf.resolve())][0]['before'], 'Là anh sao?')
        pdf.unlink()
        with self.assertRaisesRegex(ValueError, 'Thiếu'): review.pdf_job(out['project'], self.root)


if __name__ == '__main__':
    unittest.main()
