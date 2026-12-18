"""Project-local Series Memory operations used by the Photoshop bridge."""
from pathlib import Path
from uuid import uuid4

from ..held_out import is_held_out, protected_pages
from ..io import write_json
from . import series_context as context, service
from .evidence import eligible_source_status, is_sentinel, revision
from .series_memory import Evidence, Fact, Position, Scope, SeriesMemory, STORY_KINDS


def _registered(root, binding, reference, *, allow_unverified=False):
    entry = binding['sources'][reference]
    if 'learning' in entry and reference not in context._evidence_revisions(
            root, {'sources': {reference: entry}}, service.load,
            verified_only=not allow_unverified, allow_unverified=allow_unverified):
        raise ValueError('Phản hồi hoặc nguồn đã đổi. Cần tạo lại đề xuất.')
    path, _, expected = context._source_entry(root, entry)
    if expected != reference or is_held_out(protected_pages(series=binding.get('series')), entry['position'][0], entry['source_page']):
        raise ValueError('Định danh nguồn không khớp')
    page = next((p for p in service.load(path)['pages'] if p['page_id'] == entry['page_id']), None)
    if page is None or page['ordinal'] != entry['ordinal']:
        raise ValueError('Trang nguồn đã đổi')
    return entry, _segment(page, entry['segment_id'])


def _segment(page, segment_id):
    rows = [row for row in page['segments'] if row['id'] == segment_id]
    if len(rows) != 1:
        raise ValueError('Không tìm thấy vùng OCR hợp lệ')
    return rows[0]


def _scope(binding):
    return Scope(binding['series'], binding['edition'], binding['order_revision'])


def _project_binding(path, request):
    scope = Scope(request['series'], request['edition'], request['order_revision'])
    if not path.exists():
        return {'schema': 2, **vars(scope), 'pages': {}, 'sources': {}}
    binding = context._binding(path)[0]
    if _scope(binding) != scope:
        raise ValueError('Binding này thuộc series, edition hoặc timeline khác; chọn file binding mới')
    return binding


def _register(project, binding, request, root, *, allow_unverified=False):
    scope = _scope(binding)
    track = Position(request['volume'], request['chapter'], 0)
    if not track.volume or not track.chapter:
        raise ValueError('Volume và chương phải từ 1 trở lên')
    root_project = context._project_rel(project, root)
    state = service.load(project)
    from ..feedback_importer import _infer_volume
    known_volume = _infer_volume(project, state)
    if known_volume and str(int(known_volume)) != str(track.volume):
        raise ValueError('Tập đăng ký không khớp thông tin nguồn project')
    pages = state['pages']
    if not pages:
        raise ValueError('Index các trang trước khi đăng ký timeline')
    policy = protected_pages(series=scope.series)
    targets = {}
    references = dict(binding['sources'])
    for page in pages:
        position = Position(track.volume, track.chapter, page['ordinal'])
        page_id = page['page_id']
        context._page_locator(position, page_id)
        previous = binding['pages'].get(page_id)
        pos = [position.volume, position.chapter, position.page]
        if previous and previous['position'] != pos:
            raise ValueError('Thứ tự đã đăng ký bị đổi; chọn binding và order revision mới')
        # Keep protected targets registered to allow fallback without memory.
        eligible = not is_held_out(policy, position.volume, page_id)
        targets[page_id] = {'ordinal': page['ordinal'], 'position': pos, 'source_page': page_id,
                            'revisions': {row['id']: row['source_revision'] for row in page['segments']}}
        for row in page['segments']:
            if (not eligible
                    or not eligible_source_status(row.get('source_status'), allow_unverified=allow_unverified)
                    or is_sentinel(row['jp']) or row.get('exclusion')
                    or row.get('source_revision') != revision(row['jp'])):
                continue
            reference = context.source_reference(root_project, page_id, row['id'], page['ordinal'], position, page_id)
            references[reference] = {'project': root_project, 'page_id': page_id, 'segment_id': row['id'],
                                     'ordinal': page['ordinal'], 'position': pos, 'source_page': page_id}
    imported = request.get('import_binding')
    if imported:
        prior = context._binding(context._resolve(root, imported))[0]
        if _scope(prior) != scope:
            raise ValueError('Binding nhập cần cùng series, edition và order revision')
        available = context._evidence_revisions(root, prior, service.load, allow_unverified=allow_unverified)
        for key, entry in prior['sources'].items():
            if key in available and entry['project'] != root_project and not is_held_out(
                policy, entry['position'][0], entry['source_page']
            ):
                references[key] = entry
    return {**binding, 'pages': targets, 'sources': references}


