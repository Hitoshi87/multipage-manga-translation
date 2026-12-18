import json
import subprocess
import unittest
from pathlib import Path

from manga_ai import context_font_selector, lettering_styles
from manga_ai.translation import prompts, qa, scene_context, shorten

ROOT = Path(__file__).resolve().parents[1]


class ContextFontSelectorTests(unittest.TestCase):
    FONTS = (
        'MTOAstroCity',
        'Pangolin-Regular',
        'Itim-Regular',
        '000SamaritanTB',
        'SVN-Times-Italic',
        'MTOJamai',
        'Bangers-Regular',
        'Sriracha-Regular',
    )

    def test_dialogue_roles_combine_geometry_and_text_cues(self):
        calm = context_font_selector.recommend_dialogue_font(
            {'box': [100, 400, 180, 140], 'shape': 'oval'},
            text_vi='Hôm nay trời đẹp quá nhỉ.',
            text_jp='いい天気だね。',
            available_fonts=self.FONTS,
        )
        self.assertEqual(calm['role'], 'dialogue')
        self.assertEqual(calm['core_role'], 'dialogue')
        self.assertEqual(calm['postscript_font'], 'MTOAstroCity')
        self.assertFalse(calm['bold'])
        self.assertFalse(calm['italic'])

        shout = context_font_selector.recommend_dialogue_font(
            {'box': [100, 400, 220, 180], 'jaggedness': 0.72},
            text_vi='ĐỪNG HÒNG CHẠY!!',
            text_jp='逃がすかッ！！',
            available_fonts=self.FONTS,
        )
        self.assertEqual(shout['role'], 'shout')
        self.assertEqual(shout['core_role'], 'shout')
        self.assertEqual(shout['postscript_font'], 'MTOJamai')
        self.assertTrue(shout['bold'])
        self.assertTrue(shout['uppercase_hint'])
        self.assertGreater(shout['size_scale'], 1.0)

        thought = context_font_selector.recommend_dialogue_font(
            {'box': [120, 500, 180, 150], 'is_cloud': True},
            text_vi='(Liệu anh ấy có nhận ra không...)',
            text_jp='（気づいているのだろうか…）',
            available_fonts=self.FONTS,
        )
        self.assertEqual(thought['role'], 'thought')
        self.assertIn(thought['core_role'], ('dialogue', 'box'))
        self.assertTrue(thought['italic'])

        whisper = context_font_selector.recommend_dialogue_font(
            {'box': [140, 620, 130, 90]},
            text_vi='...xin lỗi nhé',
            text_jp='…ごめん',
            available_fonts=self.FONTS,
        )
        self.assertEqual(whisper['role'], 'whisper')
        self.assertEqual(whisper['core_role'], 'dialogue')
        self.assertTrue(whisper['italic'])
        self.assertLess(whisper['size_scale'], 1.0)
        self.assertGreater(whisper['tracking_delta'], 0)

        menu = context_font_selector.recommend_dialogue_font(
            {'box': [80, 60, 320, 90], 'is_box': True},
            text_vi='MENU.128: Canh cá chép kiểu Pháp',
            text_jp='MENU.128 鯉のスープ',
            available_fonts=self.FONTS,
            page_height=1440,
        )
        self.assertEqual(menu['role'], 'title_menu')
        self.assertEqual(menu['core_role'], 'box')
        self.assertTrue(menu['bold'])
        self.assertEqual(menu['postscript_font'], '000SamaritanTB')

        box = context_font_selector.recommend_dialogue_font(
            {'box': [60, 700, 260, 110], 'is_box': True},
            text_vi='Năm 1998, tại khu Ginza ở Tokyo...',
            text_jp='1998年、東京・銀座にて…',
            available_fonts=self.FONTS,
        )
        self.assertEqual(box['role'], 'box')
        self.assertEqual(box['core_role'], 'box')
        self.assertEqual(box['postscript_font'], '000SamaritanTB')

    def test_dialogue_uses_style_profile_with_extended_and_fallback_roles(self):
        prof = lettering_styles.profile({
            'id': 'p1',
            'name': 'Chef',
            'styles': [
                {'id': 'dlg', 'name': 'Dialogue', 'font': 'Pangolin-Regular', 'size': 18},
                {'id': 'box', 'name': 'Box', 'font': '000SamaritanTB', 'size': 17},
                {'id': 'sh', 'name': 'Shout', 'font': 'Bangers-Regular', 'size': 22},
                {'id': 'th', 'name': 'Thought', 'font': 'Itim-Regular', 'size': 17, 'italic': True},
            ],
            'roles': {'dialogue': 'dlg', 'box': 'box', 'shout': 'sh', 'thought': 'th'},
        })
        res_thought = context_font_selector.recommend_dialogue_font(
            {'is_cloud': True}, text_vi='(Nghĩ thầm)', style_profile=prof, available_fonts=self.FONTS,
        )
        self.assertEqual(res_thought['postscript_font'], 'Itim-Regular')

        res_whisper = context_font_selector.recommend_dialogue_font(
            {}, text_vi='…nhẹ thôi', style_profile=prof, available_fonts=self.FONTS,
        )
        self.assertEqual(res_whisper['role'], 'whisper')
        self.assertEqual(res_whisper['postscript_font'], 'Pangolin-Regular')

    def test_sfx_font_selector_covers_all_five_roles(self):
        cases = [
            ({'box': [50, 100, 320, 220], 'angle_deg': -10}, 'ẦM!!', 'ドゴォン', '', 'sfx_impact'),
            ({'box': [80, 150, 340, 90], 'angle_deg': -25}, 'XOẸT!', 'ザシュッ', 'slash', 'sfx_slash'),
            ({'box': [200, 400, 150, 110]}, 'Run lập cập', 'ブルブル', 'tremble', 'sfx_tremble'),
            ({'box': [300, 500, 120, 80]}, 'Nhẹ nhàng', 'ふわっ', 'soft', 'sfx_soft'),
            ({'box': [150, 300, 190, 120]}, 'Xèo xèo', 'ジュウウ', '', 'sfx_sizzle'),
        ]
        for reg, vi, jp, vis, expected_role in cases:
            with self.subTest(expected_role=expected_role):
                out = context_font_selector.recommend_sfx_font(
                    reg, text_vi=vi, text_jp=jp, visual_style=vis, available_fonts=self.FONTS,
                )
                self.assertEqual(out['role'], expected_role)
                self.assertIn(out['postscript_font'], self.FONTS)
                self.assertIsInstance(out['size_px'], int)
                self.assertGreaterEqual(out['size_px'], 16)
                self.assertEqual(len(out['stroke_rgb']), 3)
                self.assertEqual(len(out['fill_rgb']), 3)
                self.assertTrue(out['reason'])


