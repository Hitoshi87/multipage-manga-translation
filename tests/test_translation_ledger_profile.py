import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from manga_ai.cli import dispatch
from manga_ai.io import write_json
from manga_ai.translation import service
from manga_ai.translation.autopilot import autopilot
from manga_ai.translation.ledger import causal_ledger
from manga_ai.translation.prompts import LEDGER_OUTPUT
from manga_ai.translation.qa import validate_response


class TranslationLedgerProfileTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.project = self.root / 'project.json'
        service.save_profile(self.project, {'group_size': 1, 'context_segments': 0, 'model': 'custom-model'})

    def index(self, number, jp='フォンを煮詰める'):
        page = self.root / str(number)
        page.mkdir()
        (page / 'original.png').write_bytes(bytes([number]))
        manifest = page / 'manifest.json'
        write_json(manifest, {'schema': 1, 'width': 10, 'height': 10, 'regions': [
            {'id': 'B001', 'box': [1, 1, 8, 8], 'safe': [1, 1, 8, 8], 'fill': [255]*3,
             'auto_clean': False, 'source': jp}]})
        return service.index_page(self.project, manifest, str(number), number)['data']['segments'][0]

    @staticmethod
    def answer(payload, vi='Cô nước dùng.', notes=None, flags=()):
        obj = {'translations': [{'id': t['id'], 'vi': vi, 'flags': list(flags)} for t in payload['segments']]}
        if notes is not None:
            obj['ledger_notes'] = notes
        return json.dumps(obj), {}

    def test_provider_notes_are_optional_bounded_and_grounded_in_the_same_target(self):
        targets = [{'id': 'a', 'jp': 'フォン'}, {'id': 'b', 'jp': '塩'}]
        rows = [{'id': 'a', 'vi': 'Nước dùng.', 'flags': []}, {'id': 'b', 'vi': 'Muối.', 'flags': []}]
        for invalid in (None, [], 'bad', {'terms': {}}, {'terms': [False, {'jp': 1, 'vi': 'Nước dùng'}]}):
            with self.subTest(invalid=invalid):
                extracted = []
                self.assertEqual(validate_response(json.dumps({'translations': rows, 'ledger_notes': invalid}),
                                                   targets, notes=extracted), rows)
                self.assertEqual(extracted, [])
        pairs = [{'jp': 'フォン', 'vi': 'Muối'}, {'jp': '塩', 'vi': 'Nước dùng'},
                 {'jp': 'フォン', 'vi': '<Nước dùng>'}, {'jp': 'フォン', 'vi': 'Nước dùng' * 30},
                 {'jp': 'フォン', 'vi': 'Nước dùng'}, {'jp': 'フォン', 'vi': 'Nước dùng'}]
        extracted = []
        validate_response(json.dumps({'translations': rows, 'ledger_notes': {'terms': pairs}}), targets, notes=extracted)
        self.assertEqual(extracted, [{'jp': 'フォン', 'vi': 'Nước dùng', 'source_id': 'a', 'provenance': 'unverified_draft'}])
        self.assertEqual(validate_response(json.dumps({'translations': rows}), targets), rows)

    def test_streaming_ledger_excludes_future_and_reaches_back_across_the_volume(self):
        self.index(100)
        self.index(200)
        run = service.prepare_stream(self.project, 200)['data']
        future = run['groups'][1]
        future_term = {'terms': [{'jp': 'フォン', 'vi': 'nước cốt'}]}
        with patch.object(service, 'call_provider', side_effect=lambda p, s, b: self.answer(b, 'Cô nước cốt.', future_term)):
            service.run_group(self.project, run['id'], future['id'])
        earlier = self.index(1)
        run = service.prepare_stream(self.project, 200)['data']
        appended = run['groups'][-1]
        past_term = {'terms': [{'jp': 'フォン', 'vi': 'nước dùng'}]}
        payloads = []
        def provider(profile, system, payload):
            payloads.append(payload)
            return self.answer(payload, notes=past_term)
        with patch.object(service, 'call_provider', side_effect=provider):
            done = service.run_group(self.project, run['id'], appended['id'])['data']
            service.run_group(self.project, run['id'], run['groups'][0]['id'])
        self.assertNotIn('causal_ledger', payloads[0])
        self.assertNotIn('dialogue_memory', payloads[0])
        self.assertEqual(payloads[1]['causal_ledger'], done['causal_ledger'])
        self.assertEqual(payloads[1]['causal_ledger']['terms'][0]['source_id'], earlier['id'])
        self.assertNotIn('nước cốt', json.dumps(payloads[1], ensure_ascii=False))

    def test_ledger_rejects_a_group_that_straddles_cutoff_and_obsolete_terminology(self):
        earlier = self.index(1)
        self.index(2)
        later = self.index(3)
        run = service.prepare_stream(self.project, 3)['data']
        group = run['groups'][0]
        term = {'terms': [{'jp': 'フォン', 'vi': 'nước dùng'}]}
        with patch.object(service, 'call_provider', side_effect=lambda p, s, b: self.answer(b, notes=term)):
            service.run_group(self.project, run['id'], group['id'])
        state = service.load(self.project)
        run = state['runs'][-1]
        previous, current, _ = run['groups']
        self.assertEqual(len(causal_ledger(state, run, current)), 1)
        previous['targets'].append(later)
        self.assertEqual(causal_ledger(state, run, current), [])
        previous['targets'].pop()
        previous['results'][0]['semantic_translation'] = 'Cô nước cốt.'
        self.assertEqual(causal_ledger(state, run, current), [])
        previous['results'][0]['semantic_translation'] = 'Cô nước dùng.'
        state['pages'][0]['segments'][0]['source_revision'] = earlier['source_revision'] + 'edited'
        self.assertEqual(causal_ledger(state, run, current), [])

    def test_reviewed_text_and_ocr_flags_control_what_can_enter_ledger(self):
        self.index(1)
        self.index(2)
        service.save_profile(self.project, {'group_size': 1, 'dialogue_review': True})
        run = service.prepare_stream(self.project, 2)['data']
        notes = {'terms': [{'jp': 'フォン', 'vi': 'nước dùng'}]}
        def provider(profile, system, payload):
            if 'draft_translations' in payload:
                return self.answer(payload, 'Cô nước cốt.')
            flags = ['ocr_suspect'] if payload['segments'][0]['page_id'] == '2' else []
            return self.answer(payload, notes=notes, flags=flags)
        with patch.object(service, 'call_provider', side_effect=provider):
            for group in run['groups']:
                result = service.run_group(self.project, run['id'], group['id'])['data']
                self.assertNotIn('causal_ledger', result)

    def test_legacy_compiled_prompt_is_retained_and_can_start_accruing_terms(self):
        self.index(1)
        service.prepare_stream(self.project, 1)
        state = service.load(self.project)
        run = state['runs'][-1]
        run['compiled_system'] = run['compiled_system'].replace(LEDGER_OUTPUT, '')
        run['compiled_system_revision'] = service.digest(run['compiled_system'])
        service.save(self.project, state)
        def provider(profile, system, payload):
            self.assertEqual(system, run['compiled_system'])
            self.assertEqual(payload['task']['ledger_notes'], LEDGER_OUTPUT)
            return self.answer(payload, notes={'terms': [{'jp': 'フォン', 'vi': 'nước dùng'}]})
        with patch.object(service, 'call_provider', side_effect=provider):
            group = service.run_group(self.project, run['id'], run['groups'][0]['id'])['data']
        self.assertEqual(group['causal_ledger']['terms'][0]['vi'], 'nước dùng')
        self.assertEqual(group['attempts'][-1]['prompt_revision'], run['compiled_system_revision'])

    def test_prepare_stream_updates_only_remaining_groups_and_retains_completed_prompt(self):
        self.index(1)
        self.index(2)
        old = service.prepare_stream(self.project, 1)['data']
        with patch.object(service, 'call_provider', side_effect=lambda p, s, b: self.answer(b)):
            completed = service.run_group(self.project, old['id'], old['groups'][0]['id'])['data']
        new = service.save_profile(self.project, {'glossary': 'フォン = nước dùng'})['data']
        effective = dispatch({'operation': 'translation_stream_profile', 'project': self.project})
        self.assertEqual(effective['model'], 'custom-model')
        self.assertEqual(effective['glossary'], 'フォン = nước dùng')
        self.assertEqual(service.load(self.project)['runs'][-1]['profile_revision'], old['profile_revision'])
        updated = service.prepare_stream(self.project, 2)['data']
        self.assertEqual(updated['id'], old['id'])
        self.assertEqual(updated['groups'][0], completed)
        self.assertEqual(updated['profile_revision'], new['revision'])
        self.assertEqual(updated['profile_history'][0]['compiled_system'], old['compiled_system'])
        self.assertEqual(updated['profile_history'][0]['completed_group_ids'], [completed['id']])
        self.assertIn('フォン = nước dùng', updated['compiled_system'])
        self.assertEqual(service.prepare_stream(self.project, 2)['data'], updated)

    def test_failed_group_can_resume_with_new_localization_and_keep_failed_attempt_history(self):
        self.index(1)
        run = service.prepare_stream(self.project, 1)['data']
        group = run['groups'][0]
        with patch.object(service, 'call_provider', side_effect=ValueError('Server error')):
            report = autopilot(self.project, run['id'], max_attempts=1)
        self.assertEqual(len(report['parked']), 1)
        revise = service.save_profile(self.project, {'localization_policy': 'Giữ lối xưng hô chị và em.'})['data']
        def provider(profile, system, payload):
            self.assertIn('Giữ lối xưng hô chị và em.', system)
            return self.answer(payload)
        with patch.object(service, 'call_provider', side_effect=provider):
            self.assertEqual(autopilot(self.project, run['id'], max_attempts=1)['completed'], 1)
        saved = service.load(self.project)['runs'][-1]
        self.assertEqual(saved['groups'][0]['id'], group['id'])
        self.assertEqual(saved['groups'][0]['attempts'][0]['profile_revision'], revise['revision'])
        self.assertEqual(saved['groups'][0]['prior_attempts'][0]['profile_revision'], run['profile_revision'])

    def test_direct_run_group_updates_profile_and_rejects_concurrent_profile_change(self):
        self.index(1)
        run = service.prepare_stream(self.project, 1)['data']
        group = run['groups'][0]
        revision = service.save_profile(self.project, {'glossary': 'Lần cập nhật thứ nhất'})['data']['revision']
        def edit_during_call(profile, system, payload):
            self.assertIn('Lần cập nhật thứ nhất', system)
            service.save_profile(self.project, {'glossary': 'Lần cập nhật thứ hai'})
            return self.answer(payload)
        with patch.object(service, 'call_provider', side_effect=edit_during_call):
            with self.assertRaisesRegex(ValueError, 'profile đã thay đổi trong khi dịch'):
                service.run_group(self.project, run['id'], group['id'])
        state = service.load(self.project)
        self.assertEqual(state['runs'][-1]['profile_revision'], revision)
        self.assertEqual(state['runs'][-1]['groups'][0]['results'], [])
        with patch.object(service, 'call_provider', side_effect=lambda p, s, b: self.answer(b)) as provider:
            service.run_group(self.project, run['id'], group['id'])
        self.assertIn('Lần cập nhật thứ hai', provider.call_args.args[1])

    def test_model_vision_and_other_changes_cannot_migrate_and_nonstream_remains_frozen(self):
        self.index(1)
        old = service.prepare_stream(self.project, 1)['data']
        original = service.load(self.project)['profiles'][-1]['values']
        for change in ({'model': 'different'}, {'vision_mode': 'page'}, {'style_prompt': 'different'}):
            with self.subTest(change=change):
                service.save_profile(self.project, {**original, **change, 'glossary': 'new'})
                with patch.object(service, 'call_provider') as provider:
                    with self.assertRaisesRegex(ValueError, 'Profile đã thay đổi'):
                        service.run_group(self.project, old['id'], old['groups'][0]['id'])
                    provider.assert_not_called()
                with self.assertRaisesRegex(ValueError, 'Profile đã thay đổi'):
                    service.prepare_stream(self.project, 1)
                self.assertEqual(service.load(self.project)['runs'][-1], old)
        regular = service.prepare(self.project)['data']
        service.save_profile(self.project, {'glossary': 'more'})
        with self.assertRaisesRegex(ValueError, 'Profile đã thay đổi'):
            service.run_group(self.project, regular['id'], regular['groups'][0]['id'])
