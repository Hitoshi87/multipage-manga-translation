"""Tests for FTS5 trigram migration/search, hybrid story retrieval, and WORKFLOW_PRESETS wiring."""
from pathlib import Path
from tempfile import TemporaryDirectory
import io
import json
import sqlite3
import unittest
from unittest.mock import patch

import numpy as np

from manga_ai.cli import dispatch, main
from manga_ai.engines import list_engines
from manga_ai.io import write_json
from manga_ai.translation import service, story_retrieval
from manga_ai.translation.series_memory import (
    Evidence, Fact, Position, SCHEMA_VERSION, Scope, SeriesMemory, Target,
)
from manga_ai.ui_capabilities import WORKFLOW_PRESETS, apply_preset_to_profile


class Fts5TrigramTests(unittest.TestCase):
    def _seed(self, mem):
        def ch(op):
            return dict(operation_id=op, actor='test', expected_revision=mem.revision)
        ev = Evidence('e1', 'The Chef', 'ja', Position(1, 1, 1), '001.png', 'r1', 'v1', 'ref1')
        mem.add_evidence(ev, **ch('ev1'))
        f1 = Fact('f1', 'e1', 'event', 'dish', '', '味沢匠 nấu ブイヤベース nhân 創立２０周年 tại 築地市場',
                  ev.position, ev.position)
        f2 = Fact('f2', 'e1', 'event', 'bistro', '', 'Quán restaurant フランス料理 nhỏ tặng chiếc nhẫn bạc cho cô bé',
                  ev.position, ev.position)
        f3 = Fact('f3', 'e1', 'event', 'pending', '', 'Món ハンバーグ đang chờ duyệt',
                  ev.position, ev.position)
        for fid, fact in (('p1', f1), ('p2', f2), ('p3', f3)):
            mem.propose(fact, **ch(fid))
        mem.decide('f1', 'approved', **ch('a1'))
        mem.decide('f2', 'approved', **ch('a2'))
        return Scope('The Chef', 'ja', 'v1')

    def test_v3_to_v4_migration_and_trigram_japanese_vietnamese_search(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'mem.db'
            with SeriesMemory(path, create=True) as mem:
                self.assertEqual(SCHEMA_VERSION, 4)
                self.assertEqual(mem.db.execute('PRAGMA user_version').fetchone()[0], 4)
                scope = self._seed(mem)
            # Simulate a v3 database with unicode61 FTS table and reopen to trigger migration.
            con = sqlite3.connect(path)
            con.execute('DROP TABLE IF EXISTS facts_fts')
            con.execute("CREATE VIRTUAL TABLE facts_fts USING fts5(fact_id UNINDEXED, subject, object, value, tokenize='unicode61')")
            con.execute('PRAGMA user_version=3')
            con.commit()
            con.close()

            with SeriesMemory(path) as mem:
                self.assertEqual(mem.db.execute('PRAGMA user_version').fetchone()[0], 4)
                self.assertTrue(mem._fts_enabled)
                if mem._fts_tokenizer == 'trigram':
                    self.assertIn('f1', mem.search_fts(scope, 'ブイヤベースが最高だ'))
                    self.assertIn('f1', mem.search_fts(scope, '創立20周年の記念'))  # NFKC ２０ -> 20
                    self.assertIn('f1', mem.search_fts(scope, '築地市場へ行く'))
                    # Strict mode filters generic stopword 'restaurant' and pure hiragana/digits.
                    self.assertEqual(mem.search_fts(scope, 'Restaurant Assiette'), [])
                    self.assertEqual(mem.search_fts(scope, 'それは本当にありがたい'), [])
                    # Non-strict mode matches case-insensitive Vietnamese & proposed facts for UI search.
                    self.assertIn('f2', mem.search_fts(scope, 'NHẪN BẠC', statuses=None, strict=False))
                    self.assertIn('f3', mem.search_fts(scope, 'ハンバーグ', statuses=None, strict=False))
                    self.assertNotIn('f3', mem.search_fts(scope, 'ハンバーグ'))  # approved only by default

    def test_hybrid_story_retrieval_uses_fts_and_respects_scene_cut_and_exact_priority(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'mem.db'
            with SeriesMemory(path, create=True) as mem:
                scope = self._seed(mem)
                if mem._fts_tokenizer != 'trigram':
                    self.skipTest('SQLite built without FTS5 trigram tokenizer')
                pos_early = Position(1, 1, 1)
                pos_now = Position(1, 2, 1)
                rows = [
                    dict(id='f1', kind='event', subject='dish', object='',
                         value='味沢匠 nấu ブイヤベース', valid_from=pos_early.key(),
                         valid_until=None, known_from=pos_early.key(), sources=[]),
                    dict(id='f2', kind='event', subject='bistro', object='',
                         value='Quán restaurant フランス料理 nhỏ', valid_from=pos_early.key(),
                         valid_until=None, known_from=pos_early.key(), sources=[]),
                ]
                targets = [
                    Target('t1', pos_now, 'p2', 'あのブイヤベースをもう一度'),
                    Target('t2', pos_now, 'p2', 'Restaurant Assiette'),
                ]
                payload = {}
                with patch.object(story_retrieval, '_semantic', return_value=np.full((2, 2), 0.70)):
                    report = story_retrieval.add(payload, rows, targets, lambda _: True,
                                                 semantic=True, store=mem, scope=scope)
                self.assertEqual([f['id'] for f in payload['story_rag']['facts']], ['f1'])
                self.assertEqual(report['evidence']['f1']['reasons'], {'t1': 'fts'})
                self.assertEqual(report['ranking']['fts_hits'], 1)

                # Scene cut after pos_early must block FTS match too (no cue overlap).
                payload_cut = {}
                cut = {'t1': Position(1, 1, 5).key(), 't2': Position(1, 1, 5).key()}
                with patch.object(story_retrieval, '_semantic') as sem:
                    story_retrieval.add(payload_cut, rows, targets, lambda _: True,
                                        semantic=True, cuts=cut, store=mem, scope=scope)
                    sem.assert_not_called()
                self.assertNotIn('story_rag', payload_cut)

    def test_memory_workbench_list_finds_case_insensitive_vietnamese_via_fts(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / 'p.json'
            manifest = root / 'm.json'
            write_json(manifest, {'schema': 1, 'width': 10, 'height': 10, 'regions': [
                {'id': 'B001', 'box': [1, 1, 8, 8], 'safe': [1, 1, 8, 8],
                 'fill': [255, 255, 255], 'auto_clean': False, 'source': '味沢さん'}]})
            settings = {'binding': 'b.json', 'database': 'd.sqlite3'}
            service.save_profile(project, {'series_memory': settings, 'vision_mode': 'off'})
            page = service.index_page(project, manifest, '001.png', 1)['data']
            service.edit_source(project, page['segments'][0]['id'], '味沢さん', verified=True)
            def call(action, **kw):
                return dispatch({'operation': 'translation_memory', 'project': str(project),
                                 'settings': settings, 'action': action, **kw})
            call('register', series='The Chef', edition='ja', order_revision='v1', volume=1, chapter=1, create=True)
            src, = call('sources', page_id='001.png')
            call('propose', revision=call('status')['revision'], editor='ed',
                 source_ref=src['reference'], source_revision=src['revision'],
                 kind='event', subject='chef', object='ブイヤベース',
                 value='Tặng chiếc nhẫn bạc quý', valid_from=[1, 1, 1])
            found = call('status', query='NHẪN BẠC')
            self.assertEqual(len(found['facts']), 1)


class WorkflowPresetsWiringTests(unittest.TestCase):
    def test_list_engines_and_rpc_and_cli_expose_presets(self):
        engines = list_engines()
        self.assertEqual(set(engines['workflow_presets']), {'fast', 'balanced', 'quality'})
        listed = dispatch({'operation': 'list_presets'})
        self.assertEqual(listed['default'], 'balanced')
        self.assertEqual(set(listed['presets']), set(WORKFLOW_PRESETS))
        got = dispatch({'operation': 'get_preset', 'name': 'quality'})
        self.assertEqual(got['preset']['engine'], 'art_draft')
        with self.assertRaises(ValueError):
            dispatch({'operation': 'get_preset', 'name': 'nonexistent'})

        buf = io.StringIO()
        with patch('sys.stdout', buf):
            code = main(['presets'])
        self.assertEqual(code, 0)
        parsed = json.loads(buf.getvalue())
        self.assertIn('balanced', parsed['presets'])

    def test_apply_preset_to_profile_and_rpc_profile_and_scan(self):
        merged = apply_preset_to_profile('quality', {'group_size': 12})
        self.assertEqual(merged['group_size'], 12)
        self.assertEqual(merged['vision_mode'], 'page')
        self.assertNotIn('detector', merged)
        self.assertNotIn('series_memory', merged)  # never silently creates broken binding

        with_mem = apply_preset_to_profile('quality', {'series_memory': {'binding': 'b', 'database': 'd'}})
        self.assertEqual(with_mem['series_memory']['story_mode'], 'semantic')
        self.assertTrue(with_mem['series_memory']['context_qa'])

        with TemporaryDirectory() as tmp:
            project = Path(tmp) / 'proj.json'
            dispatch({'operation': 'translation_profile', 'project': str(project),
                      'preset': 'balanced', 'profile': {'series_name': 'The Chef', 'group_size': 18}})
            state = service.load(project)
            vals = state['profiles'][-1]['values']
            self.assertEqual(vals['vision_mode'], 'target_crop')
            self.assertTrue(vals['dialogue_review'])
            self.assertEqual(vals['group_size'], 18)

        with patch('manga_ai.engine.analyse', return_value={'ok': True}) as analyse_mock:
            dispatch({'operation': 'scan', 'input': 'a.png', 'out': 'o', 'preset': 'quality', 'detail': 'standard'})
            _, kwargs_or_args = analyse_mock.call_args.args, analyse_mock.call_args.kwargs
            args = analyse_mock.call_args.args
            self.assertEqual((args[6], args[7], args[8]), ('ai', 'koharu', 'standard'))

        with patch('manga_ai.engines.run_engine', return_value={'ok': True}) as run_mock:
            dispatch({'operation': 'run_engine', 'preset': 'quality', 'manifest': 'm', 'mapping': []})
            self.assertEqual(run_mock.call_args.args[0], 'art_draft')


if __name__ == '__main__':
    unittest.main()