class ExtendedLetteringRolesParityTests(unittest.TestCase):
    def test_python_and_jsx_extended_roles_and_fallbacks_match(self):
        self.assertEqual(lettering_styles.ROLES, ('dialogue', 'box', 'shout'))
        for role in ('thought', 'whisper', 'title_menu', 'sfx_impact', 'sfx_soft', 'sfx_tremble'):
            self.assertIn(role, lettering_styles.EXTENDED_ROLES)

        raw_profile = {
            'id': 'series_ext',
            'name': 'Series Ext',
            'styles': [
                {'id': 's_dlg', 'name': 'Dlg', 'font': 'MTOAstroCity', 'size': 18},
                {'id': 's_box', 'name': 'Box', 'font': '000SamaritanTB', 'size': 17},
                {'id': 's_sh', 'name': 'Shout', 'font': 'MTOJamai', 'size': 22},
                {'id': 's_soft', 'name': 'SoftSFX', 'font': 'Itim-Regular', 'size': 20},
            ],
            'roles': {'dialogue': 's_dlg', 'box': 's_box', 'shout': 's_sh', 'sfx_soft': 's_soft'},
        }
        py_prof = lettering_styles.profile(raw_profile)
        roles_to_check = ('dialogue', 'box', 'shout', 'thought', 'whisper', 'title_menu', 'sfx_impact', 'sfx_soft', 'sfx_tremble')
        py_resolved = {r: lettering_styles.resolve_context_role(py_prof, r) for r in roles_to_check}

        script = f"""
        const fs = require('fs');
        eval(fs.readFileSync('scripts/json.jsxinc', 'utf8'));
        eval(fs.readFileSync('scripts/lettering_styles.jsxinc', 'utf8'));
        const prof = MTAStyles.profile({json.dumps(raw_profile)});
        const roles = {json.dumps(list(roles_to_check))};
        const resolved = {{}};
        for (const r of roles) resolved[r] = MTAStyles.resolveContextRole(prof, r);
        console.log(JSON.stringify({{prof, resolved}}));
        """
        proc = subprocess.run(['node', '-e', script], cwd=ROOT, check=True, capture_output=True, text=True)
        js_out = json.loads(proc.stdout)
        self.assertEqual(py_prof, js_out['prof'])
        self.assertEqual(py_resolved, js_out['resolved'])
        self.assertEqual(py_resolved['sfx_soft']['id'], 's_soft')
        self.assertEqual(py_resolved['sfx_impact']['id'], 's_sh')
        self.assertEqual(py_resolved['whisper']['id'], 's_dlg')
        self.assertEqual(py_resolved['title_menu']['id'], 's_box')
        self.assertEqual(py_resolved['thought']['id'], 's_box')


