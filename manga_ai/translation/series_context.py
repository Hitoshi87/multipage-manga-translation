"""Read an explicit project-local binding for opt-in Translation V4 memory."""

from contextlib import ExitStack, contextmanager
from hashlib import sha256
import json
from pathlib import Path, PureWindowsPath
import sqlite3

from ..held_out import is_held_out, page_key, protected_pages
from ..project_lock import project_lock
from .evidence import eligible_source_status, is_sentinel, revision
from .series_memory import MemoryConflict, Position, Scope, SeriesMemory, Target


GUIDANCE = ('Use these approved facts only for their target IDs and only as context. '
            'For address and relationship facts, subject speaks to object for that target only. '
            'Do not reverse the pair or apply it to a speaker inside a quotation. '
            'A listed name is a spelling, not an assignment of speaker. '
            'Keep source meaning. Do not add story facts to the dialogue.')
UNAVAILABLE = (OSError, ValueError, KeyError, TypeError, sqlite3.Error)
MAX_FACTS = 20
MAX_CHARS = 4800
BINDING_LIMIT = 20_000_000


_BLOCKED_SYSTEM_ROOTS = frozenset({
    '/Users', '/Volumes', '/home', '/tmp', '/var', '/private',
    '/private/tmp', '/private/var', '/etc', '/usr', '/System',
    '/Library', '/Applications', '/root', '/opt',
})


def _validate_series_root_syntax(sr):
    if not isinstance(sr, str) or not sr.strip() or '\x00' in sr:
        raise ValueError('Invalid Series Memory series_root')
    text = sr.strip()
    if '\\' in text or text.startswith('/') or PureWindowsPath(text).drive or Path(text).is_absolute():
        raise ValueError('series_root không được là đường dẫn tuyệt đối; chỉ hỗ trợ ".", ".." hoặc "../.."')
    parts = Path(text).parts
    if len(parts) > 2 or any(part != '..' for part in parts):
        raise ValueError('series_root chỉ được phép là ".", ".." hoặc "../.." (tối đa 2 cấp cha)')
    return text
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
    options = {'story_mode', 'context_qa', 'require_context', 'repair_context', 'utterance_context',
               'turn_review', 'allow_unverified_context', 'series_root', 'fail_on_memory_unavailable'}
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
    if type(value.get('allow_unverified_context', False)) is not bool:
        raise ValueError('Invalid allow_unverified_context setting')
    if type(value.get('fail_on_memory_unavailable', False)) is not bool:
        raise ValueError('Invalid fail_on_memory_unavailable setting')
    if 'series_root' in value:
        _validate_series_root_syntax(value['series_root'])
    for key in required:
        _relative_path(value[key])


def allow_unverified(settings):
    """Draft mode defaults to True so internal runs don't require per-bubble verified clicks."""
    return bool(settings.get('allow_unverified_context', True)) if isinstance(settings, dict) else False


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


def _storage_root(root, settings):
    base = Path(root).resolve()
    sr = settings.get('series_root') if isinstance(settings, dict) else None
    if sr is not None and sr != '':
        text = _validate_series_root_syntax(sr)
        try:
            resolved = (base / text).resolve()
        except RuntimeError as exc:
            raise ValueError('Invalid Series Memory series_root symlink') from exc
        if resolved.name.casefold() == 'key.json' or resolved == resolved.parent:
            raise ValueError('series_root không được trỏ tới gốc ổ đĩa/hệ thống')
        blocked = {Path(p) for p in _BLOCKED_SYSTEM_ROOTS}
        for p in _BLOCKED_SYSTEM_ROOTS:
            try:
                blocked.add(Path(p).resolve())
            except OSError:
                pass
        try:
            blocked.add(Path.home().resolve())
        except (OSError, RuntimeError):
            pass
        if resolved in blocked:
            raise ValueError('series_root không được trỏ tới thư mục hệ thống hoặc thư mục home')
        if not base.is_relative_to(resolved):
            raise ValueError('series_root phải là thư mục cha chứa project (tối đa 2 cấp)')
        return resolved
    return base


def _project_rel(project, storage_root):
    proj = Path(project).resolve()
    base = Path(storage_root).resolve()
    if not proj.is_relative_to(base):
        raise ValueError('series_root phải là thư mục cha chứa project (ví dụ ".." cho cấu trúc nhiều tập)')
    rel = proj.relative_to(base)
    if len(rel.parts) > 3:
        raise ValueError('series_root chỉ được cách project tối đa 2 cấp thư mục')
    return rel.as_posix()


def _resolve_database(root, settings):
    return _resolve(_storage_root(root, settings), settings['database'])


def _resolve_binding(root, settings):
    return _resolve(_storage_root(root, settings), settings['binding'])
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


