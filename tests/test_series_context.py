import unittest
from unittest.mock import patch

from manga_ai.io import write_json
from manga_ai.translation import service
from manga_ai.translation.series_memory import Evidence, Fact, MemoryConflict, Position, SeriesMemory
from tests import test_translation_continuity as fixtures


class SeriesContextTest(unittest.TestCase):
    def setUp(self):
        fixtures.ContinuityTests.setUp(self)
        pages = service.load(self.project)['pages']
        first = pages[0]['segments'][0]
        service.edit_source(self.project, first['id'], 'こんばんは', verified=True)
        self.source = service.load(self.project)['pages'][0]['segments'][0]
        self.database = self.root / 'memory.db'
        self.binding = self.root / 'memory-binding.json'
        write_json(self.binding, {
            'schema': 1, 'series': 'example', 'edition': 'ja', 'order_revision': 'r1',
            'sources': {'synthetic-source': {'project': 'project.json', 'segment_id': first['id'], 'page_id': 'page1'}},
            'pages': {
                page['page_id']: {'position': [2, 1, index], 'source_page': f'{index:03d}',
                                  'revisions': {row['id']: row['source_revision'] for row in page['segments']}}
                for index, page in enumerate(pages, 1)
            },
        })
        with SeriesMemory(self.database, create=True) as store:
            def operation(identifier):
                return {'operation_id': identifier, 'actor': 'fixture-editor',
                        'expected_revision': store.revision}
            evidence = Evidence('e', 'example', 'ja', Position(2, 1, 1), '001',
                                self.source['source_revision'], 'r1', 'synthetic-source')
            store.add_evidence(evidence, **operation('evidence'))
            store.propose(Fact('f', 'e', 'term', 'こんにちは', '', 'Xin chào',
                               evidence.position, evidence.position), **operation('propose'))
            store.decide('f', 'approved', **operation('approval'))

    def prepare(self, *, enabled=True):
        profile = {'group_size': 1, 'context_segments': 0, 'dialogue_review': True}
        if enabled:
            profile['series_memory'] = {'binding': self.binding.name, 'database': self.database.name}
        service.save_profile(self.project, profile)
        run = service.prepare(self.project)['data']
        group = next(group for group in run['groups'] if group['targets'][0]['page_id'] == 'page2')
        return run['id'], group['id']

    def test_default_off_and_unavailable_database_fall_back(self):
        for enabled in (False, True):
            with self.subTest(enabled=enabled):
                if enabled:
                    self.database.write_bytes(b'broken database')
                run, group = self.prepare(enabled=enabled)
                requests = []

                def provider(profile, system, payload):
                    requests.append(payload)
                    return fixtures.ContinuityTests.answer(payload)
                with patch.object(service, 'call_provider', side_effect=provider):
                    result = service.run_group(self.project, run, group)['data']
                self.assertTrue(requests)
                self.assertTrue(all('series_memory' not in payload for payload in requests))
                meta = result['attempts'][-1]
                if enabled:
                    self.assertEqual(meta['series_memory']['status'], 'fallback')
                else:
                    self.assertNotIn('series_memory', meta)

    def test_snapshot_reaches_draft_and_integrated_review(self):
        run, group = self.prepare()
        requests = []

        def provider(profile, system, payload):
            requests.append(payload)
            return fixtures.ContinuityTests.answer(payload)
        with patch.object(service, 'call_provider', side_effect=provider):
            results = service.run_group(self.project, run, group)['data']
        self.assertEqual(len(requests), 2)
        self.assertEqual(requests[0]['series_memory'], requests[1]['series_memory'])
        self.assertEqual(requests[0]['series_memory']['facts'][0]['value'], 'Xin chào')
        self.assertEqual(results['attempts'][-1]['series_memory']['fact_count'], 1)

    def test_revocation_during_review_blocks_publish_and_old_draft_cache(self):
        run, group_id = self.prepare()
        original = []

        def provider(profile, system, payload):
            original.append(payload)
            if 'draft_translations' in payload:
                with SeriesMemory(self.database) as store:
                    store.decide('f', 'revoked', actor='fixture-editor', operation_id='revoke',
                                 expected_revision=store.revision)
            return fixtures.ContinuityTests.answer(payload)
        with patch.object(service, 'call_provider', side_effect=provider):
            with self.assertRaises(MemoryConflict):
                service.run_group(self.project, run, group_id)
        group = next(g for r in service.load(self.project)['runs'] if r['id'] == run
                     for g in r['groups'] if g['id'] == group_id)
        self.assertEqual(group['status'], 'failed')
        self.assertFalse(group['results'])
        retried = []

        def retry(profile, system, payload):
            retried.append(payload)
            return fixtures.ContinuityTests.answer(payload)
        with patch.object(service, 'call_provider', side_effect=retry):
            service.run_group(self.project, run, group_id)
        self.assertEqual(len(retried), 2)
        self.assertTrue(all('series_memory' not in payload for payload in retried))
