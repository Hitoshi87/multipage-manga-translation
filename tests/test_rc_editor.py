import argparse
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from manga_ai.held_out import protected_pages
from manga_ai.translation.series_memory import MemoryConflict, SeriesMemory
from scripts.prepare_rc_editor_demo import prepare
from tools import rc_editor


class RCEditorTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / 'isolated'
        prepare(self.root)
        self.pack = rc_editor.manifest(self.root)
        rc_editor.initialize(self.root, self.pack)

    def act(self, action, fact, revision, value=None):
        request = argparse.Namespace(action=action, fact=fact, editor='isolated-test',
                                     revision=revision, value=value, known_at=None,
                                     valid_from=None, valid_until=None)
        return rc_editor.act(self.root, self.pack, request)

    def test_editor_actions_are_explicit_revision_checked_and_reversible(self):
        with SeriesMemory(self.root / 'memory.db') as memory:
            base, rows = rc_editor.memory_view(memory, self.pack)
            self.assertTrue(all(row['status'] == 'proposed' for row in rows))
        edit = self.act('edit', 'clock', base, 'đồng hồ con nước')
        with self.assertRaises(MemoryConflict):
            self.act('accept', 'clock', base)
        approved = self.act('accept', 'clock', edit)
        benchmark = self.root / 'reviewed-benchmark.json'
        rc_editor.benchmark(self.root, self.pack, benchmark)
        reviewed = json.loads(benchmark.read_text())
        term = next(row for row in reviewed['cases'] if row['id'] == 'term')
        self.assertEqual([item['id'] for item in term['contexts']['B']], ['clock'])
        self.assertEqual([item['id'] for item in term['contexts']['C']], ['clock'])
        revoked = self.act('revoke', 'clock', approved)
        self.act('reject', 'star-chart', revoked)
        with SeriesMemory(self.root / 'memory.db') as memory:
            _, rows = rc_editor.memory_view(memory, self.pack)
            states = {row['id']: row['status'] for row in rows}
            self.assertEqual(states['clock'], 'revoked')
            self.assertEqual(states['star-chart'], 'rejected')
        page = self.root / 'review.html'
        rc_editor.render_memory(self.root, self.pack, page)
        self.assertIn('đồng hồ con nước', page.read_text())
        self.assertIn('data:image/png;base64,', page.read_text())

    def test_benchmark_rows_claim_no_responses_and_p8_stays_candidate_only(self):
        actions = self.root / 'benchmark.json'
        rc_editor.benchmark(self.root, self.pack, actions)
        table = json.loads(actions.read_text())
        self.assertEqual(len(table['cases']), 11)
        self.assertTrue(all(case['contexts'] == {'A': [], 'B': [], 'C': [], 'D': None}
                            for case in table['cases']))
        with actions.with_suffix('.csv').open() as stream:
            forms = list(csv.DictReader(stream))
        self.assertEqual(len(forms), 44)
        self.assertTrue(all(not row['editor'] and not row['response_sha256'] for row in forms))
        path = self.root / 'p8.html'
        rc_editor.reference(self.root, self.pack, path)
        queue = json.loads(path.with_suffix('.json').read_text())
        self.assertEqual({pair['status'] for pair in queue['pairs']}, {'candidate'})
        self.assertTrue(queue['needs_split_merge_review'])
        self.assertIn('ref-extra', queue['unmatched_references'])

    def test_held_out_and_mutated_images_are_refused(self):
        filename = self.root / 'development.json'
        data = json.loads(filename.read_text())
        volume, pages = next(iter(protected_pages().items()))
        row = data['sources']['p01']
        row['position'][0] = int(volume)
        row['source_page'] = sorted(pages)[0]
        filename.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, 'Held-out'):
            rc_editor.manifest(self.root)
        row['position'][0] = 1
        row['source_page'] = 'p01.png'
        filename.write_text(json.dumps(data))
        (self.root / row['image']).write_bytes(b'mutated')
        with self.assertRaisesRegex(ValueError, 'Image checksum'):
            rc_editor.manifest(self.root)