def _auto_link_sources(store, project, binding_path, root, binding, *, allow_unverified=False):
    """Recover earlier source locators for this SQLite and scope from sibling bindings."""
    scope = _scope(binding)
    earliest = min(Position(*page['position']) for page in binding['pages'].values())
    registered = {row[0] for row in store.db.execute(
        """SELECT DISTINCT source_ref FROM evidence
           WHERE series=? AND edition=? AND order_revision=? AND active=1 AND position<?""",
        (scope.series, scope.edition, scope.order_revision, earliest.key()))}
    if not registered:
        return {}
    candidates = {}
    paths = set(root.glob('*.json')) | set(root.glob('*/*.json')) | set(binding_path.parent.glob('*.json')) | set(binding_path.parent.glob('*/*.json'))
    for path in sorted(paths - {binding_path, project}):
        try:
            if (path.name.casefold() == 'key.json' or path.is_symlink()
                    or not path.is_file() or path.stat().st_size > context.BINDING_LIMIT):
                continue
            prior = context._binding(path)[0]
            if _scope(prior) != scope:
                continue
        except context.UNAVAILABLE:
            continue
        for reference in prior['sources'].keys() & registered:
            entry = prior['sources'][reference]
            try:
                source, _, expected = context._source_entry(root, entry)
                if source != project and expected == reference and Position(*entry['position']) < earliest:
                    candidates[reference] = entry
            except context.UNAVAILABLE:
                continue
    live = context._evidence_revisions(root, {'sources': candidates}, service.load, allow_unverified=allow_unverified)
    return {reference: candidates[reference] for reference in live}


def _list(store, binding, root, query, *, allow_unverified=False):
    scope = _scope(binding)
    clean_query = str(query or '').strip()[:120]
    pattern = '%' + str(query or '')[:120] + '%'
    params = (scope.series, scope.edition, scope.order_revision)
    with store.transaction():
        revision = store.revision
        counts = dict(store.db.execute("""
            SELECT f.kind, COUNT(*) FROM facts f JOIN evidence e ON e.id=f.evidence_id
            WHERE e.series=? AND e.edition=? AND e.order_revision=? AND e.active=1
            AND f.status IN ('approved', 'proposed') GROUP BY f.kind
            """, params))
        fts_ids = (store.search_fts(scope, clean_query, latest=None, limit=150, statuses=None, strict=False)
                   if len(clean_query) >= 3 and getattr(store, '_fts_enabled', False) else [])
        if fts_ids:
            ph = ','.join('?' * len(fts_ids))
            match_sql = f'(f.id IN ({ph}) OR f.subject LIKE ? OR f.value LIKE ? OR f.object LIKE ?)'
            match_params = (*fts_ids, pattern, pattern, pattern)
        else:
            match_sql = '(f.subject LIKE ? OR f.value LIKE ?)'
            match_params = (pattern, pattern)
        facts = [dict(row) for row in store.db.execute(f"""
            SELECT f.id,f.kind,f.subject,f.object,f.value,f.known_from,f.valid_from,f.valid_until,f.status,
                   e.source_ref,e.source_revision FROM facts f JOIN evidence e ON e.id=f.evidence_id
            WHERE e.series=? AND e.edition=? AND e.order_revision=? AND {match_sql}
            ORDER BY (f.status='proposed') DESC, f.known_from DESC, f.id LIMIT 150
            """, (*params, *match_params))]
        fact_ids = [fact['id'] for fact in facts]
        if fact_ids:
            visual_map = {}
            for offset in range(0, len(fact_ids), 400):
                chunk = fact_ids[offset:offset + 400]
                ph = ','.join('?' * len(chunk))
                for src in store.db.execute(
                        f'SELECT fact_id,cache_key,image_sha256,model FROM visual_sources WHERE fact_id IN ({ph})', chunk):
                    visual_map[src['fact_id']] = {k: src[k] for k in ('cache_key', 'image_sha256', 'model')}
            story_ids = [fact['id'] for fact in facts if fact['kind'] in STORY_KINDS]
            sources_by_fact = store.story_sources_batch(story_ids) if story_ids else {}
            for fact in facts:
                vis = visual_map.get(fact['id'])
                if vis:
                    fact['visual_source'] = vis
                sources = sources_by_fact.get(fact['id'], [])
                if sources:
                    fact['object'] = sources[0]['cue']
                    fact['story_source_count'] = len(sources)
    # Load the few source projects once, then expose only their eligible OCR metadata.
    active = context._evidence_revisions(root, binding, service.load, allow_unverified=allow_unverified)
    timeline = {tuple(page['position'][:2]) for page in binding['pages'].values()}
    return {'revision': revision, 'counts': counts, 'facts': facts, 'scope': vars(scope),
            'volume_chapter': list(next(iter(timeline))) if len(timeline) == 1 else None,
            'source_count': len(active), 'registered_pages': len(binding['pages']),
            'pages': sorted(binding['pages'], key=lambda key: binding['pages'][key]['ordinal'])}


