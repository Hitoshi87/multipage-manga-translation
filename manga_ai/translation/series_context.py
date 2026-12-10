"""Read an explicit project-local binding for opt-in Translation V4 memory."""

from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

from .series_memory import MemoryConflict, Position, Scope, SeriesMemory, Target


GUIDANCE = ('Use these approved facts only for their target IDs and only as context. '
            'Keep source meaning. Do not add story facts to the dialogue.')
UNAVAILABLE = (OSError, ValueError, KeyError, TypeError, sqlite3.Error)
MAX_FACTS = 12
MAX_CHARS = 2400


def validate_setting(value):
    if value is False:
        return
    if not isinstance(value, dict) or set(value) != {'binding', 'database'}:
        raise ValueError('Series Memory requires a project-relative binding and database')
    for name in value.values():
        if not isinstance(name, str) or not name.strip():
            raise ValueError('Invalid Series Memory path')
        location = Path(name)
        if location.is_absolute() or '..' in location.parts or location.name == 'key.json':
            raise ValueError('Series Memory paths must be project-relative')


def _resolve(root, name):
    location = (root / name).resolve()
    if not location.is_relative_to(root) or location.name == 'key.json':
        raise ValueError('Series Memory path leaves project directory')
    return location


def _binding(path):
    data = path.read_bytes()
    if len(data) > 2_000_000:
        raise ValueError('Series Memory binding exceeds maximum size')
    result = json.loads(data)
    if result['schema'] != 1:
        raise ValueError('Unsupported Series Memory binding')
    return result, sha256(data).hexdigest()


def _evidence_revisions(root, binding, load_project):
    projects = {}
    revisions = {}
    for reference, entry in binding['sources'].items():
        try:
            path = _resolve(root, entry['project'])
            if path not in projects:
                project = load_project(path)
                projects[path] = {segment['id']: segment for page in project['pages']
                                  for segment in page['segments']}
            segment = projects[path][entry['segment_id']]
            if (segment.get('source_status') in {'verified', 'user_corrected'}
                    and not segment.get('exclusion')
                    and segment.get('page_id') == entry['page_id']):
                revisions[reference] = segment['source_revision']
        except UNAVAILABLE:
            continue
    return revisions


def _confirmed(segment, field):
    record = segment.get(field) or {}
    return record.get('candidate', '') if record.get('status') in {'confirmed', 'verified'} else ''


def _targets(group, current, binding):
    for segment in group['targets']:
        live = current[segment['id']]
        page = binding['pages'][live['page_id']]
        if page['revisions'][live['id']] != live['source_revision']:
            raise MemoryConflict('Series Memory target binding is stale')
        yield Target(live['id'], Position(*page['position']), page['source_page'],
                     live['jp'], _confirmed(live, 'speaker'), _confirmed(live, 'addressee'))


def snapshot(path, settings, group, current, load_project):
    """Return no memory on invalid or unavailable configuration, with an audit status."""
    root = Path(path).resolve().parent
    try:
        validate_setting(settings)
        binding_path = _resolve(root, settings['binding'])
        database_path = _resolve(root, settings['database'])
        binding, binding_digest = _binding(binding_path)
        scope = Scope(binding['series'], binding['edition'], binding['order_revision'])
        targets = list(_targets(group, current, binding))
        if any(right.position < left.position for left, right in zip(targets, targets[1:])):
            raise ValueError('Series Memory page order conflicts with project order')
        revisions = _evidence_revisions(root, binding, load_project)
        with SeriesMemory(database_path) as store:
            result = store.retrieve(scope, targets, revisions, limit=MAX_FACTS)
    except UNAVAILABLE:
        return None
    return result, binding_digest, revisions


def add_context(payload, facts, fits):
    context = {'guidance': GUIDANCE, 'facts': []}
    for fact in facts:
        trial = {**context, 'facts': context['facts'] + [fact]}
        if (len(json.dumps(trial, ensure_ascii=False)) <= MAX_CHARS
                and fits({**payload, 'series_memory': trial})):
            context = trial
    if context['facts']:
        payload['series_memory'] = context


@contextmanager
def publish(path, settings, initial, group, current, load_project):
    """Recheck independently edited evidence and serialize against knowledge edits."""
    root = Path(path).resolve().parent
    latest = snapshot(path, settings, group, current, load_project)
    if latest != initial:
        raise MemoryConflict('Series Memory evidence or context changed while translating')
    with SeriesMemory(_resolve(root, settings['database'])) as store:
        with store.guard(initial[0]['revision']):
            yield
