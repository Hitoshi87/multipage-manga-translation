import unittest
from unittest.mock import patch

import cv2
import numpy as np

from manga_ai import engine, koharu_highres as k


def rect(x, y, w, h, **extra):
    return dict(box=[x, y, w, h], confidence=.9, polygons=[
        [[x,y], [x+w-1,y], [x+w-1,y+h-1], [x,y+h-1]]], **extra)


class HighResTests(unittest.TestCase):
    def test_top_title_keeps_review_gate_and_deduplicates(self):
        title = rect(100, 40, 240, 20, ambiguous_sfx=False)
        title['polygons'] = [rect(x, 42, 15, 16)['polygons'][0] for x in range(105,330,22)]
        for score in (.19, .46):
            page = dict(text=[dict(title, confidence=score)], balloon=[], sfx=[])
            added = k.extra_regions(page, [], (700, 1000))
            self.assertEqual(len(added), 1)
            self.assertEqual(added[0]['proposal_model'], 'koharu_highres')
            self.assertEqual(added[0]['ocr_status'], 'unconfirmed')
            self.assertFalse(added[0]['auto_clean'])
            self.assertFalse(added[0]['_mask'].any())
            self.assertFalse(k.extra_regions(page, added, (700, 1000)))

    def test_title_exception_rejects_rules_footer_sfx_and_weak_body(self):
        for x,y,w,h,count,score,sfx in [
            (100,40,240,20,1,.9,False), (100,40,240,20,6,.17,False),
            (100,40,240,10,6,.7,False), (100,945,240,20,6,.9,False),
            (100,40,240,20,6,.7,True), (100,480,240,20,6,.24,False),
            (100,40,50,15,3,.28,False),
        ]:
            item = rect(x,y,w,h,ambiguous_sfx=sfx)
            item.update(confidence=score, polygons=[
                rect(x+i*w//count, y, w//count-1, h)['polygons'][0] for i in range(count)])
            with self.subTest(box=item['box'], score=score, sfx=sfx):
                self.assertFalse(k.extra_regions(dict(text=[item], balloon=[]), [], (700,1000)))

    def test_weak_text_is_not_general_page_evidence(self):
        masks = np.full((3, 400, 400), -1, np.float32)
        for x in range(50,185,20):
            masks[:, 10:18, x:x+11] = 1
            masks[:, 190:198, x:x+11] = 1
        raw = dict(labels=[0,0,0], scores=[.19,.19,.19], masks=masks,
                   boxes=[[.3,.035,.36,.025],[.3,.485,.36,.025],[.3,.075,.36,.02]])
        page = k.decode(raw, 300, 400)
        self.assertEqual([t['box'] for t in page['text']], [[48,9,144,10]])
        self.assertEqual(len(k.extra_regions(page, [], (300,400))), 1)

    def test_crop_square_padding_filter_duplicate_and_sfx(self):
        raw = dict(labels=[0, 0, 1, 2, 3], scores=[.9]*5, masks=np.ones((5, 48, 48)),
                   boxes=[[.25,.5,.2,.3]]*3 + [[.85,.5,.2,.2], [.5,.5,1.,1.]])
        page = k.decode(raw, 100, 200)
        self.assertEqual(page['duplicates'], 1)
        self.assertEqual(page['text'][0]['box'], [30, 70, 40, 60])
        self.assertEqual(page['panel'][0]['box'], [0, 0, 100, 200])
        self.assertFalse(page['balloon'])
        self.assertTrue(page['text'][0]['ambiguous_sfx'])
        self.assertFalse(k.extra_regions(page, []))

    def test_new_region_is_never_clean_proof(self):
        page = dict(text=[rect(10,10,25,50,ambiguous_sfx=False),
                          rect(105,30,30,40,ambiguous_sfx=False)], balloon=[], sfx=[])
        regions = [rect(5,5,40,80)]
        added = k.extra_regions(page, regions)
        self.assertEqual(len(added), 1)
        self.assertFalse(added[0]['auto_clean'])
        self.assertFalse(added[0]['_mask'].any())
        self.assertTrue(engine.clean_block_reason({}, added[0]))
        added[0]['id'] = 'B001'
        mask = k.protected_pixels(dict(width=150,height=100,regions=added,koharu_highres=page), {'B001'})
        self.assertTrue(mask[30:70,105:135].all())

    def test_neighbor_mask_is_local_and_preserves_target_and_original(self):
        rgb = np.full((60,80,3), 239, np.uint8)
        rgb[20:40,20:60] = 10
        page = dict(text=[rect(30,30,28,20,owner='A'), rect(55,30,15,20,owner='B')], sfx=[])
        region = dict(id='A', box=[10,10,80,60])
        self.assertIs(k.ocr_input(rgb, {}, region), rgb)
        out = k.ocr_input(rgb, {'koharu_highres':page}, region)
        self.assertTrue((out[20:40,20:48] == 10).all())
        self.assertTrue((out[20:40,50:60] == 239).all())
        self.assertTrue((rgb[20:40,50:60] == 10).all())
        region['id'] = 'C'
        self.assertIs(k.ocr_input(rgb, {'koharu_highres':page}, region), rgb)

    def test_ink_conflict_blocks_even_forced_clean(self):
        region = dict(id='B001', box=[0,0,90,80], auto_clean=True, warnings=[],
                      _mask=np.ones((80,90), np.uint8))
        page = dict(text=[], sfx=[rect(30,40,12,15)], balloon=[])
        k.annotate(page, [region], np.zeros((80,90,3), np.uint8))
        self.assertFalse(region['auto_clean'])
        self.assertIn('SFX', engine.clean_block_reason({}, region))

    def test_rooms_require_a_neck_in_both_directions(self):
        for transpose in (False, True):
            mask = np.zeros((200,100), np.uint8)
            for y in (53,147):
                cv2.circle(mask, (50,y), 49, 255, -1)
            if transpose:
                mask = mask.T.copy()
            contour = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0][0]
            h,w = mask.shape
            balloon = dict(box=[0,0,w,h], polygons=[contour.reshape(-1,2).tolist()])
            pair = [rect(*( (y,39) if transpose else (39,y) ),22,22,owner=name)
                    for y,name in [(40,'a'),(135,'b')]]
            rooms = k.split_rooms(balloon, pair)
            self.assertEqual(set(rooms), {'a','b'})
            axis = 0 if transpose else 1
            self.assertLess(rooms['a']['center'][axis], rooms['b']['center'][axis])
            self.assertEqual(k.split_rooms(rect(0,0,w,h), pair), {})

    def test_missing_or_cancelled_worker_cannot_silently_fall_back(self):
        with self.assertRaises(engine.Cancelled):
            k.detect(None, lambda: True)
        with patch.object(k, 'PYTHON') as runtime:
            runtime.is_file.return_value = False
            with self.assertRaisesRegex(RuntimeError, 'setup_koharu_highres'):
                k.detect(None)

    def test_panel_inpaint_does_not_split_crossing_text_or_touch_background(self):
        rgb = np.zeros((125,220,3), np.uint8)
        mask = np.zeros(rgb.shape[:2], np.uint8)
        mask[15:30,15:30] = 255
        mask[60:65,98:116] = 255
        calls = []

        def fake(crop, support, cancel):
            calls.append((crop.shape[:2], int(np.count_nonzero(support))))
            return np.full_like(crop, 100)

        page = dict(panel=[rect(0,0,104,120), rect(110,0,110,120)])
        result = k.panel_inpaint(rgb, mask, page, fake, None)
        self.assertEqual(calls, [((120,104),225), ((125,220),90)])
        self.assertTrue((result[mask > 0] == 100).all())
        self.assertFalse(result[mask == 0].any())
        self.assertFalse(rgb.any())

    def test_baberu_suggestion_waits_for_editor_before_translation(self):
        import tempfile
        from pathlib import Path
        from PIL import Image
        from manga_ai.io import write_json
        from manga_ai.translation import service

        page = dict(text=[rect(5,10,36,20,ambiguous_sfx=False)], balloon=[], sfx=[], panel=[])
        regions = k.extra_regions(page, [])
        regions[0]['id'] = 'B001'
        regions[0].pop('_mask')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / 'project.json'
            scan = root / 'manifest.json'
            Image.new('RGB', (64,64), 'white').save(root/'original.png')
            write_json(scan, dict(schema=1,width=64,height=64,lang='eng',
                                  regions=regions,koharu_highres=page))
            service.index_page(project, scan, 'page', 1)
            with patch('manga_ai.baberu_ocr.read', return_value='ABC'):
                service.auto_ocr_page(project, 'page')
            segment = service.load(project)['pages'][0]['segments'][0]
            self.assertEqual(segment['source_status'], 'blocked_source')
            self.assertIsNone(segment['jp'])
            self.assertEqual(segment['ocr_review'], dict(reason='highres_proposal', candidate='ABC'))


class HighResSpeedAndReadingTests(unittest.TestCase):
    def test_text_metrics_ignore_punctuation_keep_missing_and_variant_characters(self):
        from scripts.benchmark_ocr import text_metrics
        rows = [dict(reference='…', output='123'), dict(reference='Ａ２！', output='A 2'),
                dict(reference='専門店', output='專店'), dict(reference='花', output='')]
        self.assertIsNone(text_metrics(rows[:1], 'output')['cer'])
        self.assertEqual(text_metrics(rows, 'output'), dict(
            edits=3, reference_characters=6, cer=.5, regions_scored=3, regions_with_errors=2))

    def test_canvas_matches_square_letterbox(self):
        for h, w in [(53, 17), (1401, 2061)]:
            rgb = np.random.default_rng(7).integers(0, 256, (h, w, 3), np.uint8)
            scale = 1920 / max(w, h)
            a,b = round(w*scale), round(h*scale)
            canvas = k._canvas(rgb)
            expected = cv2.resize(rgb, (a,b), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)
            np.testing.assert_array_equal(canvas[:b,:a], expected)
            self.assertTrue((canvas[b:] == 255).all() and (canvas[:,a:] == 255).all())

    def test_reuse_runs_every_page_and_cancellation_evicts_worker(self):
        from unittest.mock import Mock
        from manga_ai.worker_daemon import release_models
        self.addCleanup(k.release_worker)
        with patch.object(k, 'PYTHON') as python, patch.object(k, 'WEIGHTS') as weights, \
                patch.object(k, 'sha256_file', return_value=k.SHA256), patch.object(k, '_Worker') as create, \
                patch.object(k.threading, 'Timer'):
            python.is_file.return_value = weights.is_file.return_value = True
            warm = Mock(timer=None)
            warm.proc.poll.return_value = None
            warm.run.side_effect = [{}, {}, engine.Cancelled('test')]
            create.return_value = warm
            self.assertFalse(k.detect('a')['warm_worker'])
            self.assertTrue(k.detect('b')['warm_worker'])
            with self.assertRaises(engine.Cancelled):
                k.detect('c')
            self.assertEqual([call.args[0] for call in warm.run.call_args_list], ['a','b','c'])
            self.assertEqual(create.call_count, 1)
            warm.close.assert_called_once()
            fresh = Mock(timer=None)
            fresh.run.return_value = {}
            create.return_value = fresh
            self.assertFalse(k.detect('d')['warm_worker'])
            release_models(keep_stage='clean')
            fresh.close.assert_called_once()

    def test_ocr_rejects_unrelated_or_truncated_hypothesis(self):
        from manga_ai.ocr_highres import _pick
        first = ('古いレストラン', .46, 'base')
        self.assertEqual(_pick(first, [('２０２５年２月',.01,'contrast'),
                                       ('レスト',.02,'lines')], True), first)
        candidate = ('新いレストラン',.08,'deskew')
        self.assertEqual(_pick(first,[candidate], True), candidate)
        self.assertEqual(_pick(first,[(candidate[0], .45, 'lines')], True), first)

    def test_deskew_preserves_corners_and_reads_columns_right_to_left(self):
        from manga_ai.ocr_highres import _bands, _rotate
        im = np.full((120,62,3),255,np.uint8)
        im[6:-6,5:22] = 0
        im[6:-6,38:55] = 90
        bands = _bands(im, 17)
        self.assertEqual([b.min() for b in bands], [90,0])
        turned = _rotate(im, -17, 255)
        self.assertGreater(turned.shape[1], im.shape[1])
        self.assertGreater(turned.shape[0], im.shape[0])
        self.assertLess(abs(int((turned[:,:,0]<150).sum())-int((im[:,:,0]<150).sum())), 50)

    def test_standard_manifest_keeps_original_ocr_call(self):
        from manga_ai.ocr_highres import read_region
        from unittest.mock import Mock
        read = Mock(return_value='  夕方 ')
        rgb = np.full((30,10,3),255,np.uint8)
        crop, text, trace = read_region(rgb, {'lang':'jpn_vert'}, {}, read)
        read.assert_called_once_with(rgb, cancel=None)
        self.assertIs(crop,rgb)
        self.assertEqual(text,'夕方')
        self.assertIsNone(trace)

    def test_long_reversed_sign_needs_clear_gap_and_both_halves(self):
        from manga_ai.ocr_highres import _halves
        sign = np.zeros((260,40,3),np.uint8)
        sign[10:120,5:30] = 255
        sign[140:245,5:30] = 255
        first, second = _halves(sign, 0)
        self.assertEqual(int(first.min()),0)
        self.assertEqual(int(second.max()),255)
        self.assertEqual(len(_halves(sign.transpose(1,0,2), 0)),2)
        sign[120:140,15:25] = 255
        self.assertFalse(_halves(sign,0))


class JapanesePrintTests(unittest.TestCase):
    def test_small_heading_overlaps_large_line_without_cutting_strokes(self):
        from manga_ai.ocr_print import small_heading
        sign = np.full((140,360,3),255,np.uint8)
        for x in (12,69):
            sign[10:48,x:x+39] = 0
        for x,y in ((12,57),(125,58),(229,42)):
            sign[y:y+73,x:x+61] = 0
        upper, lower = small_heading(sign,80)
        self.assertEqual(np.count_nonzero(upper==0), 2*38*39*3)
        self.assertEqual(np.count_nonzero(lower==0), 3*73*61*3)
        self.assertEqual(small_heading(sign[55:],80), [])

    def test_heading_must_agree_with_both_verifier_and_full_body(self):
        from unittest.mock import Mock
        from manga_ai.ocr_print import recover_lines
        lines = [np.zeros((50,96,3),np.uint8)]*2
        base = ('北の店',.81,'base')
        def attempt(first, second, vote):
            score = Mock(side_effect=[(first,.54,'a'),(second,.13,'b'),(vote,.44,'c')])
            return recover_lines(base, lines, score, review=True)
        self.assertEqual(attempt('料理','北の店','料理'),('料理\n北の店','heading'))
        self.assertIsNone(attempt('料理','北の店','料亭'))
        self.assertIsNone(attempt('料理','西の店','料理'))

    def test_columns_keep_order_and_require_a_witness(self):
        from manga_ai.ocr_print import split_print, recover_columns
        body = np.full((250,110,3),255,np.uint8)
        body[16:210,15:38] = 20
        body[16:210,61:94] = 80
        self.assertEqual([b.min() for b in split_print(body,30)], [80,20])
        parts = [('第一行',.1,'a'),('第二行',.1,'b')]
        self.assertEqual(recover_columns(parts,('第二行',.15,'base'),['第二行']),'第一行\n第二行')
        self.assertIsNone(recover_columns(parts,('無関係',.7,'base'),['無関係']))
        self.assertIsNone(recover_columns(parts+[('第三行',.9,'c')],('第二行',.8,'base'),['第二行']))

    def test_perspective_requires_supported_corners(self):
        from manga_ai.ocr_print import rectify
        image = np.full((120,230,3),255,np.uint8)
        self.assertIsNone(rectify(image))
        cv2.fillConvexPoly(image,np.int32([[10,10],[220,21],[192,110],[4,96]]), (8,8,8))
        result = rectify(image)
        self.assertIsNotNone(result)
        self.assertTrue((result[0]==255).all())
        self.assertTrue((result[20:-20,20:-20]<50).all())

    def test_name_needs_exact_crop_vote_and_unique_project_spelling(self):
        from manga_ai.ocr_print import name_votes, glossary_names
        state = dict(profiles=[dict(values=dict(glossary='東京 → Tokyo')),
                               dict(values=dict(glossary='田中 → Tanaka'))])
        names = glossary_names(state)
        self.assertEqual(names, ('田中',))
        self.assertEqual(name_votes('田仲さん',['田中さん'],names),'田中さん')
        self.assertEqual(name_votes('田仲さん',['田中くん'],names),'田仲さん')
        self.assertEqual(name_votes('田仲さん',['田中さん'],('田仲','田中')),'田仲さん')
        self.assertEqual(name_votes('田仲さん',['田中さん','田村さん'],('田村','田中')),'田仲さん')

    def test_sign_conflicting_or_missing_evidence_does_not_rewrite(self):
        from manga_ai.ocr_print import check_sign, check_roman_sign
        im = np.full((120,300,3),255,np.uint8)
        with patch('manga_ai.ocr_print._independent',side_effect=['石田商会','寺田商会']):
            self.assertEqual(check_sign('让田商会',im,im,None),'让田商会')
        with patch('manga_ai.ocr_print._independent',return_value='石田商会'):
            self.assertEqual(check_sign('让田商会',im,im,None),'石田商会')
        with patch('manga_ai.ocr_print._independent',return_value=''):
            self.assertEqual(check_roman_sign(im,'TOKYO NORTH',None),'TOKYO NORTH')

    def test_missing_kanji_needs_both_readings(self):
        from manga_ai.ocr_print import verify_body
        image = np.full((120,120,3),255,np.uint8)
        region = dict(box=[0,0,120,120],ocr_method='base',source='旅の東京駅前')
        target = dict(box=[5,5,110,110])
        base = ('旅の─京駅前',.04,'base')
        with patch('manga_ai.ocr_print._independent',return_value='旅の東京駅前'):
            self.assertEqual(verify_body(image,region,target,base,None,None),('旅の東京駅前','kanji_vote'))
        with patch('manga_ai.ocr_print._independent',return_value='旅の北京駅前'):
            self.assertIsNone(verify_body(image,region,target,base,lambda *_:base,None))

    def test_shortening_needs_exact_reference(self):
        from manga_ai.ocr_print import verify_body
        image = np.full((120,120,3),255,np.uint8)
        region = dict(box=[0,0,120,120],ocr_method='base',source='おはよう')
        target = dict(box=[5,5,110,110])
        base = ('おはようい',.25,'base')
        def score(*args):
            return 'おはよう',.015,'inner'
        self.assertEqual(verify_body(image,region,target,base,score,None),('おはよう','edge_vote'))
        region['source'] = 'おはよ'
        self.assertIsNone(verify_body(image,region,target,base,score,None))

    def test_vertical_caption_dash_requires_geometry_and_reference(self):
        from manga_ai.ocr_print import end_rule
        image = np.full((280,60,3),255,np.uint8)
        r = dict(box=[0,0,60,280],source='北 山 |',ocr_method='base')
        self.assertIsNone(end_rule(image,r,r,'北山ーー',None,None))
        image[169:275,29:32] = 0
        self.assertEqual(end_rule(image,r,r,'北山ーー',None,None),('北山──','caption_rule'))
        self.assertIsNone(end_rule(image,r,r,'コーヒー',None,None))
        image[182:275,10:22] = 0
        self.assertIsNone(end_rule(image,r,r,'北山ーー',None,None))

    def test_dark_panel_and_two_vertical_columns(self):
        from manga_ai.ocr_print import reverse_panel, paired_columns
        page = np.full((320,200,3),255,np.uint8)
        self.assertIsNone(reverse_panel(page))
        page[10:290,52:146] = 20
        page[30:245,63:87] = 250
        page[30:190,110:134] = 250
        inverse = reverse_panel(page)
        self.assertTrue((inverse[0]==255).all())
        bands = paired_columns(inverse,32)
        self.assertEqual(len(bands),2)
        self.assertLess(len(bands[0]),len(bands[1]))

    def test_dense_groups_use_empty_gutters_only(self):
        from manga_ai.ocr_print import dense_columns
        img = np.full((200,240,3),255,np.uint8)
        for i in range(6):
            img[20:170,10+i*40:38+i*40] = 10+i*10
        self.assertEqual([int(x.min()) for x in dense_columns(img,30)], [40,10])
        img[30:100,:,:] = 0
        self.assertFalse(dense_columns(img,30))

    def test_disputed_variant_requires_two_votes(self):
        from manga_ai.ocr_print import variant_vote
        img = np.full((200,60,3),255,np.uint8)
        region = dict(box=[0,0,60,200])
        with patch('manga_ai.ocr_print.vertical_votes',return_value=['図書館','国書館']):
            self.assertIsNone(variant_vote(img,region,region,'國書館',None))
        with patch('manga_ai.ocr_print.vertical_votes',return_value=['国書館','国書館']):
            self.assertEqual(variant_vote(img,region,region,'國書館',None),'国書館')

    def test_glossary_names_supports_vietnamese_uppercase_initials(self):
        from manga_ai.ocr_print import glossary_names
        state = dict(profiles=[dict(values=dict(
            glossary='味沢 → Ajisawa\n大黒 → Đại Hắc\n東山 -> Đông Sơn\n料理 -> món ăn'))])
        self.assertEqual(glossary_names(state), ('味沢', '大黒', '東山'))

    def test_ocr_input_shape_mismatch_and_list_selected_are_safe(self):
        page = dict(text=[rect(10, 10, 20, 20, owner='A'), rect(35, 10, 15, 20, owner='B')], sfx=[])
        region = dict(id='A', box=[0, 0, 60, 40])
        clipped = np.full((35, 60, 3), 255, np.uint8)
        self.assertIs(k.ocr_input(clipped, {'koharu_highres': page}, region), clipped)
        mask = k.protected_pixels(dict(width=60, height=40, regions=[region], koharu_highres=page), ['A'])
        self.assertTrue(mask[10:30, 35:50].all())

    def test_warm_worker_skips_redundant_weight_hashing(self):
        from unittest.mock import Mock
        self.addCleanup(k.release_worker)
        with patch.object(k, 'PYTHON') as python, patch.object(k, 'WEIGHTS') as weights, \
                patch.object(k, 'sha256_file', return_value=k.SHA256) as hashed, \
                patch.object(k, '_Worker') as create, patch.object(k.threading, 'Timer'):
            python.is_file.return_value = weights.is_file.return_value = True
            warm = Mock(timer=None)
            warm.proc.poll.return_value = None
            warm.run.side_effect = lambda *_: dict(panel=[], text=[], sfx=[], balloon=[])
            create.return_value = warm
            k.detect(np.zeros((16, 16, 3), np.uint8))
            k.detect(np.zeros((16, 16, 3), np.uint8))
            self.assertEqual(hashed.call_count, 1)