def _candidates(root, binding, project, page_id, *, allow_unverified=False):
    from .utterance import confirmed
    path = context._resolve(root, project)
    page = next((p for p in service.load(path)['pages'] if p['page_id'] == page_id), None)
    if page is None:
        raise ValueError('Không tìm thấy trang nguồn')
    entries = {entry['segment_id']: (ref, entry) for ref, entry in binding['sources'].items()
               if 'learning' not in entry and entry['project'] == path.relative_to(root).as_posix() and entry['page_id'] == page_id}
    return [{'reference': entries[row['id']][0], 'segment_id': row['id'], 'page_id': page_id,
             'text': row['jp'], 'region_id': row['region_id'], 'revision': row['source_revision'],
             'source_status': row.get('source_status'),
             'source_unverified': row.get('source_status') != 'verified',
             'speaker': context._confirmed(row, 'speaker', scope=_scope(binding), allow_unverified=allow_unverified),
             'addressee': context._confirmed(row, 'addressee', scope=_scope(binding), allow_unverified=allow_unverified),
             'utterance': confirmed(row, _scope(binding), allow_unverified=allow_unverified),
             'position': entries[row['id']][1]['position']}
            for row in page['segments']
            if row['id'] in entries
            and eligible_source_status(row.get('source_status'), allow_unverified=allow_unverified)][:150]


def _changes(request):
    return {'operation_id': request.get('operation_id') or uuid4().hex,
            'actor': request['editor'], 'expected_revision': request['revision']}


def _propose(store, root, binding, request, *, allow_unverified=False):
    scope = _scope(binding)
    change = _changes(request)
    if store.revision != change['expected_revision']:
        raise ValueError('Bộ nhớ đã thay đổi; tải lại danh sách')
    references = [{'reference': request['source_ref'], 'revision': request['source_revision']}]
    is_story = request['kind'] in STORY_KINDS
    supporting = request.get('supporting_sources', [])
    if not isinstance(supporting, list) or len(supporting) > 7 or (supporting and not is_story):
        raise ValueError('Nguồn bổ sung chỉ áp dụng cho fact truyện, tối đa 7 nguồn')
    evidence = {}
    visual_source = None
    for source in references + supporting:
        reference = source['reference']
        entry, row = _registered(root, binding, reference, allow_unverified=allow_unverified)
        if (not eligible_source_status(row.get('source_status'), allow_unverified=allow_unverified)
                or row['source_revision'] != source['revision']
                or is_sentinel(row['jp']) or revision(row['jp']) != row['source_revision']):
            raise ValueError('Cần xác nhận lại OCR trước khi tạo đề xuất')
        decision = row.get('visual_decision')
        if (decision and reference == request['source_ref'] and request['kind'] in ('address', 'relationship')
                and decision.get('scope') == [scope.series, scope.edition, scope.order_revision]
                and decision.get('source_revision') == row['source_revision']
                and decision.get('confirmed') == [request['subject'], request.get('object')]
                == [context._confirmed(row, k, scope=scope, allow_unverified=allow_unverified) for k in ('speaker', 'addressee')]):
            visual_source = (decision['key'], decision['image_sha256'], decision['model'])
        position = Position(*entry['position'])
        evidence_id = service.digest([reference, row['source_revision'], vars(scope)])
        evidence.setdefault(reference, Evidence(evidence_id, scope.series, scope.edition, position, entry['source_page'],
                                                row['source_revision'], scope.order_revision, reference))
    primary = evidence[request['source_ref']]
    if request['kind'] == 'chapter_summary':
        positions = {item.position for item in evidence.values()}
        if len(positions) < 2 or len({(position.volume, position.chapter) for position in positions}) != 1:
            raise ValueError('Tóm tắt chương cần ít nhất hai trang đã xác nhận thuộc cùng chương')
    fact = Fact(request.get('fact_id') or uuid4().hex, primary.id, request['kind'], request['subject'],
                request.get('object', ''), request['value'], max(item.position for item in evidence.values()),
                Position(*request['valid_from']),
                Position(*request['valid_until']) if request.get('valid_until') else None)
    for index, item in enumerate(evidence.values()):
        prior = store.db.execute('SELECT active FROM evidence WHERE id=?', (item.id,)).fetchone()
        if prior is None:
            change['expected_revision'] = store.add_evidence(item, **{**change, 'operation_id': change['operation_id'] + f'-source-{index}'})
        elif not prior['active']:
            raise ValueError('Nguồn đã bị thu hồi')
    return {'revision': store.propose(fact, visual_source=visual_source,
                                      story_sources=[item.id for item in evidence.values()] if is_story else None,
                                      **change), 'fact_id': fact.id}


