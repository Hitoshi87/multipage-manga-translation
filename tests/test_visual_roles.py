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
        self.assertFalse(self.scan(3)['rows'][0]['verified'])
        with self.assertRaisesRegex(ValueError, 'OCR'):
            self.confirm(self.scan(3))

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
