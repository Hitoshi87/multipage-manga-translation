"""Optional series knowledge store. Project JSON owns translations and editor state."""

from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
import json
import logging
import os
import sqlite3
import unicodedata
import uuid

from ..held_out import is_held_out, page_key, protected_pages

LOG = logging.getLogger(__name__)


FACT_TYPES = frozenset({
    'character', 'alias', 'title', 'role', 'term', 'glossary',
    'relationship', 'address', 'event', 'scene', 'chapter_summary',
})
APPROVAL_TRANSITIONS = {'approved': 'proposed', 'rejected': 'proposed', 'revoked': 'approved'}
STORY_KINDS = frozenset({'scene', 'chapter_summary', 'event'})
NAME_KINDS = frozenset({'character', 'alias'})
SCHEMA_VERSION = 4
_KATA_TO_HIRA = str.maketrans({chr(c): chr(c - 0x60) for c in range(0x30A1, 0x30F7)})
_FTS_STOPWORDS = frozenset({
    'the', 'and', 'for', 'with', 'from', 'that', 'this', 'have', 'been', 'were', 'will',
    'into', 'over', 'about', 'after', 'before', 'other', 'their', 'there', 'which',
    'restaurant', 'chef', 'kitchen', 'dish', 'master', 'bank', 'guest', 'staff',
    'char', 'character', 'scene', 'event', 'page', 'chapter', 'volume', 'story', 'fact',
    'note', 'text', 'line', 'alias', 'term', 'role', 'title',
})


def _norm_jp(text):
    return ''.join(unicodedata.normalize('NFKC', str(text or '')).split()).translate(_KATA_TO_HIRA).casefold()


def _text(value, *, limit=1024):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError('Invalid memory text field')
    return value


