"""Optional series knowledge store. Project JSON owns translations and editor state."""

from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
import json
import sqlite3
import uuid

from ..held_out import is_held_out, protected_pages


FACT_TYPES = frozenset({
    'character', 'alias', 'title', 'role', 'term', 'glossary',
    'relationship', 'address', 'event', 'scene', 'chapter_summary',
})
APPROVAL_STATES = frozenset({'proposed', 'approved', 'revoked'})
SCHEMA_VERSION = 1


def _text(value, *, limit=1024):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError('Invalid memory text field')
    return value


@dataclass(frozen=True, order=True)
class Position:
    volume: int
    chapter: int
    page: int

    def __post_init__(self):
        if any(type(part) is not int or not 0 <= part < 10**9 for part in
               (self.volume, self.chapter, self.page)):
            raise ValueError('Invalid story position')

    def key(self):
        return f'{self.volume:09d}:{self.chapter:09d}:{self.page:09d}'


@dataclass(frozen=True)
class Evidence:
    id: str
    series: str
    edition: str
    position: Position
    page_id: str
    source_revision: str
    order_revision: str
    source_ref: str
    scene: str = ''

    def __post_init__(self):
        for value in (self.id, self.series, self.edition, self.page_id, self.source_revision,
                      self.order_revision, self.source_ref):
            _text(value)
        if self.scene:
            _text(self.scene)


@dataclass(frozen=True)
class Fact:
    id: str
    evidence_id: str
    kind: str
    subject: str
    object: str
    value: str
    known_from: Position
    valid_from: Position
    valid_until: Position | None = None
    confidence: float = 1.0

    def __post_init__(self):
        for text in (self.id, self.evidence_id, self.subject, self.value):
            _text(text)
        if self.kind not in FACT_TYPES:
            raise ValueError('Unknown memory fact type')
        if self.kind in {'address', 'relationship'} or self.object:
            _text(self.object)
        if self.valid_until is not None and self.valid_until <= self.valid_from:
            raise ValueError('Invalid effective interval')
        if type(self.confidence) not in (float, int) or not 0 <= self.confidence <= 1:
            raise ValueError('Invalid confidence')


class MemoryConflict(ValueError):
    """Concurrent edit, stale source, or reuse of an identifier for a different operation."""


