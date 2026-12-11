"""Opt-in fixture harness for future captured responses and offline synthetic tests.

Callers must supply explicit source and prompt revisions. This module is not
connected to the translation transport and never reads API credentials.
"""

from contextlib import closing
from dataclasses import asdict, dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import time

from .providers import redact_diagnostic


_SECRET = re.compile(r'(?i)\b(?:sk-[a-z0-9_-]{12,}|(?:gh[pousr]_|github_pat_)[a-z0-9_]{12,}|'
                     r'eyJ[a-z0-9_-]+\.[a-z0-9_-]+\.[a-z0-9_-]+|'
                     r'(?:api[_ -]?key|access[_ -]?token|authorization|password)\s*[:=])')
_STAGES = frozenset({'draft', 'integrated_review', 'vision'})
_SCHEMA = 'mmt-translation-json-v1'


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Ambiguous replay JSON')
        result[key] = value
    return result


def _contains_credentials(text, credentials):
    return (bool(_SECRET.search(text)) or redact_diagnostic(text) != text
            or any(key and key in text for key in credentials))


@dataclass(frozen=True)
class RequestIdentity:
    stage: str
    provider: str
    model_revision: str
    prompt_revision: str
    source_revision: str
    request_digest: str

    @classmethod
    def from_request(cls, stage, provider, model_revision, prompt_revision, source_revision, body):
        """Hash the canonical request body without storing messages or image bytes."""
        return cls(stage, provider, model_revision, prompt_revision, source_revision,
                   hashlib.sha256(_canonical(body)).hexdigest())

    def __post_init__(self):
        if self.stage not in _STAGES or not re.fullmatch(r'[a-f0-9]{64}', self.request_digest):
            raise ValueError('Invalid replay request identity')
        for value in (self.provider, self.model_revision, self.prompt_revision, self.source_revision):
            if (not isinstance(value, str) or not value.strip() or len(value) > 128
                    or _contains_credentials(value, ()) or value.startswith('/') or '://' in value
                    or not re.fullmatch(r'[a-zA-Z0-9_.:/@-]+', value)):
                raise ValueError('Invalid replay identity metadata')


def _payload(raw, credentials, allowed_ids):
    if not isinstance(raw, str) or len(raw.encode()) > 512_000:
        return None
    if _contains_credentials(raw, credentials):
        return None
    try:
        result = json.loads(raw, object_pairs_hook=_unique_object)
        if not isinstance(result, dict) or set(result) != {'translations'}:
            return None
        rows = result['translations']
        if not isinstance(rows, list) or not rows or not allowed_ids:
            return None
        if any(not isinstance(row, dict) or set(row) != {'id', 'vi', 'flags'}
               or not isinstance(row['vi'], str) or not isinstance(row['flags'], list)
               or not all(isinstance(flag, str) and len(flag) <= 64 for flag in row['flags'])
               for row in rows):
            return None
        if [row['id'] for row in rows] != list(allowed_ids):
            return None
        # Scan decoded values too, so escaped credential strings cannot enter the fixture.
        decoded = _canonical(result).decode()
        if _contains_credentials(decoded, credentials):
            return None
    except (TypeError, ValueError):
        return None
    return raw


class ReplayFixtures:
    def __init__(self, path, *, byte_budget=8 * 1024 * 1024, retention_days=7, keep_dialogue=False):
        if not 4096 <= byte_budget <= 64 * 1024 * 1024 or not 1 <= retention_days <= 30:
            raise ValueError('Replay retention or budget is out of bounds')
        self.path = Path(path)
        self.byte_budget = byte_budget
        self.ttl = retention_days * 86_400
        self.keep_dialogue = keep_dialogue

    def _connect(self):
        if self.path.is_symlink() or self.path.name == 'key.json':
            raise ValueError('Replay store path is invalid')
        try:
            descriptor = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(descriptor)
        connection = sqlite3.connect(self.path, isolation_level='IMMEDIATE')
        connection.execute('PRAGMA secure_delete=ON')
        page_size = connection.execute('PRAGMA page_size').fetchone()[0]
        max_pages = 16 + (2 * self.byte_budget + page_size - 1) // page_size
        connection.execute(f'PRAGMA max_page_count={max_pages}')
        return connection

    def record(self, identity, *, origin, raw=None, target_ids=(), credentials=(), usage=None, error=None):
        if origin not in {'synthetic', 'provider_capture'}:
            raise ValueError('Replay origin must be explicit')
        credentials = tuple(credentials)
        if any(_contains_credentials(value, credentials)
               for value in (identity.provider, identity.model_revision,
                             identity.prompt_revision, identity.source_revision)):
            raise ValueError('Credential detected in replay identity')
        if error is not None and error not in {'http_402', 'timeout', 'http_error', 'invalid_response', 'cancelled'}:
            raise ValueError('Invalid replay error classification')
        allowed_usage = ('prompt_tokens', 'completion_tokens', 'total_tokens', 'latency_ms')
        usage = {name: (usage or {}).get(name) for name in allowed_usage
                 if type((usage or {}).get(name)) is int and 0 <= usage[name] <= 10**9}
        response = (_payload(raw, credentials, target_ids)
                    if self.keep_dialogue and error is None and identity.stage != 'vision' else None)
        data = _canonical({'identity': asdict(identity), 'origin': origin, 'schema': _SCHEMA,
                           'raw': response, 'error': error, 'usage': usage})
        if len(data) > self.byte_budget:
            raise ValueError('Fixture exceeds budget')
        key = self.key(identity, origin)
        created = int(time.time())
        with closing(self._connect()) as connection, connection:
            connection.execute('CREATE TABLE IF NOT EXISTS fixtures '
                               '(id TEXT PRIMARY KEY, created INTEGER NOT NULL, data BLOB NOT NULL)')
            connection.execute('DELETE FROM fixtures WHERE created<=?', (created - self.ttl,))
            if connection.execute('SELECT 1 FROM fixtures WHERE id=?', (key,)).fetchone():
                saved = connection.execute('SELECT data FROM fixtures WHERE id=?', (key,)).fetchone()[0]
                if saved != data:
                    raise ValueError('Conflicting response for the same replay identity')
                return key
            total = connection.execute('SELECT coalesce(sum(length(data)),0) FROM fixtures').fetchone()[0]
            if total + len(data) > self.byte_budget:
                raise ValueError('Replay fixture budget exhausted')
            connection.execute('INSERT INTO fixtures VALUES (?,?,?)', (key, created, data))
        return key

    @staticmethod
    def key(identity, origin):
        return hashlib.sha256(_canonical([asdict(identity), origin, _SCHEMA])).hexdigest()

    def replay(self, identity, *, origin='provider_capture'):
        if origin not in {'provider_capture', 'synthetic'}:
            raise ValueError('Invalid replay origin')
        if self.path.is_symlink() or not self.path.is_file() or self.path.name == 'key.json':
            return None
        uri = self.path.resolve().as_uri() + '?mode=ro'
        with closing(sqlite3.connect(uri, uri=True)) as connection:
            row = connection.execute('SELECT data FROM fixtures WHERE id=? AND created>?',
                                     (self.key(identity, origin), int(time.time()) - self.ttl)).fetchone()
        if not row:
            return None
        data = json.loads(row[0])
        if (data['identity'] != asdict(identity) or data['origin'] != origin or data['schema'] != _SCHEMA
                or data['raw'] is None and data['error'] is None):
            return None
        return data
