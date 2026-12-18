"""Local pre-scan, without external weights, services or real manga."""
import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from manga_ai.io import write_json
from manga_ai.translation import visual_roles as vr, service, memory_workbench
from manga_ai.translation.scene_context import direct_address


def detection():
    return dict(characters=[[4, 40, 33, 80], [55, 35, 80, 80]], panels=[[0, 0, 100, 90]],
                texts=[[4, 5, 40, 34]], links=[[.94, .06]], features=[[1., 0.], [0., 1.]])


class RoleTests(unittest.TestCase):
    def hints(self, info=None, jp='すごい', **kw):
        row = dict(region_id='B001', jp=jp, box=[4, 5, 36, 29], **kw)
        data = vr.infer([row], info or detection(), [('a', [1, 0]), ('b', [0, 1])], {}, {})[0]
        return [(data['hints'][key] or {}).get('id') for key in ('speaker', 'addressee')]

    def test_single_panel_and_crowd(self):
        self.assertEqual(self.hints(), ['a', 'b'])
        info = detection()
        info['characters'].append([42, 38, 51, 65])
        self.assertEqual(self.hints(info), ['a', None])
        info['panels'] = [[0, 0, 90, 34], [0, 35, 95, 90]]
        self.assertEqual(self.hints(info), [None, None])

    def test_ambiguous_image_and_label(self):
        self.assertFalse(vr.identify([[1, 0]], [('x', [1, 0]), ('y', [1, 0])]))
        self.assertIsNone(direct_address('美緒さんが来た', {'美緒': {'mio'}}))
        self.assertIsNone(direct_address('美緒さん！', {'美緒': {'mio', 'other'}}))
        self.assertEqual(direct_address('いいか美緒さん', {'美緒': {'mio'}}), 'mio')
        self.assertIsNone(direct_address('「美緒さん！」', {'美緒': {'mio'}}))

    def test_non_dialogue(self):
        for kind in ('sfx', 'monologue', 'caption', 'narration'):
            self.assertEqual(self.hints(kind=kind), [None, None])
        for jp in ('……', '．．．', '「引用」'):
            self.assertEqual(self.hints(jp=jp), [None, None])

    def test_tip_direction_and_conflict(self):
        outline = [(0,0),(50,0),(50,35),(38,35),(32,50),(25,69),(20,50),(14,35),(0,35)]
        self.assertEqual(vr._tail(outline, [0,0,50,69], {0:[15,80,35,95]}), 0)
        self.assertIsNone(vr._tail(outline, [0,0,50,69], {0:[15,80,35,95],1:[19,98,35,112]}))


class VisualBridgeTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.project = self.root/'book.json'
        for i in (1, 2, 3):
            folder = self.root/str(i)
            folder.mkdir()
            Image.new('RGB', (100, 90), (i, i, i)).save(folder/'original.png')
            manifest = folder/'manifest.json'
            write_json(manifest, dict(schema=1, width=100, height=90, regions=[
                dict(id='B001', box=[4,5,36,29], safe=[5,6,32,22], fill=[255,255,255],
                     source='はい', auto_clean=False)]))
            page = service.index_page(self.project, manifest, f'{i:03}.png', i)['data']
            if i != 3:
                service.edit_source(self.project, page['segments'][0]['id'], 'はい', verified=True)
            write_json(vr.cache_file(self.root, page), dict(detection(), image_digest=page['image_digest']))
        self.call('register', create=True, volume=1, chapter=1, series='a', edition='ja', order_revision='1')

    def call(self, action, **options):
        return memory_workbench.dispatch(dict(project=str(self.project), action=action,
            settings={'binding':'memory.json','database':'series.sqlite3'}, editor='tester', **options))

    def scan(self, i):
        return self.call('visual_prescan', page_id=f'{i:03}.png')

    def set_name(self, i, n, name):
        return self.call('visual_reference', page_id=f'{i:03}.png', number=n, identity=name,
                         visual_revision=self.scan(i)['visual_revision'])

    def confirm(self, data):
        r = data['rows'][0]
        return self.call('roles', prescan_revision=data['revision'], visual_revision=data['visual_revision'],
                         page_id=r['page_id'], segment_id=r['segment_id'], source_revision=r['source_revision'],
                         previous_roles=[r['speaker'],r['addressee']], speaker='changed', addressee='b')

    def test_preview_is_editor_only_and_editable_with_revision(self):
        self.set_name(1, 1, 'a')
        self.set_name(1, 2, 'b')
        data = self.scan(2)
        self.assertTrue(Path(data['preview']).is_file())
        self.assertEqual(data['rows'][0]['hints']['speaker']['id'], 'a')
        self.assertFalse(data['rows'][0]['speaker'])
        self.assertNotIn('features', str(data))
        self.confirm(data)
        self.assertEqual(self.scan(2)['rows'][0]['speaker'], 'changed')
        with self.assertRaisesRegex(ValueError, 'Vai OCR'):
            self.confirm(data)
        strict = {'binding': 'memory.json', 'database': 'series.sqlite3', 'allow_unverified_context': False}
        strict_data = memory_workbench.dispatch(dict(project=str(self.project), action='visual_prescan',
                                                     settings=strict, editor='tester', page_id='003.png'))
        self.assertFalse(strict_data['rows'][0]['verified'])
        r3 = strict_data['rows'][0]
        with self.assertRaisesRegex(ValueError, 'OCR'):
            memory_workbench.dispatch(dict(project=str(self.project), action='roles', settings=strict, editor='tester',
                                           prescan_revision=strict_data['revision'], visual_revision=strict_data['visual_revision'],
                                           page_id=r3['page_id'], segment_id=r3['segment_id'], source_revision=r3['source_revision'],
                                           previous_roles=[r3['speaker'], r3['addressee']], speaker='changed', addressee='b'))

    def test_later_different_scope_and_protected_pages(self):
        self.set_name(2, 1, 'future')
        self.assertEqual(self.scan(1)['references'], 0)
        self.set_name(1, 1, 'first')
        binding = self.root/'memory.json'
        from manga_ai.io import read_json
        write_json(binding, dict(read_json(binding), edition='other'))
        self.assertEqual(self.scan(2)['references'], 0)
        with patch('manga_ai.held_out.protected_pages', return_value={'1': {'001'}}):
            with self.assertRaisesRegex(ValueError, 'bảo vệ'):
                self.scan(1)

    def test_changed_references_or_original_block_confirmation(self):
        self.set_name(1, 1, 'a')
        data = self.scan(2)
        self.set_name(1, 1, '')
        with self.assertRaisesRegex(ValueError, 'mẫu'):
            self.confirm(data)
        data = self.scan(2)
        (self.root/'2'/'original.png').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'Ảnh nguồn'):
            self.confirm(data)