@dataclass(frozen=True, order=True)
class Position:
    volume: int
    chapter: int
    page: int
    order: int = 0

    def __post_init__(self):
        if any(type(part) is not int or not 0 <= part < 10**9 for part in
               (self.volume, self.chapter, self.page, self.order)):
            raise ValueError('Invalid story position')

    def key(self):
        base = f'{self.volume:09d}:{self.chapter:09d}:{self.page:09d}'
        return base if not self.order else f'{base}:{self.order:06d}'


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
    def __init__(self, path, *, create=False, read_only=False):
        if create and read_only:
            raise ValueError('Cannot combine create and read_only')
        self.path = Path(path).resolve()
        self.read_only = bool(read_only)
        created = False
        if create:
            _create_private(self.path)
            created = True
        mode = 'ro' if self.read_only else 'rw'
        try:
            self.db = sqlite3.connect(self.path.as_uri() + '?mode=' + mode, uri=True, timeout=10,
                                      isolation_level=None)
        except BaseException:
            if created:
                self._unlink_quiet(self.path)
            raise
        self.db.row_factory = sqlite3.Row
        self._fts_enabled = False
        self._fts_tokenizer = None
        self._fts_failed = False
        try:
            self.db.execute('PRAGMA foreign_keys=ON')
            self.db.execute('PRAGMA busy_timeout=10000')
            if not self.read_only:
                try:
                    self.db.execute('PRAGMA journal_mode=WAL')
                    self.db.execute('PRAGMA synchronous=NORMAL')
                except sqlite3.OperationalError:
                    pass
                if create:
                    self._initialize()
                else:
                    version = self.db.execute('PRAGMA user_version').fetchone()[0]
                    if 0 < version < SCHEMA_VERSION:
                        self._backup_before_migrate(version)
                self._migrate()
            self._check_schema(self.db, allow_v3_fts_pending=(not self.read_only and self._fts_failed))
            fts_row = self.db.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='facts_fts'").fetchone()
            self._fts_enabled = bool(fts_row)
            if fts_row and isinstance(fts_row[0], str):
                self._fts_tokenizer = 'trigram' if 'trigram' in fts_row[0].lower() else 'unicode61'
        except BaseException:
            self.db.close()
            if created:
                self._unlink_quiet(self.path)
            raise

    def _backup_before_migrate(self, version):
        backup_path = self.path.with_suffix(f'.v{version}.bak')
        if backup_path.exists():
            return backup_path
        tmp_path = self.path.with_suffix(f'.v{version}.bak.tmp')
        try:
            with closing(sqlite3.connect(str(tmp_path))) as dest:
                self.db.backup(dest)
            os.replace(tmp_path, backup_path)
            try:
                os.chmod(backup_path, 0o600)
            except OSError:
                pass
        except BaseException:
            self._unlink_quiet(tmp_path)
            raise
        return backup_path

    @staticmethod
    def _unlink_quiet(path):
        for suffix in ('', '-wal', '-shm'):
            try:
                p = Path(str(path) + suffix)
                if p.exists():
                    p.unlink()
            except OSError:
                pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.db.close()

    @staticmethod
    def _check_schema(connection, *, allow_v3_fts_pending=False):
        version = connection.execute('PRAGMA user_version').fetchone()[0]
        if version != SCHEMA_VERSION and not (allow_v3_fts_pending and version == 3):
            raise ValueError('Unsupported Series Memory schema')
        row = connection.execute('SELECT revision FROM memory_state WHERE id=1').fetchone()
        if not row or not isinstance(row[0], str) or not row[0]:
            raise ValueError('Invalid Series Memory state')

    @staticmethod
    def integrity_issues(connection, *, full=False):
        pragma = 'PRAGMA integrity_check' if full else 'PRAGMA quick_check'
        issues = [row[0] for row in connection.execute(pragma) if row[0] != 'ok']
        for table, rowid, parent, _ in connection.execute('PRAGMA foreign_key_check'):
            issues.append(f'Mất liên kết {table} → {parent} (rowid {rowid})')
            if len(issues) >= 100:
                break
        return issues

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


    def _migrate(self):
        version = self.db.execute('PRAGMA user_version').fetchone()[0]
        if version == 1:
            with self.transaction(write=True):
                if self.db.execute('PRAGMA user_version').fetchone()[0] == 1:
                    self.db.execute("""
                        CREATE TABLE IF NOT EXISTS retrievals (
                            id TEXT PRIMARY KEY, series TEXT NOT NULL, edition TEXT NOT NULL,
                            order_revision TEXT NOT NULL, earliest TEXT NOT NULL, latest TEXT NOT NULL,
                            revision TEXT NOT NULL, fact_ids TEXT NOT NULL,
                            retrieved_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                        )
                    """)
                    self.db.execute('PRAGMA user_version=2')
            version = 2
        if version == 2:
            with self.transaction(write=True):
                if self.db.execute('PRAGMA user_version').fetchone()[0] == 2:
                    self.db.execute("""CREATE TABLE IF NOT EXISTS visual_sources (
                        fact_id TEXT PRIMARY KEY REFERENCES facts(id), cache_key TEXT NOT NULL,
                        image_sha256 TEXT NOT NULL, model TEXT NOT NULL)""")
                    self.db.execute("""CREATE TABLE IF NOT EXISTS story_facts (
                        id TEXT PRIMARY KEY REFERENCES facts(id), cue TEXT NOT NULL)""")
                    self.db.execute("""CREATE TABLE IF NOT EXISTS story_sources (
                        fact_id TEXT NOT NULL REFERENCES story_facts(id),
                        evidence_id TEXT NOT NULL REFERENCES evidence(id),
                        PRIMARY KEY (fact_id, evidence_id))""")
                    self.db.execute("""CREATE TABLE IF NOT EXISTS embeddings (
                        fact_id TEXT NOT NULL REFERENCES facts(id) ON DELETE CASCADE,
                        fact_revision TEXT NOT NULL,
                        model_id TEXT NOT NULL,
                        dim INTEGER NOT NULL,
                        vector BLOB NOT NULL,
                        PRIMARY KEY (fact_id, fact_revision, model_id))""")
                    self.db.execute('CREATE INDEX IF NOT EXISTS facts_evidence ON facts (evidence_id)')
                    self.db.execute('CREATE INDEX IF NOT EXISTS facts_status_known ON facts (status, known_from)')
                    self.db.execute('CREATE INDEX IF NOT EXISTS facts_status_kind ON facts (status, kind)')
                    self.db.execute('CREATE INDEX IF NOT EXISTS story_sources_evidence ON story_sources (evidence_id)')
                    self.db.execute('CREATE INDEX IF NOT EXISTS story_sources_fact ON story_sources (fact_id)')
                    try:
                        self.db.execute("""CREATE VIRTUAL TABLE IF NOT EXISTS facts_fts USING fts5(
                            fact_id UNINDEXED, subject, object, value, tokenize='unicode61')""")
                        self.db.execute('DELETE FROM facts_fts')
                        self.db.execute("""INSERT INTO facts_fts (fact_id, subject, object, value)
                            SELECT f.id, f.subject, COALESCE(sf.cue, f.object), f.value
                            FROM facts f LEFT JOIN story_facts sf ON sf.id=f.id""")
                    except sqlite3.OperationalError as exc:
                        LOG.warning('Không tạo được facts_fts unicode61 khi migrate v2→v3: %s', exc)
                    self.db.execute('PRAGMA user_version=3')
            version = 3
        if version == 3:
            with self.transaction(write=True):
                if self.db.execute('PRAGMA user_version').fetchone()[0] == 3:
                    if self._rebuild_fts():
                        self.db.execute('PRAGMA user_version=4')
                        self._fts_failed = False
                    else:
                        self._fts_failed = True
                        LOG.warning('Không thể khởi tạo FTS5 facts_fts; giữ user_version=3 để thử lại ở lần mở sau.')

    def _rebuild_fts(self):
        try:
            self.db.execute('DROP TABLE IF EXISTS facts_fts')
            try:
                self.db.execute("""CREATE VIRTUAL TABLE facts_fts USING fts5(
                    fact_id UNINDEXED, subject, object, value, tokenize='trigram case_sensitive 0')""")
                self._fts_tokenizer = 'trigram'
            except sqlite3.OperationalError:
                self.db.execute("""CREATE VIRTUAL TABLE facts_fts USING fts5(
                    fact_id UNINDEXED, subject, object, value, tokenize='unicode61')""")
                self._fts_tokenizer = 'unicode61'
            rows = self.db.execute("""SELECT f.id, f.subject, COALESCE(sf.cue, f.object) AS obj, f.value
                FROM facts f LEFT JOIN story_facts sf ON sf.id=f.id""").fetchall()
            if rows:
                self.db.executemany(
                    'INSERT INTO facts_fts (fact_id, subject, object, value) VALUES (?,?,?,?)',
                    [(r['id'], unicodedata.normalize('NFKC', r['subject'] or ''),
                      unicodedata.normalize('NFKC', r['obj'] or ''),
                      unicodedata.normalize('NFKC', r['value'] or '')) for r in rows],
                )
            self._fts_enabled = True
            return True
        except sqlite3.OperationalError as exc:
            LOG.warning('Lỗi tạo/nạp bảng FTS5 facts_fts: %s', exc)
            self._fts_enabled = False
            self._fts_tokenizer = None
            return False

    def _sync_fts(self, fact_id):
        if not getattr(self, '_fts_enabled', False):
            return
        self.db.execute('DELETE FROM facts_fts WHERE fact_id=?', (fact_id,))
        row = self.db.execute("""SELECT f.id, f.subject, COALESCE(sf.cue, f.object) AS obj, f.value
            FROM facts f LEFT JOIN story_facts sf ON sf.id=f.id WHERE f.id=?""", (fact_id,)).fetchone()
        if row:
            self.db.execute(
                'INSERT INTO facts_fts (fact_id, subject, object, value) VALUES (?,?,?,?)',
                (row['id'], unicodedata.normalize('NFKC', row['subject'] or ''),
                 unicodedata.normalize('NFKC', row['obj'] or ''),
                 unicodedata.normalize('NFKC', row['value'] or '')),
            )

    @property
    def revision(self):
        return self.db.execute('SELECT revision FROM memory_state WHERE id=1').fetchone()[0]

    @contextmanager
    def transaction(self, *, write=False):
        if write and getattr(self, 'read_only', False):
            raise ValueError('Series Memory đang mở ở chế độ chỉ đọc')
        self.db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
        try:
            yield
            if self.db.in_transaction:
                self.db.execute('COMMIT')
        except BaseException:
            if self.db.in_transaction:
                try:
                    self.db.execute('ROLLBACK')
                except sqlite3.Error:
                    pass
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
        if is_held_out(protected_pages(series=evidence.series), evidence.position.volume, evidence.page_id):
            raise ValueError('Held-out pages cannot enter Series Memory')
        fields = (evidence.id, evidence.series, evidence.edition, evidence.position.key(),
                  evidence.page_id, evidence.source_revision, evidence.order_revision,
                  evidence.source_ref, evidence.scene)

        def apply(_revision):
            self.db.execute('INSERT OR IGNORE INTO scopes VALUES (?,?)', (evidence.series, evidence.edition))
            self.db.execute('INSERT INTO evidence VALUES (?,?,?,?,?,?,?,?,?,1)', fields)

        return self._change('evidence', fields, apply=apply, **change)

    def propose(self, fact, *, story_sources=None, visual_source=None, **change):
        # Old clients can open this database. Keep story cues out of their single-source matcher.
        fields = (fact.id, fact.evidence_id, fact.kind, fact.subject, fact.object if story_sources is None else '', fact.value,
                  fact.known_from.key(), fact.valid_from.key(),
                  fact.valid_until.key() if fact.valid_until else None, fact.confidence)
        if story_sources is not None:
            story_sources = tuple(dict.fromkeys((fact.evidence_id, *story_sources)))
            if (fact.kind not in STORY_KINDS or not 1 <= len(story_sources) <= 8
                    or (fact.kind == 'chapter_summary' and len(story_sources) < 2)):
                raise ValueError('Story Memory requires registered evidence for the story fact')

        history = fields if story_sources is None else (*fields, fact.object, story_sources)
        if visual_source is not None:
            if (fact.kind not in ('address', 'relationship') or len(visual_source) != 3
                    or any(not isinstance(h, str) or len(h) != 64 or set(h)-set('0123456789abcdef')
                           for h in visual_source[:2])):
                raise ValueError('Invalid visual provenance')
            _text(visual_source[2], limit=256)
            history = (*history, tuple(visual_source))

        def apply(revision):
            evidence = self.db.execute('SELECT position,active FROM evidence WHERE id=?',
                                       (fact.evidence_id,)).fetchone()
            if not evidence or not evidence['active'] or fields[6] < evidence['position']:
                raise MemoryConflict('Fact requires active evidence at or before known-from')
            self.db.execute('INSERT INTO facts VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                            (*fields, 'proposed', revision))
            if visual_source is not None:
                # Keep local provenance separate from story text and the retrieval payload.
                self.db.execute("""CREATE TABLE IF NOT EXISTS visual_sources (
                    fact_id TEXT PRIMARY KEY REFERENCES facts(id), cache_key TEXT NOT NULL,
                    image_sha256 TEXT NOT NULL, model TEXT NOT NULL)""")
                self.db.execute('INSERT INTO visual_sources VALUES (?,?,?,?)', (fact.id, *visual_source))
            if story_sources is not None:
                self.db.execute('''CREATE TABLE IF NOT EXISTS story_facts (
                    id TEXT PRIMARY KEY REFERENCES facts(id), cue TEXT NOT NULL)''')
                self.db.execute('''CREATE TABLE IF NOT EXISTS story_sources (
                    fact_id TEXT NOT NULL REFERENCES story_facts(id), evidence_id TEXT NOT NULL REFERENCES evidence(id),
                    PRIMARY KEY (fact_id,evidence_id))''')
                self.db.execute('INSERT INTO story_facts VALUES (?,?)', (fact.id, fact.object))
                primary = self.db.execute('SELECT series,edition,order_revision FROM evidence WHERE id=?',
                                          (fact.evidence_id,)).fetchone()
                for identifier in story_sources:
                    item = self.db.execute('''SELECT series,edition,order_revision,position,active
                                               FROM evidence WHERE id=?''', (identifier,)).fetchone()
                    if not item or tuple(item)[:3] != tuple(primary) or not item['active'] or item['position'] > fields[6]:
                        raise MemoryConflict('Story fact requires live evidence within its scope and known-from')
                    self.db.execute('INSERT INTO story_sources VALUES (?,?)', (fact.id, identifier))
            self._sync_fts(fact.id)

        return self._change('propose', history, apply=apply, **change)

    def revise_proposal(self, fact_id, value, known_from, valid_from, valid_until, **change):
        """Edit an existing proposal without changing evidence or approval status."""
        _text(value)
        if valid_until is not None and valid_until <= valid_from:
            raise ValueError('Invalid effective interval')
        fields = (value, known_from.key(), valid_from.key(), valid_until.key() if valid_until else None)

        def apply(revision):
            if any(not row['active'] or row['position'] > fields[1] for row in self.story_sources(fact_id)):
                raise MemoryConflict('Story fact cannot be known before its latest evidence')
            result = self.db.execute(
                """UPDATE facts SET value=?,known_from=?,valid_from=?,valid_until=?,revision=?
                   WHERE id=? AND status='proposed'
                   AND evidence_id IN (SELECT id FROM evidence WHERE active=1 AND position<=?)""",
                (*fields, revision, fact_id, fields[1]),
            )
            if result.rowcount != 1:
                raise MemoryConflict('Proposal cannot be edited at this evidence revision')
            self._sync_fts(fact_id)

        return self._change('revise_proposal', (fact_id, *fields), apply=apply, **change)

    def decide(self, fact_id, status, **change):
        if status not in APPROVAL_TRANSITIONS:
            raise ValueError('An editor must explicitly approve, reject or revoke a fact')

        def apply(revision):
            if status == 'approved' and any(not row['active'] for row in self.story_sources(fact_id)):
                raise MemoryConflict('Story evidence is no longer active')
            result = self.db.execute(
                """UPDATE facts SET status=?,revision=? WHERE id=? AND status=?
                   AND evidence_id IN (SELECT id FROM evidence WHERE active=1)""",
                (status, revision, fact_id, APPROVAL_TRANSITIONS[status]),
            )
            if result.rowcount != 1:
                raise MemoryConflict('Fact decision no longer applies')

        return self._change('decision', (fact_id, status), apply=apply, **change)

    def decide_batch(self, decisions, *, operation_id, actor, expected_revision, scope=None):
        """Atomically approve, reject, or revoke multiple facts in one revision."""
        if not decisions or not isinstance(decisions, list):
            raise ValueError('Need at least one decision')
        pairs = []
        for item in decisions:
            if not isinstance(item, dict) or item.get('status') not in APPROVAL_TRANSITIONS or not item.get('fact_id'):
                raise ValueError('Invalid batch decision item')
            pairs.append((item['fact_id'], item['status']))

        def apply(revision):
            for fact_id, status in pairs:
                if status == 'approved' and any(not row['active'] for row in self.story_sources(fact_id)):
                    raise MemoryConflict('Story evidence is no longer active')
                if scope is not None:
                    result = self.db.execute(
                        """UPDATE facts SET status=?,revision=? WHERE id=? AND status=?
                           AND evidence_id IN (
                               SELECT id FROM evidence WHERE active=1
                               AND series=? AND edition=? AND order_revision=?
                           )""",
                        (status, revision, fact_id, APPROVAL_TRANSITIONS[status],
                         scope.series, scope.edition, scope.order_revision),
                    )
                else:
                    result = self.db.execute(
                        """UPDATE facts SET status=?,revision=? WHERE id=? AND status=?
                           AND evidence_id IN (SELECT id FROM evidence WHERE active=1)""",
                        (status, revision, fact_id, APPROVAL_TRANSITIONS[status]),
                    )
                if result.rowcount != 1:
                    raise MemoryConflict('Fact decision no longer applies: ' + fact_id)

        return self._change('decision_batch', pairs, operation_id=operation_id,
                            actor=actor, expected_revision=expected_revision, apply=apply)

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
            if self._has_story_sources():
                self.db.execute("""UPDATE facts SET status='revoked',revision=? WHERE id IN
                                   (SELECT fact_id FROM story_sources WHERE evidence_id=?)""", (revision, evidence_id))

        return self._change('invalidate', (evidence_id, source_revision), apply=apply, **change)

    @staticmethod
    def _copy(source, destination):
        _create_private(destination)
        try:
            with closing(sqlite3.connect(destination)) as target:
                source.backup(target)
        except BaseException:
            destination.unlink()
            raise

    def backup(self, destination):
        self._copy(self.db, Path(destination).resolve())

    @classmethod
    def restore(cls, backup, destination):
        """Validate a read-only backup and recover to a separate cache identity."""
        destination = Path(destination).resolve()
        uri = Path(backup).resolve().as_uri() + '?mode=ro'
        with closing(sqlite3.connect(uri, uri=True, timeout=2)) as previous:
            previous.execute('BEGIN')
            issues = cls.integrity_issues(previous, full=True)
            if issues:
                raise ValueError('Series Memory backup failed integrity check: ' + issues[0])
            if previous.execute('PRAGMA user_version').fetchone()[0] not in (1, 2, 3, SCHEMA_VERSION):
                raise ValueError('Unsupported Series Memory backup schema')
            cls._copy(previous, destination)
        try:
            with cls(destination) as restored:
                with restored.transaction(write=True):
                    restored.db.execute('UPDATE memory_state SET revision=? WHERE id=1', (uuid.uuid4().hex,))
        except BaseException:
            destination.unlink()
            raise

    def retrieve(self, scope, targets, evidence_revisions, *, limit=12, audit_id=None, explain=False, story=False,
                 verified_story_refs=None, prioritize=False, local_refs=None, prioritize_roles=False):
        """Return approved exact matches enforceable across the entire target group."""
        if not targets or not 1 <= limit <= 32:
            raise ValueError('Invalid Series Memory request')
        if len({target.id for target in targets}) != len(targets):
            raise ValueError('Duplicate target ID')
        protected = protected_pages(series=scope.series)
        earliest = min(target.position for target in targets).key()
        latest = max(target.position for target in targets).key()
        with self.transaction(write=False):
            revision = self.revision
            matches = {}
            omitted = []
            local_names = []
            narratives = []
            if not any(is_held_out(protected, target.position.volume, target.page_id) for target in targets):
                rows = list(self._eligible(scope, earliest, latest, evidence_revisions, protected))
                story_ids = [row['id'] for row in rows if row['kind'] in STORY_KINDS]
                sources_by_fact = self.story_sources_batch(story_ids) if story_ids else {}
                for row in rows:
                    sources = sources_by_fact.get(row['id'], []) if row['kind'] in STORY_KINDS else []
                    if sources or (story and row['kind'] in STORY_KINDS):
                        if story and sources and all((verified_story_refs is None or source['source_ref'] in verified_story_refs)
                                                     and self._evidence_current(source, evidence_revisions, protected)
                                                     and source['active'] and source['evidence_position'] <= row['known_from']
                                                     for source in sources):
                            narratives.append({**dict(row), 'object': sources[0]['cue'],
                                               'sources': [dict(source) for source in sources]})
                        continue
                    for target in targets:
                        position = target.position.key()
                        if (row['valid_from'] <= position
                                and (row['valid_until'] is None or row['valid_until'] > position)
                                and target.matches(row)):
                            if (prioritize and row['kind'] in {'address', 'relationship'}
                                    and target.source.strip().startswith(('「', '『'))
                                    and target.source.strip().endswith(('」', '』'))):
                                omitted.append({'target_ids': [target.id], 'item': row['kind'], 'reason': 'quotation'})
                                continue
                            cue = target.name_cue(row)
                            if cue:
                                key = target.id, 'name_mention', cue
                                value = row['subject'], row['value']
                            else:
                                key = target.id, row['kind'], row['subject'], row['object']
                                value = row['value']
                            matches.setdefault(key, {}).setdefault(value, row)
                # Same-bubble proof is only for local QA after translation. Never
                # merge it with the strictly earlier facts sent to the model.
                if prioritize and local_refs:
                    for target in targets:
                        reference = local_refs.get(target.id)
                        if reference:
                            local_names.extend(self._own_names(scope, target, reference, matches))
            selected = {}
            provenance = {}
            conflicts = 0
            for (target_id, *_), values in matches.items():
                if len(values) != 1:
                    conflicts += 1
                    if prioritize:
                        omitted.append({'target_ids': [target_id], 'item': 'series_memory', 'reason': 'conflict'})
                    continue
                row = next(iter(values.values()))
                item = selected.setdefault(row['id'], {
                    'id': row['id'], 'kind': row['kind'], 'subject': row['subject'],
                    'object': row['object'], 'value': row['value'], 'target_ids': [],
                })
                item['target_ids'].append(target_id)
                if explain:
                    provenance[row['id']] = {key: row[key] for key in ('source_ref', 'source_revision',
                                                                      'page_id', 'evidence_position')}
            facts = list(selected.values())
            if prioritize:
                by_id = {t.id: t for t in targets}
                def priority(fact):
                    if fact['kind'] in {'address', 'relationship'}:
                        return 0
                    if fact['kind'] in NAME_KINDS:
                        return 1 if any(by_id[sid].name_cue(fact) for sid in fact['target_ids']) else 2
                    if prioritize_roles and fact['kind'] == 'role' and any(
                            fact['subject'] in (by_id[sid].speaker, by_id[sid].addressee) for sid in fact['target_ids']):
                        return 1
                    return 3
                facts.sort(key=priority)
                omitted.extend({'target_ids': f['target_ids'], 'item': f['id'], 'reason': 'fact_limit',
                                'required': priority(f) < 3}
                               for f in facts[limit:])
            snapshot = {'revision': revision, 'facts': facts[:limit]}
            if prioritize:
                snapshot['omitted'] = omitted
                snapshot['local_names'] = local_names
            if story:
                snapshot['story'] = narratives
            if explain:
                snapshot['inspection'] = {'provenance': {row['id']: provenance[row['id']] for row in snapshot['facts']},
                                          'conflicting_matches': conflicts, 'over_fact_limit': max(0, len(selected) - limit)}
            if audit_id is not None:
                pass
        if audit_id is not None:
            with self.transaction(write=True):
                self._record_retrieval(audit_id, scope, earliest, latest, snapshot)
        return snapshot

    def _own_names(self, scope, target, reference, matches):
        when = target.position.key()
        rows = self.db.execute(
            """SELECT f.* FROM facts f JOIN evidence e ON e.id=f.evidence_id
               WHERE e.series=? AND e.edition=? AND e.order_revision=? AND e.active=1
                 AND e.source_ref=? AND e.source_revision=? AND e.position=? AND f.known_from=?
                 AND f.status='approved' AND f.kind IN ('alias','character') AND f.valid_from<=?
                 AND (f.valid_until IS NULL OR f.valid_until>?) ORDER BY f.id""",
            (scope.series, scope.edition, scope.order_revision, reference[0], reference[1],
             when, when, when, when))
        by_cue = {}
        for row in rows:
            cue = target.name_cue(row)
            if cue and (target.id, 'name_mention', cue) not in matches:
                by_cue.setdefault(cue, {})[row['subject'], row['value']] = row
        for choices in by_cue.values():
            if len(choices) == 1:
                row = next(iter(choices.values()))
                yield {'target_ids': [target.id], 'value': row['value'], 'object': row['object'],
                       'kind': row['kind'], 'id': row['id']}

    def _has_story_sources(self):
        return True

    def story_sources(self, fact_id, *, exists=None):
        if exists is False:
            return []
        return self.db.execute('''SELECT e.source_ref,e.source_revision,e.page_id,e.position,e.active,f.cue,
                                         e.position AS evidence_position
                                  FROM story_sources s JOIN evidence e ON e.id=s.evidence_id
                                  JOIN story_facts f ON f.id=s.fact_id
                                  WHERE s.fact_id=? ORDER BY e.position,e.source_ref''', (fact_id,)).fetchall()

    def story_sources_batch(self, fact_ids):
        if not fact_ids:
            return {}
        unique = list(dict.fromkeys(fact_ids))
        grouped = {}
        for offset in range(0, len(unique), 400):
            chunk = unique[offset:offset + 400]
            placeholders = ','.join('?' * len(chunk))
            rows = self.db.execute(
                f'''SELECT s.fact_id,e.source_ref,e.source_revision,e.page_id,e.position,e.active,f.cue,
                           e.position AS evidence_position
                    FROM story_sources s JOIN evidence e ON e.id=s.evidence_id
                    JOIN story_facts f ON f.id=s.fact_id
                    WHERE s.fact_id IN ({placeholders}) ORDER BY s.fact_id,e.position,e.source_ref''',
                chunk,
            ).fetchall()
            for row in rows:
                grouped.setdefault(row['fact_id'], []).append(row)
        return grouped

    def get_embeddings(self, fact_pairs, model_id):
        """Return {(fact_id, fact_revision): np.ndarray(float32)} for cached passage vectors."""
        import numpy as np
        if not fact_pairs:
            return {}
        unique = list(dict.fromkeys(fact_pairs))
        wanted = set(unique)
        ids = list(dict.fromkeys(fid for fid, _ in unique))
        found = {}
        for offset in range(0, len(ids), 400):
            chunk = ids[offset:offset + 400]
            placeholders = ','.join('?' * len(chunk))
            rows = self.db.execute(
                f'SELECT fact_id,fact_revision,dim,vector FROM embeddings WHERE model_id=? AND fact_id IN ({placeholders})',
                [model_id, *chunk],
            ).fetchall()
            for row in rows:
                key = (row['fact_id'], row['fact_revision'])
                if key in wanted:
                    vec = np.frombuffer(row['vector'], dtype=np.float32)
                    if vec.size == row['dim']:
                        found[key] = vec.copy()
        return found

    def put_embeddings(self, items, model_id):
        """Persist [(fact_id, fact_revision, np.ndarray)] normalized passage vectors."""
        import numpy as np
        if not items:
            return
        rows = []
        for fact_id, fact_revision, vec in items:
            arr = np.asarray(vec, dtype=np.float32).reshape(-1)
            rows.append((fact_id, fact_revision, model_id, int(arr.size), arr.tobytes()))
        try:
            with self.transaction(write=True):
                self.db.executemany(
                    'INSERT OR REPLACE INTO embeddings (fact_id,fact_revision,model_id,dim,vector) VALUES (?,?,?,?,?)',
                    rows,
                )
        except sqlite3.Error:
            pass

    def _fts_tokens(self, query_text, *, strict=True):
        import re
        norm = unicodedata.normalize('NFKC', str(query_text or ''))
        if getattr(self, '_fts_tokenizer', None) == 'trigram':
            if strict:
                raw = re.findall(
                    r'[\u4e00-\u9fff\u3400-\u4dbf々0-9]{3,}|[\u30a1-\u30f6ー]{3,}|[A-Za-z0-9\u00c0-\u024f\u1e00-\u1eff]{4,}',
                    norm,
                )
            else:
                raw = re.findall(
                    r'[\u4e00-\u9fff\u3400-\u4dbf々0-9]{3,}|[\u30a1-\u30f6ー]{3,}|[\u3040-\u309f]{3,}|[A-Za-z0-9\u00c0-\u024f\u1e00-\u1eff]{3,}',
                    norm,
                )
        else:
            raw = re.findall(r'[\w\u3040-\u30ff\u3400-\u9fff]{2,}', norm)
        tokens = []
        seen = set()
        for tok in raw:
            key = tok.casefold()
            if key in seen:
                continue
            if strict and (tok.isdigit() or key in _FTS_STOPWORDS):
                continue
            seen.add(key)
            tokens.append(tok)
            if len(tokens) >= 12:
                break
        return tokens

    def search_fts(self, scope, query_text, latest=None, *, limit=16, statuses=('approved',), strict=True):
        """Return matching fact_ids ordered by BM25 score (best first), or [] if unavailable."""
        if not getattr(self, '_fts_enabled', False) or not query_text:
            return []
        tokens = self._fts_tokens(query_text, strict=strict)
        if not tokens:
            return []
        expr = ' OR '.join('"' + t.replace('"', '""') + '"' for t in tokens)
        clauses = ['facts_fts MATCH ?', 'e.series=?', 'e.edition=?', 'e.order_revision=?', 'e.active=1']
        params = [expr, scope.series, scope.edition, scope.order_revision]
        if statuses:
            ph = ','.join('?' * len(statuses))
            clauses.append(f'f.status IN ({ph})')
            params.extend(statuses)
        if latest is not None:
            clauses.append('f.known_from<?')
            params.append(latest)
        params.append(int(limit))
        try:
            rows = self.db.execute(
                f"""SELECT f.id, bm25(facts_fts) AS rank
                    FROM facts_fts
                    JOIN facts f ON f.id = facts_fts.fact_id
                    JOIN evidence e ON e.id = f.evidence_id
                    WHERE {' AND '.join(clauses)}
                    ORDER BY rank LIMIT ?""",
                params,
            ).fetchall()
            return [row['id'] for row in rows]
        except sqlite3.OperationalError:
            return []

    @staticmethod
    def _evidence_current(row, revisions, protected):
        current = revisions.get(row['source_ref'])
        if isinstance(current, dict):
            matches = current == {'revision': row['source_revision'], 'position': row['evidence_position'],
                                  'page_id': page_key(row['page_id'])}
        else:
            matches = current == row['source_revision']
        return matches and not is_held_out(protected, int(row['evidence_position'].split(':')[0]), row['page_id'])

    def _eligible(self, scope, earliest, latest, revisions, protected):
        rows = self.db.execute(
            """SELECT f.*,e.source_revision,e.source_ref,e.page_id,e.position AS evidence_position
               FROM facts f JOIN evidence e ON e.id=f.evidence_id
               WHERE e.series=? AND e.edition=? AND e.order_revision=? AND e.active=1
                 AND f.status='approved' AND f.known_from<? AND f.valid_from<=?
                 AND (f.valid_until IS NULL OR f.valid_until>?)
               ORDER BY f.known_from DESC,f.confidence DESC,f.id""",
            (scope.series, scope.edition, scope.order_revision, earliest, latest, earliest),
        )
        for row in rows:
            if self._evidence_current(row, revisions, protected):
                yield row

    def candidate_terms(self, scope, target, evidence_revisions, *, limit=64):
        """Give an offline ranker only causally eligible, nonconflicting terms."""
        if not 1 <= limit <= 128:
            raise ValueError('Invalid memory candidate limit')
        protected = protected_pages(series=scope.series)
        if is_held_out(protected, target.position.volume, target.page_id):
            return []
        when = target.position.key()
        by_subject = {}
        with self.transaction():
            for row in self._eligible(scope, when, when, evidence_revisions, protected):
                if row['kind'] in {'term', 'glossary'}:
                    by_subject.setdefault(row['subject'], {}).setdefault(row['value'], row)
        return [dict(next(iter(values.values()))) for values in by_subject.values() if len(values) == 1][:limit]

    def character_names(self, scope, position, revisions, protected):
        """Aliases eligible strictly before the OCR page being scanned."""
        when = position.key()
        aliases = {}
        for row in self._eligible(scope, when, when, revisions, protected):
            if row['kind'] in {'character', 'alias'} and row['object']:
                aliases.setdefault(row['object'], set()).add(row['subject'])
        return aliases

    def _record_retrieval(self, audit_id, scope, earliest, latest, snapshot):
        """Explicit offline audit. Record IDs and time interval without dialogue text."""
        _text(audit_id)
        record = (audit_id, scope.series, scope.edition, scope.order_revision, earliest, latest,
                  snapshot['revision'], json.dumps([fact['id'] for fact in snapshot['facts']]))
        saved = self.db.execute(
            'SELECT id,series,edition,order_revision,earliest,latest,revision,fact_ids FROM retrievals WHERE id=?',
            (audit_id,),
        ).fetchone()
        if saved is not None:
            if tuple(saved) != record:
                raise MemoryConflict('Retrieval ID has already been used')
            return
        self.db.execute(
            'INSERT INTO retrievals (id,series,edition,order_revision,earliest,latest,revision,fact_ids) VALUES (?,?,?,?,?,?,?,?)',
            record,
        )


@dataclass(frozen=True)
class Scope:
    series: str
    edition: str
    order_revision: str

    def __post_init__(self):
        for value in (self.series, self.edition, self.order_revision):
            _text(value)


@dataclass(frozen=True)
class Target:
    id: str
    position: Position
    page_id: str
    source: str
    speaker: str = ''
    addressee: str = ''

    def name_cue(self, row):
        if row['kind'] in NAME_KINDS and row['object']:
            cue = unicodedata.normalize('NFKC', row['object'])
            if cue in unicodedata.normalize('NFKC', self.source):
                return cue
            norm_cue = _norm_jp(cue)
            if norm_cue and norm_cue in _norm_jp(self.source):
                return cue
        return ''

    def matches(self, row):
        subject = row['subject']
        object_id = row['object']
        if row['kind'] in {'address', 'relationship'}:
            return bool(self.speaker and self.addressee and
                        (subject, object_id) == (self.speaker, self.addressee))
        if row['kind'] in NAME_KINDS:
            return subject in (self.speaker, self.addressee) or bool(self.name_cue(row))
        norm_source = _norm_jp(self.source)
        def has(cue):
            if not cue:
                return False
            if cue in self.source:
                return True
            nc = _norm_jp(cue)
            return bool(nc) and nc in norm_source
        if row['kind'] in {'title', 'role'}:
            return subject in (self.speaker, self.addressee) or has(object_id)
        if row['kind'] in {'term', 'glossary'}:
            return has(subject)
        # Narrative facts need an explicit reference. No broad chapter summaries.
        return has(object_id)


def _create_private(path):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.close(descriptor)
