import json
import io
import unittest
from copy import deepcopy
from unittest.mock import patch

from manga_ai.translation import providers
from manga_ai.translation.transport_ids import compact, restore


class TransportIdsTests(unittest.TestCase):
    def setUp(self):
        self.ids = ['seg_' + str(i) * 32 for i in range(1, 9)]
        first, sixth = self.ids[0], self.ids[5]
        self.payload = {
            'segments': [{'id': k, 'jp': first, 'speaker': {'id': first}} for k in self.ids],
            'output_ids': self.ids,
            'context_only': [{'id': 'previous'}],
            'task': {'target_ids': self.ids},
            'series_memory': {'facts': [{'id': first, 'target_ids': [first, sixth]}]},
            'story_rag': {'facts': [{'target_ids': [sixth], 'value': first}]},
            'quote_links': [{'source_id': first, 'quote_id': sixth}],
            'adjacent_question_replies': [{'question_id': 'previous', 'reply_id': first}],
            'draft_translations': [{'id': first, 'vi': sixth}],
            'meaning_checks': [{'id': sixth, 'check': first}],
        }

    def test_scoped_references_only(self):
        snapshot = deepcopy(self.payload)
        sent, ids = compact(self.payload)
        self.assertEqual(snapshot, self.payload)
        self.assertEqual(sent['task']['target_ids'], list(ids))
        self.assertEqual(sent['output_ids'], list(ids))
        self.assertEqual(sent['series_memory']['facts'], [{'id': self.ids[0], 'target_ids': ['T001', 'T006']}])
        self.assertEqual(sent['story_rag']['facts'], [{'target_ids': ['T006'], 'value': self.ids[0]}])
        self.assertEqual(sent['segments'][0], {'id': 'T001', 'jp': self.ids[0], 'speaker': {'id': self.ids[0]}})
        self.assertEqual(sent['quote_links'][0], {'source_id': 'T001', 'quote_id': 'T006'})
        self.assertEqual(sent['adjacent_question_replies'][0], {'question_id': 'previous', 'reply_id': 'T001'})
        self.assertEqual(sent['draft_translations'][0], {'id': 'T001', 'vi': self.ids[5]})
        self.assertEqual(sent['meaning_checks'][0], {'id': 'T006', 'check': self.ids[0]})

    def test_reject_duplicates_mixed_ids_and_reorder_complete_responses(self):
        _, ids = compact(self.payload)
        def response(keys):
            return json.dumps({'translations': [{'id': k, 'vi': f'text-{k}'} for k in keys]})
        rows = json.loads(restore(response(ids), ids))['translations']
        self.assertEqual([r['id'] for r in rows], self.ids)
        self.assertEqual(rows[0]['vi'], 'text-T001')
        reversed_rows = json.loads(restore(response(list(ids)[::-1]), ids))['translations']
        self.assertEqual([r['id'] for r in reversed_rows], self.ids)
        self.assertEqual([r['vi'] for r in reversed_rows], [f'text-T{i:03}' for i in range(1, 9)])
        for wrong in ('T002', 'T099', self.ids[5], self.ids[5][:12] + self.ids[1][12:]):
            keys = list(ids)
            keys[5] = wrong
            with self.assertRaises(ValueError):
                restore(response(keys), ids)
        for wrong in (list(ids)[1:], list(ids) + ['T009']):
            with self.assertRaises(ValueError):
                restore(response(wrong), ids)

    def test_invalid_source_and_context_collision(self):
        for change in ({'context_only': [{'id': 'T002'}]}, {'output_ids': self.ids[::-1]},
                       {'segments': self.payload['segments'] * 2}):
            with self.assertRaises(ValueError):
                compact({**self.payload, **change})

    def test_review_budget_can_drop_output_order_without_losing_short_ids(self):
        payload = dict(self.payload)
        payload.pop('output_ids')
        profile = dict(_compact_target_ids=True, key_env='TEST', model='test', max_tokens=128,
                       timeout=15, json_mode=True, thinking='default', retries=0, base_url='https://example.test')
        def send(req, timeout):
            sent = json.loads(json.loads(req.data)['messages'][-1]['content'])
            self.assertNotIn('output_ids', sent)
            self.assertEqual(sent['segments'][5]['id'], 'T006')
            raw = json.dumps({'translations': [{'id': t['id'], 'vi': 'Xin chào'} for t in sent['segments']]})
            res = io.BytesIO(json.dumps({'choices': [{'message': {'content': raw}, 'finish_reason': 'stop'}]}).encode())
            res.status = 200
            return res
        with patch.object(providers, 'find_key', return_value=('test', 'dummy')), patch.object(
                providers, 'urlopen', side_effect=send):
            raw, _ = providers.openai_compatible(profile, 'Test', payload)
        self.assertEqual([r['id'] for r in json.loads(raw)['translations']], self.ids)
