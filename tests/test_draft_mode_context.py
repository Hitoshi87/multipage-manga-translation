"""End-to-end tests for draft-mode (allow_unverified_context) context, roles, and safety guards."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from unittest.mock import patch

from manga_ai.cli import dispatch
from manga_ai.io import write_json
from manga_ai.translation import service, turn_context
from manga_ai.translation.evidence import eligible_source_status


class DraftModeContextTests(unittest.TestCase):
    def _make_manifest(self, root, name, texts):
        path = root / name / 'manifest.json'
        write_json(path, {
            'schema': 1, 'width': 100, 'height': 100,
            'regions': [
                {'id': f'B{i:03d}', 'box': [5, 5 + i * 10, 40, 8], 'safe': [5, 5 + i * 10, 40, 8],
                 'fill': [255, 255, 255], 'auto_clean': False, 'source': text}
                for i, text in enumerate(texts, 1)
            ],
        })
        return path

    def test_unreviewed_workflow_end_to_end_preserves_provenance_and_needs_review(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            vol1 = root / 'Vol1'
            project = vol1 / 'project.json'
            m1 = self._make_manifest(vol1, 'p1', ['味沢さん、おはよう！', '[OCR chưa đọc được]', '除外されるべき'])
            m2 = self._make_manifest(vol1, 'p2', ['味沢さん、また来ました。', '改ざん行'])
            settings = {
                'series_root': '..',
                'binding': 'vol1.binding.json',
                'database': 'shared.sqlite3',
                'context_qa': True,
                'story_mode': 'exact',
            }
            service.save_profile(project, {'series_memory': settings, 'vision_mode': 'off', 'auto_accept': True})
            p1 = service.index_page(project, m1, '001.png', 1)['data']
            p2 = service.index_page(project, m2, '002.png', 2)['data']
            # Exclude 3rd bubble on page 1; tamper source_revision on 2nd bubble of page 2.
            service.exclude_source(project, p1['segments'][2]['id'], True)
            state = service.load(project)
            state['pages'][1]['segments'][1]['source_revision'] = 'tampered-rev'
            service.save(project, state)

            # Never call edit_source(..., verified=True)!
            def mem(action, cfg=settings, **kw):
                return dispatch({'operation': 'translation_memory', 'project': str(project),
                                 'settings': cfg, 'action': action, **kw})

            reg = mem('register', series='TestSeries', edition='ja', order_revision='v1',
                      volume=1, chapter=1, create=True)
            # Only the 2 eligible unreviewed bubbles should be registered (sentinel, excluded, tampered blocked).
            self.assertEqual(reg['source_count'], 2)
            s1_list = mem('sources', page_id='001.png')
            self.assertEqual(len(s1_list), 1)
            self.assertTrue(s1_list[0]['source_unverified'])
            self.assertEqual(s1_list[0]['source_status'], 'unreviewed')
            s1 = s1_list[0]
            s2, = mem('sources', page_id='002.png')

            # Assign speaker/addressee roles directly on unreviewed bubble.
            mem('roles', page_id='002.png', segment_id=s2['segment_id'],
                source_revision=s2['revision'], editor='ed', speaker='ken', addressee='aji')

            # Propose & approve an address fact + alias fact + story event on page 1.
            for kind, subj, obj, val in (
                ('alias', 'aji', '味沢', 'Ajisawa'),
                ('address', 'ken', 'aji', 'tôi → anh'),
                ('event', 'aji', '味沢', 'Ajisawa mở cửa quán sáng sớm.'),
            ):
                fact = mem('propose', revision=mem('status')['revision'], editor='ed',
                           source_ref=s1['reference'], source_revision=s1['revision'],
                           kind=kind, subject=subj, object=obj, value=val, valid_from=[1, 1, 1])
                mem('approved', fact_id=fact['fact_id'], revision=fact['revision'], editor='ed')

            # Prescan, learning_preview, and extract_chapter all see unreviewed bubbles.
            pre = mem('prescan')
            self.assertTrue(any(r['segment_id'] == s2['segment_id'] for r in pre['rows']))
            learn = mem('learning_preview', page_id='002.png')
            self.assertEqual(learn['verified'], 2)
            with patch('manga_ai.translation.service.call_provider',
                       return_value=(json.dumps({'proposals': []}), {})):
                ext = mem('extract_chapter', page_id='002.png')
                self.assertEqual(ext['verified'], 2)

            # Separate second chapter project sharing series_root reads memory & projects turn_context.
            vol2 = root / 'Vol2'
            proj2 = vol2 / 'project.json'
            m3 = self._make_manifest(vol2, 'p1', ['味沢さん、こんにちは！'])
            cfg2 = {**settings, 'binding': 'vol2.binding.json', 'require_context': True,
                    'repair_context': True, 'utterance_context': True, 'turn_review': True}
            service.save_profile(proj2, {'series_memory': cfg2, 'vision_mode': 'off',
                                         'dialogue_review': True, 'auto_accept': True})
            p3 = service.index_page(proj2, m3, '001.png', 1)['data']
            dispatch({'operation': 'translation_memory', 'project': str(proj2), 'settings': cfg2,
                      'action': 'register', 'series': 'TestSeries', 'edition': 'ja',
                      'order_revision': 'v1', 'volume': 2, 'chapter': 1})
            s3, = dispatch({'operation': 'translation_memory', 'project': str(proj2), 'settings': cfg2,
                            'action': 'sources', 'page_id': '001.png'})
            dispatch({'operation': 'translation_memory', 'project': str(proj2), 'settings': cfg2,
                      'action': 'roles', 'page_id': '001.png', 'segment_id': s3['segment_id'],
                      'source_revision': s3['revision'], 'editor': 'ed', 'speaker': 'ken', 'addressee': 'aji',
                      'utterance': {'mode': 'dialogue'}})
            run = service.prepare(proj2)['data']
            gid = run['groups'][0]['id']
            view = service.preview_group(proj2, run['id'], gid)
            seg = view['payload']['segments'][0]
            self.assertEqual(seg['speaker']['status'], 'draft_confirmed')
            self.assertEqual(seg['addressee']['status'], 'draft_confirmed')
            self.assertEqual(seg['turn_context']['self'], 'tôi')
            self.assertEqual(seg['turn_context']['other'], 'anh')
            self.assertTrue(seg['turn_context']['source_unverified'])
            self.assertEqual(seg['utterance']['mode'], 'dialogue')
            self.assertTrue(seg['utterance']['source_unverified'])
            self.assertTrue(view['payload'].get('story_rag', {}).get('facts'))

            # Even with auto_accept=True, unreviewed source must stay needs_review after run_group,
            # and attempt + run must be tagged draft_unverified_context=True.
            reply = json.dumps({'translations': [{'id': s3['segment_id'], 'vi': 'Chào anh Ajisawa!', 'flags': []}]})
            with patch('manga_ai.translation.service.call_provider', return_value=(reply, {})):
                done = service.run_group(proj2, run['id'], gid)['data']
            self.assertEqual(done['results'][0]['status'], 'needs_review')
            self.assertTrue(done['attempts'][-1].get('draft_unverified_context'))
            saved_run = service.load(proj2)['runs'][-1]
            self.assertTrue(saved_run.get('draft_unverified_context'))

            # Even if the target itself IS verified, unverified memory evidence blocks auto_accept.
            service.edit_source(proj2, s3['segment_id'], '味沢さん、こんにちは！', verified=True)
            dispatch({'operation': 'translation_memory', 'project': str(proj2), 'settings': cfg2,
                      'action': 'register', 'series': 'TestSeries', 'edition': 'ja',
                      'order_revision': 'v1', 'volume': 2, 'chapter': 1})
            run2 = service.prepare(proj2)['data']
            with patch('manga_ai.translation.service.call_provider', return_value=(reply, {})):
                done2 = service.run_group(proj2, run2['id'], run2['groups'][0]['id'])['data']
            self.assertEqual(done2['results'][0]['status'], 'needs_review')
            self.assertTrue(done2['attempts'][-1].get('draft_unverified_context'))

    def test_safety_gates_strict_mode_and_bulk_verify(self):
        self.assertFalse(eligible_source_status('excluded', allow_unverified=True))
        self.assertFalse(eligible_source_status('blocked_source', allow_unverified=True))
        self.assertFalse(eligible_source_status('raw', allow_unverified=True))
        self.assertTrue(eligible_source_status('unreviewed', allow_unverified=True))
        self.assertFalse(eligible_source_status('unreviewed', allow_unverified=False))

        facts = [{'id': 'f1', 'kind': 'address', 'subject': 'a', 'object': 'b', 'value': 'tôi → anh', 'target_ids': ['1']}]
        excluded_turn = {'id': '1', 'jp': 'こんにちは', 'source_status': 'excluded',
                         'speaker': {'status': 'confirmed', 'id': 'a'},
                         'addressee': {'status': 'confirmed', 'id': 'b'}}
        self.assertEqual(turn_context.project_turn(excluded_turn, facts, allow_unverified=True), {})

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / 'p.json'
            m = self._make_manifest(root, 'p1', ['一行目', '[OCR chưa đọc được]', '除外', '改ざん'])
            service.save_profile(project, {'vision_mode': 'off'})
            page = service.index_page(project, m, '001.png', 1)['data']
            service.exclude_source(project, page['segments'][2]['id'], True)
            st = service.load(project)
            st['pages'][0]['segments'][3]['source_revision'] = 'bad'
            service.save(project, st)

            # Strict mode rejects unreviewed registration.
            strict_cfg = {'binding': 'b.json', 'database': 'd.sqlite3', 'allow_unverified_context': False}
            reg = dispatch({'operation': 'translation_memory', 'project': str(project), 'settings': strict_cfg,
                            'action': 'register', 'series': 'S', 'edition': 'ja', 'order_revision': 'v1',
                            'volume': 1, 'chapter': 1, 'create': True})
            self.assertEqual(reg['source_count'], 0)

            # Bulk verify promotes only the 1 valid unreviewed segment, skips OCR-suspect, and records audit trail.
            with self.assertRaises(ValueError):
                dispatch({'operation': 'translation_verify_sources', 'project': str(project), 'confirm': False})
            st = service.load(project)
            m_sus = self._make_manifest(root, 'p2', ['疑わしい行', '低信頼行'])
            p_sus = service.index_page(project, m_sus, '002.png', 2)['data']
            st = service.load(project)
            st['pages'][1]['segments'][0]['ocr_review'] = {'reason': 'low_conf'}
            st['pages'][1]['segments'][1]['baberu_stats'] = {'max_cost': 0.95}
            service.save(project, st)

            res = dispatch({'operation': 'translation_verify_sources', 'project': str(project),
                            'editor': 'tester'})['data']
            self.assertEqual(res['verified'], 1)
            self.assertEqual(res['skipped'], 5)
            self.assertEqual(res['skipped_suspect'], 2)
            promoted = service.load(project)['pages'][0]['segments'][0]
            self.assertEqual(promoted['source_status'], 'verified')
            self.assertEqual(len(promoted['source_history']), 1)
            self.assertEqual(promoted['source_provenance']['based_on'], 'bulk_verify')
            self.assertEqual(promoted['source_provenance']['editor'], 'tester')
            # Suspect segments stay unreviewed.
            self.assertEqual(service.load(project)['pages'][1]['segments'][0]['source_status'], 'unreviewed')
            self.assertEqual(service.load(project)['pages'][1]['segments'][1]['source_status'], 'unreviewed')


if __name__ == '__main__':
    unittest.main()
