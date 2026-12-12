"""Read an explicit project-local binding for opt-in Translation V4 memory."""

from contextlib import ExitStack, contextmanager
from hashlib import sha256
import json
from pathlib import Path, PureWindowsPath
import sqlite3

from ..held_out import is_held_out, page_key, protected_pages
from ..project_lock import project_lock
from .evidence import is_sentinel, revision
from .series_memory import MemoryConflict, Position, Scope, SeriesMemory, Target


GUIDANCE = ('Use these approved facts only for their target IDs and only as context. '
            'For address and relationship facts, subject speaks to object for that target only. '
            'Do not reverse the pair or apply it to a speaker inside a quotation. '
            'A listed name is a spelling, not an assignment of speaker. '
            'Keep source meaning. Do not add story facts to the dialogue.')
UNAVAILABLE = (OSError, ValueError, KeyError, TypeError, sqlite3.Error)
MAX_FACTS = 12
MAX_CHARS = 2400
BINDING_LIMIT = 2_000_000


def _relative_path(name):
    if not isinstance(name, str) or not name.strip():
        raise ValueError('Invalid Series Memory path')
    path = Path(name)
    if (path.is_absolute() or PureWindowsPath(name).drive or '\\' in name
            or '..' in path.parts or path.name.casefold() == 'key.json'):
        raise ValueError('Series Memory paths must be project-relative')
    return path


def validate_setting(value):
    if value is False:
        return
    required = {'binding', 'database'}
    options = {'story_mode', 'context_qa', 'require_context', 'repair_context', 'utterance_context', 'turn_review'}
    if not isinstance(value, dict) or not required <= value.keys() <= required | options:
        raise ValueError('Series Memory requires a project-relative binding and database')
    if type(value.get('context_qa', False)) is not bool:
        raise ValueError('Invalid context QA setting')
    if value.get('story_mode', 'off') not in ('off', 'exact', 'semantic'):
        raise ValueError('Invalid Story RAG mode')
    if type(value.get('require_context', False)) is not bool:
        raise ValueError('Invalid required context setting')
    if value.get('require_context') and (not value.get('context_qa') or value.get('story_mode', 'off') == 'off'):
        raise ValueError('Cần bật cả QA ngữ cảnh và Story RAG để bắt buộc có dữ kiện')
    if type(value.get('repair_context', False)) is not bool or (
            value.get('repair_context') and not value.get('require_context')):
        raise ValueError('Cần bật QA v7.1 trước khi dùng sửa có kiểm chứng v7.2')
    if type(value.get('utterance_context', False)) is not bool or (
            value.get('utterance_context') and not value.get('repair_context')):
        raise ValueError('Cần bật QA v7.2 trước khi dùng ngữ cảnh v7.3')
    if type(value.get('turn_review', False)) is not bool or (
            value.get('turn_review') and not value.get('utterance_context')):
        raise ValueError('QA v7.4 cần bật ngữ cảnh v7.3')
    for key in required:
        _relative_path(value[key])


def check_delivery(payload, *, required=False):
    """Count distinct targets per source. A strict run needs a common target."""
    ids = [s['id'] for s in payload['segments']]
    if not ids or len(set(ids)) != len(ids):
        raise ValueError('Nhóm dịch trống hoặc trùng ID bóng')
    covered = {}
    for key in ('series_memory', 'story_rag'):
        covered[key] = set()
        for fact in payload.get(key, {}).get('facts', []):
            targets = fact.get('target_ids')
            if (not isinstance(targets, list) or not targets or not set(targets).issubset(ids)
                    or len(set(targets)) != len(targets) or not str(fact.get('value') or '').strip()):
                raise ValueError('Dữ kiện trống hoặc sai ID bóng trong ' + key)
            covered[key].update(targets)
    common = covered['series_memory'] & covered['story_rag']
    if required and not common:
        raise ValueError('Thiếu Series Memory và Story RAG cho cùng bóng. Kiểm tra nguồn, vai, quyền duyệt và giới hạn nhóm.')
    return dict(targets=len(ids), both=len(common), **{k: len(v) for k,v in covered.items()})


def _resolve(root, name):
    try:
        location = (root / _relative_path(name)).resolve()
    except RuntimeError as exc:
        raise ValueError('Invalid Series Memory symlink') from exc
    if not location.is_relative_to(root) or location.name.casefold() == 'key.json':
        raise ValueError('Series Memory path leaves project directory')
    return location


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate key in Series Memory binding')
        result[key] = value
    return result


