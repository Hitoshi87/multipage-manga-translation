from dataclasses import replace
import unittest

from manga_ai.translation.scene_context import Observation, reconcile
from manga_ai.translation.series_memory import Position, Scope


class SceneContextTest(unittest.TestCase):
    def test_prescan_blocks_future_knowledge_and_leaves_conflicts_unknown(self):
        scope = Scope('fixture', 'ja', 'seq-v1')
        past, first, later = Position(2, 1, 1), Position(2, 1, 2), Position(2, 1, 3)
        scene = Observation('scene-1', scope, past, '001', 'r1', 'scene_start', 'first-scene',
                            'confirmed', past)
        summary = Observation('summary', scope, past, '001', 'r1', 'chapter_summary', 'spoiler',
                              'confirmed', later, additional_evidence=((later, '003', 'r3'),))
        role = Observation('role', scope, first, '002', 'r2', 'speaker', 'person-A',
                           'confirmed', first, ('segment-2',))
        conflict = replace(role, id='conflict', value='person-B')
        candidate = replace(role, id='candidate', kind='addressee', status='candidate')
        derived = replace(role, id='lookahead-role', evidence_until=later,
                          additional_evidence=((later, '003', 'r3'),))
        stale = replace(scene, id='stale', source_revision='old')
        different = replace(summary, id='wrong-edition', scope=Scope('fixture', 'en', 'seq-v1'))
        result = reconcile(scope, [scene, summary, role, conflict, candidate, derived, stale, different],
                           {'segment-2': first, 'segment-3': later},
                           {'001': 'r1', '002': 'r2', '003': 'r3'})
        self.assertEqual([row.id for row in result['context']['prior']], ['scene-1'])
        self.assertEqual(result['context']['prior_scene_id'], 'scene-1')
        self.assertEqual(result['context']['roles'], {'segment-2': {'speaker': None}})
        self.assertEqual([row.id for row in result['editor_only']['future']], ['summary', 'lookahead-role'])
        self.assertEqual([row.id for row in result['editor_only']['candidates']], ['candidate'])

    def test_old_summary_is_eligible_after_its_last_evidence_page(self):
        scope = Scope('fixture', 'ja', 'seq-v1')
        first, end = Position(3, 1, 1), Position(3, 1, 10)
        row = Observation('s1', scope, first, '001', 'r1', 'chapter_summary', 'past arc',
                          'confirmed', end, additional_evidence=((end, '010', 'r10'),))
        result = reconcile(scope, [row], {'t': Position(3, 2, 1)}, {'001': 'r1', '010': 'r10'})
        self.assertEqual(result['context']['prior'], [row])


    def test_each_secondary_page_requires_actual_revision(self):
        scope = Scope('fixture', 'ja', 'order')
        first, second, target = Position(1, 1, 1), Position(1, 1, 2), Position(1, 1, 3)
        args = ('one', scope, first, '001', 'r1', 'chapter_summary', 'fact', 'confirmed', second)
        with self.assertRaisesRegex(ValueError, 'secondary'):
            Observation(*args, additional_evidence=((second, '002', None),))
        observation = Observation(*args, additional_evidence=((second, '002', 'r2'),))
        result = reconcile(scope, [observation], {'target': target}, {'001': 'r1'})
        self.assertEqual(result['context']['prior'], [])
