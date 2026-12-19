import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from manga_ai.io import write_json
from manga_ai.translation import providers, service
from manga_ai.translation.continuity import dialogue_memory, review


class ContinuityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        env_patch = patch.dict(os.environ, {
            'MMT_APP_DATA_DIR': str(self.root / '_appdata'),
            'MMT_SHARED_LIBRARY_DIR': '0',
        })
        env_patch.start()
        self.addCleanup(env_patch.stop)
        self.project = self.root / 'project.json'
        service.save_profile(self.project, {'group_size': 1, 'context_segments': 0, 'dialogue_review': True,
                                           'address_policy': 'A nói với B: A xưng tớ, gọi B là cậu.'})
        for number in range(1, 4):
            page = self.root / str(number)
            page.mkdir()
            (page / 'original.png').write_bytes(b'page' + bytes([number]))
            write_json(page / 'manifest.json', {'schema': 1, 'width': 10, 'height': 10, 'regions': [
                {'id': 'B001', 'box': [1, 1, 8, 8], 'safe': [1, 1, 8, 8], 'fill': [255, 255, 255],
                 'auto_clean': False, 'source': 'こんにちは'}]})
            service.index_page(self.project, page / 'manifest.json', 'page' + str(number), number)

    @staticmethod
    def answer(payload, text='Tớ chào cậu.', flags=()):
        return json.dumps({'translations': [{'id': row['id'], 'vi': text, 'flags': list(flags)}
                                             for row in payload['segments']]}), {}

    def test_second_pass_preserves_original_flags_and_accounts_for_both_calls(self):
        run = service.prepare(self.project)['data']
        def provider(profile, system, payload):
            self.assertIn('A nói với B', system)
            if 'draft_translations' in payload:
                self.assertEqual(profile['retries'], 1)
                self.assertEqual(profile['timeout'], 120)
                raw, _ = self.answer(payload, 'Tôi chào cậu.')
                return raw, {'usage': {'prompt_tokens': 20, 'completion_tokens': 4, 'total_tokens': 24}}
            raw, _ = self.answer(payload, flags=['ambiguous_reference'])
            return raw, {'usage': {'prompt_tokens': 10, 'completion_tokens': 5, 'total_tokens': 15}}
        with patch.object(service, 'call_provider', side_effect=provider) as call:
            data = service.run_group(self.project, run['id'], run['groups'][0]['id'])['data']
        row = data['results'][0]
        self.assertEqual(call.call_count, 2)
        self.assertEqual(row['semantic_translation'], 'Tôi chào cậu.')
        self.assertEqual(row['dialogue_original_translation'], 'Tớ chào cậu.')
        self.assertIn('ambiguous_reference', row['flags'])
        self.assertIn('address_terms_changed', row['qa_warnings'])
        self.assertIn('needs_review', row['flags'])
        self.assertEqual(data['attempts'][-1]['usage'], {'prompt_tokens': 30, 'completion_tokens': 9, 'total_tokens': 39})

    def test_timeout_retries_once_without_images_or_ledger_and_with_half_the_memory(self):
        target = {'id': 'a', 'jp': 'こんにちは'}
        draft = [{'id': 'a', 'vi': 'Chào.', 'flags': []}]
        image = {'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,YQ=='}}
        profile = {**service.load(self.project)['profiles'][-1]['values'], '_vision_images': [image]}
        payload = {'segments': [target], 'image_context': [{'id': 'a'}], 'causal_ledger': {'terms': ['x']},
                   'dialogue_memory': [{'id': str(i)} for i in range(4)]}
        calls = []

        def respond(request, timeout):
            content = json.loads(request.data)['messages'][-1]['content']
            calls.append(content)
            if len(calls) == 1:
                self.assertEqual(timeout, 120)
                raise TimeoutError('mock timeout')
            raw, _ = self.answer(payload, 'Xin chào.')
            return io.BytesIO(json.dumps({'choices': [{'finish_reason': 'stop', 'message': {'content': raw}}],
                                          'usage': {'prompt_tokens': 12, 'completion_tokens': 4}}).encode())

        with patch.object(providers, 'find_key', return_value=('mock-key', 'test')), \
                patch.object(providers, 'urlopen', side_effect=respond):
            rows, meta = review(profile, 'system', payload, draft, [target], service.call_provider)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][1], image)
        self.assertIn('image_context', json.loads(calls[0][0]['text']))
        fallback = json.loads(calls[1])
        self.assertNotIn('image_context', fallback)
        self.assertNotIn('causal_ledger', fallback)
        self.assertEqual(fallback['dialogue_memory'], [{'id': '2'}, {'id': '3'}])
        self.assertEqual(fallback['draft_translations'], draft)
        self.assertEqual(rows[0]['vi'], 'Xin chào.')
        self.assertEqual(meta['status'], 'completed')
        self.assertIn('hết thời gian', meta['retry_error'])
        self.assertFalse(meta['usage_complete'])

    def test_invalid_json_then_timeout_keeps_draft_and_records_both_errors(self):
        target = {'id': 'a', 'jp': 'こんにちは'}
        rows = [{'id': 'a', 'vi': 'Chào.', 'flags': []}]
        usage = {'prompt_tokens': 10, 'completion_tokens': 2}
        payload = {'segments': [target]}
        with patch.object(service, 'call_provider', side_effect=[('{', {'usage': usage}), TimeoutError('timed out')]) as call:
            revised, meta = review({}, 'system', payload, rows, [target], call)
        self.assertEqual(call.call_count, 2)
        self.assertEqual(meta['status'], 'failed')
        self.assertEqual(meta['retry_error'], 'Invalid translation JSON')
        self.assertEqual(meta['error'], 'timed out')
        self.assertEqual(meta['usage'], usage)
        self.assertEqual(revised[0]['vi'], 'Chào.')
        self.assertIn('dialogue_review_failed', revised[0]['_qa_warnings'])

    def test_failed_review_keeps_the_draft_and_resume_does_not_pay_again(self):
        run = service.prepare(self.project)['data']
        def provider(profile, system, payload):
            if 'draft_translations' in payload:
                raise ValueError('API unavailable')
            return self.answer(payload)
        with patch.object(service, 'call_provider', side_effect=provider) as call:
            data = service.run_group(self.project, run['id'], run['groups'][0]['id'])['data']
            service.run_group(self.project, run['id'], run['groups'][0]['id'])
        self.assertEqual(call.call_count, 2)
        self.assertEqual(data['results'][0]['semantic_translation'], 'Tớ chào cậu.')
        self.assertIn('dialogue_review_failed', data['results'][0]['qa_warnings'])
        self.assertEqual(data['attempts'][-1]['dialogue_review']['status'], 'failed')

    def test_invalid_second_pass_ids_cannot_replace_valid_draft(self):
        run = service.prepare(self.project)['data']
        def provider(profile, system, payload):
            if 'draft_translations' in payload:
                return '{"translations":[{"id":"wrong","vi":"Em","flags":[]}]}', {}
            return self.answer(payload)
        with patch.object(service, 'call_provider', side_effect=provider):
            result = service.run_group(self.project, run['id'], run['groups'][0]['id'])['data']['results'][0]
        self.assertEqual(result['semantic_translation'], 'Tớ chào cậu.')
        self.assertIn('dialogue_review_failed', result['qa_warnings'])

    def test_memory_uses_past_only_even_when_groups_finish_out_of_order(self):
        service.save_profile(self.project, {'group_size': 1, 'context_segments': 0, 'dialogue_review': False})
        run = service.prepare(self.project)['data']
        payloads = []
        def provider(profile, system, payload):
            payloads.append(payload)
            self.assertLessEqual(len(system) + len(json.dumps(payload, ensure_ascii=False)), profile['max_input_chars'])
            return self.answer(payload)
        with patch.object(service, 'call_provider', side_effect=provider):
            for index in (2, 0, 1):
                service.run_group(self.project, run['id'], run['groups'][index]['id'])
        self.assertNotIn('dialogue_memory', payloads[0])
        self.assertNotIn('dialogue_memory', payloads[1])
        self.assertEqual([row['id'] for row in payloads[2]['dialogue_memory']], [run['groups'][0]['targets'][0]['id']])
        self.assertEqual(payloads[2]['dialogue_memory'][0]['speaker']['status'], 'unknown')

    def test_stale_or_uncertain_draft_is_not_promoted_to_dialogue_memory(self):
        service.save_profile(self.project, {'group_size': 1, 'context_segments': 0, 'dialogue_review': False})
        run = service.prepare(self.project)['data']
        with patch.object(service, 'call_provider', side_effect=lambda p, s, b: self.answer(b, flags=['speaker_unclear'])):
            service.run_group(self.project, run['id'], run['groups'][0]['id'])
        seen = []
        def provider(profile, system, payload):
            seen.append(payload)
            return self.answer(payload)
        with patch.object(service, 'call_provider', side_effect=provider):
            service.run_group(self.project, run['id'], run['groups'][1]['id'])
        self.assertNotIn('dialogue_memory', seen[0])
        service.edit_source(self.project, run['groups'][1]['targets'][0]['id'], 'さようなら')
        with patch.object(service, 'call_provider', side_effect=provider):
            service.run_group(self.project, run['id'], run['groups'][2]['id'])
        self.assertNotIn('dialogue_memory', seen[1])

    def test_human_correction_becomes_context_without_inventing_a_speaker(self):
        service.save_profile(self.project, {'group_size': 1, 'context_segments': 0, 'dialogue_review': False})
        run = service.prepare(self.project)['data']
        with patch.object(service, 'call_provider', side_effect=lambda p, s, b: self.answer(b, flags=['speaker_unclear'])):
            service.run_group(self.project, run['id'], run['groups'][0]['id'])
        sid = run['groups'][0]['targets'][0]['id']
        service.accept(self.project, run['id'], [{'id': sid, 'text': 'Mình chào cậu.'}])
        seen = []
        def provider(profile, system, payload):
            seen.append(payload)
            return self.answer(payload)
        with patch.object(service, 'call_provider', side_effect=provider):
            service.run_group(self.project, run['id'], run['groups'][1]['id'])
        memory = seen[0]['dialogue_memory'][0]
        self.assertEqual(memory['vi'], 'Mình chào cậu.')
        self.assertEqual(memory['status'], 'human_approved')
        self.assertEqual(memory['provenance'], 'human_approved')
        self.assertEqual(memory['addressee']['status'], 'unknown')

    def test_memory_edit_during_request_invalidates_the_result(self):
        service.save_profile(self.project, {'group_size': 1, 'context_segments': 0, 'dialogue_review': False})
        run = service.prepare(self.project)['data']
        with patch.object(service, 'call_provider', side_effect=lambda p, s, b: self.answer(b)):
            service.run_group(self.project, run['id'], run['groups'][0]['id'])
        def provider(profile, system, payload):
            service.accept(self.project, run['id'], [{'id': run['groups'][0]['targets'][0]['id'], 'text': 'Chào nhé.'}])
            return self.answer(payload)
        with patch.object(service, 'call_provider', side_effect=provider):
            with self.assertRaisesRegex(ValueError, 'Ngữ cảnh bản dịch đã thay đổi'):
                service.run_group(self.project, run['id'], run['groups'][1]['id'])
        self.assertEqual(service.load(self.project)['runs'][-1]['groups'][1]['results'], [])

    def test_legacy_run_does_not_gain_a_paid_review_pass(self):
        run = service.prepare(self.project)['data']
        state = service.load(self.project)
        state['runs'][-1]['translation_quality_version'] = 2
        service.save(self.project, state)
        with patch.object(service, 'call_provider', side_effect=lambda p, s, b: self.answer(b)) as call:
            service.run_group(self.project, run['id'], run['groups'][0]['id'])
        self.assertEqual(call.call_count, 1)

    def test_input_limit_skips_review_without_sending_oversized_payload(self):
        rows = [{'id': 'a', 'vi': 'Tớ chào cậu.', 'flags': []}]
        def unexpected(*args):
            self.fail('Oversized review must not call API')
        result, meta = review({'max_input_chars': 10}, 'system', {'segments': []}, rows, [], unexpected)
        self.assertEqual(meta['status'], 'skipped_input_limit')
        self.assertIn('dialogue_review_skipped', result[0]['_qa_warnings'])

    def test_context_qa_contrasts_and_quotes(self):
        from manga_ai.translation.qa import context_warnings
        cases = [
            ('見た事はなかったが…', 'Tôi đã tận mắt thấy.', 'Tôi chưa từng thấy.', 'meaning_negation'),
            ('僕が君を助けた。', 'Cậu đã cứu tôi.', 'Cậu được tôi cứu.', 'meaning_agent'),
            ('３日後', '3 ngày trước.', '3 ngày nữa.', 'meaning_time'),
            ('明日の大会', 'Hội thi hôm qua', 'Hội thi ngày mai', 'meaning_time'),
            ('蓮君', 'Chào Rin.', 'Chào Ren.', 'meaning_name'),
        ]
        fact = {'kind':'alias', 'target_ids':['t'], 'object':'蓮', 'value':'Ren'}
        for jp, bad, good, expected in cases:
            target = {'id':'t', 'jp':jp}
            with self.subTest(jp=jp):
                self.assertEqual(context_warnings(target, bad, [fact]), [expected])
                self.assertFalse(context_warnings(target, good, [fact]))
                self.assertFalse(context_warnings({'id':'t','jp':'「'+jp+'」'}, bad, [fact]))
        self.assertFalse(context_warnings({'id':'b', 'jp':'蓮君'}, 'Chào Rin.', [fact]))

    def test_v2_turn_cues_distinguish_echo_and_listener_from_agent(self):
        from manga_ai.translation.continuity import turn_checks
        from manga_ai.translation.qa import context_warnings, source_checks
        previous = {'id':'q', 'jp':'ねえお兄さん、向こうでは何をしているの？', 'source_status':'verified'}
        echo = {'id':'a', 'jp':'お、お兄さん！？', 'source_status':'verified'}
        payload = {'segments':[echo], 'context_only':[previous]}
        self.assertEqual(turn_checks(payload, {'q':0,'a':1})['a'], ['meaning_echo'])
        self.assertFalse(turn_checks(payload, {'q':0,'a':2})['a'])
        self.assertFalse(source_checks(echo,'どうした？'))
        self.assertFalse(source_checks({**echo,'source_status':'unreviewed'}, previous['jp']))
        self.assertFalse(source_checks({**echo,'jp':'「お兄さん！？」'}, previous['jp']))
        self.assertFalse(source_checks({**previous,'jp':'君は何をしてる？'}))
        self.assertFalse(source_checks({**previous,'jp':'君は向こうでは何をしているの？'}))
        self.assertFalse(source_checks({**previous,'jp':'あそこで何をやってるの？'}))
        facts = [{'kind':'character','value':'Ren','target_ids':['a'],'object':'蓮'}]
        for target, checks, bad, good in [
            (previous,['meaning_distal'],'Anh đang làm gì vậy?', 'Anh ơi, đằng kia họ đang làm gì?'),
            (echo,['meaning_echo'],'Ren!?', 'A... anh ơi!?'),
            ({**echo,'jp':'銀行の山田さんという方からです。'},['meaning_affiliation'],
             'Giám đốc Yamada gọi.', 'Có người tên Yamada ở ngân hàng gọi.'),
            ({**echo,'jp':'体育祭のことだよ。'},['meaning_event'],'Là giờ thể dục.', 'Là hội thao.')]:
            self.assertEqual(source_checks(target,previous['jp']),checks)
            self.assertEqual(context_warnings(target,bad,facts,checks=checks),checks)
            self.assertFalse(context_warnings(target,good,facts,checks=checks))
        self.assertEqual(context_warnings(previous,'Cậu kia đang làm gì?',[],checks=source_checks(previous)),
                         ['meaning_distal'])
        call = dict(id='call',jp='アラ林田さん…田中君…',source_status='verified')
        self.assertEqual(context_warnings(call,'Ara, Hayashida, Tanaka!',[],checks=source_checks(call)),
                         ['meaning_full_name'])

    def test_v3_name_question_and_beneficiary(self):
        from manga_ai.translation.qa import context_warnings
        fact = dict(kind='alias', target_ids=['x'], object='蓮', value='Ren')
        target = dict(id='x', jp='蓮さんですか？', source_status='verified')
        self.assertEqual(context_warnings(target, 'Rin ư?', [fact], enhanced=True), ['meaning_name'])
        self.assertFalse(context_warnings(target, 'Ren ư?', [fact], enhanced=True))
        self.assertFalse(context_warnings(target, 'Rin ư?', [fact]))
        target['jp'] = '私は君に教えてもらった。'
        self.assertEqual(context_warnings(target, 'Tôi đã dạy cậu.', [], enhanced=True), ['meaning_agent'])
        self.assertFalse(context_warnings(target, 'Cậu đã dạy tôi.', [], enhanced=True))

    def test_duplicate_ocr_requires_same_page_substantial_text_and_overlap(self):
        from manga_ai.translation.qa import duplicate_regions
        a = dict(id='a', page_id='p', jp='もう一度だけ。', box=[10,20,60,70])
        b = dict(a, id='b', box=[12,22,60,70], jp='もう一度だけ！')
        self.assertEqual(duplicate_regions([a,b]), {'a','b'})
        for change in (dict(page_id='q'), dict(box=[90,22,60,70]), dict(jp='まだ一度だけ')):
            self.assertFalse(duplicate_regions([a, {**b, **change}]))
        self.assertFalse(duplicate_regions([dict(a,jp='……'),dict(b,jp='……')]))

    def test_grounded_checks_stay_scoped_and_skip_unknown_source(self):
        from manga_ai.translation.qa import grounded_warnings
        role = dict(kind='role', subject='dr', object='先生', value='bác sĩ', target_ids=['a'])
        turn = dict(id='a', source_status='verified', jp='先生はまだですか？')
        payload = dict(segments=[turn], series_memory=dict(facts=[role]))
        self.assertEqual(grounded_warnings(turn, 'Thầy chưa đến à?', payload, {}), ['meaning_title'])
        for alt in [dict(id='b'), dict(source_status='unreviewed'), dict(jp='「先生」')]:
            self.assertFalse(grounded_warnings({**turn, **alt}, 'Thầy chưa đến à?', payload, {}))
        self.assertFalse(grounded_warnings(turn, 'Bác sĩ chưa đến à?', payload, {}))
        turn.update(jp='あなたが作ったの？', addressee=dict(status='confirmed', id='visitor'))
        self.assertEqual(grounded_warnings(turn, 'Cô làm ư?', payload, {}), ['meaning_listener'])
        self.assertFalse(grounded_warnings(turn, 'Tự tay làm ư?', payload, {}))
        turn['addressee']['id'] = 'dr'
        self.assertFalse(grounded_warnings(turn, 'Cô làm ư?', payload, {}))

    def test_grounded_checks_lexical_contrasts_and_negative_controls(self):
        from manga_ai.translation.qa import grounded_warnings
        for jp, bad, good, code in [
                ('大物になれるよ。','Sẽ thành người lớn.', 'Sẽ làm nên chuyện.', 'stature'),
                ('赤唐辛子も。','Cả ớt khô.', 'Cả ớt đỏ.', 'ingredient'),
                ('体がごつごつしている。','Da thô ráp.', 'Dáng xương xẩu.', 'build')]:
            turn = dict(id='a', source_status='verified', jp=jp)
            self.assertEqual(grounded_warnings(turn, bad, {}, {}), ['meaning_' + code])
            self.assertFalse(grounded_warnings(turn, good, {}, {}))
        for jp, vi in [('大人になる。','Thành người lớn.'), ('乾燥赤唐辛子','Ớt khô'), ('肌がゴツゴツ','Da thô ráp')]:
            self.assertFalse(grounded_warnings(dict(id='t',source_status='verified',jp=jp), vi, {}, {}))

    def test_grounded_topic_only_from_recent_verified_prior_turns(self):
        from manga_ai.translation.qa import grounded_warnings
        a,b,t = [dict(id=i, jp=jp, source_status='verified') for i,jp in
                 [('a','トマトです'),('b','トマトは甘い'),('c','野菜として人気だね')]]
        payload = dict(context_only=[a],segments=[b,t])
        vi = 'Các loại rau củ đang được ưa chuộng.'
        self.assertEqual(grounded_warnings(t,vi,payload,dict(a=0,b=1,c=2)),['meaning_topic'])
        for positions in [None,dict(a=0,b=1,c=8),dict(a=0,b=3,c=2)]:
            self.assertFalse(grounded_warnings(t,vi,payload,positions))
        a['source_status'] = 'unreviewed'
        self.assertFalse(grounded_warnings(t,vi,payload,dict(a=0,b=1,c=2)))

    def test_dialect_and_results_checks_do_not_fire_on_faithful_translations(self):
        from manga_ai.translation.qa import turn_warnings
        for jp,bad,good,code in [
                ('いらっしゃーい！','Chị ơi!', 'Chào mừng quý khách!', 'greeting'),
                ('ほとんど飲んでねえぞ','Chưa tới giờ uống.', 'Hầu như chưa uống gì.', 'extent'),
                ('県の準優勝だ','Đã vào chung kết.', 'Giành á quân.', 'result'),
                ('二度も同じコーヒーを頼む','Gọi hai phần cà phê.', 'Gọi cùng món hai lần.', 'repetition'),
                ('豚肉を焼く','Nướng thịt bò.', 'Nướng thịt lợn.', 'species'),
                ('違うんじゃないか？','Sai rồi đấy.', 'Có nhầm không?', 'question')]:
            turn = dict(id='test', source_status='verified', jp=jp)
            self.assertEqual(turn_warnings(turn,bad,{},None),['meaning_'+code])
            self.assertFalse(turn_warnings(turn,good,{},None))
            self.assertFalse(turn_warnings(dict(turn, source_status='unreviewed'),bad,{},None))

    def test_review_needs_adjacent_turn_and_matching_speaker_for_reflexive(self):
        from manga_ai.translation.qa import turn_warnings
        previous = dict(id='p', source_status='verified', jp='もう言うな！', speaker=dict(status='confirmed',id='m'))
        target = dict(previous, id='t', jp='自分で決めるよ')
        payload = dict(segments=[previous,target])
        positions = {'p':1, 't':2}
        wrong = 'Cậu tự quyết đi.'
        self.assertEqual(turn_warnings(target,wrong,payload,positions), ['meaning_reflexive'])
        self.assertFalse(turn_warnings(target,wrong,payload,dict(p=0,t=2)))
        self.assertFalse(turn_warnings(dict(target,speaker=dict(status='confirmed',id='other')),wrong,payload,positions))
        self.assertFalse(turn_warnings(target,'Tôi tự quyết.',payload,positions))
        previous['jp']='まだですか？'
        target['jp']='いえ、どうぞ。'
        self.assertEqual(turn_warnings(target,'Vâng, mời vào.',payload,positions), ['meaning_reply'])
        self.assertFalse(turn_warnings(target,'Không, mời vào.',payload,positions))

    def test_strict_review_stops_instead_of_trimming_facts_or_skipping(self):
        from manga_ai.translation.continuity import INTEGRATED_REVIEW
        target = dict(id='t', jp='お帰り')
        draft = [dict(id='t',vi='Mừng cậu về.',flags=[])]
        fact = dict(id='f', value='x'*200, kind='role', target_ids=['t'])
        payload = dict(segments=[target], series_memory={'facts':[fact]},
                       story_rag={'facts':[dict(fact, id='s', kind='event')]})
        limit = len(INTEGRATED_REVIEW)+1+len(json.dumps(dict(payload, draft_translations=draft),ensure_ascii=False))
        profile = dict(series_memory=dict(context_qa=True, require_context=True), max_input_chars=limit)
        with self.assertRaisesRegex(ValueError, 'Review'):
            review(profile, '', payload, draft, [target], lambda *_: self.fail('unexpected request'),
                   integrated=True, context_qa_version=3)

    def test_review_v2_preserves_ocr_and_draft_but_keeps_hashes_local(self):
        visual = dict(main_text='山本君…佐々木さん',uncertain=True,furigana=[],image_digest='img',
                      based_on_revision='revision',profile_revision='profile')
        target = dict(id='t',jp=visual['main_text'],source_status='verified',independent_visual_transcription=visual)
        payload = dict(segments=[target],context_only=[])
        for version, enabled in ((1,True),(2,False),(2,True)):
            expected = enabled and version==2
            profile = {'series_memory':{'context_qa':enabled}}
            draft = [dict(id='t',vi='Yama... Sasaki...',flags=[])]
            def provider(p,system,data):
                self.assertEqual(bool(data.get('meaning_checks')),expected)
                self.assertEqual('Rà riêng' in system,expected)
                self.assertNotIn(visual['main_text'],system)
                sent = data['segments'][0]['independent_visual_transcription']
                self.assertEqual('image_digest' not in sent,expected)
                self.assertEqual(sent['main_text'],visual['main_text'])
                self.assertTrue(sent['uncertain'])
                return self.answer(data,'Yamamoto... Sasaki...')
            _, meta=review(profile,'',payload,draft,[target],provider,integrated=True,context_qa_version=version)
            self.assertEqual(meta['status'],'completed')
            self.assertEqual(payload['segments'][0]['independent_visual_transcription']['image_digest'],'img')

    def test_focus_can_drop_before_required_checks_without_skipping_review(self):
        from manga_ai.translation.continuity import INTEGRATED_REVIEW
        from manga_ai.translation.qa import SEMANTIC_REVIEW_CHECKS
        target = dict(id='t', jp='銀行の山田さんという方です', source_status='verified')
        draft = [dict(id='t',vi='Giám đốc Yamada.',flags=[])]
        payload = dict(segments=[target])
        checks = [{'id':'t', 'check':SEMANTIC_REVIEW_CHECKS['meaning_affiliation']}]
        expected = dict(payload, draft_translations=draft, meaning_checks=checks)
        limit = len(INTEGRATED_REVIEW)+2+len(json.dumps(expected,ensure_ascii=False))
        def send(profile, system, request):
            self.assertNotIn('Rà riêng',system)
            self.assertEqual(request,expected)
            return self.answer(request,'Người tên Yamada ở ngân hàng.')
        _,meta=review({'series_memory':{'context_qa':True},'max_input_chars':limit},'',payload,draft,
                      [target],send,integrated=True,context_qa_version=2)
        self.assertEqual(meta['status'],'completed')
        self.assertEqual(meta['context_requests'][0]['omitted'][0]['item'],'review_focus')

    def test_meaning_check_reserved_before_context_and_reported_if_impossible(self):
        from manga_ai.translation.continuity import INTEGRATED_REVIEW
        target = {'id':'t', 'jp':'３日後'}
        draft = {'id':'t', 'vi':'3 ngày trước.', 'flags':[]}
        payload = {'segments':[target], 'context_only':[{'id':'old', 'jp':'あ'*500}]}
        def size(data):
            return len(INTEGRATED_REVIEW) + 2 + len(json.dumps({**data, 'draft_translations':[draft]}, ensure_ascii=False))
        for limit, kept in [(size(payload), True), (size({'segments':[target], 'context_only':[]}), False)]:
            profile = {'max_input_chars':limit, 'series_memory':{'context_qa':True}}
            calls = []
            def provider(p, system, data):
                calls.append(data)
                self.assertLessEqual(len(system)+len(json.dumps(data, ensure_ascii=False)),limit)
                if len(calls) == 1:
                    raise TimeoutError('test')
                return self.answer(data, '3 ngày sau.')
            rows, meta = review(profile, '', payload, [{**draft,'flags':[]}], [target], provider, integrated=True)
            self.assertEqual(meta['status'], 'completed')
            self.assertEqual(len(calls), 2)
            for sent, receipt in zip(calls, meta['context_requests']):
                self.assertEqual(sent.get('meaning_checks', []), receipt['meaning_checks'])
                self.assertEqual(bool(receipt['meaning_checks']), kept)
                self.assertIn('context_trimmed', [x['reason'] for x in receipt['omitted']])
            self.assertEqual('needs_review' in rows[0]['flags'], not kept)
            self.assertEqual(len(payload['context_only']), 1)

    def test_meaning_review_flags_added_adoption_and_records_actual_context(self):
        from manga_ai.translation.continuity import INTEGRATED_REVIEW
        from manga_ai.translation.qa import adds_adoption

        target = {'id': 'a', 'jp': 'その子を引き取って財産を譲るつもりだ'}
        draft = [{'id': 'a', 'vi': 'Tôi định nhận đứa bé làm con và để lại tài sản.', 'flags': []}]
        fact = {'id': 'f', 'kind': 'scene', 'value': 'Bối cảnh trước đó.' * 60, 'target_ids': ['a']}
        payload = {'segments': [target], 'story_rag': {'facts': [fact]}}
        self.assertTrue(adds_adoption(target['jp'], draft[0]['vi']))
        self.assertFalse(adds_adoption('養子としてその子を引き取る', draft[0]['vi']))

        full_limit = len(INTEGRATED_REVIEW) + 650
        with patch.object(service, 'call_provider', side_effect=lambda _p, _s, b:
                          self.answer(b, 'Tôi định đón đứa bé về và để lại tài sản.')) as send:
            rows, meta = review({'max_input_chars': full_limit}, 'system', payload, draft, [target],
                                send, integrated=True)
        sent = send.call_args.args[2]
        self.assertEqual(sent['meaning_checks'][0]['id'], 'a')
        self.assertNotIn('story_rag', sent)
        self.assertEqual(meta['context_requests'][0]['facts']['story_rag'], [])
        self.assertEqual(meta['context_requests'][0]['omitted_from_draft'], {'story_rag': ['f']})
        self.assertFalse(adds_adoption(target['jp'], rows[0]['vi']))

    def test_review_distinguishes_temporary_care_from_adoption(self):
        from manga_ai.translation.qa import qa_warnings

        source = '引き取ってくれる親族が決まるまでという事で預かったのだけれど'
        target = {'id': 'care', 'jp': source}
        draft = [{'id': 'care', 'vi': 'Chúng tôi nhận nuôi cháu cho đến khi tìm được người thân nhận nuôi...', 'flags': []}]
        corrected = 'Chúng tôi trông nom cháu tạm thời, cho đến khi có người thân đón cháu về. Nhưng...'
        self.assertIn('meaning_temporary_care', qa_warnings(source, draft[0]['vi']))
        self.assertNotIn('meaning_temporary_care', qa_warnings(source, corrected))
        self.assertNotIn('meaning_temporary_care', qa_warnings('養子に引き取るまで預かる', draft[0]['vi']))
        draft[0]['_qa_warnings'] = ['meaning_temporary_care']
        with patch.object(service, 'call_provider', side_effect=lambda _p, _s, payload:
                          self.answer(payload, corrected)) as send:
            rows, meta = review({}, 'system', {'segments': [target]}, draft, [target], send, integrated=True)
        checks = send.call_args.args[2]['meaning_checks']
        self.assertIn('temporarily looking after', checks[0]['check'])
        self.assertEqual(meta['changed_ids'], ['care'])
        self.assertEqual(rows[0]['vi'], corrected)
        service._apply_text_qa(rows, {'targets': [target]}, {}, {'care': target}, {'care': 0}, {})
        self.assertNotIn('meaning_temporary_care', rows[0].get('_qa_warnings', []))

    def test_over_budget_review_trims_old_sources_and_keeps_confirmed_name(self):
        from manga_ai.translation.continuity import INTEGRATED_REVIEW

        target = {'id': 'a', 'jp': '味沢さん'}
        draft = [{'id': 'a', 'vi': 'Chào ông Ajisawa.', 'flags': []}]
        name = {'id': 'name-fact', 'kind': 'alias', 'value': 'Ajisawa', 'target_ids': ['a']}
        payload = {'segments': [target], 'series_memory': {'facts': [name]},
                   'context_only': [{'id': 'old', 'jp': '昔' * 1000}, {'id': 'latest', 'jp': '先ほど'}]}
        with patch.object(service, 'call_provider', side_effect=lambda _p, _s, body:
                          self.answer(body, draft[0]['vi'])) as send:
            _, meta = review({'max_input_chars': len(INTEGRATED_REVIEW) + 700}, 'system',
                             payload, draft, [target], send, integrated=True)
        self.assertEqual(meta['status'], 'completed')
        self.assertEqual([row['id'] for row in send.call_args.args[2]['context_only']], ['latest'])
        self.assertEqual(meta['context_requests'][0]['facts']['series_memory'], [name])

    def test_cancel_between_passes_does_not_save_a_partial_group(self):
        run = service.prepare(self.project)['data']
        cancel = self.root / 'cancel'
        def provider(profile, system, payload):
            cancel.touch()
            return self.answer(payload)
        with patch.object(service, 'call_provider', side_effect=provider) as call:
            with self.assertRaisesRegex(ValueError, 'Đã hủy'):
                service.run_group(self.project, run['id'], run['groups'][0]['id'], cancel=cancel)
        self.assertEqual(call.call_count, 1)
        self.assertEqual(service.load(self.project)['runs'][-1]['groups'][0]['results'], [])

    def test_legacy_profile_roundtrip_keeps_all_existing_revisions(self):
        state = service.load(self.project)
        values = state['profiles'][-1]['values']
        values.pop('address_policy')
        values.pop('dialogue_review')
        state['profiles'][-1]['revision'] = service.digest(values)
        service.save(self.project, state)
        saved = service.save_profile(self.project, values)['data']
        self.assertEqual(saved['revision'], state['profiles'][-1]['revision'])

    def test_memory_is_bounded_and_prefers_a_human_correction(self):
        sources = [{'id': str(i), 'page_id': 'p1', 'page_ordinal': 1, 'order': i, 'jp': 'こんにちは',
                    'source_status': 'verified', 'source_revision': 'r'} for i in range(20)]
        last = {'id': 'current', 'page_id': 'p2', 'page_ordinal': 2, 'jp': 'はい', 'source_revision': 'r'}
        groups = []
        for source in sources:
            snapshot = {**source, 'segment_version': service.segment_version(source)}
            groups.append({'id': 'g' + source['id'], 'status': 'completed', 'targets': [snapshot],
                           'results': [{**snapshot, 'semantic_translation': 'Chào.', 'flags': [],
                                        'status': 'human_approved' if source['id'] == '0' else 'validated'}]})
        current = {'id': 'current', 'targets': [last], 'status': 'pending'}
        groups.append(current)
        memory = dialogue_memory({'pages': [{'ordinal': 1, 'segments': sources}, {'ordinal': 2, 'segments': [last]}]},
                                 {'groups': groups}, current)
        self.assertEqual(len(memory), 18)
        self.assertEqual(memory[0]['id'], '0')
        self.assertEqual(memory[-1]['id'], '19')
        self.assertEqual([int(r['id']) for r in memory], sorted(int(r['id']) for r in memory))

    def test_memory_includes_review_drafts_up_to_five_pages_and_skips_bad_ocr_and_blank_text(self):
        sources = [{'id': str(i), 'page_id': str(i), 'page_ordinal': i,
                    'jp': 'こんにちは', 'source_revision': 'r'} for i in range(1, 8)]
        pages = [{'ordinal': s['page_ordinal'], 'segments': [s]} for s in sources]
        groups = []
        for source in sources:
            sid = source['id']
            flags = ['needs_review'] + (['ocr_suspect'] if sid == '3' else [])
            groups.append({'id': sid, 'status': 'completed', 'targets': [source],
                           'results': [{**source, 'semantic_translation': ' ' if sid == '4' else 'Chào.',
                                        'status': 'needs_review', 'flags': flags}]})
        result = dialogue_memory({'pages': pages}, {'groups': groups[::-1]}, groups[-1])
        self.assertEqual([row['id'] for row in result], ['2', '5', '6'])
        self.assertTrue(all(row['provenance'] == 'unverified_draft' for row in result))

    def test_missing_usage_does_not_create_a_misleading_complete_cost(self):
        service.save_profile(self.project, {'group_size': 1, 'dialogue_review': True,
                                           'input_price_per_million': 1, 'output_price_per_million': 2})
        run = service.prepare(self.project)['data']
        def provider(profile, system, payload):
            raw, _ = self.answer(payload)
            return raw, {'usage': {'prompt_tokens': 20, 'completion_tokens': 4}} if 'draft_translations' in payload else {}
        with patch.object(service, 'call_provider', side_effect=provider):
            group = service.run_group(self.project, run['id'], run['groups'][0]['id'])['data']
        attempt = group['attempts'][-1]
        self.assertFalse(attempt['usage_complete'])
        self.assertNotIn('estimated_cost', attempt)


if __name__ == '__main__':
    unittest.main()
