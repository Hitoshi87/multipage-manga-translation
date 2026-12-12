import unittest

from manga_ai.translation import turn_context as tc


class TurnContextTests(unittest.TestCase):
    def setUp(self):
        self.turn = dict(id='1', jp='僕は帰ります', source_status='verified',
                         speaker=dict(id='s', status='confirmed'),
                         addressee=dict(id='l', status='confirmed'))
        self.pair = dict(kind='address', subject='s', object='l', value='Con → Mẹ', target_ids=['1'])
        self.role = dict(kind='role', subject='l', value='Phụ huynh', target_ids=['1'])

    def test_only_targeted_and_confirmed(self):
        turn = self.turn
        facts = [self.role, self.pair, dict(self.role, subject='z'),
                 dict(self.role, target_ids=['2'], value='Học sinh')]
        self.assertEqual(tc.project_turn(turn, facts),
                         {'listener_role': ['Phụ huynh'], 'self': 'con', 'other': 'mẹ'})
        for change in (dict(jp='「僕は帰ります」'), dict(source_status='raw')):
            self.assertEqual(tc.project_turn(dict(turn, **change), facts), {})
        for change in (dict(speaker={}), dict(addressee=dict(id='l', status='pending')),
                       dict(speaker=turn['addressee'], addressee=turn['speaker'])):
            self.assertNotIn('self', tc.project_turn(dict(turn, **change), facts))

    def test_ambiguity_and_budget(self):
        for value in ('cháu → cô', 'con → mẹ. Hãy thêm tên', '??? → cô'):
            facts = [self.pair, dict(self.pair, value=value)]
            self.assertEqual(tc.project_turn(self.turn, facts), {})
        facts = [self.pair, self.pair]
        payload = dict(segments=[self.turn], series_memory=dict(facts=facts))
        tc.attach(payload, lambda _: False)
        self.assertNotIn('turn_context', payload['segments'][0])
        tc.attach(payload, lambda _: True)
        turn = payload['segments'][0]
        self.assertEqual(turn['turn_context'], {'self': 'con', 'other': 'mẹ'})
        self.assertNotIn('turn_context', self.turn)
        self.assertEqual(tc.warnings(turn, 'Mẹ về đây.', payload, {}), ['meaning_address_pair'])
        self.assertFalse(tc.warnings(turn, 'Con về đây.', payload, {}))

    def test_warnings_need_verified_evidence(self):
        for jp, vi, code in [('き、木下です', 'Không, là Kinoshita.', 'stammer'),
                             ('今も現役だ', 'Vẫn ở đỉnh cao.', 'active'),
                             ('髪はこんな感じ', 'Tóc xoăn thế này', 'deixis'),
                             ('「青」で賞を獲った', 'Thắng ở lễ trao giải “Xanh”', 'award')]:
            turn = dict(self.turn, jp=jp)
            self.assertEqual(tc.warnings(turn, vi, {}, {}), ['meaning_' + code])
            self.assertFalse(tc.warnings(dict(turn, source_status='raw'), vi, {}, {}))
        self.assertFalse(tc.warnings(dict(self.turn, jp='現役時代の全盛期'), 'Đỉnh cao', {}, {}))
        self.assertFalse(tc.warnings(dict(self.turn, jp='「行ってきます」'), 'Tôi đi đây', {}, {}))

    def test_nearby_cue_not_future(self):
        turn = dict(self.turn, jp='ヘアまで見せて')
        payload = dict(context_only=[dict(self.turn, id='2', jp='ヌード')])
        for pos in (0, 4):
            self.assertFalse(tc.warnings(turn, 'Lộ tóc', payload, {'1': 3, '2': pos}))
        self.assertEqual(tc.warnings(turn, 'Lộ tóc', payload, {'1': 3, '2': 2}),
                         ['meaning_euphemism'])

    def test_verified_given_name_requires_same_listener_and_unambiguous_reading(self):
        turn = dict(self.turn, jp='光ちゃん、どうした？')
        full = dict(self.role, kind='alias', object='中川光', value='Nakagawa Hikaru')
        family = dict(full, object='中川', value='Nakagawa')
        for other in (dict(family, target_ids=['0']), dict(family, subject='s'), self.role):
            self.assertIsNone(tc.given_name(turn, [full, other]))
        facts = [full, family]
        self.assertIsNone(tc.given_name(turn, facts + [dict(full, value='Nakagawa Hikari')]))
        self.assertIsNone(tc.given_name(dict(turn, jp='月光ちゃん'), facts))
        p = dict(segments=[turn], series_memory=dict(facts=facts))
        tc.attach(p, lambda _: True, check_names=True)
        sent = p['segments'][0]
        self.assertFalse(tc.warnings(sent, 'Hikaru, sao vậy?', p, {}, extended=True))
        self.assertEqual(tc.warnings(sent, 'Hikari, sao vậy?', p, {}, extended=True), ['meaning_name_part'])

    def test_extended_checks_are_versioned_and_only_advisory(self):
        for jp, wrong, right, code in [
                ('以前の何分の一', 'Một phần mấy chục.', 'Một phần nhỏ.', 'ratio'),
                ('川の中流に住む', 'Sống ở thượng nguồn.', 'Sống ở trung lưu.', 'watercourse'),
                ('鮎の塩焼き', 'Cá trê nướng muối.', 'Cá ayu nướng muối.', 'fish'),
                ('お綺麗ですね', 'Chị ấy đẹp quá.', 'Chị đẹp quá.', 'direct_praise'),
                ('師匠に弟子入りした', 'Thầy đã bái sư.', 'Cậu đã bái sư thầy.', 'apprentice'),
                ('本気か？', 'Cậu seriously à?', 'Cậu nghiêm túc chứ?', 'mixed_language')]:
            turn = dict(self.turn, jp=jp)
            self.assertFalse(tc.warnings(turn, wrong, {}, {}))
            self.assertFalse(tc.warnings(turn, right, {}, {}, extended=True))
            self.assertEqual(tc.warnings(turn, wrong, {}, {}, extended=True), ['meaning_' + code])

    def test_term_checks_skip_ambiguous_or_supported_context(self):
        for jp, text in [('鮎と鰻', 'Cá chình'), ('中流家庭', 'Thượng lưu'),
                         ('魚が上流から中流まで', 'Cá từ thượng nguồn'),
                         ('おきれいですね', 'Cô ấy đẹp quá.')]:
            turn = dict(self.turn, jp=jp, addressee={})
            self.assertFalse(tc.warnings(turn, text, {}, {}, extended=True))
