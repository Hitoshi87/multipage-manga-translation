"""Synthetic chapters and volumes exercising the real bridge, payload and publish paths."""
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np

from manga_ai.cli import dispatch
from manga_ai.held_out import protected_pages
from manga_ai.io import write_json
from manga_ai.translation import service, story_retrieval
from manga_ai.translation.series_memory import Position, Target
from tests import test_translation_continuity as fixtures


class StoryRetrievalTest(unittest.TestCase):
    def test_exact_and_semantic_matches_for_same_fact_respect_each_target(self):
        start, end = Position(1, 2, 1), Position(1, 2, 2)
        fact = dict(id='f', kind='event', subject='Mio', object='', value='Hẹn ở bến.',
                    valid_from=start.key(), valid_until=end.key(), known_from=start.key(), sources=[])
        targets = [Target('A', start, 'p1', 'Mio'), Target('B', start, 'p1', 'Cuộc hẹn'),
                   Target('C', end, 'p2', 'Cuộc hẹn')]
        payload = {}
        with patch.object(story_retrieval, '_semantic', return_value=np.full((3, 1), .95)):
            report = story_retrieval.add(payload, [fact], targets, lambda _: True, semantic=True)
        self.assertEqual(payload['story_rag']['facts'][0]['target_ids'], ['A', 'B'])
        self.assertEqual(report['evidence']['f']['reasons'], {'A': 'role_or_cue', 'B': 'semantic'})
        for invalid in (np.full((1, 1), .95), np.full((3, 1), np.nan)):
            payload = {}
            with self.subTest(matrix=invalid), patch.object(story_retrieval, '_semantic', return_value=invalid):
                report = story_retrieval.add(payload, [fact], targets, lambda _: True, semantic=True)
                self.assertEqual(report['status'], 'exact_fallback')
                self.assertEqual(payload['story_rag']['facts'][0]['target_ids'], ['A'])


class StoryMemoryTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.books = {}
        self.first = self.chapter('v1c1', 1, 1, ['蓮と美緒は灯台へ。星図を持つ。'])
        self.chapter2 = self.chapter('v1c2', 1, 2, [
            '蓮：美緒さん、灯台で星図を見よう。',
            '美緒：蓮くん、灯台の鍵を開けた。',
            '蓮：美緒、灯台の次は？',
        ], import_from=self.first)
        self.volume2 = self.chapter('v2c1', 2, 1, [
            '美緒：蓮、灯台で星図の続きだ。',
            '蓮：美緒さん、星図を見て。'
        ], import_from=self.chapter2)
        self.future = self.chapter('v2c2', 2, 2, ['透子：蓮は王冠を隠した。灯台も燃やした。'],
                                   import_from=self.volume2)
        # Intentionally register later source locators in earlier projects. SQL, not the authoring
        # folder layout, must enforce the cutoff even when future material is already approved.
        self.register(self.chapter2, import_from=self.future)
        self.register(self.volume2, import_from=self.future)
        self.source = self.rows(self.first, '001.png')[0]
        self.approve(self.first, self.source, 'alias', 'ren', '蓮', 'Ren')
        self.approve(self.first, self.source, 'alias', 'mio', '美緒', 'Mio')
        self.approve(self.first, self.source, 'term', '星図', '', 'tinh đồ')
        self.approve(self.first, self.source, 'address', 'ren', 'mio', 'anh → em',
                     valid_until=[2, 1, 1])
        self.approve(self.first, self.source, 'address', 'ren', 'mio', 'tôi → cô',
                     valid_from=[2, 1, 1])
        self.approve(self.first, self.source, 'address', 'mio', 'ren', 'em → anh')
        self.old_scene = self.approve(self.first, self.source, 'scene', 'ren', '灯台', 'Hai người hẹn ở hải đăng.')
        later = self.rows(self.future, '001.png')[0]
        self.approve(self.future, later, 'alias', 'toko', '透子', 'Tōko')
        self.approve(self.future, later, 'event', 'ren', '灯台', 'SPOILER: Ren giấu vương miện.')
        self.defer_candidate = self.propose(self.first, self.source, 'scene', 'ren', '灯台', 'PROPOSED_UNREVIEWED')
        other = self.chapter('edition-en', 1, 1, ['蓮は灯台へ。'], edition='en')
        self.approve(other, self.rows(other, '001.png')[0], 'event', 'ren', '灯台', 'OTHER_EDITION')
        start, end = (self.rows(self.chapter2, f'{page:03}.png')[0] for page in (1, 2))
        self.summary = self.approve(self.chapter2, start, 'chapter_summary', 'ren', '灯台',
                                    'Mio đã mở khóa hải đăng.', supporting_sources=[self.support(end)])

    def chapter(self, name, volume, chapter, lines, *, import_from=None, edition='ja'):
        folder = self.root / name
        folder.mkdir()
        project = self.root / f'{name}.json'
        self.books[project] = (volume, chapter, edition)
        service.save_profile(project, {'group_size': 1, 'dialogue_review': True, 'context_segments': 0})
        for ordinal, text in enumerate(lines, 1):
            manifest = folder / f'{ordinal}.json'
            write_json(manifest, {'schema': 1, 'width': 80, 'height': 60, 'regions': [
                {'id': 'B001', 'box': [2, 2, 50, 38], 'safe': [4, 4, 35, 30], 'fill': [255, 255, 255],
                 'auto_clean': False, 'source': text}]})
            page = service.index_page(project, manifest, f'{ordinal:03}.png', ordinal)['data']
            service.edit_source(project, page['segments'][0]['id'], text, verified=True)
        self.register(project, import_from=import_from, create=not (self.root / 'series.sqlite3').exists())
        return project

    @staticmethod
    def settings(project, mode=None):
        config = {'binding': f'{project.stem}.binding.json', 'database': 'series.sqlite3'}
        return {**config, 'story_mode': mode} if mode is not None else config

    def memory(self, project, action, **fields):
        return dispatch({'operation': 'translation_memory', 'action': action, 'project': str(project),
                         'settings': self.settings(project), **fields})

    def register(self, project, *, import_from=None, create=False):
        volume, chapter, edition = self.books[project]
        self.memory(project, 'register', series='Synthetic', edition=edition, order_revision='story-v1',
                    volume=volume, chapter=chapter, create=create,
                    import_binding=self.settings(import_from)['binding'] if import_from else '')

    def rows(self, project, page):
        return self.memory(project, 'sources', page_id=page)

    @staticmethod
    def support(row):
        return {'reference': row['reference'], 'revision': row['revision']}

    def propose(self, project, source, kind, subject, cue, value, **kwargs):
        defaults = {'valid_from': [1, 1, 1]}
        return self.memory(project, 'propose', revision=self.memory(project, 'status')['revision'],
                           editor='synthetic-fixture', kind=kind, subject=subject, object=cue, value=value,
                           source_ref=source['reference'], source_revision=source['revision'],
                           **{**defaults, **kwargs})

    def approve(self, project, source, kind, subject, cue, value, **kwargs):
        fact = self.propose(project, source, kind, subject, cue, value, **kwargs)
        self.memory(project, 'approved', revision=fact['revision'], fact_id=fact['fact_id'], editor='synthetic-fixture')
        return fact['fact_id']

    def roles(self, project, row, speaker, addressee, **fields):
        if 'prescan_revision' in fields:
            fields['previous_roles'] = [row['speaker'], row['addressee']]
        return self.memory(project, 'roles', page_id=row['page_id'], segment_id=row['segment_id'],
                           source_revision=row.get('source_revision', row.get('revision')), speaker=speaker,
                           addressee=addressee, editor='synthetic-fixture', **fields)

    def prepare(self, project, mode, *, group_size=1):
        profile = {**service.load(project)['profiles'][-1]['values'],
                   'series_memory': self.settings(project, mode), 'group_size': group_size}
        service.save_profile(project, profile)
        return service.prepare(project)['data']

    @staticmethod
    def preview(project, run, group=None):
        return dispatch({'operation': 'translation_preview_group', 'project': str(project), 'run_id': run['id'],
                         'group_id': (group or run['groups'][0])['id']})

    @staticmethod
    def values(view, section):
        return {row['value'] for row in view['payload'].get(section, {}).get('facts', [])}

    def test_context_matches_draft_and_review_across_chapters_and_volumes(self):
        accepted = []
        for project, expected_names, expected_address in [
                (self.chapter2, ('Ren', 'Mio'), 'anh → em'),
                (self.volume2, ('Ren', 'Mio'), 'em → anh')]:
            before = project.read_bytes()
            scan = self.memory(project, 'prescan')
            self.assertEqual(project.read_bytes(), before, 'Scanning must not write any roles')
            first = scan['rows'][0]
            role = first['hints']
            self.assertEqual((role['speaker']['status'], role['addressee']['status']), ('candidate', 'candidate'))
            self.assertFalse(first['speaker'] or first['addressee'])
            self.roles(project, first, role['speaker']['id'], role['addressee']['id'], prescan_revision=scan['revision'])
            run = self.prepare(project, 'exact')
            preview = self.preview(project, run)
            exact = self.values(preview, 'series_memory')
            story = self.values(preview, 'story_rag')
            self.assertEqual(exact, {*expected_names, 'tinh đồ', expected_address})
            self.assertEqual(story, {'Hai người hẹn ở hải đăng.'} | (
                {'Mio đã mở khóa hải đăng.'} if project == self.volume2 else set()))
            self.assertEqual(len(preview['story_rag']['evidence'][self.old_scene]['sources']), 1)
            if project == self.volume2:
                self.assertEqual(len(preview['story_rag']['evidence'][self.summary]['sources']), 2)

            def translate(profile, system, payload):
                self.assertEqual(payload['series_memory'], preview['payload']['series_memory'])
                self.assertEqual(payload['story_rag'], preview['payload']['story_rag'])
                self.assertNotIn('SPOILER', str(payload))
                self.assertNotIn('PROPOSED_UNREVIEWED', str(payload))
                self.assertNotIn('OTHER_EDITION', str(payload))
                facts = {row['kind']: row['value'] for row in payload['series_memory']['facts']
                         if row['kind'] in ('term', 'address')}
                names = sorted(row['value'] for row in payload['series_memory']['facts'] if row['kind'] == 'alias')
                return fixtures.ContinuityTests.answer(payload, ', '.join(names + [facts['term'], facts['address']]))

            with patch.object(service, 'call_provider', side_effect=translate) as provider:
                group = service.run_group(project, run['id'], run['groups'][0]['id'])['data']
            self.assertEqual(provider.call_count, 2)
            self.assertEqual(group['attempts'][-1]['story_rag']['selected'], len(story))
            recorded = self.preview(project, run)['api_context']
            for stage, request in [(recorded['draft'], provider.call_args_list[0]),
                                   (recorded['review_requests'][0], provider.call_args_list[1])]:
                for section in ('series_memory', 'story_rag'):
                    self.assertEqual(stage['facts'][section], request.args[2][section]['facts'])
            output = group['results'][0]['semantic_translation']
            self.assertIn('Mio, Ren, tinh đồ', output)
            self.assertIn(expected_address, output)
            accepted.append(group['status'])
        self.assertEqual(Counter(accepted), {'completed': 2})

        second = self.rows(self.volume2, '002.png')[0]
        self.roles(self.volume2, second, 'ren', 'mio')
        run = self.prepare(self.volume2, 'exact')
        addresses = self.values(self.preview(self.volume2, run, run['groups'][1]), 'series_memory')
        self.assertIn('tôi → cô', addresses)
        self.assertNotIn('anh → em', addresses)
        self.assertNotIn('em → anh', addresses)

    def test_summary_is_ineligible_at_its_latest_evidence_and_across_mixed_group(self):
        run = self.prepare(self.chapter2, 'exact')
        before, same_page, later = [self.preview(self.chapter2, run, group) for group in run['groups']]
        for view in (before, same_page):
            self.assertNotIn('Mio đã mở khóa hải đăng.', self.values(view, 'story_rag'))
        self.assertIn('Mio đã mở khóa hải đăng.', self.values(later, 'story_rag'))
        batched = self.prepare(self.chapter2, 'exact', group_size=10)
        self.assertGreater(len(batched['groups'][0]['targets']), 1)
        self.assertNotIn('Mio đã mở khóa hải đăng.', self.values(self.preview(self.chapter2, batched), 'story_rag'))

    def test_story_off_and_unknown_attribution_leave_only_exact_non_role_facts(self):
        project = self.chapter2
        request = self.memory(project, 'prescan')
        self.assertTrue(request['rows'])
        run = self.prepare(project, None)
        view = self.preview(project, run)
        self.assertNotIn('story_rag', view['payload'])
        self.assertNotIn('story_rag', view)
        self.assertEqual(self.values(view, 'series_memory'), {'Ren', 'Mio', 'tinh đồ'})
        self.assertEqual(view['payload']['segments'][0]['speaker'], {'status': 'unknown'})
        explicit = self.prepare(project, 'off')
        self.assertEqual(explicit['profile_revision'], run['profile_revision'])
        self.assertEqual(self.preview(project, explicit)['payload'], view['payload'])

    def test_revising_other_evidence_removes_summary_and_blocks_backdating(self):
        start, end = (self.rows(self.chapter2, f'{page:03}.png')[0] for page in (1, 2))
        fact = self.propose(self.chapter2, start, 'chapter_summary', 'ren', '灯台', 'PENDING',
                            supporting_sources=[self.support(end)])
        with self.assertRaisesRegex(ValueError, 'latest evidence'):
            self.memory(self.chapter2, 'edit', fact_id=fact['fact_id'], revision=fact['revision'],
                        editor='synthetic-fixture', value='PENDING', known_from=[1, 2, 1], valid_from=[1, 2, 1])
        service.edit_source(self.chapter2, end['segment_id'], '美緒は鍵について聞いた。', verified=True)
        with self.assertRaisesRegex(ValueError, 'Evidence'):
            self.memory(self.chapter2, 'approved', fact_id=fact['fact_id'],
                        revision=fact['revision'], editor='synthetic-fixture')
        run = self.prepare(self.volume2, 'exact')
        self.assertNotIn('Mio đã mở khóa hải đăng.', self.values(self.preview(self.volume2, run), 'story_rag'))

    def test_withdrawn_verification_blocks_story_even_with_same_text_revision(self):
        end = self.rows(self.chapter2, '002.png')[0]
        run = self.prepare(self.volume2, 'exact')
        self.assertIn('Mio đã mở khóa hải đăng.', self.values(self.preview(self.volume2, run), 'story_rag'))
        changed = service.edit_source(self.chapter2, end['segment_id'], end['text'], verified=False)['data']
        self.assertEqual(changed['source_revision'], end['revision'])
        self.assertNotIn('Mio đã mở khóa hải đăng.', self.values(self.preview(self.volume2, run), 'story_rag'))

    def test_story_toggle_preserves_exact_names_on_corrected_sources(self):
        source = self.rows(self.first, '001.png')[0]
        service.edit_source(self.first, source['segment_id'], source['text'], verified=False)
        for mode in ('off', 'exact'):
            run = self.prepare(self.chapter2, mode)
            view = self.preview(self.chapter2, run)
            self.assertEqual(self.values(view, 'series_memory'), {'Ren', 'Mio', 'tinh đồ'})
            self.assertFalse(self.values(view, 'story_rag'))

    def test_changing_a_supporting_source_during_draft_does_not_publish_stale_context(self):
        from manga_ai.translation.series_memory import MemoryConflict
        run = self.prepare(self.volume2, 'exact')
        group = run['groups'][0]
        end = self.rows(self.chapter2, '002.png')[0]

        def answer(profile, system, payload):
            if 'draft_translations' not in payload:
                self.assertIn('Mio đã mở khóa hải đăng.', self.values({'payload': payload}, 'story_rag'))
                service.edit_source(self.chapter2, end['segment_id'], '美緒は鍵を失くした。', verified=True)
            return fixtures.ContinuityTests.answer(payload)

        with patch.object(service, 'call_provider', side_effect=answer), self.assertRaises(MemoryConflict):
            service.run_group(self.volume2, run['id'], group['id'])
        stored = service.load(self.volume2)['runs'][-1]['groups'][0]
        self.assertNotEqual(stored['status'], 'completed')
        self.assertFalse(stored['results'])
        fresh = self.preview(self.volume2, run)
        self.assertNotIn('Mio đã mở khóa hải đăng.', self.values(fresh, 'story_rag'))

    def test_semantic_ranker_receives_only_eligible_facts_and_is_optional(self):
        self.approve(self.first, self.source, 'event', 'person', '波止場', 'Đã thấy thuyền ở bến.')
        run = self.prepare(self.chapter2, 'semantic')
        calls = []

        def rank(rows, targets):
            calls.append([row['value'] for row in rows])
            self.assertTrue(all('SPOILER' not in row['value'] for row in rows))
            self.assertTrue(all(row['kind'] != 'chapter_summary' for row in rows))
            self.assertTrue(all(row['value'] not in ('PROPOSED_UNREVIEWED', 'OTHER_EDITION') for row in rows))
            return np.full((len(targets), len(rows)), .95)

        with patch('manga_ai.translation.story_retrieval._semantic', side_effect=rank):
            view = self.preview(self.chapter2, run)
        self.assertTrue(calls)
        self.assertIn('Đã thấy thuyền ở bến.', self.values(view, 'story_rag'))
        with patch('manga_ai.translation.story_retrieval._semantic', side_effect=RuntimeError('missing optional model')):
            fallback = self.preview(self.chapter2, run)
        self.assertEqual(fallback['story_rag']['status'], 'exact_fallback')
        self.assertEqual(self.values(fallback, 'story_rag'), {'Hai người hẹn ở hải đăng.'})

    def test_prescan_does_not_use_future_alias_or_confirm_a_mention(self):
        chapter = self.chapter2
        row = next(s for s in service.load(chapter)['pages'][0]['segments'])
        text = '透子：美緒さん、蓮のことを聞いた。'
        service.edit_source(chapter, row['id'], text, verified=True)
        self.register(chapter, import_from=self.future)
        scan = self.memory(chapter, 'prescan')
        hints = scan['rows'][0]['hints']
        self.assertIsNone(hints['speaker']['id'])
        self.assertEqual(hints['addressee']['id'], 'mio')
        self.assertNotIn('toko', str(hints))
        self.assertIn({'spelling':'蓮', 'ids':['ren']}, hints['mentions'])
        self.assertFalse(scan['rows'][0]['speaker'])
        self.roles(chapter, scan['rows'][0], '', 'mio')
        with self.assertRaisesRegex(ValueError, 'Vai OCR đã đổi'):
            self.roles(chapter, scan['rows'][0], 'ren', 'mio', prescan_revision=scan['revision'])
        self.approve(self.first, self.source, 'role', 'ren', '', 'thủy thủ')
        with self.assertRaisesRegex(ValueError, 'chạy lại pre-scan'):
            self.roles(chapter, scan['rows'][0], 'ren', 'mio', prescan_revision=scan['revision'])

    def test_held_out_target_never_enters_prescan_or_story_retrieval(self):
        volume, pages = next(iter(protected_pages().items()))
        protected = sorted(pages)[0]
        chapter = self.chapter('heldout_fixture', int(volume), 1, ['蓮：美緒、灯台で星図を見よう。'],
                               import_from=self.first)
        state = service.load(chapter)
        page = state['pages'][0]
        manifest = page['manifest']
        state['pages'] = []
        service.save(chapter, state)
        result = service.index_page(chapter, manifest, protected, 1)['data']
        service.edit_source(chapter, result['segments'][0]['id'], result['segments'][0]['jp'], verified=True)
        self.register(chapter, import_from=self.first)
        scan = self.memory(chapter, 'prescan')
        self.assertEqual(scan['rows'], [])
        with patch('manga_ai.translation.story_retrieval._semantic') as rank:
            view = self.preview(chapter, self.prepare(chapter, 'semantic'))
        rank.assert_not_called()
        self.assertNotIn('series_memory', view['payload'])
        self.assertNotIn('story_rag', view['payload'])

    def test_legacy_matcher_cannot_follow_new_story_cue(self):
        from manga_ai.translation.series_memory import Position, SeriesMemory, Target
        with SeriesMemory(self.root / 'series.sqlite3') as store:
            raw = store.db.execute('SELECT * FROM facts WHERE id=?', (self.old_scene,)).fetchone()
            self.assertEqual(raw['object'], '')
            self.assertFalse(Target('t', Position(2, 1, 1), '001', '灯台').matches(raw))

    def test_conflicting_approved_alias_and_story_fact_are_withheld(self):
        self.approve(self.first, self.source, 'alias', 'other-person', '蓮', 'Khác')
        self.approve(self.first, self.source, 'scene', 'ren', '灯台', 'Bản tóm tắt mâu thuẫn.')
        hints = self.memory(self.chapter2, 'prescan')['rows'][0]['hints']
        self.assertIsNone(hints['speaker']['id'])
        run = self.prepare(self.chapter2, 'exact')
        view = self.preview(self.chapter2, run)
        self.assertFalse(self.values(view, 'story_rag'))
        self.assertNotIn('Khác', self.values(view, 'series_memory'))
        self.assertNotIn('Ren', self.values(view, 'series_memory'))
        self.assertIn('Mio', self.values(view, 'series_memory'))