def _alter(store, root, binding, request, *, allow_unverified=False):
    scope = _scope(binding)
    fact = store.db.execute("""
        SELECT e.source_ref,e.source_revision FROM facts f JOIN evidence e ON e.id=f.evidence_id
        WHERE f.id=? AND e.series=? AND e.edition=? AND e.order_revision=?
        """, (request['fact_id'], scope.series, scope.edition, scope.order_revision)).fetchone()
    if not fact:
        raise ValueError('Fact không thuộc series/edition đang mở')
    action = request['action']
    if action in {'approved', 'edit'}:
        for source in store.story_sources(request['fact_id']) or [fact]:
            _, row = _registered(root, binding, source['source_ref'], allow_unverified=allow_unverified)
            if (row['source_revision'] != source['source_revision']
                    or not eligible_source_status(row.get('source_status'), allow_unverified=allow_unverified)
                    or is_sentinel(row['jp']) or revision(row['jp']) != row['source_revision']):
                raise ValueError('Evidence không còn đủ điều kiện')
    change = _changes(request)
    if action == 'edit':
        new_revision = store.revise_proposal(request['fact_id'], request['value'], Position(*request['known_from']),
                                             Position(*request['valid_from']),
                                             Position(*request['valid_until']) if request.get('valid_until') else None, **change)
    else:
        new_revision = store.decide(request['fact_id'], action, **change)
    return {'revision': new_revision}



def _assign_roles(project, binding, request, *, allow_unverified=False):
    state = service.load(project)
    page = next((row for row in state['pages'] if row['page_id'] == request['page_id']), None)
    if page is None:
        raise ValueError('Không tìm thấy trang để gán vai')
    row = _segment(page, request['segment_id'])
    if (row['source_revision'] != request['source_revision']
            or not eligible_source_status(row.get('source_status'), allow_unverified=allow_unverified)
            or is_sentinel(row['jp']) or revision(row['jp']) != row['source_revision']):
        raise ValueError('OCR đã đổi hoặc chưa được xác nhận')
    location = binding['pages'][page['page_id']]
    if location['revisions'].get(row['id']) != row['source_revision'] or location['ordinal'] != page['ordinal']:
        raise ValueError('Nguồn đã đổi; cần đăng ký lại trang')
    if is_held_out(protected_pages(series=binding.get('series')), location['position'][0], location['source_page']):
        raise ValueError('Không chỉnh vai từ màn hình Memory cho trang held-out')
    if request.get('visual_revision') is not None:
        from .visual_roles import revision_for
        if request['visual_revision'] != revision_for(state, binding, page):
            raise ValueError('Ảnh hoặc mẫu nhân vật đã đổi, cần quét lại.')
    scan_scope = _scope(binding) if request.get('visual_revision') else None
    if request.get('prescan_revision') is not None and request.get('previous_roles') != [
            context._confirmed(row, field, scope=scan_scope, allow_unverified=allow_unverified) for field in ('speaker', 'addressee')]:
        raise ValueError('Vai OCR đã đổi; chạy lại pre-scan trước khi xác nhận')
    actor = request['editor'].strip()
    if not actor:
        raise ValueError('Cần tên người đối chiếu')
    if request.get('smart_key') is not None:
        from .smart_vision import approval
        row['visual_decision'] = approval(project, state, binding, page, row, request)
    else:
        row.pop('visual_decision', None)
    for role in ('speaker', 'addressee'):
        value = request.get(role, '').strip()
        if len(value) > 120:
            raise ValueError('ID nhân vật quá dài')
        row[role] = ({'status': 'confirmed', 'candidate': value, 'editor': actor,
                      'scope': vars(_scope(binding)),
                      'source_revision': row['source_revision']} if value else {'status': 'unknown'})
    if 'utterance' in request:
        from .utterance import validate
        roles = [context._confirmed(row, f, scope=_scope(binding), allow_unverified=allow_unverified) for f in ('speaker', 'addressee')]
        row['utterance'] = dict(status='confirmed', revision=row['source_revision'], scope=vars(_scope(binding)),
                                roles=roles, editor=actor, frame=validate(request['utterance'], *roles, jp=row['jp']))
    elif row.get('utterance'):
        from .utterance import confirmed
        if not confirmed(row, _scope(binding), allow_unverified=allow_unverified):
            row.pop('utterance')
    service.save(project, state)
    return {'status': 'saved'}


