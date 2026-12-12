import json
import unittest
from copy import deepcopy

from manga_ai.translation import service, verified_terms as vt
from manga_ai.translation.qa import SEMANTIC_REVIEW_CHECKS


class VerifiedTermsTests(unittest.TestCase):
    def setUp(self):
        self.ruby = dict(source_id='s', status='verified', base='公彦', reading='きみひこ')
        self.turn = dict(id='s', source_status='verified', jp='公彦さん？', furigana=[self.ruby],
                         speaker=dict(status='confirmed', id='one'), addressee=dict(status='confirmed', id='two'))
        self.payload = dict(task=dict(context_check='original'), segments=[self.turn],
                            series_memory=dict(facts=[]))

    def test_version_is_opt_in(self):
        self.assertEqual(service._context_version({}), {})
        self.assertEqual(service._context_version(dict(series_memory=dict(context_qa=True))),
                         dict(context_qa_version=2))
        self.assertTrue(vt.CHECKS.items() <= SEMANTIC_REVIEW_CHECKS.items())

    def test_verified_ruby_and_optional_budget(self):
        original = deepcopy(self.payload)
        vt.attach(self.payload, lambda _: False)
        self.assertEqual(self.payload, original)
        vt.attach(self.payload, lambda _: True)
        self.assertEqual(self.payload['segments'][0]['name_readings'], {'公彦': 'Kimihiko'})
        self.assertNotIn('name_readings', self.turn)
        self.assertEqual(vt.warnings(self.turn, 'Kuni?', self.payload), ['meaning_reading'])
        self.assertFalse(vt.warnings(self.turn, 'Anh Kimihiko?', self.payload))

    def test_no_inference_from_proposed_ocr_other_turn_or_substring(self):
        for changes in [dict(source_status='unreviewed'), dict(jp='「公彦さん」'), dict(jp='大公彦さん'),
                        dict(jp='公彦'), dict(furigana=[dict(self.ruby, source_id='t')]),
                        dict(furigana=[dict(self.ruby, status='proposed')]),
                        dict(furigana=[dict(self.ruby, reading='???')]), dict(furigana=[])]:
            turn = dict(self.turn, **changes)
            p = dict(self.payload, segments=[turn], prior_readings=[self.ruby])
            vt.attach(p, lambda _: True)
            self.assertNotIn('name_readings', p['segments'][0])
            self.assertFalse(vt.warnings(turn, 'Kuni', p))

    def test_tight_review_preserves_ruby_original_sources_and_both_fact_lists(self):
        from manga_ai.translation.continuity import review, INTEGRATED_REVIEW
        target = self.turn
        role = dict(id='r', kind='role', subject='two', value='Bạn', target_ids=['s'])
        story = dict(role, id='f', kind='scene', value='Đang ở trường')
        payload = dict(self.payload, series_memory=dict(facts=[role]), story_rag=dict(facts=[story]),
                       context_only=[dict(id='prior', jp='こんにちは')])
        rows = [dict(id='s', vi='Kimihiko?', flags=[])]
        base = dict(payload, draft_translations=rows)
        limit = len('system\n\n' + INTEGRATED_REVIEW) + len(json.dumps(base, ensure_ascii=False))
        vt.attach(payload, lambda _: True)
        observed = []

        def send(profile, system, body):
            observed.append(body)
            return json.dumps(dict(translations=rows)), {}

        profile = dict(max_input_chars=limit, series_memory=dict(context_qa=True, require_context=True))
        _, meta = review(profile, 'system', payload, rows, [target], send, integrated=True, context_qa_version=8)
        self.assertEqual(meta['status'], 'completed')
        self.assertEqual(observed, [base])
        self.assertIn('name_readings', payload['segments'][0])

    def test_conflicts_never_choose_a_name(self):
        fact = dict(kind='alias', subject='two', object='公彦', value='Akihiko', target_ids=['s'])
        for facts, entries in [([fact], [self.ruby]), ([], [self.ruby, dict(self.ruby, reading='あきひこ')])]:
            turn = dict(self.turn, furigana=entries)
            p = dict(self.payload, segments=[turn], series_memory=dict(facts=facts))
            vt.attach(p, lambda _: True)
            self.assertNotIn('name_readings', p['segments'][0])
            self.assertEqual(vt.warnings(turn, 'Kimihiko', p), ['meaning_reading_conflict'])

    def test_kana_and_long_vowels(self):
        for kana, expected in [('リョウ', 'Ryou'), ('じゅん', 'Jun'), ('けんいち', 'Kenichi'),
                               ('いっき', 'Ikki'), ('っ', None), ('おう1', None)]:
            self.assertEqual(vt.romanize(kana), expected)
        turn = dict(self.turn, jp='大友さん', furigana=[dict(self.ruby, base='大友', reading='おおとも')])
        for vi in ['Ông Ōtomo', 'Otomo', 'Ootomo']:
            self.assertFalse(vt.warnings(turn, vi, {}))

    def test_terms_only_if_approved_and_scoped(self):
        turn = dict(self.turn, jp='星図がある。')
        term = dict(kind='term', subject='星図', value='tinh đồ', target_ids=['s'])
        for facts in [[dict(term, target_ids=['x'])], [dict(term, status='pending')],
                      [term, dict(term, value='bản đồ sao')]]:
            self.assertFalse(vt.warnings(turn, 'Có sao.', dict(series_memory=dict(facts=facts))))
        payload = dict(series_memory=dict(facts=[term]))
        self.assertEqual(vt.warnings(turn, 'Có sao.', payload), ['meaning_term'])
        self.assertFalse(vt.warnings(turn, 'Có tinh đồ.', payload))

    def test_directed_address(self):
        turn = dict(self.turn, jp='俺だよ', turn_context={'self': 'cháu', 'other': 'ông'})
        self.assertEqual(vt.warnings(turn, 'Tớ đây, cậu nhớ chứ?', {}), ['meaning_elder'])
        self.assertFalse(vt.warnings(dict(turn, speaker={}), 'Tớ đây, cậu nhớ chứ?', {}))
        self.assertFalse(vt.warnings(turn, 'Cháu đây, ông nhớ chứ?', {}))
        turn = dict(turn, jp='作造じいちゃん', turn_context={'relationship': 'ông nội'})
        self.assertFalse(vt.warnings(turn, 'Ông nội', {}))

    def test_job_label_only_with_an_exact_approved_term(self):
        turn = dict(self.turn, jp='「レンタル結婚」の仕事')
        term = dict(kind='term', subject='レンタル結婚', value='cưới thuê', target_ids=['s'])
        p = dict(series_memory=dict(facts=[term]))
        self.assertFalse(vt.warnings(turn, 'Nghề "cưới thuê"', p))
        self.assertFalse(vt.warnings(turn, 'Cho thuê chồng', {}))
        self.assertEqual(vt.warnings(turn, 'Nghề "cho thuê chồng"', p), ['meaning_term'])
        self.assertFalse(vt.warnings(dict(turn, jp='「レンタル結婚」と彼は言った'), 'Cho thuê chồng', p))
        self.assertFalse(vt.warnings(dict(turn, source_status='unreviewed'), 'Cho thuê chồng', p))

    def test_paired_cases(self):
        for jp, wrong, good, code in [
                ('やあ作造じいちゃん', 'Chào ông nội', 'Chào ông', 'elder'),
                ('サッちゃん', 'Sát!', 'Sacchan!', 'nickname'),
                ('知事の許可を', 'Cấp phép cho Thống đốc', 'Xin thống đốc cấp phép', 'permission'),
                ('過疎の問題', 'Dân số già hóa', 'Dân cư thưa thớt', 'population'),
                ('東京の大学出て', 'Muốn tốt nghiệp đại học', 'Sau khi tốt nghiệp đại học', 'fragment'),
                ('男性と付きあっていてその子供をおろした', 'Đã phá thai', 'Đã phá thai đứa con của anh ta', 'referent'),
                ('いいかげんにして', 'Bớt nói nhảm', 'Dừng lại đi', 'rebuke'),
                ('男に婚約を解消されたら大友家は世間の笑い者', 'Nhà Otomo bị hủy hôn',
                 'Con bị hủy hôn, nhà Otomo chịu tai tiếng', 'passive')]:
            with self.subTest(jp=jp):
                turn = dict(self.turn, jp=jp)
                self.assertEqual(vt.warnings(turn, wrong, {}), ['meaning_' + code])
                self.assertFalse(vt.warnings(turn, good, {}))
                self.assertFalse(vt.warnings(dict(turn, source_status='unreviewed'), wrong, {}))
                self.assertFalse(vt.warnings(dict(turn, jp='「'+jp+'」'), wrong, {}))
