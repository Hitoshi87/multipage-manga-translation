"""Project-local Series Memory operations used by the Photoshop bridge."""
from pathlib import Path
from uuid import uuid4

from ..held_out import is_held_out, protected_pages
from ..io import write_json
from . import series_context as context, service
from .evidence import is_sentinel
from .series_memory import Evidence, Fact, Position, Scope, SeriesMemory


def _registered(root, binding, reference):
    entry = binding['sources'][reference]
    path, _, expected = context._source_entry(root, entry)
    if expected != reference:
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


def _register(project, binding, request, root):
    scope = _scope(binding)
    track = Position(request['volume'], request['chapter'], 0)
    if not track.volume or not track.chapter:
        raise ValueError('Volume và chương phải từ 1 trở lên')
    root_project = project.relative_to(root).as_posix()
    pages = service.load(project)['pages']
    if not pages:
        raise ValueError('Index các trang trước khi đăng ký timeline')
    policy = protected_pages()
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
            if not eligible or row.get('source_status') != 'verified' or is_sentinel(row['jp']):
                continue
            reference = context.source_reference(root_project, page_id, row['id'], page['ordinal'], position, page_id)
            references[reference] = {'project': root_project, 'page_id': page_id, 'segment_id': row['id'],
                                     'ordinal': page['ordinal'], 'position': pos, 'source_page': page_id}
    imported = request.get('import_binding')
    if imported:
        prior = context._binding(context._resolve(root, imported))[0]
        if _scope(prior) != scope:
            raise ValueError('Binding nhập cần cùng series, edition và order revision')
        available = context._evidence_revisions(root, prior, service.load)
        for key, entry in prior['sources'].items():
            if key in available and entry['project'] != root_project and not is_held_out(
                policy, entry['position'][0], entry['source_page']
            ):
                references[key] = entry
    return {**binding, 'pages': targets, 'sources': references}


def _list(store, binding, root, query):
    scope = _scope(binding)
    pattern = '%' + str(query or '')[:120] + '%'
    params = (scope.series, scope.edition, scope.order_revision)
    with store.transaction():
        revision = store.revision
        counts = dict(store.db.execute("""
            SELECT f.kind, COUNT(*) FROM facts f JOIN evidence e ON e.id=f.evidence_id
            WHERE e.series=? AND e.edition=? AND e.order_revision=? AND e.active=1
            AND f.status IN ('approved', 'proposed') GROUP BY f.kind
            """, params))
        facts = [dict(row) for row in store.db.execute("""
            SELECT f.id,f.kind,f.subject,f.object,f.value,f.known_from,f.valid_from,f.valid_until,f.status,
                   e.source_ref,e.source_revision FROM facts f JOIN evidence e ON e.id=f.evidence_id
            WHERE e.series=? AND e.edition=? AND e.order_revision=? AND (f.subject LIKE ? OR f.value LIKE ?)
            ORDER BY (f.status='proposed') DESC, f.known_from DESC, f.id LIMIT 150
            """, (*params, pattern, pattern))]
    # Load the few source projects once, then expose only their verified OCR metadata.
    active = context._evidence_revisions(root, binding, service.load)
    return {'revision': revision, 'counts': counts, 'facts': facts, 'scope': vars(scope),
            'source_count': len(active), 'registered_pages': len(binding['pages']),
            'pages': sorted(binding['pages'], key=lambda key: binding['pages'][key]['ordinal'])}


def _candidates(root, binding, project, page_id):
    path = context._resolve(root, project)
    page = next((p for p in service.load(path)['pages'] if p['page_id'] == page_id), None)
    if page is None:
        raise ValueError('Không tìm thấy trang nguồn')
    entries = {entry['segment_id']: (ref, entry) for ref, entry in binding['sources'].items()
               if entry['project'] == path.relative_to(root).as_posix() and entry['page_id'] == page_id}
    return [{'reference': entries[row['id']][0], 'segment_id': row['id'], 'page_id': page_id,
             'text': row['jp'], 'region_id': row['region_id'], 'revision': row['source_revision'],
             'position': entries[row['id']][1]['position']}
            for row in page['segments'] if row['id'] in entries and row.get('source_status') == 'verified'][:150]


def _changes(request):
    return {'operation_id': request.get('operation_id') or uuid4().hex,
            'actor': request['editor'], 'expected_revision': request['revision']}