class TranslationPolishTests(unittest.TestCase):
    def test_prompt_invariants_and_new_rules(self):
        composed = prompts.compose({})
        self.assertLess(len(composed), 8950)
        for required in (
            'do not flag ocr_suspect merely because noisy text OCR disagrees',
            'do not put “ạ” on every polite line',
            'evidence of future events',
            'チワッ',
            'no_dialogue',
            'MENU.xxx',
        ):
            self.assertIn(required, composed)

    def test_false_no_dialogue_greeting_in_qa(self):
        for jp in ('チワッ', 'ちわっ', 'オッス！', 'いらっしゃい', 'らっしゃい', 'ただいま', 'おかえり'):
            with self.subTest(jp=jp):
                seg = {'id': 'g1', 'jp': jp}
                self.assertIn('false_no_dialogue_greeting', qa.universal_draft_warnings(seg, ''))
                self.assertIn('false_no_dialogue_greeting', qa.check_dialogue_segment(seg, {'vi': '', 'flags': ['no_dialogue']}))
                self.assertNotIn('false_no_dialogue_greeting', qa.universal_draft_warnings(seg, 'Chào!'))
        self.assertEqual(qa.universal_draft_warnings({'id': 'sfx1', 'jp': 'ゴゴゴ'}, ''), [])

    def test_scene_context_prioritizes_vocatives_and_page_turn_qa_pairs(self):
        ctx = [
            {'id': 'c0', 'page_id': '001.jpg', 'page_ordinal': 1, 'jp': '昨日はありがとう'},
            {'id': 'c1', 'page_id': '001.jpg', 'page_ordinal': 1, 'jp': '味沢さん！'},
            {'id': 'c2', 'page_id': '001.jpg', 'page_ordinal': 1, 'jp': 'どうしたんだ？'},
        ]
        targets = [{'id': 't1', 'page_id': '002.jpg', 'page_ordinal': 2, 'jp': '実は頼みがあるんだ'}]
        positions = {'c0': 0, 'c1': 1, 'c2': 2, 't1': 3}
        res = scene_context.prioritize_context_turns(
            ctx, targets, positions=positions, aliases={'味沢': {'ajisawa'}},
        )
        by_id = {d['id']: d for d in res['decisions']}
        self.assertGreaterEqual(by_id['c1']['rank'], 5)
        self.assertIn('vocative', by_id['c1']['reasons'])
        self.assertGreaterEqual(by_id['c2']['rank'], 5)
        self.assertIn('qa_page_turn', by_id['c2']['reasons'])
        self.assertGreater(by_id['c1']['boost'], 0)
        self.assertGreater(by_id['c2']['boost'], 0)

    def test_lossless_spoken_micro_shortening(self):
        s1 = 'Cô ấy đã nấu món này một cách cẩn thận lắm'
        out1 = shorten.condense_spoken_vietnamese(s1)
        self.assertNotIn('một cách', out1)
        self.assertIn('cẩn thận lắm', out1)

        s2 = 'Chúng ta hãy cùng nhau thử món mới của {chef} nhé!'
        out2 = shorten.condense_spoken_vietnamese(s2)
        self.assertTrue(out2.startswith('Hãy '))
        self.assertIn('{chef}', out2)

        s3 = 'Tôi biết rồi, tôi không bỏ cuộc đâu'
        out3_repeated = shorten.condense_spoken_vietnamese(s3, budget=32, micro_bubble=False)
        self.assertEqual(out3_repeated, 'Tôi biết rồi, không bỏ cuộc đâu')
        self.assertIn('không', out3_repeated)
        out3_micro = shorten.condense_spoken_vietnamese(s3, budget=28, micro_bubble=True)
        self.assertEqual(out3_micro, 'Biết rồi, không bỏ cuộc đâu')
        self.assertIn('không', out3_micro)

        s4 = 'Tôi không biết đâu'
        out4 = shorten.condense_spoken_vietnamese(s4, budget=15, micro_bubble=True)
        self.assertEqual(out4, 'Không biết đâu')
        self.assertEqual(shorten.condense_spoken_vietnamese(s4, budget=15, micro_bubble=False), s4)


if __name__ == '__main__':
    unittest.main()