def _evidence_revisions(root, binding, load_project, *, verified_only=False, verified_refs=None,
                        allow_unverified=False, unverified_refs=None):
    from ..feedback_importer import _infer_volume, current_semantic_approvals
    from .chapter_learning import evidence_stamp
    protected = protected_pages(series=binding.get('series'))
    projects = {}
    approvals = {}
    needs_feedback = {s.get('project') for s in binding['sources'].values() if isinstance(s, dict) and 'learning' in s}
    revisions = {}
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
            status = segment.get('source_status')
            if 'learning' in entry:
                stamp = entry['learning']
                if not isinstance(stamp, dict):
                    continue
                decision = approvals[path].get(segment['id']) if stamp.get('decision') else None
                if (not eligible_source_status(status, allow_unverified=allow_unverified)
                        or stamp != evidence_stamp(segment, decision, stamp['roles'])):
                    continue
            if (eligible_source_status(status, allow_unverified=allow_unverified, allow_user_corrected=not verified_only)
                    and not is_sentinel(segment.get('jp')) and segment['source_revision'] == revision(segment['jp'])
                    and not segment.get('exclusion') and segment.get('page_id') == entry['page_id']):
                revisions[reference] = {**locator, 'revision': segment['source_revision']}
                if verified_refs is not None and eligible_source_status(status, allow_unverified=allow_unverified):
                    verified_refs.add(reference)
                if unverified_refs is not None and status == 'unreviewed':
                    unverified_refs.add(reference)
        except UNAVAILABLE:
            continue
    return revisions


def _confirmed(segment, field, *, scope=None, allow_unverified=False):
    record = segment.get(field)
    if isinstance(record, dict) and record.get('status') in {'confirmed', 'verified'}:
        if scope is not None and (not eligible_source_status(segment.get('source_status'), allow_unverified=allow_unverified)
                                  or record.get('scope') != vars(scope)
                                  or not record.get('source_revision')):
            return ''
        if 'source_revision' in record and record['source_revision'] != segment.get('source_revision'):
            return ''
        value = record.get('candidate')
        if isinstance(value, str) and value.strip() and value.strip().casefold() != 'unknown' and len(value) <= 120:
            return value
    return ''


def _targets(group, current, binding, *, scope=None, skipped=None, allow_unverified=False):
    for segment in group['targets']:
        live = current[segment['id']]
        page = binding['pages'][live['page_id']]
        if (page['revisions'][live['id']] != live['source_revision']
                or page['ordinal'] != live['page_ordinal'] or is_sentinel(live.get('jp'))
                or live['source_revision'] != revision(live['jp'])):
            if skipped is not None:
                skipped.append({'target_id': live['id'], 'reason': 'stale_target_binding'})
                continue
            raise MemoryConflict('Series Memory target binding is stale')
        position = Position(*page['position'])
        locator = _page_locator(position, page['source_page'])
        yield Target(live['id'], position, locator['page_id'], live['jp'],
                     _confirmed(live, 'speaker', scope=scope, allow_unverified=allow_unverified),
                     _confirmed(live, 'addressee', scope=scope, allow_unverified=allow_unverified))


