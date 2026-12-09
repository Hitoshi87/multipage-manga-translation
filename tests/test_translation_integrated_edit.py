import json
import unittest
from unittest.mock import patch

from manga_ai.translation import service
from manga_ai.translation.continuity import INTEGRATED_REVIEW, REVIEW_INSTRUCTION, review
from tests import test_translation_continuity as fixtures


class IntegratedEditTests(unittest.TestCase):
    def test_editor_receives_adjacent_pairs_in_the_existing_review_request(self):
        fixtures.ContinuityTests.setUp(self)
        state = service.load(self.project)
        source = [page['segments'][0] for page in state['pages']]
        for segment, text in zip(source, ('どうした？', '大丈夫。', 'そう？')):
            service.edit_source(self.project, segment['id'], text, verified=True)
        service.save_profile(self.project, {
            'group_size': 2, 'context_segments': 3, 'dialogue_review': True,
            'style_examples': 'Văn viết → Văn nói', 'max_input_chars': 32000,
        })
        run = service.prepare(self.project)['data']
        requests = []

        def provider(profile, prompt, payload):
            requests.append(payload)
            self.assertLessEqual(len(prompt) + len(json.dumps(payload, ensure_ascii=False)), 32000)
            if 'draft_translations' in payload:
                self.assertIn(INTEGRATED_REVIEW, prompt)
                self.assertNotIn(REVIEW_INSTRUCTION, prompt)
                self.assertNotIn('Do not shorten for lettering', prompt)
                self.assertIn('110%', prompt)
                self.assertIn('A → B', prompt)
                self.assertEqual(prompt.count('STYLE_EXAMPLES:'), 1)
            return fixtures.ContinuityTests.answer(payload)

        with patch.object(service, 'call_provider', side_effect=provider) as call:
            for group in run['groups']:
                data = service.run_group(self.project, run['id'], group['id'])['data']
                self.assertEqual(service.dialogue_review_status(data), 'completed')

        self.assertEqual(call.call_count, 4)
        expected = [{'question_id': source[0]['id'], 'reply_id': source[1]['id']}]
        for draft, edited in zip(requests[::2], requests[1::2]):
            self.assertNotIn('adjacent_question_replies', draft)
            self.assertEqual(edited['adjacent_question_replies'], expected)

    def test_pair_hints_use_only_three_prior_turns_and_never_bridge_a_gap(self):
        context = [{'id': str(i), 'jp': '本当？'} for i in range(5)]
        target = {'id': '6', 'jp': 'はい。'}
        rows = [{'id': '6', 'vi': 'Vâng.', 'flags': []}]
        positions = {str(i): i for i in range(7)}
        payload = {'context_only': context, 'segments': [target]}

        with patch.object(service, 'call_provider', return_value=fixtures.ContinuityTests.answer(payload)) as call:
            review({}, 'system', payload, rows, [target], call, integrated=True, positions=positions)
        self.assertEqual(call.call_args.args[2]['adjacent_question_replies'], [
            {'question_id': '2', 'reply_id': '3'},
            {'question_id': '3', 'reply_id': '4'},
        ])

    def test_pair_hints_yield_to_input_budget(self):
        turns = [{'id': 'q', 'jp': '本当？'}, {'id': 'a', 'jp': 'はい。'}]
        payload = {'segments': turns}
        rows = [{'id': turn['id'], 'vi': 'Vâng.', 'flags': []} for turn in turns]
        system = 'system'
        limit = len(system + '\n\n' + INTEGRATED_REVIEW) + len(json.dumps(
            {**payload, 'draft_translations': rows}, ensure_ascii=False))
        with patch.object(service, 'call_provider', return_value=fixtures.ContinuityTests.answer(payload)) as call:
            _, meta = review({'max_input_chars': limit}, system, payload, rows, turns, call,
                             integrated=True, positions={'q': 0, 'a': 1})
        self.assertEqual(meta['status'], 'completed')
        self.assertNotIn('adjacent_question_replies', call.call_args.args[2])
