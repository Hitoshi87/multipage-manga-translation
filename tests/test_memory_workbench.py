from tempfile import TemporaryDirectory
from pathlib import Path
import unittest
from unittest.mock import patch

import numpy as np

from manga_ai.cli import dispatch
from manga_ai.io import write_json
from manga_ai.translation import service
from tests import test_translation_continuity as fixtures


class MemoryWorkbenchTests(unittest.TestCase):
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

            def approve_term(source, subject):
                term = call('propose', revision=call('status')['revision'], editor='fixture',
                            source_ref=source['reference'], source_revision=source['revision'],
                            kind='term', subject=subject, value='ngọn đèn', valid_from=[1, 1, 1])
                call('approved', fact_id=term['fact_id'], revision=term['revision'], editor='fixture')

            approve_term(first, '航路灯')
            approve_term(later, '未公開')
            with patch('manga_ai.alignment_assist.encode', return_value=np.array([[1.0, 0.0], [1.0, 0.0]])) as encode:
                view = dispatch({'operation': 'translation_preview_group', 'project': str(project),
                                 'run_id': run['id'], 'group_id': group['id'], 'semantic_terms': True})
            encode.assert_called_once_with(['灯台', '航路灯'])
            self.assertEqual(view['semantic_terms']['candidates'][0]['subject'], '航路灯')
            self.assertEqual(view['payload'], preview['payload'])