def _binding(path):
    with path.open('rb') as stream:
        data = stream.read(BINDING_LIMIT + 1)
    if len(data) > BINDING_LIMIT:
        raise ValueError('Series Memory binding exceeds maximum size')
    result = json.loads(data, object_pairs_hook=_object)
    if (not isinstance(result, dict) or result.get('schema') != 2
            or not all(isinstance(result.get(key), dict) for key in ('sources', 'pages'))):
        raise ValueError('Unsupported or malformed Series Memory binding')
    return result, sha256(data).hexdigest()


def _page_locator(position, source_page):
    if (not isinstance(source_page, str) or not source_page.strip()
            or source_page in {'.', '..'} or '/' in source_page or '\\' in source_page):
        raise ValueError('Series Memory requires a source page basename')
    return {'position': position.key(), 'page_id': page_key(source_page)}


def source_reference(project, page_id, segment_id, ordinal, position, source_page):
    """Identity of the registered source locator, independent of its OCR text."""
    relative = _relative_path(project).as_posix()
    locator = _page_locator(position, source_page)
    if type(ordinal) is not int or ordinal < 0:
        raise ValueError('Invalid Series Memory source ordinal')
    data = [relative, page_id, segment_id, ordinal, locator]
    return sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _source_entry(root, entry):
    path = _resolve(root, entry['project'])
    position = Position(*entry['position'])
    locator = _page_locator(position, entry['source_page'])
    reference = source_reference(path.relative_to(root).as_posix(), entry['page_id'],
                                 entry['segment_id'], entry['ordinal'], position, entry['source_page'])
    if 'learning' in entry:
        from .service import digest
        reference = digest([reference, entry['learning']])
    return path, locator, reference


def _evidence_revisions(root, binding, load_project, *, verified_only=False, verified_refs=None):
    from ..feedback_importer import _infer_volume, current_semantic_approvals
    from .chapter_learning import evidence_stamp
    protected = protected_pages()
    projects = {}
    approvals = {}
    needs_feedback = {s.get('project') for s in binding['sources'].values() if isinstance(s, dict) and 'learning' in s}
    revisions = {}
    statuses = {'verified'} if verified_only else {'verified', 'user_corrected'}
    for reference, entry in binding['sources'].items():
        try:
            path, locator, expected = _source_entry(root, entry)
            volume = entry['position'][0]
            if reference != expected or is_held_out(protected, volume, locator['page_id']):
                continue
            if path not in projects:
                project = load_project(path)
                if entry['project'] in needs_feedback:
                    approvals[path] = current_semantic_approvals(project)
                projects[path] = _infer_volume(path, project), {page['page_id']: page for page in project['pages']}
            known_volume, pages = projects[path]
            if known_volume and int(known_volume) != volume:
                continue
            page = pages[entry['page_id']]
            segments = [row for row in page['segments'] if row['id'] == entry['segment_id']]
            if len(segments) != 1 or page['ordinal'] != entry['ordinal']:
                continue
            segment = segments[0]
            if 'learning' in entry:
                stamp = entry['learning']
                if not isinstance(stamp, dict):
                    continue
                decision = approvals[path].get(segment['id']) if stamp.get('decision') else None
                if (segment.get('source_status') != 'verified' or
                        stamp != evidence_stamp(segment, decision, stamp['roles'])):
                    continue
            if (segment.get('source_status') in statuses
                    and not is_sentinel(segment.get('jp')) and segment['source_revision'] == revision(segment['jp'])
                    and not segment.get('exclusion') and segment.get('page_id') == entry['page_id']):
                revisions[reference] = {**locator, 'revision': segment['source_revision']}
                if verified_refs is not None and segment['source_status'] == 'verified':
                    verified_refs.add(reference)
        except UNAVAILABLE:
            continue
    return revisions


def _confirmed(segment, field, *, scope=None):
    record = segment.get(field)
    if isinstance(record, dict) and record.get('status') in {'confirmed', 'verified'}:
        if scope is not None and (segment.get('source_status') != 'verified'
                                  or record.get('scope') != vars(scope)
                                  or not record.get('source_revision')):
            return ''
        if 'source_revision' in record and record['source_revision'] != segment.get('source_revision'):
            return ''
        value = record.get('candidate')
        if isinstance(value, str) and value.strip() and value.strip().casefold() != 'unknown' and len(value) <= 120:
            return value
    return ''