class SmartVisionTests(unittest.TestCase):
    setUp = VisualBridgeTests.setUp
    call = VisualBridgeTests.call
    scan = VisualBridgeTests.scan
    set_name = VisualBridgeTests.set_name

    def plan(self):
        service.save_profile(self.project, {'model': 'jet/test', 'vision_mode':'off'})
        self.set_name(1, 1, 'sample-private')
        self.set_name(1, 2, 'sample-two')
        # Simulate an occluded speaker on page 2.
        page = service.load(self.project)['pages'][1]
        write_json(vr.cache_file(self.root, page), dict(detection(), features=[[0,0],[0,0]],
                                                        image_digest=page['image_digest']))
        return self.call('smart_preview', page_id='002.png')['smart']

    def run_mock(self, plan, model='test'):
        import json
        def reply(options, prompt, payload):
            self.assertEqual(options['retries'], 0)
            self.assertEqual(len(options['_vision_images']), 1)
            self.assertNotIn('sample-private', str(payload))
            self.assertEqual(payload['previous'], ['はい'])
            raw = dict(code=str(10000+int(plan['key'][:8],16)%90000),
                       rows=[dict(id=1,s='P1',a='P2',why='Đối thoại')])
            return json.dumps(raw), dict(model_returned=model)
        with patch('manga_ai.translation.providers.openai_compatible', side_effect=reply) as api:
            batch = self.call('smart_roles', page_id='002.png', smart_key=plan['key'], allow_images=True)
            self.assertEqual(api.call_count, 1)
        return batch

    def approve(self, batch):
        row = batch['rows'][0]
        return self.call('roles', page_id='002.png', segment_id=row['segment_id'],
                         prescan_revision=batch['revision'], previous_roles=['',''],
                         source_revision=row['source_revision'], visual_revision=row['visual_revision'],
                         smart_key=batch['smart']['key'], speaker='sample-two', addressee='sample-private')

    def test_gate_cache_and_editor(self):
        from manga_ai.translation import series_context as sc
        from manga_ai.io import read_json
        plan = self.plan()
        with patch('manga_ai.translation.providers.openai_compatible') as api:
            with self.assertRaisesRegex(ValueError,'xác nhận'):
                self.call('smart_roles', page_id='002.png', smart_key=plan['key'])
            self.assertEqual(self.call('smart_preview', page_id='001.png')['smart']['samples'], 0)
            api.assert_not_called()
        before = self.project.read_bytes()
        batch = self.run_mock(plan)
        with patch('manga_ai.translation.providers.openai_compatible') as api:
            replay = self.call('smart_roles', page_id='002.png', smart_key=plan['key'])
            self.assertTrue(replay['smart']['cached'])
            api.assert_not_called()
        self.assertEqual(self.project.read_bytes(), before)
        row = batch['rows'][0]
        self.assertFalse(row['speaker'])
        # The synthetic image has no matching face. Retain the raw observation
        # for inspection, but do not offer either invented role for one-click use.
        self.assertEqual(row['smart_evidence']['suggested'], ['sample-two', 'sample-private'])
        self.assertIsNone(row['hints']['speaker'])
        self.assertIsNone(row['hints']['addressee'])
        self.assertEqual(row['role_check']['after'], ['', ''])
        self.approve(batch)
        page = service.load(self.project)['pages'][1]
        segment = page['segments'][0]
        self.assertEqual(segment['visual_decision']['key'], plan['key'])
        self.assertEqual(segment['visual_decision']['editor'], 'tester')
        binding = read_json(self.root/'memory.json')
        target, = sc._targets(dict(targets=[segment]), {segment['id']:segment}, binding,
                              scope=memory_workbench._scope(binding))
        self.assertEqual((target.speaker, target.addressee), ('sample-two','sample-private'))
        self.assertFalse(self.call('status')['facts'])
        with self.assertRaisesRegex(ValueError,'Vai OCR'):
            self.approve(batch)
        source, = self.call('sources', page_id='002.png')
        self.call('propose', revision=batch['revision'], source_ref=source['reference'],
                  source_revision=source['revision'], kind='address', subject='sample-two',
                  object='sample-private', value='chú/cháu', valid_from=source['position'])
        fact, = self.call('status')['facts']
        self.assertEqual(fact['status'], 'proposed')
        self.assertEqual(fact['visual_source']['cache_key'], plan['key'])
        self.assertTrue(self.call('check')['ok'])

    def test_previous_page_change_and_provider_guard(self):
        plan = self.plan()
        with self.assertRaisesRegex(ValueError, 'model'):
            self.run_mock(plan, model='other')
        batch = self.run_mock(plan)
        previous = service.load(self.project)['pages'][0]['segments'][0]
        service.edit_source(self.project, previous['id'], 'ちがう', verified=True)
        with self.assertRaisesRegex(ValueError,'Ngữ cảnh Vision'):
            self.approve(batch)
        with self.assertRaisesRegex(ValueError,'đã đổi'):
            self.call('smart_roles', page_id='002.png', smart_key=plan['key'])

    def test_bad_ids_and_canary(self):
        import json
        from manga_ai.translation.smart_vision import parse
        target = dict(id=1, s='P1', a='-', why='test')
        for rows in [[],[target,target],[dict(target,id=2)], [dict(target,s='P5')],
                     [dict(target,a='P1')], [dict(target,why='')]]:
            with self.assertRaises(ValueError):
                parse(json.dumps(dict(code='12345', rows=rows)), '12345', dict(targets=[1],cast=['P1']))
        with self.assertRaisesRegex(ValueError,'mã trên ảnh'):
            parse('{"code":"12340","rows":[]}', '12345', dict(targets=[],cast=[]))

    def test_only_fill_missing(self):
        from manga_ai.translation.smart_vision import _merge
        row = dict(speaker='', addressee='', hints={'speaker':{'id':'A'},'addressee':None}, reasons=[])
        _merge(row, dict(s='P1',a='P2',why='turn'), {'P1':'B','P2':'A'}, {})
        self.assertEqual(row['hints']['speaker']['id'], 'A')
        self.assertIsNone(row['hints']['addressee'])
        self.assertTrue(any('Mâu thuẫn' in r for r in row['reasons']))

    def test_cached_reply_refreshes_stamp_after_previous_page_status_change(self):
        plan = self.plan()
        batch = self.run_mock(plan)
        state = service.load(self.project)
        state['pages'][0]['segments'][0]['source_status'] = 'user_corrected'
        service.save(self.project, state)
        with self.assertRaisesRegex(ValueError, 'Ngữ cảnh Vision'):
            self.approve(batch)
        reloaded = self.call('smart_roles', page_id='002.png', smart_key=plan['key'], allow_images=False)
        self.assertTrue(reloaded['smart']['cached'])
        self.approve(reloaded)