def _propose(store, root, binding, request):
    entry, row = _registered(root, binding, request['source_ref'])
    if row['source_status'] != 'verified' or row['source_revision'] != request['source_revision'] or is_sentinel(row['jp']):
        raise ValueError('Cần xác nhận lại OCR trước khi tạo đề xuất')
    position = Position(*entry['position'])
    scope = _scope(binding)
    # Include the OCR revision so a correction gets distinct, auditable evidence.
    evidence_id = service.digest([request['source_ref'], row['source_revision'], vars(scope)])
    change = _changes(request)
    if store.revision != change['expected_revision']:
        raise ValueError('Bộ nhớ đã thay đổi; tải lại danh sách')
    prior = store.db.execute('SELECT active FROM evidence WHERE id=?', (evidence_id,)).fetchone()
    if prior is None:
        evidence = Evidence(evidence_id, scope.series, scope.edition, position, entry['source_page'],
                            row['source_revision'], scope.order_revision, request['source_ref'])
        change['expected_revision'] = store.add_evidence(evidence, **{**change, 'operation_id': change['operation_id'] + '-source'})
    fact = Fact(request.get('fact_id') or uuid4().hex, evidence_id, request['kind'], request['subject'],
                request.get('object', ''), request['value'], position, Position(*request['valid_from']),
                Position(*request['valid_until']) if request.get('valid_until') else None)
    return {'revision': store.propose(fact, **change), 'fact_id': fact.id}


def _alter(store, root, binding, request):
    scope = _scope(binding)
    fact = store.db.execute("""
        SELECT e.source_ref,e.source_revision FROM facts f JOIN evidence e ON e.id=f.evidence_id
        WHERE f.id=? AND e.series=? AND e.edition=? AND e.order_revision=?
        """, (request['fact_id'], scope.series, scope.edition, scope.order_revision)).fetchone()
    if not fact:
        raise ValueError('Fact không thuộc series/edition đang mở')
    action = request['action']
    if action in {'approved', 'edit'}:
        entry, row = _registered(root, binding, fact['source_ref'])
        if row['source_revision'] != fact['source_revision'] or row['source_status'] != 'verified' or is_held_out(
            protected_pages(), entry['position'][0], entry['source_page']
        ):
            raise ValueError('Evidence không còn đủ điều kiện')
    change = _changes(request)
    if action == 'edit':
        revision = store.revise_proposal(request['fact_id'], request['value'], Position(*request['known_from']),
                                         Position(*request['valid_from']),
                                         Position(*request['valid_until']) if request.get('valid_until') else None, **change)
    else:
        revision = store.decide(request['fact_id'], action, **change)
    return {'revision': revision}



def _assign_roles(project, binding, request):
    state = service.load(project)
    page = next((row for row in state['pages'] if row['page_id'] == request['page_id']), None)
    if page is None:
        raise ValueError('Không tìm thấy trang để gán vai')
    row = _segment(page, request['segment_id'])
    if row['source_revision'] != request['source_revision'] or row.get('source_status') != 'verified':
        raise ValueError('OCR đã đổi hoặc chưa được xác nhận')
    location = binding['pages'][page['page_id']]
    if is_held_out(protected_pages(), location['position'][0], location['source_page']):
        raise ValueError('Không chỉnh vai từ màn hình Memory cho trang held-out')
    actor = request['editor'].strip()
    if not actor:
        raise ValueError('Cần tên người đối chiếu')
    for role in ('speaker', 'addressee'):
        value = request.get(role, '').strip()
        if len(value) > 120:
            raise ValueError('ID nhân vật quá dài')
        row[role] = ({'status': 'confirmed', 'candidate': value, 'editor': actor,
                      'source_revision': row['source_revision']} if value else {'status': 'unknown'})
    service.save(project, state)
    return {'status': 'saved'}

def dispatch(request):
    project = Path(request['project']).resolve()
    root = project.parent
    settings = request['settings']
    context.validate_setting(settings)
    binding_path = context._resolve(root, settings['binding'])
    database_path = context._resolve(root, settings['database'])
    action = request['action']
    if action == 'register':
        if database_path == binding_path or project in (binding_path, database_path):
            raise ValueError('Project, database và binding cần là ba file riêng')
        binding = _register(project, _project_binding(binding_path, request), request, root)
        with SeriesMemory(database_path, create=request.get('create') is True) as store:
            write_json(binding_path, binding)
            return _list(store, binding, root, None)
    if action == 'restore':
        source = context._resolve(root, request['copy_name'])
        SeriesMemory.restore(source, database_path)
    binding = context._binding(binding_path)[0]
    with SeriesMemory(database_path) as store:
        if action in {'status', 'restore'}:
            return _list(store, binding, root, request.get('query'))
        if action == 'backup':
            store.backup(context._resolve(root, request['copy_name']))
            return {'revision': store.revision}
        if action == 'check':
            rows = [row[0] for row in store.db.execute('PRAGMA quick_check')]
            return {'revision': store.revision, 'ok': rows == ['ok'], 'issues': rows}
        if action == 'sources':
            return _candidates(root, binding, request.get('source_project') or project.name, request['page_id'])
        if action == 'roles':
            return _assign_roles(project, binding, request)
        if action == 'propose':
            return _propose(store, root, binding, request)
        if action in {'edit', 'approved', 'rejected', 'revoked'}:
            return _alter(store, root, binding, request)
    raise ValueError('Thao tác Series Memory không hợp lệ')