class SeriesMemory:
    def __init__(self, path, *, create=False):
        self.path = Path(path).resolve()
        if create:
            with self.path.open('xb'):
                pass
        self.db = sqlite3.connect(self.path.as_uri() + '?mode=rw', uri=True, timeout=2,
                                 isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA foreign_keys=ON')
        try:
            if create:
                self._initialize()
            self._check_schema(self.db)
        except BaseException:
            self.db.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.db.close()

    @staticmethod
    def _check_schema(connection):
        if connection.execute('PRAGMA user_version').fetchone()[0] != SCHEMA_VERSION:
            raise ValueError('Unsupported Series Memory schema')
        connection.execute('SELECT revision FROM memory_state WHERE id=1').fetchone()

    def _initialize(self):
        self.db.executescript("""
            BEGIN IMMEDIATE;
            CREATE TABLE memory_state (id INTEGER PRIMARY KEY CHECK (id=1), revision TEXT NOT NULL);
            INSERT INTO memory_state VALUES (1, lower(hex(randomblob(16))));
            CREATE TABLE scopes (series TEXT, edition TEXT, PRIMARY KEY (series, edition));
            CREATE TABLE evidence (
                id TEXT PRIMARY KEY, series TEXT NOT NULL, edition TEXT NOT NULL,
                position TEXT NOT NULL, page_id TEXT NOT NULL, source_revision TEXT NOT NULL,
                order_revision TEXT NOT NULL, source_ref TEXT NOT NULL, scene TEXT NOT NULL,
                active INTEGER NOT NULL DEFAULT 1,
                FOREIGN KEY (series, edition) REFERENCES scopes (series, edition)
            );
            CREATE TABLE facts (
                id TEXT PRIMARY KEY, evidence_id TEXT NOT NULL REFERENCES evidence(id),
                kind TEXT NOT NULL, subject TEXT NOT NULL, object TEXT NOT NULL, value TEXT NOT NULL,
                known_from TEXT NOT NULL, valid_from TEXT NOT NULL, valid_until TEXT,
                confidence REAL NOT NULL, status TEXT NOT NULL DEFAULT 'proposed',
                revision TEXT NOT NULL
            );
            CREATE INDEX facts_lookup ON facts (status, subject, known_from);
            CREATE INDEX evidence_scope ON evidence (series, edition, order_revision, active);
            CREATE TABLE changes (
                id TEXT PRIMARY KEY, action TEXT NOT NULL, payload TEXT NOT NULL,
                actor TEXT NOT NULL, revision TEXT NOT NULL, changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            PRAGMA user_version=1;
            COMMIT;
        """)

    @property
    def revision(self):
        return self.db.execute('SELECT revision FROM memory_state WHERE id=1').fetchone()[0]

    @contextmanager
    def transaction(self, *, write=False):
        self.db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
        try:
            yield
            self.db.execute('COMMIT')
        except BaseException:
            self.db.execute('ROLLBACK')
            raise

    @contextmanager
    def guard(self, revision):
        with self.transaction(write=True):
            if self.revision != revision:
                raise MemoryConflict('Series Memory changed while translating')
            yield

    def _change(self, action, fields, *, operation_id, actor, expected_revision, apply):
        _text(operation_id)
        _text(actor)
        payload = json.dumps(fields, ensure_ascii=False, sort_keys=True)
        with self.transaction(write=True):
            previous = self.db.execute('SELECT * FROM changes WHERE id=?', (operation_id,)).fetchone()
            if previous:
                if (previous['action'], previous['payload'], previous['actor']) != (action, payload, actor):
                    raise MemoryConflict('Operation ID has already been used')
                return previous['revision']
            if self.revision != expected_revision:
                raise MemoryConflict('Series Memory revision is stale')
            revision = uuid.uuid4().hex
            apply(revision)
            self.db.execute('UPDATE memory_state SET revision=? WHERE id=1', (revision,))
            self.db.execute('INSERT INTO changes (id,action,payload,actor,revision) VALUES (?,?,?,?,?)',
                            (operation_id, action, payload, actor, revision))
            return revision

    def add_evidence(self, evidence, **change):
        if is_held_out(protected_pages(), evidence.position.volume, evidence.page_id):
            raise ValueError('Held-out pages cannot enter Series Memory')
        fields = (evidence.id, evidence.series, evidence.edition, evidence.position.key(),
                  evidence.page_id, evidence.source_revision, evidence.order_revision,
                  evidence.source_ref, evidence.scene)

        def apply(_revision):
            self.db.execute('INSERT OR IGNORE INTO scopes VALUES (?,?)', (evidence.series, evidence.edition))
            self.db.execute('INSERT INTO evidence VALUES (?,?,?,?,?,?,?,?,?,1)', fields)

        return self._change('evidence', fields, apply=apply, **change)

    def propose(self, fact, **change):
        fields = (fact.id, fact.evidence_id, fact.kind, fact.subject, fact.object, fact.value,
                  fact.known_from.key(), fact.valid_from.key(),
                  fact.valid_until.key() if fact.valid_until else None, fact.confidence)

        def apply(revision):
            evidence = self.db.execute('SELECT position,active FROM evidence WHERE id=?',
                                       (fact.evidence_id,)).fetchone()
            if not evidence or not evidence['active'] or fields[6] < evidence['position']:
                raise MemoryConflict('Fact requires active evidence at or before known-from')
            self.db.execute('INSERT INTO facts VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                            (*fields, 'proposed', revision))

        return self._change('propose', fields, apply=apply, **change)

    def decide(self, fact_id, status, **change):
        if status not in APPROVAL_STATES - {'proposed'}:
            raise ValueError('An editor must explicitly approve or revoke a fact')

        def apply(revision):
            result = self.db.execute(
                """UPDATE facts SET status=?,revision=? WHERE id=? AND status=?
                   AND evidence_id IN (SELECT id FROM evidence WHERE active=1)""",
                (status, revision, fact_id, 'proposed' if status == 'approved' else 'approved'),
            )
            if result.rowcount != 1:
                raise MemoryConflict('Fact decision no longer applies')

        return self._change('decision', (fact_id, status), apply=apply, **change)

    def invalidate_evidence(self, evidence_id, source_revision, **change):
        """Invalidate derived knowledge after a source correction or withdrawal."""
        def apply(revision):
            result = self.db.execute(
                'UPDATE evidence SET active=0 WHERE id=? AND source_revision=? AND active=1',
                (evidence_id, source_revision),
            )
            if result.rowcount != 1:
                raise MemoryConflict('Evidence revision is stale')
            self.db.execute("UPDATE facts SET status='revoked',revision=? WHERE evidence_id=?",
                            (revision, evidence_id))

        return self._change('invalidate', (evidence_id, source_revision), apply=apply, **change)

    def backup(self, destination):
        destination = Path(destination).resolve()
        with destination.open('xb'):
            pass
        target = sqlite3.connect(destination)
        try:
            self.db.backup(target)
            self._check_schema(target)
        finally:
            target.close()

    @classmethod
    def restore(cls, backup, destination):
        """Recover to a separate file and assign a new cache identity."""
        with cls(backup) as previous:
            if previous.db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ValueError('Series Memory backup failed integrity check')
            previous.backup(destination)
        with cls(destination) as restored:
            with restored.transaction(write=True):
                restored.db.execute('UPDATE memory_state SET revision=? WHERE id=1', (uuid.uuid4().hex,))
