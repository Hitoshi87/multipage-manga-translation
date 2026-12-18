from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from manga_ai.held_out import protected_pages
from manga_ai.translation.series_memory import Evidence, Fact, MemoryConflict, Position, SCHEMA_VERSION, SeriesMemory


def evidence(*, evidence_id='e1', series='fixture', edition='ja', page_id='001', volume=1):
    return Evidence(evidence_id, series, edition, Position(volume, 1, 1), page_id,
                    'ocr-r1', 'order-r1', 'synthetic-page')


class SeriesMemoryTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'memory.db'
        self.memory = SeriesMemory(self.path, create=True)
        self.addCleanup(self.memory.db.close)

    def change(self, operation_id):
        return dict(operation_id=operation_id, actor='fixture-editor',
                    expected_revision=self.memory.revision)

    def test_proposal_explicit_decision_conflict_and_invalidation(self):
        page = evidence()
        original_change = self.change('source')
        inserted = self.memory.add_evidence(page, **original_change)
        fact = Fact('f1', page.id, 'alias', 'p1', '', 'Lam', page.position, page.position)
        self.memory.propose(fact, **self.change('propose'))
        self.assertEqual(self.memory.add_evidence(page, **original_change), inserted)
        with self.assertRaises(MemoryConflict):
            self.memory.decide(fact.id, 'approved', **original_change)
        with SeriesMemory(self.path) as second:
            with self.assertRaises(MemoryConflict):
                second.decide(fact.id, 'approved', operation_id='concurrent',
                              actor='other-editor', expected_revision=inserted)
        self.memory.decide(fact.id, 'approved', **self.change('approve'))
        with self.assertRaises(MemoryConflict):
            self.memory.invalidate_evidence(page.id, 'wrong', **self.change('invalidate'))
        self.memory.invalidate_evidence(page.id, page.source_revision, **self.change('invalidate'))
        status = self.memory.db.execute('SELECT status FROM facts WHERE id=?', (fact.id,)).fetchone()[0]
        self.assertEqual(status, 'revoked')

    def test_held_out_evidence_is_rejected(self):
        volume, pages = next(iter(protected_pages().items()))
        page_id = sorted(pages)[0]
        with self.assertRaisesRegex(ValueError, 'Held-out'):
            self.memory.add_evidence(evidence(series='The Chef', volume=int(volume), page_id=page_id),
                                     **self.change('held-out'))
        # Other manga series are not blocked by The Chef's frozen evaluation split.
        self.memory.add_evidence(evidence(series='Other Manga', volume=int(volume), page_id=page_id),
                                 **self.change('other-series'))

    def test_backup_restore_changes_identity_and_preserves_provenance(self):
        self.memory.add_evidence(evidence(), **self.change('source'))
        backup = self.path.with_name('backup.db')
        restored = self.path.with_name('restored.db')
        self.memory.backup(backup)
        with self.assertRaises(FileExistsError):
            self.memory.backup(backup)
        SeriesMemory.restore(backup, restored)
        with SeriesMemory(restored) as recovered:
            self.assertNotEqual(recovered.revision, self.memory.revision)
            self.assertEqual(recovered.db.execute('SELECT source_revision FROM evidence').fetchone()[0], 'ocr-r1')

    def test_missing_and_unsupported_store_are_not_initialized(self):
        missing = self.path.with_name('missing.db')
        with self.assertRaises(sqlite3.OperationalError):
            SeriesMemory(missing)
        self.assertFalse(missing.exists())
        self.memory.db.execute('PRAGMA user_version=100')
        with self.assertRaisesRegex(ValueError, 'Unsupported'):
            SeriesMemory(self.path)

    def approve(self, identifier, page, kind, subject, object_id, value, *, known=None, until=None):
        fact = Fact(identifier, page.id, kind, subject, object_id, value,
                    known or page.position, page.position, until)
        self.memory.propose(fact, **self.change('propose-' + identifier))
        self.memory.decide(fact.id, 'approved', **self.change('approve-' + identifier))

    def test_causal_retrieval_across_volumes_and_directed_addresses(self):
        from manga_ai.translation.series_memory import Scope, Target
        page = evidence()
        self.memory.add_evidence(page, **self.change('source'))
        self.approve('name', page, 'alias', 'p1', '', 'Lam')
        self.approve('term', page, 'term', '星図', '', 'tinh đồ')
        self.approve('forward', page, 'address', 'p1', 'p2', 'anh')
        self.approve('reverse', page, 'address', 'p2', 'p1', 'em')
        self.approve('future', page, 'event', 'secret', '星図', 'spoiler', known=Position(2, 1, 6))
        self.approve('expires', page, 'address', 'p1', 'p2', 'chị', until=Position(2, 1, 5))
        other = evidence(evidence_id='e2', edition='en')
        self.memory.add_evidence(other, **self.change('other-source'))
        self.approve('edition', other, 'term', '星図', '', 'other edition')
        targets = [Target('forward', Position(2, 1, 5), '005', '星図', 'p1', 'p2'),
                   Target('reverse', Position(2, 1, 6), '006', '星図', 'p2', 'p1'),
                   Target('unknown', Position(2, 1, 7), '007', '星図', 'p1')]
        scope = Scope('fixture', 'ja', 'order-r1')
        revisions = {page.source_ref: page.source_revision}
        snapshot = self.memory.retrieve(scope, targets, revisions, audit_id='group-1')
        self.assertEqual({row['id']: row['target_ids'] for row in snapshot['facts']}, {
            'name': ['forward', 'reverse', 'unknown'], 'term': ['forward', 'reverse', 'unknown'],
            'forward': ['forward'], 'reverse': ['reverse'],
        })
        self.assertEqual(self.memory.retrieve(scope, targets, {}, limit=1)['facts'], [])
        self.assertEqual(self.memory.retrieve(Scope('fixture', 'ja', 'order-r2'), targets, revisions)['facts'], [])
        self.assertEqual(self.memory.db.execute('SELECT count(*) FROM retrievals').fetchone()[0], 1)
        self.memory.invalidate_evidence(page.id, page.source_revision, **self.change('ocr-corrected'))
        self.assertEqual(self.memory.retrieve(scope, targets, revisions)['facts'], [])

    def test_conflicting_values_and_same_page_knowledge_are_excluded(self):
        from manga_ai.translation.series_memory import Scope, Target
        page = evidence()
        self.memory.add_evidence(page, **self.change('source'))
        for identifier, value in [('f1', 'tinh đồ'), ('f2', 'bản đồ sao')]:
            self.approve(identifier, page, 'term', '星図', '', value)
        self.approve('future', page, 'event', 'secret', '星図', 'spoiler', known=Position(1, 1, 2))
        result = self.memory.retrieve(Scope('fixture', 'ja', 'order-r1'),
                                      [Target('t', Position(1, 1, 2), '002', '星図')],
                                      {page.source_ref: page.source_revision})
        self.assertEqual(result['facts'], [])


    def test_explicit_interval_and_interrupted_write(self):
        from manga_ai.translation.series_memory import Scope, Target
        page = evidence()
        self.memory.add_evidence(page, **self.change('source'))
        self.approve('older', page, 'address', 'p1', 'p2', 'chú', until=Position(2, 1, 2))
        fact = Fact('newer', page.id, 'address', 'p1', 'p2', 'anh', page.position, Position(2, 1, 2))
        self.memory.propose(fact, **self.change('new-proposal'))
        self.memory.decide(fact.id, 'approved', **self.change('new-approval'))
        before = self.memory.revision
        with self.assertRaisesRegex(OSError, 'simulated'):
            with self.memory.transaction(write=True):
                self.memory.db.execute("UPDATE facts SET status='revoked'")
                self.memory.db.execute("UPDATE memory_state SET revision='partial'")
                raise OSError('simulated crash before commit')
        with SeriesMemory(self.path) as recovered:
            snapshot = recovered.retrieve(
                Scope('fixture', 'ja', 'order-r1'),
                [Target('first', Position(2, 1, 1), '001', '会話', 'p1', 'p2'),
                 Target('second', Position(2, 1, 2), '002', '会話', 'p1', 'p2')],
                {page.source_ref: page.source_revision},
            )
        self.assertEqual(snapshot['revision'], before)
        self.assertEqual({row['id']: row['target_ids'] for row in snapshot['facts']},
                         {'older': ['first'], 'newer': ['second']})


    def test_worker_exit_before_commit_preserves_last_verified_revision(self):
        self.memory.add_evidence(evidence(), **self.change('source'))
        revision = self.memory.revision
        worker = """
import os
import sqlite3
import sys
db = sqlite3.connect(sys.argv[1], isolation_level=None)
db.execute('BEGIN IMMEDIATE')
db.execute("UPDATE memory_state SET revision='not-committed'")
db.execute("UPDATE evidence SET active=0")
os._exit(27)
"""
        exited = subprocess.run([sys.executable, '-I', '-c', worker, str(self.path)],
                                timeout=10, check=False)
        self.assertEqual(exited.returncode, 27)
        with SeriesMemory(self.path) as recovered:
            self.assertEqual(recovered.revision, revision)
            self.assertEqual(recovered.db.execute('SELECT active FROM evidence').fetchone()[0], 1)
            self.assertEqual(recovered.db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
            recovered.invalidate_evidence('e1', 'ocr-r1', **self.change('after-recovery'))
        self.assertNotEqual(self.memory.revision, revision)


    def test_legacy_backup_migrates_only_destination(self):
        old_path = self.path.with_name('legacy-backup.db')
        with sqlite3.connect(old_path) as legacy:
            original = SeriesMemory.__new__(SeriesMemory)
            original.db = legacy
            original._initialize()
            old_revision = original.revision
            self.assertEqual(legacy.execute('PRAGMA user_version').fetchone()[0], 1)
        original_bytes = old_path.read_bytes()
        restored_path = old_path.with_name('migrated.db')
        SeriesMemory.restore(old_path, restored_path)
        self.assertEqual(old_path.read_bytes(), original_bytes)
        with SeriesMemory(restored_path) as restored:
            self.assertNotEqual(restored.revision, old_revision)
            self.assertEqual(restored.db.execute('PRAGMA user_version').fetchone()[0], SCHEMA_VERSION)
            self.assertEqual(restored.db.execute('SELECT COUNT(*) FROM retrievals').fetchone()[0], 0)

    def test_corrupt_backup_does_not_create_recovery_destination(self):
        corrupt = self.path.with_name('damaged.db')
        corrupt.write_bytes(b'not a sqlite backup')
        destination = self.path.with_name('discarded.db')
        with self.assertRaises(sqlite3.DatabaseError):
            SeriesMemory.restore(corrupt, destination)
        self.assertFalse(destination.exists())
