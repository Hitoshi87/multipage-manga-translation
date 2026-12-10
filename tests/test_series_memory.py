from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from manga_ai.held_out import protected_pages
from manga_ai.translation.series_memory import Evidence, Fact, MemoryConflict, Position, SeriesMemory


def evidence(*, evidence_id='e1', edition='ja', page_id='001', volume=1):
    return Evidence(evidence_id, 'fixture', edition, Position(volume, 1, 1), page_id,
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
        with self.assertRaisesRegex(ValueError, 'Held-out'):
            self.memory.add_evidence(evidence(volume=int(volume), page_id=sorted(pages)[0]),
                                     **self.change('held-out'))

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
