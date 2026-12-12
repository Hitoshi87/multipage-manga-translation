import json
import unittest

from manga_ai.translation import service, series_context, turn_review, utterance
from tools import blind_review


class TurnReviewTests(unittest.TestCase):
    def test_version(self):
        cfg = dict(database='db', binding='file', context_qa=True, story_mode='exact',
                   require_context=True, repair_context=True, utterance_context=True, turn_review=True)
        series_context.validate_setting(cfg)
        self.assertEqual(service._context_version(dict(series_memory=cfg))['context_qa_version'], 11)
        with self.assertRaises(ValueError):
            series_context.validate_setting(dict(cfg, utterance_context=False))

    def turn(self, jp, facts=(), **fields):
        t = dict(id='x', jp=jp, source_status='verified', **fields)
        p = dict(task=dict(utterance_guide=''), segments=[t], series_memory=dict(facts=facts))
        turn_review.attach(p, lambda _: True)
        return p['segments'][0]

    def test_switch_is_local_and_verified(self):
        jp = 'そうか……もぉやだァ 健ちゃんダメだったらァ'
        self.assertIn('possible_switch_at', self.turn(jp)['turn_checks'])
        frame = dict(mode='dialogue', switch_at='健ちゃん', second_listener='ken')
        self.assertEqual(utterance.validate(frame, 'a', 'b', jp), frame)
        for bad in [dict(frame, second_listener='a'), dict(frame, second_listener='b'),
                    dict(frame, switch_at='知らない'), dict(frame, mode='thought')]:
            with self.assertRaises(ValueError):
                utterance.validate(bad, 'a', 'b', jp)
        for other in [jp + jp, '「' + jp + '」', '健ちゃんダメ']:
            with self.assertRaises(ValueError):
                utterance.validate(frame, 'a', 'b', other)
        t = self.turn(jp, utterance=frame)
        self.assertIn('listener_switch', turn_review.warnings(t, 'Nếu Ken mà không được thì…'))
        self.assertFalse(turn_review.warnings(t, 'Thôi nào Ken, em đã bảo đừng mà!'))
        self.assertNotIn('turn_checks', self.turn('「' + jp + '」'))
        self.assertNotIn('turn_checks', self.turn(jp, utterance=dict(mode='thought')))
        self.assertFalse(turn_review.hints(dict(t, source_status='unreviewed'), {}))

    def test_company_needs_real_evidence(self):
        jp = '日々自動車で営業をやってるんだ'
        t = self.turn(jp)
        self.assertEqual(turn_review.warnings(t, 'Bán hàng bằng ô tô'), ['company_reading', 'company_work'])
        fact = dict(kind='term', subject='日々', target_ids=['x'], value='Hibi')
        self.assertFalse(turn_review.warnings(self.turn(jp, [fact]), 'Làm ở hãng xe Hibi'))
        for f in [dict(fact, status='revoked'), dict(fact, target_ids=['z'])]:
            self.assertIn('company_reading', turn_review.warnings(self.turn(jp, [f]), 'Hibi'))
        ruby = dict(status='verified', source_id='x', base='日々', reading='ひび')
        self.assertEqual(turn_review.warnings(self.turn(jp, furigana=[ruby]), 'Hobo'), ['company_spelling'])
        self.assertIn('company_reading', turn_review.warnings(self.turn(jp, [dict(fact, value='Hobo')], furigana=[ruby]), 'Hibi'))

    def test_slang_and_ellipsis(self):
        self.assertIn('slang_person', turn_review.warnings(self.turn('トッポイアンちゃん'), 'Cô Topoi'))
        self.assertNotIn('turn_checks', self.turn('アンちゃん'))
        self.assertIn('elliptical_action', turn_review.warnings(self.turn('もう一回シタイって'), 'Muốn gọi lại'))
        self.assertIn('hesitation', turn_review.warnings(self.turn('あ あのォ……'), 'Xin lỗi.'))

    def test_grade_reversal_and_insufficient_proof(self):
        req = dict(targets=[dict(id='1', X='A', Y='B')], sequence=[dict(id='1', jp='そうか')])
        vote = dict(id='1', X='', Y='M', jp='そう', note='Y sai')
        def parse(*rows):
            return blind_review.parse(json.dumps(dict(results=rows)), req)[0]
        first = parse(vote)
        opposite = parse(dict(vote, X='M', Y=''))
        self.assertEqual(blind_review.reconcile([first, opposite], 0)['consensus'], dict(old='', new='M'))
        self.assertIsNone(blind_review.reconcile([first, first], 0)['consensus'])
        self.assertIn('missing_evidence', parse(dict(vote, jp='嘘'))['audit'])
        self.assertIn('uncertain', parse(dict(vote, X='U'))['audit'])
        conflicting = parse(dict(vote, note_final='Cả hai đều đúng'))
        self.assertEqual(conflicting['Y'], 'M')
        self.assertIn('unexpected_fields', conflicting['audit'])
        self.assertIsNone(blind_review.reconcile([conflicting, opposite], 0)['consensus'])
        with self.assertRaises(ValueError):
            blind_review.parse('{"results":[{"id":"1","X":"","Y":"M","Y":""}]}', req)
        req['targets'][0]['Y'] = 'A'
        self.assertIn('identical_conflict', parse(vote)['audit'])
        for rows in [(vote, vote), (dict(vote, id='2'),), (dict(vote, id=None),), (dict(vote, X='M: bad'),)]:
            with self.assertRaises(ValueError):
                parse(*rows)
