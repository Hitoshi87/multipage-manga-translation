"""No network access, real image packing and project dispatch."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image

from manga_ai.cli import dispatch
from manga_ai.runtime.resources import sha256_file
from manga_ai.translation import service, visual_qa


class VisualQATests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.project = self.root / 'project.json'
        image = self.root / 'original.png'
        Image.new('RGB', (200, 300), 'white').save(image)
        segment = dict(id='private-id', page_id='p', region_id='B001', box=[0, 4, 60, 90],
                       jp='誰ですか', source_revision='v', source_status='verified')
        page = dict(page_id='p', image_digest=sha256_file(image), manifest=str(self.root/'manifest.json'),
                    segments=[segment])
        profile = dict(provider_kind='openai_compatible', base_url='https://example.test/v1',
                       model='jet/fake', vision_mode='off', general_prompt='private notes')
        target = dict(id=segment['id'], source_revision='v')
        group = dict(status='completed', context=[], targets=[target],
                     results=[dict(target, semantic_translation='Ai nói thế?')])
        self.state = dict(schema_version=1, pages=[page], profiles=[dict(values=profile, revision='p')],
                          runs=[dict(id='r', profile_revision='p', groups=[group])])
        service.save(self.project, self.state)
        self.req = dict(operation='translation_visual_qa_preview', project=str(self.project),
                        run_id='r', segment_id=segment['id'])
        self.issue = dict(id=1, kinds=['action'], why='Câu hỏi nhận diện người.', fix='Ai vậy?')

    def plan(self):
        self.info = dispatch(self.req)['data']
        self.code = str(10000+int(self.info['key'][:8], 16) % 90000)
        self.send = dict(self.req, operation='translation_visual_qa', key=self.info['key'],
                         image_sha256=self.info['image_sha256'])

    def response(self):
        return json.dumps(dict(code=self.code, issues=[self.issue])), dict(model_returned='fake')

    @patch('manga_ai.translation.providers.openai_compatible')
    def test_opt_in_cache_and_no_mutation(self, call):
        before = self.project.read_bytes()
        self.plan()
        self.assertFalse(self.info['cached'])
        with self.assertRaisesRegex(ValueError, 'xác nhận'):
            dispatch(self.send)
        call.assert_not_called()
        call.return_value = self.response()
        out = dispatch(dict(self.send, allow_images=True))
        self.assertEqual(out['status'], 'review_required')
        self.assertEqual(out['data']['issues'][0]['segment_id'], 'private-id')
        profile, system, payload = call.call_args.args
        self.assertEqual(payload, dict(rows=[dict(id=1, jp='誰ですか', vi='Ai nói thế?')]))
        self.assertEqual(profile['retries'], 0)
        self.assertTrue(profile['_reject_redirect'])
        self.assertEqual(len(profile['_vision_images']), 1)
        self.assertNotIn('private', system)
        self.assertTrue(dispatch(self.send)['data']['cached'])
        call.assert_called_once()
        self.assertEqual(self.project.read_bytes(), before)

    @patch('manga_ai.translation.providers.openai_compatible')
    def test_changed_draft_or_image_fails_closed(self, call):
        self.plan()
        self.state['runs'][0]['groups'][0]['results'][0]['semantic_translation'] = 'Mới'
        service.save(self.project, self.state)
        with self.assertRaisesRegex(ValueError, 'đã đổi'):
            dispatch(dict(self.send, allow_images=True))
        (self.root/'original.png').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'Ảnh nguồn'):
            dispatch(self.req)
        call.assert_not_called()

    @patch('manga_ai.translation.providers.openai_compatible')
    def test_wrong_model_no_cache(self, call):
        self.plan()
        call.return_value = self.response()[0], dict(model_returned='other')
        with self.assertRaisesRegex(ValueError, 'model'):
            dispatch(dict(self.send, allow_images=True))
        self.assertFalse(dispatch(self.req)['data']['cached'])

    def test_invalid_sources(self):
        for change in ('duplicate', 'local', 'stale', 'insecure', 'wrong_page'):
            state = service.load(self.project)
            page = state['pages'][0]
            prof = state['profiles'][0]['values']
            if change == 'duplicate':
                page['segments'] *= 2
            elif change == 'local':
                prof['provider_kind'] = 'local_openai_compatible'
            elif change == 'stale':
                page['segments'][0]['source_revision'] = 'stale'
            elif change == 'insecure':
                prof['base_url'] = 'http://example.org'
            else:
                page['segments'][0]['page_id'] = 'absent'
            with self.subTest(change=change), self.assertRaises(ValueError):
                visual_qa._inputs(state, 'r', 'private-id')

    def test_copy_warnings_are_local_and_conservative(self):
        warnings = visual_qa.copy_warnings
        self.assertEqual(len(warnings('Mời anh tới Rome.', 'Mời anh tới Milan.')), 1)
        self.assertEqual(len(warnings('Chúng tôi sẽ đi.', 'Tôi sẽ đi.')), 1)
        self.assertEqual(len(warnings('Tôi đi Osaka.', 'Chúng tôi đi Kyoto.')), 2)
        self.assertFalse(warnings('Tôi đi Osaka.', 'Mình đi Osaka.'))
        self.assertFalse(warnings('Tôi đi Osaka.', ''))
        self.assertFalse(warnings('— Không thể nào.', '— Đừng nói vậy.'))
        self.assertFalse(warnings('"Anh ấy đi rồi."', '"Cô ấy đi rồi."'))

    def test_uncertain_listener_is_an_advisory_check_only(self):
        warn = visual_qa.listener_warning
        self.assertTrue(warn(dict(jp='あなたは？'), 'Còn cô?'))
        self.assertTrue(warn(dict(jp='こんにちは'), 'Chào mọi người.'))
        self.assertFalse(warn(dict(jp='皆さんこんにちは'), 'Chào mọi người.'))
        self.assertFalse(warn(dict(jp='あなたは？', addressee=dict(status='confirmed', id='q')), 'Còn cô?'))
        self.assertFalse(warn(dict(jp='あなたは？'), 'Còn bạn?'))

    @patch('manga_ai.translation.providers.openai_compatible')
    def test_focused_plan_skips_clean_page_and_only_sends_flagged_rows(self, call):
        self.assertTrue(dispatch(dict(self.req, focused=True))['data']['skipped'])
        with self.assertRaisesRegex(ValueError, 'đã đổi'):
            dispatch(dict(self.req, operation='translation_visual_qa', focused=True))
        call.assert_not_called()
        page = self.state['pages'][0]
        first = page['segments'][0]
        page['segments'].append(dict(first, id='other', region_id='B002', box=[15, 180, 40, 25]))
        group = self.state['runs'][0]['groups'][0]
        target = dict(group['targets'][0], id='other')
        group['targets'].append(target)
        group['results'].append(dict(target, semantic_translation='Cần rà.', flags=['needs_review']))
        service.save(self.project, self.state)
        self.req['focused'] = True
        self.plan()
        self.assertEqual(self.info['region_ids'], ['B002'])
        self.assertEqual((self.info['count'], self.info['page_count']), (1, 2))
        call.return_value = json.dumps(dict(code=self.code, issues=[])), dict(model_returned='fake')
        dispatch(dict(self.send, allow_images=True))
        self.assertEqual(call.call_args.args[2]['rows'], [dict(id=1, jp='誰ですか', vi='Cần rà.')])

    def test_ocr_disagreement_uses_image_revision_and_dakuten(self):
        page = self.state['pages'][0]
        row = dict(page['segments'][0], jp='バリに行く', raw_ocr='パ リ に 行く',
                   source_status='unreviewed')
        self.assertEqual(visual_qa.ocr_conflict(row, page), row['raw_ocr'])
        row['source_status'] = 'verified'
        self.assertEqual(visual_qa.ocr_conflict(row, page), '')

    def test_reject_malformed_results_and_ocr_rewrites(self):
        rows = [dict(jp='誰ですか', vi='Ai nói thế?')]
        for changes in [dict(id=True),dict(id=2),dict(kinds=['ocr']),dict(kinds=['style']),
                        dict(why=' '),dict(fix=''),dict(fix='Ai nói thế?'),dict(fix='{name}')]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                visual_qa.parse(json.dumps(dict(code='abc', issues=[dict(self.issue, **changes)])), 'abc', rows)
        for obj in [dict(code='abc',issues=[self.issue]*2),dict(code='def',issues=[])]:
            with self.assertRaises(ValueError):
                visual_qa.parse(json.dumps(obj), 'abc', rows)
        ocr = dict(self.issue, kinds=['ocr'], fix='')
        self.assertEqual(visual_qa.parse(json.dumps(dict(code='abc',issues=[ocr])), 'abc',rows),[ocr])
