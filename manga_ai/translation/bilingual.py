"""Immutable aligned Japanese/draft/edited snapshots, written locally per paid group."""
import html
from pathlib import Path
from ..io import write_json, read_json


def draft_file(project, run, group):
    return Path(project).with_suffix('.bilingual') / run['id'] / (group['id'] + '.draft.json')


def cached_draft(project, run, group, signature):
    path = draft_file(project, run, group)
    if path.exists():
        saved = read_json(path)
        if saved.get('signature') == signature:
            return saved
    return None


def save_draft(project, run, group, signature, raw, metadata):
    write_json(draft_file(project, run, group), {'schema': 1, 'signature': signature,
               'targets': group['targets'], 'raw_response': raw, 'metadata': metadata,
               'status': 'draft_not_approved'})


def archive(project, run, group, sources, pages=()):
    folder = Path(project).with_suffix('.bilingual') / run['id']
    target = folder / (group['id'] + '.json')
    if target.exists():
        render_snapshot(target)
        return str(target)
    rows = []
    attempts = group.get('attempts') or [{}]
    role_map = (attempts[-1].get('draft_context') or {}).get('roles', {})
    images = {p['page_id']: str(Path(p['manifest']).parent / 'original.png') for p in pages}
    for source, result in zip(group['targets'], group['results']):
        current = sources[source['id']]
        rows.append({'id': source['id'], 'page_id': current['page_id'], 'region_id': current['region_id'],
                     'manifest_box': current.get('box'), 'jp_ocr_original': current.get('raw_ocr'),
                     'original_image': images.get(current['page_id']),
                     'jp_used': source['jp'], 'source_revision': source['source_revision'],
                     'source_status': current.get('source_status'),
                     'vi_draft': result['draft_translation'], 'vi_edited': result['semantic_translation'],
                     'flags': result['flags'], 'qa_warnings': result.get('qa_warnings', []),
                     **{field: ({'status': 'confirmed', 'id': role_map[source['id']][field]}
                                if role_map.get(source['id'], {}).get(field) else {'status': 'unknown'})
                        for field in ('speaker', 'addressee')}})
    write_json(target, {'schema': 1, 'run_id': run['id'], 'group_id': group['id'],
                        'profile_revision': run['profile_revision'], 'rows': rows})
    render_snapshot(target)
    return str(target)


def render_snapshot(target):
    target = Path(target)
    if target.with_suffix('.html').exists():
        return
    rows = read_json(target)['rows']
    def escape(value): return html.escape(str(value or '')).replace('\n', '<br>')
    table = ''.join('<tr>' + ''.join('<td>' + escape(r[k]) + '</td>' for k in
                    ('page_id', 'region_id', 'jp_used', 'vi_draft', 'vi_edited', 'flags')) + '</tr>' for r in rows)
    target.with_suffix('.html').write_text('<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'"><title>Đối chiếu Nhật–Việt</title>'
        '<style>body{font:16px system-ui}table{border-collapse:collapse;width:100%}td,th{border:1px solid #bbb;padding:10px;vertical-align:top}</style>'
        '<p>Bản lưu khi dịch: OCR và người nói chưa được mặc định xác nhận. Sửa tay về sau nằm trong project.</p>'
        '<table><tr><th>Trang</th><th>Bóng</th><th>Nhật</th><th>Việt nháp</th><th>Việt biên tập</th><th>Cần xem lại</th></tr>'
        + table + '</table>', encoding='utf8')


def overview(project, run_id=None):
    from . import service
    state = service.load(project)
    run = next((r for r in state['runs'] if r['id'] == run_id), None) if run_id else (state['runs'][-1] if state['runs'] else None)
    if not run:
        raise ValueError('Project chưa có lượt dịch')
    folder = Path(project).with_suffix('.bilingual') / run['id']
    links = []
    count = 0
    for i, group in enumerate(run['groups']):
        target = folder / (group['id'] + '.json')
        if not target.exists():
            continue
        render_snapshot(target)
        rows = read_json(target)['rows'];count += len(rows)
        pages = ', '.join(dict.fromkeys(str(r['page_id']) for r in rows))
        links.append('<li><a href="' + html.escape(target.with_suffix('.html').name, quote=True) + '">Nhóm '
                     + str(i + 1) + '</a> — ' + html.escape(pages) + ' (' + str(len(rows)) + ' câu)</li>')
    if not links:
        raise ValueError('Lượt này chưa có bản Nhật–Việt đã lưu; bản lưu tự tạo khi nhóm dịch mới hoàn thành')
    index = folder / 'index.html'
    index.write_text('<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'"><title>Bản lưu Nhật–Việt</title><style>body{font:18px system-ui;max-width:1000px;margin:32px auto}li{margin:12px}</style>'
                     '<h1>Bản lưu Nhật–Việt</h1><p>' + str(len(links)) + ' nhóm, ' + str(count)
                     + ' câu. Mỗi nhóm có Nhật OCR, Việt nháp và Việt sau kiểm tra. Đây là bản lưu lúc dịch, chưa tự nhận sửa tay trong Photoshop.</p><ul>'
                     + ''.join(links) + '</ul>', encoding='utf8')
    return {'path': str(index), 'groups': len(links), 'segments': count}