def _prescan(store, project, root, binding, request, *, allow_unverified=False):
    from .scene_context import character_candidates
    state = service.load(project)
    scope = _scope(binding)
    protected = protected_pages(series=scope.series)
    revisions = context._evidence_revisions(root, binding, service.load,
                                            verified_only=not allow_unverified,
                                            allow_unverified=allow_unverified)
    pages = sorted((page for page in state['pages'] if page['page_id'] in binding['pages']), key=lambda page: page['ordinal'])
    start = request.get('start', 0)
    if type(start) is not int or not 0 <= start <= len(pages):
        raise ValueError('Vị trí bắt đầu pre-scan không hợp lệ')
    results = []
    page_batch = pages[start:start + 12]
    with store.transaction():
        memory_revision = store.revision
        for page in page_batch:
            registered = binding['pages'][page['page_id']]
            position = Position(*registered['position'])
            if page['ordinal'] != registered['ordinal'] or is_held_out(protected, position.volume, registered['source_page']):
                continue
            aliases = store.character_names(scope, position, revisions, protected)
            for row in page['segments']:
                if (not eligible_source_status(row.get('source_status'), allow_unverified=allow_unverified)
                        or is_sentinel(row.get('jp'))
                        or row['source_revision'] != registered['revisions'].get(row['id'])
                        or row['source_revision'] != revision(row['jp'])):
                    continue
                hints = character_candidates(row['jp'], aliases)
                if not any(hints.values()):
                    continue
                results.append({'page_id':page['page_id'], 'region_id':row['region_id'], 'segment_id':row['id'],
                                'source_revision': row['source_revision'], 'text':row['jp'], 'hints':hints,
                                'speaker':context._confirmed(row, 'speaker'), 'addressee':context._confirmed(row, 'addressee')})
    next_start = start + len(page_batch)
    return {'revision': memory_revision, 'rows':results, 'page_count':len(page_batch),
            'next_start':next_start if next_start < len(pages) else None}

