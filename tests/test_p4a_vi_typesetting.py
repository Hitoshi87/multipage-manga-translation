"""P4-A regression & Python<->ExtendScript parity tests for Vietnamese 3-tier typesetting."""
import json
import shutil
import subprocess
import unicodedata
import unittest
from pathlib import Path

from manga_ai.layout_plan import (
    is_vi_reduplication,
    layout_candidates,
    page_size_cap,
    plan_layout,
    rect_shape,
    wrap_scored,
)

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which('node')

JS_RUNNER = r"""
const fs = require('fs'), vm = require('vm');
const ctx = {};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync('scripts/core.jsxinc', 'utf8'), ctx);
const req = JSON.parse(fs.readFileSync(0, 'utf8'));
const u = s => s.length * 0.5;
const out = {
  wraps: (req.wraps || []).map(c => {
    const r = ctx.MTA.wrapScored(c.paragraphs, c.widths, s => s.length, c.sourceParagraphs);
    return r ? { cost: r.cost, lines: Array.from(r.lines) } : null;
  }),
  plans: (req.plans || []).map(c => {
    const p = ctx.MTA.planLayout(c.shape, c.paragraphs, u, c.ref, c.options);
    return p ? { size: p.size, lines: Array.from(p.lines), axis: p.axis, baseline: p.baseline, fill: p.fill, score: p.selectionScore } : null;
  }),
};
console.log(JSON.stringify(out));
"""


