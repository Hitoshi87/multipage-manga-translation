import unittest
from copy import deepcopy

from manga_ai.translation import service, series_context
from manga_ai.translation.context_repair import repair


class ContextRepairTests(unittest.TestCase):
    def setUp(self):
        self.turn = dict(id='b', jp='行ってきます！', source_status='verified',
                         speaker=dict(id='child', status='confirmed'),
                         addressee=dict(id='parent', status='confirmed'))
        self.address = dict(kind='address', subject='child', object='parent', value='con → mẹ',
                            id='m', target_ids=['b'])
        self.story = dict(kind='chapter_summary', subject='chapter', value='Đi học.', id='s', target_ids=['b'])
        self.payload = dict(segments=[self.turn], series_memory=dict(facts=[self.address]),
                            story_rag=dict(facts=[self.story]))
        self.settings = dict(context_qa=True, story_mode='exact', require_context=True,
                             binding='source.json', database='test.sqlite')
        self.pos = {'b': 0}

    def test_explicit_opt_in_only(self):
        self.assertEqual(service._context_version(dict(series_memory=self.settings))['context_qa_version'], 8)
        enabled = dict(self.settings, repair_context=True)
        series_context.validate_setting(enabled)
        self.assertEqual(service._context_version(dict(series_memory=enabled))['context_qa_version'], 9)
        for invalid in [dict(enabled, repair_context=1), dict(enabled, require_context=False),
                        dict(enabled, story_mode='off')]:
            with self.assertRaises(ValueError):
                series_context.validate_setting(invalid)

    def test_confirmed_pair_is_directional_and_conflicts_abstain(self):
        self.assertEqual(repair(self.turn, 'Em đi nhé!', self.payload, self.pos)[0], 'Con đi nhé!')
        for patch in (dict(subject='parent', object='child'), dict(target_ids=['another']),
                      dict(status='revoked'), dict(status='proposed')):
            payload = deepcopy(self.payload)
            payload['series_memory']['facts'][0].update(patch)
            self.assertIsNone(repair(self.turn, 'Em đi nhé!', payload, self.pos)[1])
        self.payload['series_memory']['facts'].append(dict(self.address, value='em → chị'))
        self.assertIsNone(repair(self.turn, 'Em đi nhé!', self.payload, self.pos)[1])

    def test_no_guess_or_cross_target_story(self):
        for turn in (dict(self.turn, source_status='unreviewed'),
                     dict(self.turn, jp='「行ってきます」'),
                     dict(self.turn, addressee={'id': 'parent', 'status': 'candidate'}),
                     dict(self.turn, speaker={'id': 'child', 'status': 'unknown'})):
            self.assertIsNone(repair(turn, 'Em đi nhé!', self.payload, self.pos)[1])
        self.story['target_ids'] = ['x']
        self.assertIsNone(repair(self.turn, 'Em đi nhé!', self.payload, self.pos)[1])

    def test_repair_is_logged_and_never_approved(self):
        for version, completed, flags, should_change in [
                (8, True, [], False), (9, False, [], False), (9, True, ['ocr_suspect'], False),
                (9, True, ['no_dialogue'], False), (9, True, [], True)]:
            row = dict(id='b', vi='Em đi nhé!', flags=flags, _review_completed=completed)
            service._apply_text_qa([row], dict(targets=[self.turn]), dict(context_qa_version=version),
                                   {'b': self.turn}, self.pos,
                                   dict(series_memory=dict(self.settings, repair_context=True)), self.payload)
            if should_change:
                self.assertEqual(row['vi'], 'Con đi nhé!')
                self.assertEqual(row['_provider_translation'], 'Em đi nhé!')
                self.assertIn('needs_review', row['flags'])
                change = row['_text_adjustments'][0]
                self.assertEqual(change['kind'], 'context_repair')
                self.assertEqual(change['story_ids'], ['s'])
                self.assertEqual(change['memory_ids'], ['m'])
            else:
                self.assertEqual(row['vi'], 'Em đi nhé!')

    def test_name_requires_matching_verified_reading_and_listener(self):
        self.turn.update(jp='太郎さん？', name_readings={'太郎': 'Tarou'},
                         furigana=[dict(base='太郎', reading='たろう', source_id='b', status='verified')])
        self.payload['series_memory']['facts'].append(dict(self.address, kind='role', subject='parent', value='Bố'))
        text = 'Anh Taku?'
        self.assertEqual(repair(self.turn, text, self.payload, self.pos)[0], 'Anh Tarou?')
        for invalid in [dict(self.turn, name_readings={'太郎': 'Taro'}), dict(self.turn, furigana=[]),
                        dict(self.turn, furigana=[dict(self.turn['furigana'][0], source_id='other')])]:
            self.assertIsNone(repair(invalid, text, self.payload, self.pos)[1])
        self.payload['series_memory']['facts'].append(dict(self.address, kind='alias', subject='parent',
                                                          object='太郎', value='Taku'))
        self.assertIsNone(repair(self.turn, text, self.payload, self.pos)[1])

    def test_lexical_edits_and_negative_controls(self):
        cases = [('この川の中流に魚が多い', 'Cá ở thượng nguồn.', 'Cá ở trung lưu.'),
                 ('上流と中流の魚', 'Cá ở thượng nguồn.', None),
                 ('この川の鮎', 'Cá chình ở đây.', 'Cá ayu ở đây.'),
                 ('川で鮎と鰻を釣る', 'Cá chình ở đây.', None),
                 ('この川の鮎', '{{Cá chình}}', None),
                 ('この川の鮎', 'Cá chình và cá trê.', None),
                 ('豚肉を使う', 'Dùng thịt bò.', 'Dùng thịt lợn.'),
                 ('牛肉と豚肉', 'Dùng thịt bò.', None),
                 ('二度同じものを注文', 'Gọi hai món y hệt nhau.', 'Gọi cùng một món hai lần.'),
                 ('二度同じものを二皿注文', 'Gọi hai món y hệt nhau.', None)]
        for jp, text, expected in cases:
            with self.subTest(jp=jp, text=text):
                turn = dict(self.turn, jp=jp)
                out, change = repair(turn, text, self.payload, self.pos)
                self.assertEqual(out, expected or text)
                self.assertEqual(bool(change), bool(expected))
                self.assertIsNone(repair(turn, out, self.payload, self.pos)[1])

    def test_verified_terms_take_precedence(self):
        self.turn['jp'] = '川の鮎'
        self.payload['series_memory']['facts'].append(dict(self.address, kind='term', subject='鮎', value='cá hương'))
        self.assertIsNone(repair(self.turn, 'Cá chình.', self.payload, self.pos)[1])

    def test_only_approved_story_situates_a_greeting(self):
        self.turn['jp'] = 'いらっしゃい！'
        self.story.update(subject='child', value='Phụ việc ở cửa hàng.')
        self.assertEqual(repair(self.turn, 'Anh ơi!', self.payload, self.pos)[0], 'Mời quý khách vào ạ!')
        self.story.update(status='proposed')
        self.assertIsNone(repair(self.turn, 'Anh ơi!', self.payload, self.pos)[1])

    def test_master_needs_verified_alias_for_third_person(self):
        self.turn['jp'] = '田中先生に弟子入りしたのは知っていた'
        text = 'Em biết thầy Tanaka đã bái sư...'
        self.assertIsNone(repair(self.turn, text, self.payload, self.pos)[1])
        self.payload['series_memory']['facts'].append(dict(
            self.address, kind='alias', subject='teacher', object='田中', value='Tanaka'))
        self.assertEqual(repair(self.turn, text, self.payload, self.pos)[0],
                         'Em biết chuyện nhận thầy Tanaka làm sư phụ...')

    def test_restaurant_requires_matching_role_and_event(self):
        self.turn['jp'] = 'どうしますか？ 一人前下げましょうか？'
        self.address.update(kind='role', value='Người phục vụ')
        text = 'Chị dùng món này chứ? Em bớt một phần nhé?'
        self.assertIsNone(repair(self.turn, text, self.payload, self.pos)[1])
        self.story['value'] = 'Hai khách bước vào nhà hàng.'
        self.assertEqual(repair(self.turn, text, self.payload, self.pos)[0],
                         'Chị tính sao? Em dọn bớt một phần nhé?')

    def test_mixed_language_requires_native_evidence(self):
        text = 'Cậu seriously nghĩ thế thật à?'
        self.turn['jp'] = '本気でそう思うの？'
        self.assertEqual(repair(self.turn, text, self.payload, self.pos)[0], 'Cậu nghĩ thế thật à?')
        self.turn['jp'] = 'Seriously そう思うの？'
        self.assertIsNone(repair(self.turn, text, self.payload, self.pos)[1])

    def test_role_and_story_resolve_professional_title(self):
        self.turn['jp'] = '先生はどこ？'
        self.address.update(kind='role', subject='third', object='先生', value='Bác sĩ ở phòng khám')
        text = 'Thầy đâu?'
        self.assertIsNone(repair(self.turn, text, self.payload, self.pos)[1])
        self.story.update(value='Họ đi tìm bác sĩ.')
        self.assertEqual(repair(self.turn, text, self.payload, self.pos)[0], 'Bác sĩ đâu?')
        self.turn['jp'] = '担任の先生はどこ？'
        self.assertIsNone(repair(self.turn, text, self.payload, self.pos)[1])

    def test_extent_requires_exact_negative_and_no_time_cue(self):
        self.turn['jp'] = '殆ど食べていないよ'
        text = 'Chưa đến giờ ăn.'
        self.assertEqual(repair(self.turn, text, self.payload, self.pos)[0], 'Hầu như chưa ăn gì.')
        self.turn['jp'] = 'ほとんど食べていない、まだ食事の時間じゃない'
        self.assertIsNone(repair(self.turn, text, self.payload, self.pos)[1])