def _targets(group, current, binding, *, scope=None):
    for segment in group['targets']:
        live = current[segment['id']]
        page = binding['pages'][live['page_id']]
        if (page['revisions'][live['id']] != live['source_revision']
                or page['ordinal'] != live['page_ordinal'] or is_sentinel(live.get('jp'))
                or live['source_revision'] != revision(live['jp'])):
            raise MemoryConflict('Series Memory target binding is stale')
        position = Position(*page['position'])
        locator = _page_locator(position, page['source_page'])
        yield Target(live['id'], position, locator['page_id'], live['jp'],
                     _confirmed(live, 'speaker', scope=scope), _confirmed(live, 'addressee', scope=scope))


def _inputs(path, settings, group, current, load_project):
    root = Path(path).resolve().parent
    validate_setting(settings)
    binding, binding_digest = _binding(_resolve(root, settings['binding']))
    database_path = _resolve(root, settings['database'])
    scope = Scope(binding['series'], binding['edition'], binding['order_revision'])
    targets = list(_targets(group, current, binding, scope=scope if settings.get('context_qa') else None))
    if any(right.position < left.position for left, right in zip(targets, targets[1:])):
        raise ValueError('Series Memory page order conflicts with project order')
    verified_refs = set()
    revisions = _evidence_revisions(root, binding, load_project, verified_refs=verified_refs)
    local_refs = {}
    if settings.get('context_qa'):
        for target in targets:
            row = current[target.id]
            page = binding['pages'][row['page_id']]
            ref = source_reference(Path(path).resolve().name, row['page_id'], target.id,
                                   page['ordinal'], target.position, page['source_page'])
            if ref in verified_refs:
                local_refs[target.id] = (ref, row['source_revision'])
    return database_path, scope, targets, revisions, binding_digest, verified_refs, local_refs, binding


def _exclude_legacy_names(result):
    """Quarantine conflicting context without changing approvals or the SQLite revision."""
    from .dialogue import chef_conflict
    for section in ('facts', 'local_names', 'story'):
        if section not in result:
            continue
        keep = []
        for fact in result[section]:
            cue = fact.get('subject', '') + ' ' + fact['object']
            if chef_conflict(cue, fact['value']):
                result.setdefault('name_conflicts', []).append(fact['id'])
            else:
                keep.append(fact)
        result[section] = keep


def snapshot(path, settings, group, current, load_project, *, explain=False):
    """Return no memory on invalid or unavailable configuration, with an audit status."""
    try:
        database_path, scope, targets, revisions, binding_digest, verified_refs, local_refs, binding = _inputs(
            path, settings, group, current, load_project)
        story = settings.get('story_mode', 'off') != 'off'
        enhanced = settings.get('context_qa', False)
        with SeriesMemory(database_path) as store:
            result = store.retrieve(scope, targets, revisions, limit=MAX_FACTS, explain=explain,
                                    story=story, verified_story_refs=verified_refs, prioritize=enhanced,
                                    local_refs=local_refs, prioritize_roles=settings.get('utterance_context', False))
        if enhanced:
            protected = protected_pages()
            eligible = not any(is_held_out(protected, t.position.volume, t.page_id) for t in targets)
            if eligible and settings.get('utterance_context'):
                from .utterance import timeline
                result['frames'], result['cuts'] = timeline(current, binding, scope, targets, protected)
            result['roles'] = {}
            for target in targets:
                result['roles'][target.id] = {
                    field: getattr(target, field) for field in ('speaker', 'addressee')
                    if eligible and getattr(target, field)}
                for field in ('speaker', 'addressee'):
                    record = current[target.id].get(field)
                    if isinstance(record, dict) and record.get('candidate') and field not in result['roles'][target.id]:
                        result['omitted'].append({'target_ids': [target.id], 'item': field,
                                                  'reason': 'role_unverified_or_out_of_scope'})
        if story:
            result['story_targets'] = targets
        from .prompts import is_chef
        if is_chef(scope.series):
            _exclude_legacy_names(result)
    except UNAVAILABLE:
        return None
    return result, binding_digest, revisions