def dispatch(request):
    project = Path(request['project']).resolve()
    project_root = project.parent
    saved_settings = None
    if project.is_file():
        try:
            loaded = service.load(project)
            if loaded.get('profiles') and isinstance(loaded['profiles'][-1]['values'].get('series_memory'), dict):
                saved_settings = loaded['profiles'][-1]['values']['series_memory']
        except (OSError, ValueError, KeyError, TypeError):
            saved_settings = None
    if request.get('settings') is not None:
        settings = dict(request['settings']) if isinstance(request['settings'], dict) else request['settings']
        if (isinstance(settings, dict) and saved_settings
                and 'allow_unverified_context' not in settings
                and 'allow_unverified_context' in saved_settings):
            settings['allow_unverified_context'] = saved_settings['allow_unverified_context']
    elif saved_settings is not None:
        settings = dict(saved_settings)
    else:
        raise ValueError('Thiếu cấu hình Series Memory')
    context.validate_setting(settings)
    draft = context.allow_unverified(settings)
    root = context._storage_root(project_root, settings)
    binding_path = context._resolve_binding(project_root, settings)
    database_path = context._resolve_database(project_root, settings)
    action = request['action']
    if action == 'register':
        if database_path == binding_path or project in (binding_path, database_path):
            raise ValueError('Project, database và binding cần là ba file riêng')
        binding = _register(project, _project_binding(binding_path, request), request, root, allow_unverified=draft)
        with SeriesMemory(database_path, create=request.get('create') is True) as store:
            linked = {} if request.get('import_binding') else _auto_link_sources(
                store, project, binding_path, root, binding, allow_unverified=draft)
            binding['sources'].update(linked)
            write_json(binding_path, binding)
            return {**_list(store, binding, root, None, allow_unverified=draft),
                    'auto_link': {'source_count': len(linked),
                                  'volumes': sorted({entry['position'][0] for entry in linked.values()})}}
    if action == 'restore':
        source = context._resolve(root, request['copy_name'])
        SeriesMemory.restore(source, database_path)
    binding = context._binding(binding_path)[0]
    with SeriesMemory(database_path) as store:
        if action in {'status', 'restore'}:
            return _list(store, binding, root, request.get('query'), allow_unverified=draft)
        if action == 'backup':
            store.backup(context._resolve(root, request['copy_name']))
            return {'revision': store.revision}
        if action == 'check':
            with store.transaction():
                issues = store.integrity_issues(store.db)
                return {'revision': store.revision, 'ok': not issues, 'issues': issues or ['ok']}
        if action == 'sources':
            return _candidates(root, binding, request.get('source_project') or context._project_rel(project, root),
                               request['page_id'], allow_unverified=draft)
        if action == 'roles':
            if request.get('prescan_revision') is not None and request['prescan_revision'] != store.revision:
                raise ValueError('Series Memory đã đổi; chạy lại pre-scan')
            return _assign_roles(project, binding, request, allow_unverified=draft)
        if action == 'prescan':
            return _prescan(store, project, root, binding, request, allow_unverified=draft)
        if action in ('learning_preview', 'learning_propose'):
            from .chapter_learning import workbench
            return workbench(store, project, binding_path, binding, request, storage_root=root, allow_unverified=draft)
        if action in ('smart_preview', 'smart_roles'):
            from . import smart_vision, visual_roles
            batch = visual_roles.workbench(store, project, binding, dict(request, action='visual_prescan', warm=False),
                                           allow_unverified=draft, storage_root=root)
            return smart_vision.workbench(store, project, binding, request, batch)
        if action in ('visual_prescan', 'visual_reference'):
            from .visual_roles import workbench
            return workbench(store, project, binding, request, allow_unverified=draft, storage_root=root)
        if action == 'propose':
            return _propose(store, root, binding, request, allow_unverified=draft)
        if action in {'edit', 'approved', 'rejected', 'revoked'}:
            return _alter(store, root, binding, request, allow_unverified=draft)
        if action == 'decide_batch':
            scope = _scope(binding)
            items = request.get('decisions')
            if not isinstance(items, list) or not items:
                raise ValueError('Danh sách quyết định không hợp lệ')
            for item in items:
                if not isinstance(item, dict) or not item.get('fact_id'):
                    raise ValueError('Mục quyết định không hợp lệ')
                fact = store.db.execute("""
                    SELECT e.source_ref,e.source_revision FROM facts f JOIN evidence e ON e.id=f.evidence_id
                    WHERE f.id=? AND e.series=? AND e.edition=? AND e.order_revision=?
                    """, (item['fact_id'], scope.series, scope.edition, scope.order_revision)).fetchone()
                if not fact:
                    raise ValueError('Fact không thuộc series/edition đang mở')
                if item.get('status') == 'approved':
                    for source in store.story_sources(item['fact_id']) or [fact]:
                        _, row = _registered(root, binding, source['source_ref'], allow_unverified=draft)
                        if (row['source_revision'] != source['source_revision']
                                or not eligible_source_status(row.get('source_status'), allow_unverified=draft)
                                or is_sentinel(row['jp']) or revision(row['jp']) != row['source_revision']):
                            raise ValueError('Evidence không còn đủ điều kiện')
            return {'revision': store.decide_batch(items, scope=scope, **_changes(request))}
        if action == 'extract_chapter':
            from .chapter_learning import extract_chapter_memory
            return extract_chapter_memory(project, binding_path, request['page_id'],
                                          include_accepted=request.get('include_accepted', True),
                                          cancel=request.get('cancel'), storage_root=root, allow_unverified=draft)
    raise ValueError('Thao tác Series Memory không hợp lệ')
