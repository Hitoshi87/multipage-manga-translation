"""Synthetic chapters and volumes exercising the real bridge, payload and publish paths."""
from collections import Counter
import os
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
    def test_late_semantic_match_and_atomic_fallback(self):
        pos = Position(1, 1, 1)
        targets = [Target(str(i), pos, 'p', '港町へ行く') for i in range(9)]
        rows = [dict(id=str(i), kind='event', subject='char' + str(i), object='', value='Bến',
                     valid_from=pos.key(), valid_until=None, known_from=pos.key(), sources=[]) for i in range(25)]
        rows.append(dict(rows[0], id='exact', subject='港町'))

        def late(batch, group):
            self.assertLessEqual(len(group), 8)
            self.assertLessEqual(len(batch), 24)
            return np.array([[.94 if (t.id, r['id']) == ('8', '24') else .45 for r in batch] for t in group])

        payload = {}
        with patch.object(story_retrieval, '_semantic', side_effect=late):
            report = story_retrieval.add(payload, rows, targets, lambda _: True, semantic=True)
        self.assertEqual(report['ranking']['semantic_pairs'], 225)
        self.assertEqual(report['ranking']['semantic_batches'], 4)
        self.assertEqual(report['evidence']['24']['reasons'], {'8': 'semantic'})
        self.assertEqual(report['evidence']['exact']['rank'], 1)
        self.assertNotIn('ranking', payload['story_rag'])
        for bad in (np.array([[1.09]]), np.array([[np.nan]]), RuntimeError('unavailable')):
            payload = {}
            batches = [np.full((8, 24), .95), np.full((8, 1), .95), np.full((1, 24), .95), bad]
            with patch.object(story_retrieval, '_semantic', side_effect=batches):
                report = story_retrieval.add(payload, rows, targets, lambda _: True, semantic=True)
            self.assertEqual(report['status'], 'exact_fallback')
            self.assertEqual(list(report['evidence']), ['exact'])

    def test_approved_name_is_target_specific_and_other_bubbles_get_space(self):
        pos = Position(1, 1, 1)
        targets = [Target('a', pos, 'p', '味沢さん'), Target('b', pos, 'p', '味沢さん'),
                   Target('c', pos, 'p', '港町')]
        payload = {'series_memory': {'facts': [dict(kind='alias', subject='A', object='味沢', value='Ajisawa',
                                                    target_ids=['a'])]}}
        rows = [dict(id=str(i), kind='event', subject='A', object=str(i), value='Đầu bếp',
                     valid_from=pos.key(), valid_until=None, known_from=pos.key(), sources=[]) for i in range(9)]
        rows.append(dict(rows[0], id='last', subject='港町'))
        report = story_retrieval.add(payload, rows, targets, lambda _: True)
        self.assertEqual(report['selected'], story_retrieval.MAX_ITEMS)
        self.assertIn('last', report['evidence'])
        self.assertEqual(report['evidence']['0']['reasons'], {'a': 'approved_name'})
        self.assertEqual(len(report['omitted_by_budget']), 2)

    def test_relationship_boost_requires_both_roles_in_order(self):
        pos = Position(1, 1, 1)
        targets = [Target('a', pos, 'p', 'はい', 'X', 'Y'), Target('b', pos, 'p', 'はい', 'Y', 'X')]
        payload = {'series_memory': {'facts': [dict(kind='address', subject='X', object='Y',
                                                    value='tôi → anh', target_ids=['a', 'b'])]}}
        rows = [dict(id='related', kind='event', subject='X', object='', value='Lời hẹn',
                     valid_from=pos.key(), valid_until=None, known_from=pos.key(), sources=[])]
        report = story_retrieval.add(payload, rows, targets, lambda _: True)
        scores = report['evidence']['related']['scores']
        self.assertGreater(scores['a'], scores['b'])

    def test_chef_migrates_only_new_revisions_and_preserves_places(self):
        from manga_ai.translation.prompts import chef_profile
        old = dict(series_name='ザ・シェフ (The Chef)', general_prompt='Nhân vật chính Shinjuku',
                   address_policy='Shinjuku thường xưng tôi', forbidden_terms=['Ajisawa', 'Shinjuku', 'Other'],
                   glossary='味沢匠 / 味沢 / Ajizawa / Ajisawa → Shinjuku (nhân vật)\n新宿 → Shinjuku',
                   style_examples='味沢 → Shinjuku\n新宿 → Shinjuku')
        state = {'profiles': [{'revision': 'old', 'values': old}]}
        updated = service._profile_for_new_run(state)['values']
        self.assertEqual(updated, chef_profile(updated))
        self.assertIn('Ajisawa → Shinjuku', old['glossary'])
        self.assertNotIn('Ajisawa → Shinjuku', updated['glossary'])
        self.assertIn('新宿 → Shinjuku', updated['glossary'])
        self.assertEqual(updated['forbidden_terms'], ['Other'])
        self.assertEqual(updated['general_prompt'], 'Nhân vật chính Ajisawa')
        self.assertEqual(updated['address_policy'], 'Ajisawa thường xưng tôi')
        self.assertEqual(updated['style_examples'], '新宿 → Shinjuku')
        service._profile_for_new_run(state)
        self.assertEqual(len(state['profiles']), 2)
        other = dict(old, series_name='Other')
        self.assertEqual(chef_profile(other), other)

    def test_chef_qa_does_not_rewrite_mixed_locations_or_markup(self):
        from manga_ai.translation.prompts import chef_profile
        profile = chef_profile({'series_name': 'The Chef'})
        for jp, vi, expected, warn in [
                ('味沢さん', 'Anh Shinjuku!', 'Anh Ajisawa!', False),
                ('味沢…味沢匠', 'Shinjuku… Shinjuku Takumi', 'Ajisawa… Ajisawa Takumi', False),
                ('味沢…味沢匠', 'Shinjuku…', 'Shinjuku…', True),
                ('新宿まで', 'Tới Shinjuku.', 'Tới Shinjuku.', False),
                ('味沢が新宿へ', 'Ajisawa đến Shinjuku.', 'Ajisawa đến Shinjuku.', False),
                ('味沢が新宿へ', 'Shinjuku đến Shinjuku.', 'Shinjuku đến Shinjuku.', True),
                ('栄沢', 'Anh Shinjuku!', 'Anh Shinjuku!', True),
                ('味沢', '{{Shinjuku}}', '{{Shinjuku}}', True)]:
            with self.subTest(jp=jp, vi=vi):
                target = dict(id='x', jp=jp)
                row = dict(id='x', vi=vi, flags=[])
                service._apply_text_qa([row], dict(targets=[target]), {}, {'x': target}, {'x': 0}, profile)
                self.assertEqual(row['vi'], expected)
                self.assertEqual('meaning_name' in row.get('_qa_warnings', []), warn)
                if vi != expected:
                    self.assertEqual(row['_provider_translation'], vi)

    def test_quarantine_conflicting_fact_without_renaming_a_place(self):
        from manga_ai.translation.series_context import _exclude_legacy_names
        old = dict(id='old', object='味沢', value='Shinjuku')
        place = dict(id='place', object='新宿', value='Shinjuku')
        result = {'facts': [old, place], 'story': [dict(old, id='story')], 'revision': 'unchanged'}
        _exclude_legacy_names(result)
        self.assertEqual(result, {'facts': [place], 'story': [], 'revision': 'unchanged',
                                  'name_conflicts': ['old', 'story']})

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
        payload = {}
        with patch.object(story_retrieval, '_semantic', return_value=np.full((3, 1), .95)):
            report = story_retrieval.add(payload, [fact], targets, lambda trial: len(
                trial['story_rag']['facts'][0]['target_ids']) == 1, semantic=True)
        self.assertEqual(payload['story_rag']['facts'][0]['target_ids'], ['A'])
        self.assertEqual(report['omitted_targets'], {'f': ['B']})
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
        env_patch = patch.dict(os.environ, {
            'MMT_APP_DATA_DIR': str(self.root / '_appdata'),
            'MMT_SHARED_LIBRARY_DIR': '0',
        })
        env_patch.start()
        self.addCleanup(env_patch.stop)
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

    def prepare(self, project, mode, *, group_size=1, enhanced=False):
        profile = {**service.load(project)['profiles'][-1]['values'],
                   'series_memory': self.settings(project, mode), 'group_size': group_size}
        if enhanced:
            profile['series_memory']['context_qa'] = True
        service.save_profile(project, profile)
        return service.prepare(project)['data']

    @staticmethod
    def preview(project, run, group=None):
        return dispatch({'operation': 'translation_preview_group', 'project': str(project), 'run_id': run['id'],
                         'group_id': (group or run['groups'][0])['id']})

    @staticmethod
    def values(view, section):
        return {row['value'] for row in view['payload'].get(section, {}).get('facts', [])}

    def test_auto_topic_handles_family_names_and_discards_unverified_pages(self):
        p = self.chapter('Vol6', 6, 1, ['城ノ内由美子が到着。', '城ノ内さん、おはよう。'])
        self.assertFalse(self.memory(p, 'learning_preview',page_id='001.png')['proposals'])
        preview = self.memory(p, 'learning_preview', page_id='002.png')
        self.assertEqual(preview['proposals'][0]['object'], '城ノ内')
        source = self.rows(p,'002.png')[0]
        service.edit_source(p, source['segment_id'], source['text'], verified=False)
        strict_cfg = {**self.settings(p), 'allow_unverified_context': False}
        self.assertFalse(dispatch({'operation': 'translation_memory', 'action': 'learning_preview',
                                   'project': str(p), 'settings': strict_cfg, 'page_id': '002.png'})['proposals'])

    def test_chapter_extract_is_causal_idempotent_and_requires_all_sources(self):
        p = self.chapter('Vol8', 8, 1, ['船長が出発した。', '船長は海にいる。', '船長は？'])
        fields = dict(page_id='002.png', cue='船長')
        self.assertFalse(self.memory(p, 'learning_preview', page_id='001.png')['proposals'])
        preview = self.memory(p, 'learning_preview', **fields)
        item, = preview['proposals']
        self.assertEqual([s['page'] for s in item['sources']], ['001.png','002.png'])
        self.assertEqual(item['kind'], 'chapter_summary')
        req = dict(**fields, revision=preview['revision'], proposal_id=item['id'], editor='editor')
        proposed = self.memory(p, 'learning_propose', **req)
        self.assertEqual(self.memory(p, 'learning_propose', **req)['revision'], proposed['revision'])
        run = self.prepare(p, 'exact')
        def present(i):
            return item['value'] in self.values(self.preview(p, run, run['groups'][i]), 'story_rag')
        self.assertFalse(present(2))
        accepted = self.memory(p, 'approved', fact_id=item['id'], revision=proposed['revision'], editor='editor')
        self.assertEqual([present(i) for i in range(3)], [False, False, True])
        self.assertEqual(self.memory(p, 'learning_propose', **req)['status'], 'approved')
        # A second chapter can recover the same evidence locators.
        future = self.chapter('Vol9', 9, 1, ['船長は？'])
        later = self.prepare(future, 'exact')
        self.assertIn(item['value'], self.values(self.preview(future, later), 'story_rag'))
        service.edit_source(p, self.rows(p, '002.png')[0]['segment_id'], '船長が戻った。', verified=True)
        self.assertNotIn(item['value'], self.values(self.preview(future, later), 'story_rag'))
        with self.assertRaisesRegex(ValueError, 'thay đổi'):
            self.memory(p, 'learning_propose', **req)
        self.memory(p, 'revoked', fact_id=item['id'], revision=accepted['revision'], editor='editor')

    def _learn_fixture(self):
        from manga_ai.feedback_importer import apply_decision
        p = self.chapter('Vol7', 7, 1, ['春子さん、お待ちください。','春子さん、どうぞ。'])
        src = self.rows(p,'001.png')[0]
        self.roles(p, src, 'ken', 'haru')
        run = self.prepare(p, 'exact', enhanced=True)
        state = service.load(p)
        g = state['runs'][-1]['groups'][0]
        g.update(status='completed', results=[dict(g['targets'][0], status='needs_review',
                                                   semantic_translation='Mời cô Hana.', flags=[])])
        service.save(p, state)
        def decide(intent, text):
            return apply_decision(p, dict(candidate_id=src['segment_id'], run_id=run['id'], reviewer='test',
                segment_id=src['segment_id'], region_id=src['region_id'], expected_source_revision=src['revision'],
                intent=intent, text=text))
        return p, src, run, decide

    def test_feedback_requires_semantics_and_verified_direction_and_blocks_stale_approval(self):
        p, src, run, decide = self._learn_fixture()
        def preview():
            return self.memory(p, 'learning_preview', page_id='001.png')
        for intent, text in [('record_only', 'Haruko'), ('approve_lettering', 'Mời cô Haruko.'),
                             ('approve_semantic', 'Mời cô\nHana.')]:
            decide(intent, text)
            self.assertFalse(preview()['proposals'])
        decide('approve_semantic', 'Cô Haruko, tôi mời cô.')
        scan = preview()
        alias, address = scan['proposals']
        self.assertEqual([alias['kind'],alias['subject'],alias['object'],alias['value']],
                         ['alias','haru','春子','Haruko'])
        self.assertEqual([address['subject'],address['object'],address['value']], ['ken','haru','tôi → cô'])
        def propose(row):
            return self.memory(p, 'learning_propose', page_id='001.png', editor='test',
                               revision=preview()['revision'], proposal_id=row['id'])
        res = propose(alias)
        self.memory(p, 'approved', editor='test', revision=res['revision'], fact_id=alias['id'])
        def names():
            return self.values(self.preview(p,run,run['groups'][1]), 'series_memory')
        self.assertIn('Haruko', names())
        res = propose(address)
        decide('approve_semantic', 'Tôi mời cô Hana.')
        self.assertNotIn('Haruko', names())
        with self.assertRaisesRegex(ValueError, 'Phản hồi'):
            self.memory(p, 'approved', editor='test', revision=res['revision'], fact_id=address['id'])

    def test_rejected_and_revoked_learning_do_not_reappear_or_train_roles(self):
        p, src, run, decide = self._learn_fixture()
        decide('approve_semantic','Cô Haruko, tôi mời cô.')
        for row in self.memory(p,'learning_preview',page_id='001.png')['proposals']:
            params = dict(page_id='001.png', editor='test', proposal_id=row['id'],
                          revision=self.memory(p,'status')['revision'])
            result = self.memory(p,'learning_propose', **params)
            for action in (['approved','revoked'] if row['kind']=='alias' else ['rejected']):
                result = self.memory(p, action, fact_id=row['id'], editor='test', revision=result['revision'])
            self.assertEqual(self.memory(p,'learning_propose', **params)['status'],action)
        self.roles(p,src,'ken','')
        self.assertFalse(self.memory(p,'learning_preview',page_id='001.png')['proposals'])

    def test_confirmed_roles_are_scoped_and_dispatch_receipts_match_both_passes(self):
        project = self.volume2
        self.roles(project, self.rows(project, '001.png')[0], 'mio', 'ren')
        self.roles(project, self.rows(project, '002.png')[0], 'ren', 'mio')
        legacy = self.preview(project, self.prepare(project, 'off'))['payload']
        self.assertEqual(legacy['segments'][0]['speaker'], {'status': 'unknown'})
        run = self.prepare(project, 'exact', group_size=2, enhanced=True)
        self.assertEqual(run['context_qa_version'], 6)
        group = run['groups'][0]
        seen = []

        def translate(profile, system, payload):
            self.assertNotIn('synthetic-fixture', str(payload))
            self.assertNotIn('OTHER_EDITION', str(payload))
            self.assertNotIn('PROPOSED_UNREVIEWED', str(payload))
            self.assertNotIn('SPOILER', str(payload))
            roles = {}
            for segment, pair in zip(payload['segments'], [('mio','ren'), ('ren','mio')]):
                for field, value in zip(('speaker', 'addressee'), pair):
                    self.assertEqual(segment[field], {'id': value, 'status': 'confirmed'})
                roles[segment['id']] = dict(zip(('speaker', 'addressee'), pair))
            self.assertEqual(len(roles), 2)
            self.assertEqual({f['value']: f['target_ids'] for f in payload['series_memory']['facts']
                              if f['kind'] == 'address'}, {'em → anh': [list(roles)[0]], 'tôi → cô': [list(roles)[1]]})
            seen.append((roles, service.digest(payload)))
            return fixtures.ContinuityTests.answer(payload, 'Ren và Mio.')

        with patch.object(service, 'call_provider', side_effect=translate):
            service.run_group(project, run['id'], group['id'])
        receipt = self.preview(project, run)['api_context']
        self.assertEqual(seen, [(r['roles'], r['payload_sha256'])
                                for r in (receipt['draft'], receipt['review_requests'][0])])

    def test_strict_both_http_requests_include_scoped_memory_and_story(self):
        import hashlib
        import io
        import json
        from manga_ai.translation import providers

        project = self.volume2
        self.roles(project, self.rows(project, '001.png')[0], 'mio', 'ren')
        first = self.rows(project, '001.png')[0]
        service.edit_ruby(project, first['segment_id'], [{'base': '美緒', 'reading': 'みお'}], confirmed=True)
        config = dict(self.settings(project, 'exact'), context_qa=True, require_context=True)
        service.save_profile(project, {**service.load(project)['profiles'][-1]['values'], 'series_memory':config})
        run = service.prepare(project)['data']
        observed = []
        self.assertEqual(run['context_qa_version'], 8)
        self.assertFalse(self.preview(project, run)['memory']['blocked'])

        def send(request, timeout):
            body = json.loads(request.data)
            payload = json.loads(body['messages'][-1]['content'])
            self.assertTrue(payload['series_memory']['facts'])
            self.assertTrue(payload['story_rag']['facts'])
            self.assertIn('context_check', payload['task'])
            self.assertEqual(payload['segments'][0]['name_readings'], {'美緒': 'Mio'})
            if 'draft_translations' in payload:
                from manga_ai.translation.verified_terms import CHECKS
                self.assertIn({'id': payload['segments'][0]['id'], 'check': CHECKS['meaning_term']},
                              payload['meaning_checks'])
            self.assertEqual(payload['output_ids'], [row['id'] for row in payload['segments']])
            for segment in payload['segments']:
                for ref, section in [('memory_refs', 'series_memory'), ('story_refs', 'story_rag')]:
                    self.assertEqual(segment.get(ref, []), [
                        i for i, fact in enumerate(payload[section]['facts'], 1)
                        if segment['id'] in fact['target_ids']])
            observed.append((hashlib.sha256(request.data).hexdigest(), service.digest(payload)))
            raw, _ = fixtures.ContinuityTests.answer(payload, 'Mio và Ren.')
            response = io.BytesIO(json.dumps({'choices':[{'finish_reason':'stop', 'message':{'content':raw}}]}).encode())
            response.status = 200
            return response

        with patch.object(providers, 'find_key', return_value=('secret-token', 'test')), patch.object(
                providers, 'urlopen', side_effect=send):
            group = service.run_group(project, run['id'], run['groups'][0]['id'])['data']
            self.assertIn('meaning_term', group['results'][0]['qa_warnings'])
            self.assertIn('needs_review', group['results'][0]['flags'])
        receipt = self.preview(project, run)['api_context']
        self.assertNotIn('secret-token', str(receipt))
        self.assertEqual(len(observed), 2)
        for pair, record in zip(observed, [receipt['draft'], receipt['review_requests'][0]]):
            wire = record['wire_context']
            self.assertEqual(list(wire['target_map'].values()), [s['id'] for s in run['groups'][0]['targets']])
            self.assertNotEqual(record['logical_payload_sha256'], record['payload_sha256'])
            self.assertEqual(pair, (wire['body_sha256'], record['payload_sha256']))
            self.assertEqual(wire['payload_sha256'], record['payload_sha256'])
            self.assertEqual((wire['http_status'], wire['both']), (200, 1))

    def test_visual_qa_uses_scoped_roles_and_retrieves_approved_context(self):
        from manga_ai.translation import visual_qa

        project = self.volume2
        self.roles(project, self.rows(project, '001.png')[0], 'mio', 'ren')
        state = service.load(project)
        page = state['pages'][0]
        segment = page['segments'][0]
        segment['visual_decision'] = dict(source_revision=segment['source_revision'],
                                          scope=['Synthetic', 'ja', 'story-v1'],
                                          editor='fixture', confirmed=['mio', 'ren'])
        profile = {'series_memory': self.settings(project, 'exact')}
        roles, smart, facts = visual_qa._context(project, state, profile, page, [segment])
        packed = visual_qa._target_context([segment], roles, smart, facts)
        self.assertEqual(packed['approved_roles'], [
            dict(id=1, via='smart_vision', speaker='P1', addressee='P2')])
        self.assertIn('em → anh', [f['value'] for f in packed['series_memory']])
        self.assertTrue(packed['story_rag'])
        self.assertFalse(any(value in str(packed) for value in
                             ('SPOILER', 'OTHER_EDITION', 'PROPOSED_UNREVIEWED', 'source_ref')))
        segment['visual_decision']['source_revision'] = 'obsolete'
        self.assertFalse(visual_qa._context(project, state, profile, page, [segment])[1])

    def test_strict_missing_data_stops_before_draft(self):
        project = self.first
        config = dict(self.settings(project, 'exact'), context_qa=True, require_context=True)
        service.save_profile(project, {**service.load(project)['profiles'][-1]['values'], 'series_memory':config})
        run = service.prepare(project)['data']
        self.assertTrue(self.preview(project, run)['memory']['blocked'])
        with patch.object(service, 'call_provider') as send, self.assertRaisesRegex(ValueError, 'Story RAG'):
            service.run_group(project, run['id'], run['groups'][0]['id'])
        send.assert_not_called()

    def test_strict_missing_or_disjoint_and_foreign_targets(self):
        from manga_ai.translation.series_context import check_delivery, validate_setting
        with self.assertRaises(ValueError):
            validate_setting(dict(self.settings(self.volume2), require_context=True))
        payload = dict(segments=[dict(id='a'),dict(id='b')],
                       series_memory={'facts':[dict(value='A', target_ids=['a'])]})
        for ids in (['b'], ['bad'], [], ['a','a']):
            payload['story_rag'] = {'facts':[dict(value='B', target_ids=ids)]}
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                check_delivery(payload, required=True)

    def test_stale_foreign_and_unconfirmed_roles_do_not_unlock_address(self):
        project = self.volume2
        self.roles(project, self.rows(project, '001.png')[0], 'mio', 'ren')
        run = self.prepare(project, 'off', enhanced=True)
        state = service.load(project)
        row = state['pages'][0]['segments'][0]
        original = dict(row['speaker'])
        for change in ({'scope': {}}, {'source_revision': 'old'}, {'status': 'candidate'}, {'scope': None}):
            row['speaker'] = {**original, **change}
            service.save(project, state)
            view = self.preview(project, run)
            segment = view['payload']['segments'][0]
            self.assertEqual(segment['speaker'], {'status': 'unknown'})
            self.assertEqual(segment['addressee']['id'], 'ren')
            self.assertNotIn('em → anh', self.values(view, 'series_memory'))
            self.assertNotIn('story_rag', view['payload'])

    def test_role_change_invalidates_unpublished_draft_even_without_matching_facts(self):
        from manga_ai.translation.series_memory import MemoryConflict
        project = self.volume2
        source = self.rows(project, '001.png')[0]
        self.roles(project, source, 'a', '')
        run = self.prepare(project, 'off', enhanced=True)
        speakers = []
        reviews = []
        def translate(profile, system, payload):
            if 'draft_translations' not in payload:
                speakers.append(payload['segments'][0]['speaker']['id'])
                if len(speakers) == 1:
                    self.roles(project, source, 'b', '')
            else:
                reviews.append(payload['segments'][0]['speaker']['id'])
            return fixtures.ContinuityTests.answer(payload, 'Ren và Mio.')
        with patch.object(service, 'call_provider', side_effect=translate):
            with self.assertRaises(MemoryConflict):
                service.run_group(project, run['id'], run['groups'][0]['id'])
            self.assertFalse(service.load(project)['runs'][-1]['groups'][0]['results'])
            service.run_group(project, run['id'], run['groups'][0]['id'])
        self.assertEqual(speakers, ['a', 'b'])
        self.assertEqual(reviews, ['b'])

    def test_current_source_spelling_is_checked_locally_only_and_conflicts_suppressed(self):
        project = self.chapter('new-name', 3, 1, ['太郎君', '太郎君'], import_from=self.volume2)
        source = self.rows(project,'001.png')[0]
        self.approve(project, source, 'alias', 'taro', '太郎', 'Taro')
        run = self.prepare(project, 'exact', group_size=2, enhanced=True)
        def translate(profile, system, payload):
            self.assertNotIn('Taro', str(payload))
            return fixtures.ContinuityTests.answer(payload, 'Chào Ta.')
        with patch.object(service, 'call_provider', side_effect=translate):
            group = service.run_group(project, run['id'], run['groups'][0]['id'])['data']
        self.assertIn('meaning_name', group['results'][0]['qa_warnings'])
        self.assertEqual(group['results'][0]['status'], 'needs_review')
        self.assertNotIn('meaning_name', group['results'][1].get('qa_warnings', []))
        self.assertEqual(self.preview(project, run)['api_context']['local_name_checks'][0]['value'], 'Taro')
        self.approve(project, source, 'alias', 'taro2', '太郎', 'Tarō')
        run = self.prepare(project, 'exact', group_size=2, enhanced=True)
        with patch.object(service, 'call_provider', side_effect=translate):
            service.run_group(project, run['id'], run['groups'][0]['id'])
        self.assertFalse(self.preview(project, run)['api_context']['local_name_checks'])

    def test_priorities_keep_direct_facts_and_omit_quoted_address(self):
        from manga_ai.translation.series_context import add_context
        project = self.chapter('quoted', 3, 1, ['「こんにちは」','美緒、蓮'], import_from=self.volume2)
        for page in ('001.png','002.png'):
            self.roles(project, self.rows(project, page)[0], 'ren', 'mio')
        run = self.prepare(project, 'off', enhanced=True)
        self.assertNotIn('tôi → cô', self.values(self.preview(project, run), 'series_memory'))
        with patch('manga_ai.translation.series_context.MAX_FACTS',1):
            view = self.preview(project, run, run['groups'][1])
            self.assertEqual(self.values(view,'series_memory'), {'tôi → cô'})
        payload = {'context_only':['old','recent']}
        add_context(payload, view['payload']['series_memory']['facts'],
                    lambda p: 'series_memory' not in p or len(p['context_only']) <= 1, prioritize=True)
        self.assertEqual(payload['context_only'], ['recent'])
        self.assertEqual(payload['series_memory'], view['payload']['series_memory'])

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
        service.save_profile(self.volume2, {'series_memory': {**self.settings(self.volume2, 'exact'), 'allow_unverified_context': False}, 'vision_mode': 'off'})
        run = service.prepare(self.volume2)['data']
        self.assertIn('Mio đã mở khóa hải đăng.', self.values(self.preview(self.volume2, run), 'story_rag'))
        changed = service.edit_source(self.chapter2, end['segment_id'], end['text'], verified=False)['data']
        self.assertEqual(changed['source_revision'], end['revision'])
        self.assertNotIn('Mio đã mở khóa hải đăng.', self.values(self.preview(self.volume2, run), 'story_rag'))

    def test_story_toggle_preserves_exact_names_on_corrected_sources(self):
        source = self.rows(self.first, '001.png')[0]
        service.edit_source(self.first, source['segment_id'], source['text'], verified=False)
        for mode in ('off', 'exact'):
            service.save_profile(self.chapter2, {'series_memory': {**self.settings(self.chapter2, mode), 'allow_unverified_context': False}, 'vision_mode': 'off'})
            run = service.prepare(self.chapter2)['data']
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
        from manga_ai import held_out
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
        with patch.object(held_out, '_DEFAULT_SPLIT_SERIES', held_out._DEFAULT_SPLIT_SERIES | {'synthetic'}):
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
