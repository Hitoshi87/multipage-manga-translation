import json
import unittest
from copy import deepcopy
from unittest.mock import patch

from manga_ai.translation import service, grouping, continuity, dialogue
from tests import test_translation_continuity as fixtures


class WindowTests(unittest.TestCase):
    def setUp(self):
        self.turns = [dict(id=str(i), page_id=str(i//6), page_ordinal=i//6, region_id='B'+str(i),
                           jp='こんにちは', source_status='verified', panel_id='p', panel_status='predicted')
                      for i in range(8)]
        self.group = dict(context=self.turns[:6], targets=self.turns[6:7])
        self.current = {s['id']:s for s in self.turns}
        self.positions = {s['id']:i for i,s in enumerate(self.turns)}

    def select(self, approved=()):
        kept, audit = grouping.scene_window(self.group, self.current, self.positions, approved)
        return [s['id'] for s in kept], {r['id']:r['reason'] for r in audit}

    def test_question_and_continuation_cross_page_without_panel_id_collision(self):
        self.turns[2]['jp'] = '今日は？'
        self.turns[5]['jp'] = 'そうだけど……'
        self.group['context'].append(self.turns[7])
        kept, why = self.select()
        self.assertEqual(kept, ['2', '3', '4', '5'])
        self.assertEqual((why['2'], why['3'], why['5']), ('question', 'reply', 'continuation'))
        self.assertNotIn('7', why)
        self.assertEqual(why['0'], 'older')

    def test_time_cut_requires_verified_marker_and_respects_explicit_quote(self):
        self.turns[6].update(jp='翌朝', source_status='unreviewed')
        self.assertEqual(self.select(['0'])[0], ['0','3','4','5'])
        self.turns[6]['source_status']='verified'
        self.assertEqual(self.select(['0'])[0], [])
        self.group['unresolved_quote_links']=[dict(source_id='0', quote_id='6')]
        self.assertEqual(self.select()[0], ['0'])

    def test_page_gap_and_same_panel(self):
        self.turns[6].update(page_id='0', page_ordinal=0)
        self.assertEqual(self.select()[0], list('012345'))
        self.turns[6].update(page_id='4', page_ordinal=4)
        self.assertEqual(self.select()[0], [])

    def test_approved_pair_beats_older_draft_and_uncertain_drafts_stay_local(self):
        p = dict(id='0', jp='舟', vi='Thuyền', source_revision='r', segment_version='v',
                 status='needs_review', flags=['speaker_unclear'])
        decisions=[dict(id='0',rank=4)]
        self.assertEqual(dialogue.scene_translations([p],decisions),[])
        q = dialogue.scene_translations([dict(p,status='human_approved')],decisions)[0]
        self.assertNotIn('jp',q)
        self.assertEqual(q['source_revision'],'r')
        self.assertEqual(q['vi'],'Thuyền')

    def test_trim_review_by_rank_without_mutating_draft(self):
        target = self.turns[6]
        turns = [self.turns[0],self.turns[1],self.turns[5]]
        turns[1]['jp']='長'*800
        rows=[dict(id='6',vi='Chào.',flags=[])]
        payload=dict(segments=[target], context_only=turns)
        original=deepcopy(payload)
        plan=[dict(id=t['id'],rank=rank) for t,rank in zip(turns,[6,2,5])]
        seen=[]
        def send(profile, system, body):
            self.assertLessEqual(len(system)+len(json.dumps(body,ensure_ascii=False)),profile['max_input_chars'])
            seen.append(body)
            return json.dumps(dict(translations=rows)),{}
        _,meta=continuity.review(dict(max_input_chars=len(continuity.INTEGRATED_REVIEW)+750),'',payload,
                                 rows,[target],send,integrated=True,positions=self.positions,scene_plan=plan)
        self.assertEqual([t['id'] for t in seen[0]['context_only']], ['0','5'])
        self.assertTrue(meta['context_requests'][0]['scene_context']['turns'][1]['budget_cut'])
        self.assertEqual(original,payload)

    def test_forced_cut_warns_even_after_successful_review(self):
        target = self.turns[6]
        question = dict(self.turns[5], jp='長' * 900 + '？')
        rows = [dict(id='6', vi='Chào.', flags=[])]
        reply = json.dumps(dict(translations=rows))
        def send(profile, system, body):
            self.assertFalse(body.get('context_only'))
            return reply, {}
        revised, meta = continuity.review(
            dict(max_input_chars=len(continuity.INTEGRATED_REVIEW) + 750), '',
            dict(segments=[target], context_only=[question]), rows, [target], send,
            integrated=True, positions=self.positions, scene_plan=[dict(id='5', rank=5, reason='question')])
        self.assertEqual(meta['status'], 'completed')
        self.assertIn('dialogue_scene_omitted', revised[0]['_qa_warnings'])
        self.assertIn('needs_review', revised[0]['flags'])


class SceneServiceTests(unittest.TestCase):
    def setUp(self):
        fixtures.ContinuityTests.setUp(self)

    def test_profile_opt_in_roundtrip_and_stream(self):
        profile=service.load(self.project)['profiles'][-1]
        values=profile['values']
        with self.assertRaises(ValueError):
            service.save_profile(self.project,dict(values,scene_context=1))
        self.assertEqual(service.save_profile(self.project,dict(values,scene_context=False))['data']['revision'],
                         profile['revision'])
        self.assertNotIn('scene_context_version', service.prepare(self.project)['data'])
        service.save_profile(self.project,dict(values,scene_context=True,context_segments=6))
        run=service.prepare_stream(self.project,1)['data']
        self.assertEqual(run['scene_context_version'],1)
        self.assertNotIn('context_qa_version',run)
        with patch.object(service,'call_provider',side_effect=lambda p,s,b:fixtures.ContinuityTests.answer(b)):
            service.run_group(self.project,run['id'],run['groups'][0]['id'])
            run=service.prepare_stream(self.project,2)['data']
            gid=run['groups'][-1]['id']
            preview=service.preview_group(self.project,run['id'],gid)
            self.assertNotIn('scene_context',preview['payload'])
            self.assertNotIn('dialogue_memory',preview['payload'])
            self.assertNotIn('jp',preview['payload']['prior_translations'][0])
            self.assertEqual(preview['scene_context']['aligned'],1)
            service.run_group(self.project,run['id'],gid)
        receipt=service.preview_group(self.project,run['id'],gid)['api_context']
        for step in [receipt['draft'],receipt['review_requests'][0]]:
            self.assertEqual(step['scene_context'],preview['scene_context'])

    def test_edited_prior_translation_invalidates_result(self):
        service.save_profile(self.project,dict(scene_context=True,group_size=1))
        run=service.prepare(self.project)['data']
        with patch.object(service,'call_provider',side_effect=lambda p,s,b:fixtures.ContinuityTests.answer(b)):
            service.run_group(self.project,run['id'],run['groups'][0]['id'])
        def send(p,s,b):
            service.accept(self.project,run['id'],[dict(id=b['prior_translations'][0]['id'],text='Xin chào!')])
            return fixtures.ContinuityTests.answer(b)
        with patch.object(service,'call_provider',side_effect=send):
            with self.assertRaisesRegex(ValueError,'Ngữ cảnh bản dịch'):
                service.run_group(self.project,run['id'],run['groups'][1]['id'])