class RoleConsensusTests(unittest.TestCase):
    def test_only_unique_panels_contribute_to_scene(self):
        from manga_ai.translation.role_consensus import _scene_portraits
        info = detection()
        info['panels'] = [[0, 0, 43, 90], [44, 0, 100, 90]]
        refs = [('X', [1., 0.]), ('Y', [0., 1.])]
        peak, faces = _scene_portraits(info, refs, [0, 1], 1, 2)
        self.assertEqual(peak.get('X', 0), 0)
        self.assertEqual([f[0] for f in faces], ['', 'Y'])
        self.assertEqual(_scene_portraits(info, refs, [0, 0], 1, 2)[0], {})

    def test_multiple_views_and_unknown_face(self):
        from manga_ai.translation.role_consensus import _portraits
        peak, faces = _portraits({'features':[[1, 0], [0, 0]]},
                                 [('X',[1, 0]), ('X',[.99, .1]), ('Y',[0, 1])])
        self.assertEqual(peak['X'], 1)
        self.assertEqual(faces[0], ('X', 1, 1))
        self.assertEqual(faces[1][1:], (0, 0))

    def test_same_bad_gallery_guess_is_not_a_new_identity(self):
        from manga_ai.translation.role_consensus import _corrections
        guesses = [['old',''], ['', 'old']]
        self.assertFalse(_corrections(guesses, [('new',''), ('','new')], [(1,{},'new')]*2,
                                      {'new'}, {'new'}, set(), ()))

    def test_keep_editor_roles_and_avoid_inventing_listener(self):
        from manga_ai.translation.role_consensus import _reconcile
        guess = dict(id='new', origin='smart_vision')
        row = dict(speaker='author', addressee='', text='誰？', reasons=[],
                   hints=dict(speaker=None, addressee=guess), smart_evidence={'suggested':['other','new']})
        segment = dict(box=[4, 5, 36, 29], jp='誰？')
        _reconcile([row], [segment], detection(), {}, [], (), set())
        self.assertEqual(row['speaker'], 'author')
        self.assertIsNone(row['hints']['addressee'])
        self.assertEqual(row['smart_evidence']['suggested'], ['other','new'])

    def test_keep_continuation_out_of_new_scene(self):
        from manga_ai.translation.role_consensus import _break, _reconcile
        segment = dict(box=[4, 5, 36, 29], jp='翌日、朝だ')
        self.assertTrue(_break(segment))
        self.assertTrue(_break(dict(segment, jp='はい', utterance={'frame':{'scene_start':True}})))
        segment['utterance'] = dict(frame=dict(mode='thought'))
        row = dict(speaker='', addressee='', text='誰？', reasons=[],
                   hints=dict(speaker=None, addressee=dict(id='X',origin='smart_vision')),
                   smart_evidence={'suggested':['','X']})
        _reconcile([row], [segment], detection(), {'X':.99}, [], ('X','Y'), set())
        self.assertIsNone(row['hints']['addressee'])

    def test_consensus_on_reciprocal_speakers(self):
        from manga_ai.translation.role_consensus import _corrections
        remap = _corrections([['k','b'],['b','k']], [('a',''),('','a')],
                             [(1,{},''), (2,{},'')], {'a','b'}, {'a','b'}, set(), ())
        self.assertEqual(remap, {'k':'a'})

    def test_missing_magi_cache_raises_value_error(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from manga_ai.translation.role_consensus import apply
        with TemporaryDirectory() as tmp:
            page = dict(page_id='002.png', image_digest='d2', segments=[])
            prev = dict(page_id='001.png', image_digest='d1', segments=[])
            gallery = [(prev, dict(number=1, box=[0, 0, 10, 10], identity='A'))]
            with self.assertRaisesRegex(ValueError, 'Mẫu MAGI'):
                apply(Path(tmp).resolve(), page, prev, gallery, [dict(segment_id='s1')])