def suggest_terms(path, settings, group, current, load_project):
    """Rank prior approved terms against the first target for editor review only."""
    if not settings:
        return {'status': 'memory_off', 'candidates': []}
    database, scope, targets, revisions, _, _, _, _ = _inputs(path, settings, group, current, load_project)
    protected = protected_pages()
    if not targets or any(is_held_out(protected, target.position.volume, target.page_id) for target in targets):
        return {'status': 'not_eligible', 'candidates': []}
    first = targets[0]
    with SeriesMemory(database) as memory:
        revision = memory.revision
        rows = memory.candidate_terms(scope, first, revisions, limit=32)
        if memory.revision != revision:
            raise MemoryConflict('Series Memory changed while reading terms')
    rows = [row for row in rows if row['subject'] not in first.source]
    if not rows:
        return {'status': 'no_candidates', 'revision': revision, 'candidates': []}
    from ..alignment_assist import encode
    vectors = encode([first.source, *(row['subject'] for row in rows)])
    ranked = sorted(zip(vectors[1:] @ vectors[0], rows), key=lambda pair: (-pair[0], pair[1]['id']))
    return {'status': 'review_only', 'revision': revision, 'target_id': first.id, 'target_ocr': first.source,
            'candidates': [{**{key: row[key] for key in ('id', 'subject', 'value', 'source_revision', 'page_id')},
                            'score': round(float(score), 4)} for score, row in ranked[:5] if score >= .85]}


def add_context(payload, facts, fits, *, prioritize=False, compact_ids=None):
    from .transport_ids import fact_chars
    def reserve(candidate):
        if not fits(candidate) and candidate.get('context_only'):
            # Never discard a turn if even removing all context cannot fit this item.
            if fits({**candidate, 'context_only': []}):
                while not fits(candidate):
                    candidate['context_only'] = candidate['context_only'][1:]
                payload['context_only'] = candidate['context_only']
        return fits(candidate)

    if prioritize and not reserve(payload):
        raise ValueError('Không đủ chỗ cho vai đã duyệt, hãy giảm kích thước nhóm')
    context = {'guidance': GUIDANCE, 'facts': []}
    for fact in facts:
        trial = {**context, 'facts': context['facts'] + [fact]}
        check = reserve if prioritize and fact['kind'] in ('alias','character','address','relationship') else fits
        if (fact_chars(trial, compact_ids) <= MAX_CHARS
                and check({**payload, 'series_memory': trial})):
            context = trial
    if context['facts']:
        payload['series_memory'] = context


@contextmanager
def publish(path, settings, initial, group, current, load_project):
    """Check source projects under nonblocking locks, then serialize SQLite edits."""
    project = Path(path).resolve()
    root = project.parent
    binding, digest = _binding(_resolve(root, settings['binding']))
    if digest != initial[1]:
        raise MemoryConflict('Series Memory evidence or context changed while translating')
    origins = set()
    for reference in initial[2]:
        origin, _, expected = _source_entry(root, binding['sources'][reference])
        if reference != expected:
            raise MemoryConflict('Series Memory evidence location changed while translating')
        if origin != project:
            origins.add(origin)
    with ExitStack() as stack:
        try:
            for origin in sorted(origins):
                stack.enter_context(project_lock(origin, timeout=0))
        except TimeoutError as exc:
            raise MemoryConflict('Series Memory source project is being edited; retry the group') from exc
        latest = snapshot(path, settings, group, current, load_project)
        if latest != initial:
            raise MemoryConflict('Series Memory evidence or context changed while translating')
        with SeriesMemory(_resolve(root, settings['database'])) as store:
            with store.guard(initial[0]['revision']):
                yield


def story_links(payload, targets):
    """Only use approved links actually delivered to this target, never visual guesses."""
    by_id = {target.id: target for target in targets}
    links = {key: {} for key in by_id}
    for fact in payload.get('series_memory', {}).get('facts', []):
        for key in fact['target_ids']:
            target = by_id.get(key)
            if not target:
                continue
            if target.name_cue(fact):
                links[key][fact['subject']] = 'name'
            elif fact['kind'] in {'relationship', 'address'} and target.matches(fact):
                for person in (target.speaker, target.addressee):
                    links[key][person] = 'directed_pair'
    return links
