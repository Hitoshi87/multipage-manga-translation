from tempfile import TemporaryDirectory
from pathlib import Path
import unittest
from unittest.mock import patch

import numpy as np

from manga_ai.cli import dispatch
from manga_ai.io import read_json, write_json
from manga_ai.translation import service
from tests import test_translation_continuity as fixtures


class MemoryWorkbenchTests(unittest.TestCase):
    def test_register_auto_links_earlier_evidence_only_in_matching_sqlite_scope(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)

            def make_project(name, volume, series='The Chef', edition='ja', create=False):
                project = root / (name + '.json')
                manifest = root / name / 'manifest.json'
                write_json(manifest, {'schema': 1, 'width': 10, 'height': 10, 'regions': [
                    {'id': 'B001', 'box': [1, 1, 8, 8], 'safe': [1, 1, 8, 8],
                     'fill': [255, 255, 255], 'auto_clean': False, 'source': '味沢さん'}]})
                settings = {'binding': name + '.binding.json', 'database': 'shared.sqlite3'}
                service.save_profile(project, {'series_memory': settings, 'vision_mode': 'off'})
                page = service.index_page(project, manifest, '001.png', 1)['data']
                service.edit_source(project, page['segments'][0]['id'], '味沢さん', verified=True)

                def call(action, **fields):
                    return dispatch({'operation': 'translation_memory', 'project': str(project),
                                     'settings': settings, 'action': action, **fields})

                registered = call('register', series=series, edition=edition, order_revision='v1',
                                  volume=volume, chapter=1, create=create)
                source, = call('sources', page_id='001.png')
                return project, call, source, registered

            def add(call, source, value, *, approved=True):
                fact = call('propose', revision=call('status')['revision'], editor='fixture',
                            source_ref=source['reference'], source_revision=source['revision'],
                            kind='alias', subject='chef', object='味沢', value=value, valid_from=[1, 1, 1])
                if approved:
                    call('approved', fact_id=fact['fact_id'], revision=fact['revision'], editor='fixture')

            _, previous, source, _ = make_project('previous', 27, create=True)
            add(previous, source, 'Ajisawa')
            add(previous, source, 'Pending', approved=False)
            for name, volume, series, edition in [('other', 28, 'Other Series', 'ja'),
                                                   ('edition', 29, 'The Chef', 'en'),
                                                   ('future', 36, 'The Chef', 'ja')]:
                _, call, reference, _ = make_project(name, volume, series, edition)
                add(call, reference, name)

            project, call, current, registered = make_project('current', 35)
            self.assertEqual(registered['auto_link'], {'source_count': 1, 'volumes': [27]})
            self.assertEqual(set(read_json(root / 'current.binding.json')['sources']),
                             {source['reference'], current['reference']})
            self.assertEqual(registered['revision'], previous('status')['revision'])
            self.assertIn('Pending', [f['value'] for f in registered['facts'] if f['status'] == 'proposed'])

            run = service.prepare(project)['data']
            group = run['groups'][0]
            preview = service.preview_group(project, run['id'], group['id'])
            facts = preview['payload']['series_memory']['facts']
            self.assertEqual([fact['value'] for fact in facts], ['Ajisawa'])

    def test_beta_workflow_and_inspector_match_draft(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / 'project.json'
            for i in (1, 2):
                path = root / str(i) / 'manifest.json'
                write_json(path, {'schema': 1, 'width': 10, 'height': 10, 'regions': [
                    {'id': 'B001', 'box': [1, 1, 8, 8], 'safe': [1, 1, 8, 8],
                     'fill': [255, 255, 255], 'auto_clean': False, 'source': '灯台'}]})
                page = service.index_page(project, path, f'{i:03}.png', i)['data']
                service.edit_source(project, page['segments'][0]['id'], '灯台', verified=True)
            settings = {'binding': 'chapter.memory.json', 'database': 'series.sqlite3'}

            def call(action, **fields):
                return dispatch({'operation': 'translation_memory', 'project': str(project),
                                 'action': action, 'settings': settings, **fields})

            state = call('register', series='fixture', edition='ja', order_revision='v1', volume=1,
                         chapter=1, create=True)
            first, = call('sources', page_id='001.png')
            later, = call('sources', page_id='002.png')
            call('roles', page_id=later['page_id'], segment_id=later['segment_id'],
                 source_revision=later['revision'], speaker='ren', addressee='mio', editor='fixture')
            proposed = call('propose', revision=state['revision'], editor='fixture',
                            source_ref=first['reference'], source_revision=first['revision'],
                            kind='address', subject='ren', object='mio', value='anh', valid_from=[1, 1, 1])
            self.assertEqual(call('status')['facts'][0]['status'], 'proposed')
            call('approved', fact_id=proposed['fact_id'], revision=proposed['revision'], editor='fixture')
            self.assertTrue(call('check')['ok'])
            call('backup', copy_name='backup.sqlite3')
            restored = dispatch({'operation': 'translation_memory', 'project': str(project), 'action': 'restore',
                                 'settings': {**settings, 'database': 'restored.sqlite3'},
                                 'copy_name': 'backup.sqlite3'})
            self.assertNotEqual(restored['revision'], call('status')['revision'])
            service.save_profile(project, {'series_memory': settings, 'group_size': 1, 'dialogue_review': True})
            run = service.prepare(project)['data']
            group = next(group for group in run['groups'] if group['targets'][0]['page_id'] == '002.png')
            preview = dispatch({'operation': 'translation_preview_group', 'project': str(project),
                                'run_id': run['id'], 'group_id': group['id']})
            self.assertEqual(preview['memory']['selected'], 1)
            evidence = preview['memory']['included_evidence'][proposed['fact_id']]
            self.assertEqual(evidence['source_ref'], first['reference'])
            self.assertEqual(evidence['source_revision'], first['revision'])
            self.assertNotIn('source_ref', preview['payload']['series_memory']['facts'][0])
            self.assertEqual(preview['payload']['series_memory']['facts'][0]['value'], 'anh')
            with patch.object(service, 'call_provider', side_effect=lambda profile, prompt, payload:
                              fixtures.ContinuityTests.answer(payload)) as call_provider:
                service.run_group(project, run['id'], group['id'])
            self.assertEqual(call_provider.call_args_list[0].args[2], preview['payload'])
            self.assertEqual(call_provider.call_args_list[1].args[2]['series_memory'],
                             preview['payload']['series_memory'])

            import sqlite3
            with sqlite3.connect(root / 'backup.sqlite3') as db:
                db.execute('PRAGMA foreign_keys=OFF')
                db.execute("DELETE FROM evidence")
            bad = {**settings, 'database': 'backup.sqlite3'}
            checked = dispatch({'operation': 'translation_memory', 'project': str(project),
                                'action': 'check', 'settings': bad})
            self.assertFalse(checked['ok'])
            with self.assertRaises(ValueError):
                dispatch({'operation': 'translation_memory', 'project': str(project), 'action': 'restore',
                          'settings': {**settings, 'database': 'invalid.sqlite3'}, 'copy_name': 'backup.sqlite3'})
            self.assertFalse((root / 'invalid.sqlite3').exists())

            def approve_term(source, subject):
                term = call('propose', revision=call('status')['revision'], editor='fixture',
                            source_ref=source['reference'], source_revision=source['revision'],
                            kind='term', subject=subject, value='ngọn đèn', valid_from=[1, 1, 1])
                call('approved', fact_id=term['fact_id'], revision=term['revision'], editor='fixture')

            approve_term(first, '航路灯')
            approve_term(later, '未公開')
            with patch('manga_ai.alignment_assist.encode',
                       side_effect=lambda texts, prefix='query: ': np.tile(np.array([[1.0, 0.0]], dtype=np.float32), (len(texts), 1))) as encode:
                view = dispatch({'operation': 'translation_preview_group', 'project': str(project),
                                 'run_id': run['id'], 'group_id': group['id'], 'semantic_terms': True})
            self.assertEqual([(c.args, c.kwargs) for c in encode.call_args_list], [
                ((['灯台'],), {'prefix': 'query: '}),
                ((['航路灯'],), {'prefix': 'passage: '}),
            ])
            self.assertEqual(view['semantic_terms']['candidates'][0]['subject'], '航路灯')
            self.assertEqual(view['payload'], preview['payload'])