class P4AVietnameseTypesettingTests(unittest.TestCase):
    def run_js(self, payload):
        self.assertIsNotNone(NODE, 'Node.js is required for Python<->JS parity verification')
        res = subprocess.run(
            [NODE, '-e', JS_RUNNER],
            input=json.dumps(payload, ensure_ascii=False),
            capture_output=True,
            text=True,
            cwd=ROOT,
            check=True,
        )
        return json.loads(res.stdout)

    def test_reduplication_true_positives_and_false_positive_guards(self):
        # True Vietnamese reduplications (láy vần cùng thanh điệu & láy hoàn toàn)
        for a, b in [
            ('om', 'sòm'),
            ('áy', 'náy'),
            ('bối', 'rối'),
            ('bồi', 'hồi'),
            ('lúng', 'túng'),
            ('từ', 'từ'),
            ('luôn', 'luôn'),
        ]:
            with self.subTest(true_pair=(a, b)):
                self.assertTrue(is_vi_reduplication(a, b))

        # False positives that MUST NOT be treated as reduplications
        for a, b in [
            ('làm', 'tạm'),       # bằng + trắc tone mismatch
            ('đánh', 'nhanh'),    # trắc + bằng tone mismatch
            ('lên', 'trên'),      # function word / particle
            ('đi', 'thi'),        # single-char rhyme
            ('bà', 'già'),        # title + single-char rhyme
            ('có', 'gió'),        # single-char rhyme
            ('hai', 'cái'),       # numeral + function word
            ('a', 'a'),           # single-char
        ]:
            with self.subTest(false_pair=(a, b)):
                self.assertFalse(is_vi_reduplication(a, b))

    def test_pre_uppercase_proper_name_and_all_caps_neutrality(self):
        # Pre-uppercase source reveals TitleCase proper name "Fujiwara" even though rendered text is ALL-CAPS.
        upper = ['HÔM NAY NGHỊ SĨ FUJIWARA MỜI']
        orig = ['Hôm nay Nghị sĩ Fujiwara mời']
        r_with_src = wrap_scored(upper, [20, 20], len, source_paragraphs=orig)
        self.assertIsNotNone(r_with_src)
        self.assertTrue(any('NGHỊ SĨ FUJIWARA' in ln for ln in r_with_src[1]), f'Expected NGHỊ SĨ FUJIWARA together: {r_with_src[1]}')

        # Pure ALL-CAPS input without TitleCase source must NOT treat every adjacent uppercase pair as proper names
        all_caps_no_src = wrap_scored(['HÔM NAY TRỜI ĐẸP QUÁ'], [12, 12], len)
        self.assertIsNotNone(all_caps_no_src)

        js = self.run_js({
            'wraps': [
                {'paragraphs': upper, 'widths': [20, 20], 'sourceParagraphs': orig},
                {'paragraphs': ['HÔM NAY TRỜI ĐẸP QUÁ'], 'widths': [12, 12]},
            ]
        })['wraps']
        self.assertEqual(r_with_src[1], js[0]['lines'])
        self.assertAlmostEqual(r_with_src[0], js[0]['cost'], places=6)
        self.assertEqual(all_caps_no_src[1], js[1]['lines'])
        self.assertAlmostEqual(all_caps_no_src[0], js[1]['cost'], places=6)

    def test_numbers_decimals_percentages_currency_and_units_stay_bound(self):
        cases = [
            (['Giá chỉ còn 100 yên thôi'], [15, 15], '100 yên'),
            (['Cân nặng khoảng 3,5 kg đấy'], [16, 16], '3,5 kg'),
            (['Tăng thêm 12.5% rồi đó'], [14, 14], '12.5%'),
            (['Phí chỉ $20 thôi nha'], [13, 13], '$20'),
            (['Sau 3 tháng quay lại'], [12, 12], '3 tháng'),
            (['Rác thải thế kỷ 21 luôn'], [14, 14], 'kỷ 21'),
        ]
        js_cases = [{'paragraphs': p, 'widths': w} for p, w, _ in cases]
        js_out = self.run_js({'wraps': js_cases})['wraps']
        for (p, w, must_keep), js_res in zip(cases, js_out):
            py_res = wrap_scored(p, w, len)
            self.assertIsNotNone(py_res)
            self.assertTrue(any(must_keep in ln for ln in py_res[1]), f'{must_keep!r} split in {py_res[1]}')
            self.assertEqual(py_res[1], js_res['lines'])
            self.assertAlmostEqual(py_res[0], js_res['cost'], places=6)

    def test_foreign_names_hyphens_and_multiword_terms_parity(self):
        cases = [
            (['Bữa tối với Goto Industries nhé'], [20, 20], 'Goto Industries'),
            (['Gặp anh Jean-Luc hôm nay'], [16, 16], 'Jean-Luc'),
            (['Hôm nay bà Ouchi đã khỏi'], [17, 17], 'bà Ouchi'),
            (['Mời đến để phục vụ hôm nay'], [16, 16], 'phục vụ'),
        ]
        js_out = self.run_js({'wraps': [{'paragraphs': p, 'widths': w} for p, w, _ in cases]})['wraps']
        for (p, w, must_keep), js_res in zip(cases, js_out):
            py_res = wrap_scored(p, w, len)
            self.assertIsNotNone(py_res)
            self.assertTrue(any(must_keep in ln for ln in py_res[1]), f'{must_keep!r} split in {py_res[1]}')
            self.assertEqual(py_res[1], js_res['lines'])
            self.assertAlmostEqual(py_res[0], js_res['cost'], places=6)

    def test_unicode_nfc_and_nfd_produce_identical_breaks_in_python_and_es3(self):
        nfc = 'Mời đến để phục vụ hôm nay'
        nfd = unicodedata.normalize('NFD', nfc)
        self.assertNotEqual(nfc, nfd)
        # Measure by NFC length so width metric itself is identical while strings are NFC vs NFD
        py_nfc = wrap_scored([nfc], [16, 16], lambda s: len(unicodedata.normalize('NFC', s)))
        py_nfd = wrap_scored([nfd], [16, 16], lambda s: len(unicodedata.normalize('NFC', s)))
        self.assertEqual([unicodedata.normalize('NFC', l) for l in py_nfd[1]], py_nfc[1])
        self.assertAlmostEqual(py_nfd[0], py_nfc[0], places=6)

        # Verify ES3 also recognizes NFD Vietnamese compounds identically when given NFD tokens
        nfd_pair = unicodedata.normalize('NFD', 'Đi cảm ơn nhé')
        py_nfd_len = wrap_scored([nfd_pair], [14, 14], len)
        js_nfd_len = self.run_js({'wraps': [{'paragraphs': [nfd_pair], 'widths': [14, 14]}]})['wraps'][0]
        self.assertEqual(py_nfd_len[1], js_nfd_len['lines'])
        self.assertAlmostEqual(py_nfd_len[0], js_nfd_len['cost'], places=6)

    def test_intentional_standalone_particle_vs_stranded_particle_and_manual_breaks(self):
        # 1) Intentional short standalone particle utterances stay clean
        short1 = wrap_scored(['Vâng ạ.'], [10], len)
        self.assertEqual(short1[1], ['Vâng ạ.'])
        short2 = wrap_scored(['Nhé!'], [10], len)
        self.assertEqual(short2[1], ['Nhé!'])

        # 2) Stranded final particle on >=3-word utterance prefers balanced wrap avoiding orphan "mà!!"
        stranded = wrap_scored(['Đó là Taiichi mà!!'], [12, 12], len)
        self.assertNotEqual(stranded[1][-1], 'mà!!')

        # 3) Manual line breaks (authored paragraphs) are strictly hard constraints
        manual = plan_layout(
            rect_shape([0, 0, 220, 180]),
            ['Nghị sĩ Fujiwara', 'đến để phục vụ'],
            lambda s: len(s) * 0.5,
            1.15,
            {'min': 12, 'max': 24, 'leading': 1.2, 'autoLayout': True},
        )
        self.assertIsNotNone(manual)
        self.assertEqual(manual['lines'][0], 'Nghị sĩ Fujiwara')
        self.assertEqual(manual['lines'][1], 'đến để phục vụ')

        js_plan = self.run_js({
            'plans': [{
                'shape': rect_shape([0, 0, 220, 180]),
                'paragraphs': ['Nghị sĩ Fujiwara', 'đến để phục vụ'],
                'ref': 1.15,
                'options': {'min': 12, 'max': 24, 'leading': 1.2, 'autoLayout': True},
            }]
        })['plans'][0]
        self.assertEqual(manual['lines'], js_plan['lines'])
        self.assertAlmostEqual(manual['size'], js_plan['size'], places=6)

    def test_very_narrow_balloon_never_fails_due_to_soft_semantic_penalties(self):
        # Width 8 cannot fit "phục vụ" (7) + anything, and width 5 forces splitting "phục | vụ".
        # Soft penalties must STILL return a valid fit (never None or overflow!).
        narrow = wrap_scored(['phục vụ hôm nay'], [5, 5, 5, 5], len)
        self.assertIsNotNone(narrow)
        self.assertTrue(all(len(ln) <= 5 for ln in narrow[1]))
        self.assertEqual(' '.join(narrow[1]), 'phục vụ hôm nay')

        # Tight balloon plan_layout with lineCount override strictly honors lineCount
        plan_lc = plan_layout(
            rect_shape([0, 0, 140, 220]),
            ['Nghe nói đầu bếp đặc biệt đến để phục vụ hôm nay.'],
            lambda s: len(s) * 0.5,
            1.15,
            {'min': 10, 'max': 30, 'leading': 1.1, 'lineCount': 4},
        )
        self.assertIsNotNone(plan_lc)
        self.assertEqual(len(plan_lc['lines']), 4)

        js_out = self.run_js({
            'wraps': [{'paragraphs': ['phục vụ hôm nay'], 'widths': [5, 5, 5, 5]}],
            'plans': [{
                'shape': rect_shape([0, 0, 140, 220]),
                'paragraphs': ['Nghe nói đầu bếp đặc biệt đến để phục vụ hôm nay.'],
                'ref': 1.15,
                'options': {'min': 10, 'max': 30, 'leading': 1.1, 'lineCount': 4},
            }],
        })
        self.assertEqual(narrow[1], js_out['wraps'][0]['lines'])
        self.assertEqual(plan_lc['lines'], js_out['plans'][0]['lines'])
        self.assertAlmostEqual(plan_lc['size'], js_out['plans'][0]['size'], places=6)

        # Verify page_size_cap and layout_candidates ranking remain intact
        self.assertEqual(page_size_cap([24, 30, 50], 1.25, 12), 1.25 * 30)
        cands = layout_candidates(
            rect_shape([0, 0, 200, 180]),
            ['Mời đến để phục vụ hôm nay nhé!'],
            lambda s: len(s) * 0.5,
            1.15,
            {'min': 10, 'max': 30, 'leading': 1.1, 'autoLayout': True},
        )
        self.assertTrue(len(cands) >= 1)
        self.assertEqual([c['selectionScore'] for c in cands], sorted(c['selectionScore'] for c in cands))

    def test_final_particle_not_double_counted_and_convex_size_guard_parity(self):
        # 1) Verify <=3-char final particle ("nhé.") carries the SAME uniform total
        #    semantic penalty as a >3-char final particle ("thôi.") — NO double-counting
        #    with the +0.50 single-word short-row orphan penalty.
        short_p = wrap_scored(['Đi ăn cơm nhé.'], [10, 4], lambda s: len(s))
        long_p = wrap_scored(['Đi ăn cơm thôi.'], [10, 5], lambda s: len(s))
        self.assertIsNotNone(short_p)
        self.assertIsNotNone(long_p)
        self.assertEqual(short_p[1], ['Đi ăn cơm', 'nhé.'])
        self.assertEqual(long_p[1], ['Đi ăn cơm', 'thôi.'])
        # Both rows have near-zero rag and identical w_part=0.65 total semantic cost
        # (scaled by quality_scale=0.80 -> 0.52), not 0.65 + 0.50 = 1.15!
        self.assertLess(abs(short_p[0] - long_p[0]), 0.02)

        # 2) Verify convex soft size guard resists unnecessary ~9% shrink on tapered
        #    oval balloon when full size keeps compound "ăn vạ" intact, with Py<->JS parity.
        rows = []
        for y in range(280):
            t = (y - 140) / 140.0
            hw = max(25.0, 96.0 * (1.0 - t * t) ** 0.5)
            rows.append([y, round(130.0 - hw, 2), round(130.0 + hw, 2)])
        oval = {'box': [34, 0, 192, 280], 'center': [130, 140], 'rows': rows}
        text = ['Nào, đừng ăn vạ nữa.']
        opts = {'min': 24, 'max': 58, 'leading': 1.05, 'autoLayout': True, 'sparseFill': .18, 'sparseBoost': 1.12}
        py_plan = plan_layout(oval, text, lambda s: len(s) * 0.5, 1.15, dict(opts))
        self.assertIsNotNone(py_plan)
        self.assertFalse(
            any(py_plan['lines'][i].endswith('ăn') and py_plan['lines'][i + 1].startswith('vạ')
                for i in range(len(py_plan['lines']) - 1)),
            f'Compound "ăn vạ" should stay intact: {py_plan["lines"]}',
        )
        js_out = self.run_js({
            'wraps': [
                {'paragraphs': ['Đi ăn cơm nhé.'], 'widths': [10, 4]},
                {'paragraphs': ['Đi ăn cơm thôi.'], 'widths': [10, 5]},
            ],
            'plans': [{'shape': oval, 'paragraphs': text, 'ref': 1.15, 'options': opts}],
        })
        self.assertEqual(short_p[1], js_out['wraps'][0]['lines'])
        self.assertAlmostEqual(short_p[0], js_out['wraps'][0]['cost'], places=6)
        self.assertEqual(long_p[1], js_out['wraps'][1]['lines'])
        self.assertAlmostEqual(long_p[0], js_out['wraps'][1]['cost'], places=6)
        js_plan = js_out['plans'][0]
        self.assertEqual(py_plan['lines'], js_plan['lines'])
        self.assertAlmostEqual(py_plan['size'], js_plan['size'], places=6)
        self.assertAlmostEqual(py_plan['selectionScore'], js_plan['score'], places=6)

    def test_paragraph_text_float_dust_tolerance_and_real_reflow_rejection(self):
        self.assertIsNotNone(NODE, 'Node.js is required for JSX paragraphText test')
        probe = r"""
const fs = require('fs'), vm = require('vm');
const ctx = {
  TextType: { PARAGRAPHTEXT: 'PARAGRAPHTEXT', POINTTEXT: 'POINTTEXT' },
  UnitValue: (v, u) => ({ value: v, unit: u, as: () => v }),
};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync('scripts/core.jsxinc', 'utf8'), ctx);
function makeLayer(beforeBox, afterBox) {
  let switched = false;
  const uv = v => ({ as: () => v });
  return {
    translated: null,
    textItem: {
      contents: 'A\rB',
      set kind(v) { if (v === 'PARAGRAPHTEXT') switched = true; },
    },
    get bounds() {
      const b = switched ? afterBox : beforeBox;
      return b.map(uv);
    },
    translate(dx, dy) { this.translated = [dx.value, dy.value]; },
  };
}
const results = {};
for (const [name, afterBox] of [
  ['dust_w', [100, 200, 478.00000000000045, 472]],
  ['dust_h', [100, 200, 477, 473.00000000000023]],
  ['reflow_w', [100, 200, 482, 472]],
  ['reflow_h', [100, 200, 477, 512]],
]) {
  const layer = makeLayer([100, 200, 477, 472], afterBox);
  try {
    ctx.MTA.paragraphText(layer, [90, 180, 400, 320], 48, 300);
    results[name] = { ok: true, translated: layer.translated };
  } catch (e) {
    results[name] = { ok: false, error: String(e.message || e) };
  }
}
console.log(JSON.stringify(results));
"""
        res = subprocess.run([NODE, '-e', probe], capture_output=True, text=True, cwd=ROOT, check=True)
        out = json.loads(res.stdout)
        self.assertTrue(out['dust_w']['ok'], out['dust_w'])
        self.assertTrue(out['dust_h']['ok'], out['dust_h'])
        self.assertFalse(out['reflow_w']['ok'], out['reflow_w'])
        self.assertIn('đổi dòng', out['reflow_w']['error'])
        self.assertFalse(out['reflow_h']['ok'], out['reflow_h'])
        self.assertIn('đổi dòng', out['reflow_h']['error'])

    def test_diamond_silhouette_tapered_caps_and_new_compounds_parity(self):
        # 1) Newly added high-frequency Vietnamese 2-syllable compounds stay bound in Python & ES3.
        compound_cases = [
            (['Này ông già kia,'], [9, 9], 'Này ông'),
            (['Gặp lão già khó tính'], [13, 13], 'lão già'),
            (['Cơ sở trực thuộc tập đoàn'], [17, 17], 'trực thuộc'),
            (['Thật đáng thương cho nó'], [16, 16], 'đáng thương'),
        ]
        js_wraps = self.run_js({'wraps': [{'paragraphs': p, 'widths': w} for p, w, _ in compound_cases]})['wraps']
        for (p, w, expected_sub), js_res in zip(compound_cases, js_wraps):
            py_res = wrap_scored(p, w, len)
            self.assertIsNotNone(py_res)
            self.assertTrue(any(expected_sub in ln for ln in py_res[1]), f'{expected_sub!r} missing in {py_res[1]}')
            self.assertEqual(py_res[1], js_res['lines'])
            self.assertAlmostEqual(py_res[0], js_res['cost'], places=6)

        # 2) Oval balloon plan_layout avoids anti-diamond / hourglass wraps and stays 100% Py<->JS identical.
        def make_oval(w, h):
            cx, cy = w / 2.0, h / 2.0
            rx, ry = w * 0.46, h * 0.46
            rows = []
            for y in range(h):
                t = max(-0.999, min(0.999, (y - cy) / ry))
                hw = max(18.0, rx * (1.0 - t * t) ** 0.5)
                rows.append([y, round(cx - hw, 2), round(cx + hw, 2)])
            return {'box': [int(cx - rx), int(cy - ry), int(2 * rx), int(2 * ry)], 'center': [cx, cy], 'rows': rows}

        oval_small = make_oval(180, 220)
        oval_tall = make_oval(220, 320)
        opts = {'min': 16, 'max': 46, 'leading': 1.12, 'autoLayout': True, 'sparseFill': .18, 'sparseBoost': 1.12}
        plan_cases = [
            (oval_small, ['Về nhà mau lên!']),
            (oval_small, ['Này ông già kia,']),
            (oval_tall, ['Cứ để ta ở đây cho tới khi Akari gật đầu.']),
        ]
        js_plans = self.run_js({
            'plans': [{'shape': sh, 'paragraphs': txt, 'ref': 1.15, 'options': opts} for sh, txt in plan_cases]
        })['plans']
        for (sh, txt), js_p in zip(plan_cases, js_plans):
            py_p = plan_layout(sh, txt, lambda s: len(s) * 0.5, 1.15, dict(opts))
            self.assertIsNotNone(py_p)
            self.assertEqual(py_p['lines'], js_p['lines'])
            self.assertAlmostEqual(py_p['size'], js_p['size'], places=6)
            self.assertAlmostEqual(py_p['axis'], js_p['axis'], places=6)
            self.assertAlmostEqual(py_p['baseline'], js_p['baseline'], places=6)
            self.assertAlmostEqual(py_p['selectionScore'], js_p['score'], places=6)
            # Never produce an hourglass 3-line block where middle line is narrower than BOTH top and bottom!
            if len(py_p['lines']) == 3:
                w0, w1, w2 = [len(ln) for ln in py_p['lines']]
                self.assertFalse(w1 < w0 and w1 < w2, f'Hourglass 3-line wrap detected: {py_p["lines"]}')

        # 3) scripts/core.jsxinc regionShape uses room_shape automatically when present.
        probe = r"""
const fs = require('fs'), vm = require('vm');
const ctx = {};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync('scripts/core.jsxinc', 'utf8'), ctx);
const reg = {
  safe: [10, 10, 100, 100],
  shape: { box: [10, 10, 100, 100], center: [60, 60], rows: [[60, 10, 110]] },
  room_shape: { box: [12, 12, 92, 94], center: [58, 59], rows: [[59, 14, 102]] },
};
console.log(JSON.stringify(ctx.MTA.regionShape(reg, { multiLobe: false })));
"""
        res = subprocess.run([NODE, '-e', probe], capture_output=True, text=True, cwd=ROOT, check=True)
        chosen = json.loads(res.stdout)
        self.assertEqual(chosen['box'], [12, 12, 92, 94])


if __name__ == '__main__':
    unittest.main()
