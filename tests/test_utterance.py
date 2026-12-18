import json
import unittest
from unittest.mock import patch

from manga_ai.translation import series_context, service, story_retrieval, utterance
from manga_ai.translation.evidence import revision
from manga_ai.translation.series_memory import Position, Scope, Target
from tests import test_story_memory as fixtures


class UtteranceTests(unittest.TestCase):
    def test_memory_budget_measures_short_wire_ids_without_mutating_local_ids(self):
        from manga_ai.translation.transport_ids import compact, fact_chars
        ids = ['seg_' + str(i).zfill(32) for i in range(16)]
        facts = [dict(kind='role', subject=f'p{i}', target_ids=ids, value='Chủ quán') for i in range(8)]
        payload = dict(segments=[dict(id=k) for k in ids], task=dict(target_ids=ids))
        legacy = dict(payload)
        series_context.add_context(legacy, facts, lambda p: True)
        self.assertLess(len(legacy['series_memory']['facts']), len(facts))
        series_context.add_context(payload, facts, lambda p: True, compact_ids=ids)
        sent, _ = compact(payload)
        self.assertEqual(len(sent['series_memory']['facts']), len(facts))
        self.assertEqual(payload['series_memory']['facts'][0]['target_ids'], ids)
        self.assertEqual(fact_chars(payload['series_memory'], ids),
                         len(json.dumps(sent['series_memory'], ensure_ascii=False)))
        limited = dict(segments=payload['segments'], task=payload['task'])
        series_context.add_context(limited, facts, lambda p: 'series_memory' not in p, compact_ids=ids)
        self.assertNotIn('series_memory', limited)

    def test_opt_in_and_invalid_combinations(self):
        cfg = dict(binding='x', database='y', require_context=True, context_qa=True,
                   repair_context=True, story_mode='exact', utterance_context=True)
        series_context.validate_setting(cfg)
        self.assertEqual(service._context_version(dict(series_memory=cfg))['context_qa_version'], 10)
        for change in (dict(utterance_context=1), dict(repair_context=False)):
            with self.assertRaises(ValueError):
                series_context.validate_setting({**cfg, **change})
        for frame in (dict(mode='thought'), dict(mode='narration'), dict(scene_start=1),
                      dict(mode='lie'), dict(mentioned_role='bad\ninput')):
            with self.assertRaises(ValueError):
                utterance.validate(frame, 'a', 'b')

    def test_same_scope_current_roles_and_prior_facts_only(self):
        fx = fixtures.StoryMemoryTest()
        self.addCleanup(fx.doCleanups)
        fx.setUp()
        project = fx.volume2
        row = fx.rows(project, '001.png')[0]
        fx.approve(fx.first, fx.source, 'role', 'ren', '', 'Chủ quán')
        fx.approve(fx.first, fx.source, 'relationship', 'mio', 'ren', 'Khách và chủ quán')
        fx.roles(project, row, 'mio', 'ren', utterance=dict(mode='dialogue', mentioned_role='mẹ'))
        cfg = dict(fx.settings(project, 'exact'), context_qa=True, require_context=True,
                   repair_context=True, utterance_context=True)
        service.save_profile(project, dict(service.load(project)['profiles'][-1]['values'], series_memory=cfg))
        run = service.prepare(project)['data']
        view = fx.preview(project, run)
        turn = view['payload']['segments'][0]
        self.assertEqual(turn['addressee']['roles'], ['Chủ quán'])
        self.assertEqual(turn['utterance']['relationship'], 'Khách và chủ quán')
        self.assertEqual(turn['utterance']['mentioned_role'], 'mẹ')
        self.assertNotIn('SPOILER', str(view['payload']))
        fx.roles(project, row, 'ren', '')
        self.assertFalse(fx.rows(project, '001.png')[0]['utterance'])
        fx.roles(project, row, 'ren', '', utterance=dict(mode='thought', mentioned_role='bố'))
        service.edit_source(project, row['segment_id'], '別の文', verified=True)
        self.assertFalse(fx.rows(project, '001.png')[0]['utterance'])

    def test_scene_cut_precedes_semantic_and_preserves_references(self):
        pos = Position(5, 2, 5)
        old = Position(5, 2, 1).key()
        rows = [dict(id='old', subject='a', object='港町', kind='scene', known_from=old, valid_from=old,
                     valid_until=None, value='Cảnh cũ', sources=[])]
        targets = [Target('1', pos, 'p', 'はい', 'a'), Target('2', pos, 'p', 'はい', 'a'),
                   Target('3', pos, 'p', '港町へ', 'a'), Target('4', pos, 'p', 'はい', 'b')]
        p = {}
        with patch.object(story_retrieval, '_semantic') as score:
            audit = story_retrieval.add(p, rows, targets, lambda _: True, semantic=True,
                                        cuts={i: pos.key() for i in '234'})
            score.assert_not_called()
        self.assertEqual(p['story_rag']['facts'][0]['target_ids'], ['1', '3'])
        self.assertEqual(audit['ranking']['filtered_by_scene'], {'old': ['2', '4']})
        rows.append(dict(rows[0], id='new', known_from=pos.key(), object='病院'))
        p = {}
        story_retrieval.add(p, rows, targets[:1], lambda _: True, cuts={})
        self.assertEqual([f['id'] for f in p['story_rag']['facts']], ['new'])

    def test_location_caption_only_affects_current_and_later_turns(self):
        scope = Scope('series', 'ja', 'v1')
        current, pages, targets = {}, {}, []
        for i, text in enumerate(('電話だ', '富山県 氷見市――', 'ただいま', '元気？'), 1):
            key = str(i)
            pos = Position(4, 1 if i < 4 else 2, i)
            current[key] = dict(id=key, jp=text, page_id=key, page_ordinal=i,
                                source_status='verified', source_revision=revision(text))
            pages[key] = dict(ordinal=i, position=[pos.volume, pos.chapter, i], source_page=key,
                              revisions={key: revision(text)})
            targets.append(Target(key, pos, key, text))
        frames, cuts = utterance.timeline(current, dict(pages=pages), scope, targets, {})
        self.assertEqual(frames, {'2': {'scene_start': True}})
        self.assertEqual(cuts, {'2': targets[1].position.key(), '3': targets[1].position.key()})
        current['2']['source_status'] = 'unreviewed'
        self.assertEqual(utterance.timeline(current, dict(pages=pages), scope, targets, {}), ({}, {}))

    def test_warnings_do_not_rewrite_unresolved_meaning(self):
        turn = dict(source_status='verified', jp='親父さん もう一杯', utterance=dict(mode='dialogue'),
                    addressee=dict(roles=['Chủ quán']))
        self.assertEqual(utterance.warnings(turn, 'Bố ơi!'), ['address_vendor'])
        self.assertFalse(utterance.warnings(turn, 'Chú ơi!'))
        self.assertFalse(utterance.warnings(dict(turn, addressee={}), 'Bố ơi!'))
        self.assertEqual(utterance.warnings(dict(turn, jp='断りに行く'), 'Đến xin lỗi'), ['meaning_notice'])
        thought = dict(turn, jp='痩せたな', utterance=dict(mode='thought', mentioned_role='bố'))
        self.assertEqual(utterance.warnings(thought, 'Cậu gầy quá.'), ['thought_listener'])
        self.assertFalse(utterance.warnings(thought, 'Bố gầy quá.'))
