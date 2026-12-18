import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image

from manga_ai.io import read_json, write_json
from manga_ai.translation import service


class NoDialogueWorkflowTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.project = self.root / 'project.json'
        for ordinal, source in enumerate(('チワッ', '……'), 1):
            page = self.root / str(ordinal)
            page.mkdir()
            Image.new('RGB', (100, 100), 'white').save(page / 'original.png')
            write_json(page / 'manifest.json', {'schema': 1, 'width': 100, 'height': 100, 'regions': [
                {'id': 'B001', 'box': [10, 10, 25, 25], 'safe': [10, 10, 25, 25],
                 'fill': [255, 255, 255], 'auto_clean': False, 'source': source}
            ]})
            service.index_page(self.project, page / 'manifest.json', f'{ordinal}.jpg', ordinal)

    def prepare(self, mode='page', *, dialogue_review=False, streaming=False):
        service.save_profile(self.project, {'group_size': 1, 'context_segments': 1, 'vision_mode': mode,
                                           'dialogue_review': dialogue_review, 'max_input_chars': 32000})
        return (service.prepare_stream(self.project, 2) if streaming else service.prepare(self.project))['data']

    @staticmethod
    def answer(payload, text='', flags=('no_dialogue',)):
        return json.dumps({'translations': [
            {'id': target['id'], 'vi': text, 'flags': list(flags)} for target in payload['segments']
        ]}), {}

    def test_excludes_blank_and_streams_next_group_without_stale_context(self):
        path = self.root / '1/manifest.json'
        manifest = read_json(path)
        manifest['regions'][0]['source'] = '。'
        write_json(path, manifest)
        service.index_page(self.project, path, '1.jpg', 1)
        run = self.prepare(streaming=True)
        first, second = run['groups']

        def provider(profile, system, payload):
            self.assertTrue(profile['_vision_images'])
            self.assertIn('no_dialogue', system)
            if payload['segments'][0]['jp'] == '……':
                self.assertEqual(payload['context_only'], [])
                self.assertNotIn('prior_translations', payload)
                return self.answer(payload, '...', ())
            return self.answer(payload)

        with patch.object(service, 'call_provider', side_effect=provider) as call:
            service.run_group(self.project, run['id'], first['id'])
            self.assertEqual(service.prepare_stream(self.project, 2)['data']['id'], run['id'])
            service.run_group(self.project, run['id'], second['id'])
        self.assertEqual(call.call_count, 2)
        source = service.load(self.project)['pages'][0]['segments'][0]
        self.assertEqual(source['source_status'], 'excluded')
        self.assertTrue(source['exclusion']['auto'])
        self.assertEqual(source['exclusion']['reason'], 'no_dialogue_model')
        blank, reaction = service.export_mapping(self.project, run['id'], draft=True)['data']['pages']
        self.assertEqual(blank['mapping'], [])
        self.assertEqual(blank['excluded_regions'], ['B001'])
        self.assertEqual(blank['required_count'], 0)
        self.assertEqual(reaction['mapping'][0]['translation'], '...')
        self.assertEqual(service.resume_or_prepare(self.project)['data']['id'], run['id'])

        # A person can restore the source, reindex the same scan, and add a translation.
        service.exclude_source(self.project, source['id'], excluded=False)
        service.index_page(self.project, self.root / '1/manifest.json', '1.jpg', 1)
        self.assertTrue(service.load(self.project)['pages'][0]['segments'][0]['auto_exclude_overridden'])
        service.accept(self.project, run['id'], [{'id': source['id'], 'text': 'Ừm.'}])
        self.assertEqual(service.export_mapping(self.project, run['id'])['data']['pages'][0]['mapping'][0]['translation'], 'Ừm.')

    def test_text_only_or_visual_ocr_conflict_is_held_for_human_review(self):
        for mode in ('off', 'page'):
            with self.subTest(mode=mode):
                state = service.load(self.project)
                source = state['pages'][0]['segments'][0]
                source['visual_ocr'] = {'main_text': 'チワッ', 'furigana': []}
                service.save(self.project, state)
                run = self.prepare(mode)
                group = run['groups'][0]
                with patch.object(service, 'call_provider', side_effect=lambda p, s, b: self.answer(b)):
                    result = service.run_group(self.project, run['id'], group['id'])['data']['results'][0]
                self.assertEqual(result['semantic_translation'], '')
                self.assertIn('needs_review', result['flags'])
                self.assertEqual(service.load(self.project)['pages'][0]['segments'][0]['source_status'], 'unreviewed')
                page = service.export_mapping(self.project, run['id'], draft=True)['data']['pages'][0]
                self.assertEqual(page['mapping'], [])
                # Drafts keep the page exportable: the silent bubble is held (original art
                # stays, no clean/text) and listed for high-priority review.
                self.assertEqual(page['required_count'], 0)
                self.assertEqual(page['held_regions'], ['B001'])
                self.assertEqual(page['review'][0]['priority'], 'high')
                self.assertIn('no_dialogue', page['review'][0]['flags'])
                # A final mapping still demands a human decision for that bubble.
                final = service.export_mapping(self.project, run['id'])['data']['pages'][0]
                self.assertEqual(final['required_count'], 1)
                self.assertNotIn('held_regions', final)

    def test_kana_without_visual_ocr_is_kept_for_human_review(self):
        run = self.prepare()
        with patch.object(service, 'call_provider', side_effect=lambda p, s, b: self.answer(b)):
            result = service.run_group(self.project, run['id'], run['groups'][0]['id'])['data']['results'][0]
        segment = service.load(self.project)['pages'][0]['segments'][0]
        self.assertEqual(segment['jp'], 'チワッ')
        self.assertNotIn('visual_ocr', segment)
        self.assertNotIn('exclusion', segment)
        self.assertEqual(segment['source_status'], 'unreviewed')
        self.assertIn('needs_review', result['flags'])
        page = service.export_mapping(self.project, run['id'], draft=True)['data']['pages'][0]
        self.assertEqual(page['excluded_regions'], [])
        self.assertEqual(page['mapping'], [])
        self.assertEqual(page['required_count'], 0)
        self.assertEqual(page['held_regions'], ['B001'])
        self.assertIsNotNone(page['integrity_revision'])

    def test_one_silent_bubble_no_longer_fails_the_whole_draft_page(self):
        # Vol 33 p.115: B001 'チワッ' marked no_dialogue, other bubbles translated.
        path = self.root / '1/manifest.json'
        manifest = read_json(path)
        manifest['regions'].append({'id': 'B002', 'box': [50, 50, 30, 30], 'safe': [50, 50, 30, 30],
                                    'fill': [255, 255, 255], 'auto_clean': True, 'source': 'よお早太'})
        write_json(path, manifest)
        service.index_page(self.project, path, '1.jpg', 1)
        run = self.prepare('off')

        def provider(profile, system, payload):
            return json.dumps({'translations': [
                {'id': t['id'], 'vi': '' if t['jp'] == 'チワッ' else 'Chào Hayata.',
                 'flags': ['no_dialogue'] if t['jp'] == 'チワッ' else []} for t in payload['segments']]}), {}

        with patch.object(service, 'call_provider', side_effect=provider):
            for group in run['groups']:
                service.run_group(self.project, run['id'], group['id'])
        page = service.export_mapping(self.project, run['id'], draft=True, page_ids=['1.jpg'])['data']['pages'][0]
        self.assertEqual([m['id'] for m in page['mapping']], ['B002'])
        self.assertEqual(page['required_regions'], ['B002'])
        self.assertEqual(page['held_regions'], ['B001'])
        # Same completeness rule as chapterMappingIssue / output_integrity._complete_mapping.
        self.assertEqual(set(page['required_regions']), {m['id'] for m in page['mapping']})

    def test_unreadable_ocr_marker_allows_exclusion_but_raw_kana_blocks_it(self):
        for raw, excluded in [('[OCR chưa đọc được]', True), ('チワ ッ', False)]:
            with self.subTest(raw=raw):
                segment = {'jp': '。', 'raw_ocr': raw, 'source_status': 'unreviewed'}
                row = {'flags': ['no_dialogue']}
                service._apply_no_dialogue(row, segment, has_images=True)
                self.assertEqual(service.model_excluded(segment), excluded)
                self.assertEqual('needs_review' in row['flags'], not excluded)

    def test_text_only_retry_cannot_auto_exclude_a_new_no_dialogue_proposal(self):
        run = self.prepare(dialogue_review=True)

        def provider(profile, system, payload):
            if 'draft_translations' not in payload:
                return self.answer(payload, 'Ừm.', ())
            if profile.get('_vision_images'):
                raise TimeoutError('mock timeout')
            return self.answer(payload)

        with patch.object(service, 'call_provider', side_effect=provider):
            result = service.run_group(self.project, run['id'], run['groups'][0]['id'])['data']['results'][0]
        self.assertEqual(result['semantic_translation'], '')
        self.assertIn('needs_review', result['flags'])
        self.assertEqual(service.load(self.project)['pages'][0]['segments'][0]['source_status'], 'unreviewed')

    def test_visual_review_can_recover_a_draft_that_marked_real_dialogue_empty(self):
        run = self.prepare(dialogue_review=True)

        def provider(profile, system, payload):
            self.assertTrue(profile['_vision_images'])
            return self.answer(payload, 'Ừm.', ()) if 'draft_translations' in payload else self.answer(payload)

        with patch.object(service, 'call_provider', side_effect=provider):
            result = service.run_group(self.project, run['id'], run['groups'][0]['id'])['data']['results'][0]
        self.assertEqual(result['semantic_translation'], 'Ừm.')
        self.assertNotIn('no_dialogue', result['flags'])
        self.assertEqual(service.load(self.project)['pages'][0]['segments'][0]['source_status'], 'unreviewed')