def _inputs(path, settings, group, current, load_project, *, skipped=None, unverified_refs=None):
    root = Path(path).resolve().parent
    validate_setting(settings)
    draft = allow_unverified(settings)
    storage_root = _storage_root(root, settings)
    binding, binding_digest = _binding(_resolve_binding(root, settings))
    database_path = _resolve_database(root, settings)
    scope = Scope(binding['series'], binding['edition'], binding['order_revision'])
    targets = list(_targets(group, current, binding, scope=scope if settings.get('context_qa') else None,
                            skipped=skipped, allow_unverified=draft))
    if not targets:
        raise MemoryConflict('Series Memory target binding is stale')
    if any(right.position < left.position for left, right in zip(targets, targets[1:])):
        raise ValueError('Series Memory page order conflicts with project order')
    verified_refs = set()
    revisions = _evidence_revisions(storage_root, binding, load_project,
                                    verified_refs=verified_refs, allow_unverified=draft,
                                    unverified_refs=unverified_refs)
    local_refs = {}
    if settings.get('context_qa'):
        project_rel = _project_rel(path, storage_root)
        for target in targets:
            row = current[target.id]
            page = binding['pages'][row['page_id']]
            ref = source_reference(project_rel, row['page_id'], target.id,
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


def is_unavailable(value):
    return value is None or (isinstance(value, dict) and value.get('status') == 'unavailable')


def snapshot(path, settings, group, current, load_project, *, explain=False):
    """Return (result, binding_digest, revisions) or {'status':'unavailable','error':...}."""
    skipped_targets = []
    unverified_refs = set()
    try:
        database_path, scope, targets, revisions, binding_digest, verified_refs, local_refs, binding = _inputs(
            path, settings, group, current, load_project, skipped=skipped_targets, unverified_refs=unverified_refs)
        draft = allow_unverified(settings)
        story = settings.get('story_mode', 'off') != 'off'
        enhanced = settings.get('context_qa', False)
        with SeriesMemory(database_path, read_only=True) as store:
            result = store.retrieve(scope, targets, revisions, limit=MAX_FACTS, explain=explain,
                                    story=story, verified_story_refs=verified_refs, prioritize=enhanced,
                                    local_refs=local_refs, prioritize_roles=settings.get('utterance_context', False))
        if skipped_targets:
            result['skipped_targets'] = skipped_targets
        if enhanced:
            protected = protected_pages(series=scope.series)
            eligible = not any(is_held_out(protected, t.position.volume, t.page_id) for t in targets)
            if eligible and settings.get('utterance_context'):
                from .utterance import timeline
                result['frames'], result['cuts'] = timeline(current, binding, scope, targets, protected,
                                                            allow_unverified=draft)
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
            for ctx in group.get('context', []):
                live_ctx = current.get(ctx['id'])
                if live_ctx and ctx['id'] not in result['roles']:
                    ctx_roles = {field: val for field in ('speaker', 'addressee')
                                 for val in [_confirmed(live_ctx, field, scope=scope, allow_unverified=draft)] if eligible and val}
                    if ctx_roles:
                        result['roles'][ctx['id']] = ctx_roles
        if story:
            result['story_targets'] = targets
        if draft:
            has_unverified_evidence = bool(
                unverified_refs and (result.get('facts') or result.get('story') or result.get('local_names')))
            has_unverified_role = any(
                (current.get(sid) or {}).get('source_status') != 'verified'
                for sid, role_vals in (result.get('roles') or {}).items() if role_vals)
            has_unverified_frame = any(
                (current.get(sid) or {}).get('source_status') != 'verified'
                for sid in (result.get('frames') or {}))
            if has_unverified_evidence or has_unverified_role or has_unverified_frame:
                result['draft_unverified_context'] = True
        from .prompts import is_chef
        if is_chef(scope.series):
            _exclude_legacy_names(result)
    except UNAVAILABLE as exc:
        return {'status': 'unavailable', 'error': type(exc).__name__, 'message': str(exc)[:200]}
    return result, binding_digest, revisions


def suggest_terms(path, settings, group, current, load_project):
    """Rank prior approved terms against the first target for editor review only."""
    if not settings:
        return {'status': 'memory_off', 'candidates': []}
    database, scope, targets, revisions, _, _, _, _ = _inputs(path, settings, group, current, load_project)
    protected = protected_pages(series=scope.series)
    if not targets or any(is_held_out(protected, target.position.volume, target.page_id) for target in targets):
        return {'status': 'not_eligible', 'candidates': []}
    first = targets[0]
    with SeriesMemory(database, read_only=True) as memory:
        revision = memory.revision
        rows = memory.candidate_terms(scope, first, revisions, limit=32)
        if memory.revision != revision:
            raise MemoryConflict('Series Memory changed while reading terms')
    rows = [row for row in rows if row['subject'] not in first.source]
    if not rows:
        return {'status': 'no_candidates', 'revision': revision, 'candidates': []}
    from ..alignment_assist import encode
    q_vec = encode([first.source], prefix='query: ')[0]
    p_vecs = encode([row['subject'] for row in rows], prefix='passage: ')
    ranked = sorted(zip(p_vecs @ q_vec, rows), key=lambda pair: (-pair[0], pair[1]['id']))
    return {'status': 'review_only', 'revision': revision, 'target_id': first.id, 'target_ocr': first.source,
            'candidates': [{**{key: row[key] for key in ('id', 'subject', 'value', 'source_revision', 'page_id')},
                            'score': round(float(score), 4)} for score, row in ranked[:5] if score >= .78]}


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


def snapshot_content_key(snap):
    """Compare only the facts/roles/story relevant to this group, ignoring unrelated DB revisions."""
    out = {}
    for k, v in snap.items():
        if k == 'revision':
            continue
        if k == 'story_targets' and isinstance(v, list):
            out[k] = [[t.id, t.position.key(), t.page_id, t.source, t.speaker, t.addressee] for t in v]
        else:
            out[k] = v
    return out


@contextmanager
def publish(path, settings, initial, group, current, load_project):
    """Check source projects under nonblocking locks, then serialize SQLite edits."""
    project = Path(path).resolve()
    root = project.parent
    storage_root = _storage_root(root, settings)
    binding, digest = _binding(_resolve_binding(root, settings))
    if digest != initial[1]:
        raise MemoryConflict('Series Memory evidence or context changed while translating')
    origins = set()
    for reference in initial[2]:
        origin, _, expected = _source_entry(storage_root, binding['sources'][reference])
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
        with SeriesMemory(_resolve_database(root, settings)) as store:
            with store.transaction(write=True):
                latest = snapshot(path, settings, group, current, load_project)
                if (not isinstance(latest, tuple) or latest[1] != initial[1] or latest[2] != initial[2]
                        or snapshot_content_key(latest[0]) != snapshot_content_key(initial[0])):
                    raise MemoryConflict('Series Memory evidence or context changed while translating')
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
