"""Review two explicitly paired project pages without adopting a translation."""
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from ..feedback_importer import _infer_volume
from ..held_out import is_held_out, protected_pages
from ..io import read_json, validate_manifest
from ..reference_alignment import ReferenceItem, propose_alignment
from ..runtime.resources import sha256_file
from . import service


def _project(path):
    selected = Path(path)
    path = selected.resolve(strict=True)
    if any(item.name.casefold() == 'key.json' for item in (selected, path)):
        raise ValueError('Hãy chọn Project JSON, không dùng file key.json')
    state = service.load(path)
    volume = str(_infer_volume(path, state))
    if not volume.isascii() or not volume.isdecimal():
        raise ValueError('Không xác định được volume từ project; không thể kiểm tra held-out')
    inferred = _infer_volume(path, {'pages': state['pages']})
    if inferred and int(inferred) != int(volume):
        raise ValueError('Volume metadata không khớp đường dẫn project hoặc manifest')
    return path, state, int(volume)


def _page(project, identifier, exclusions):
    _, state, volume = project
    if not isinstance(identifier, str) or not identifier.strip() or is_held_out(exclusions, volume, identifier):
        raise ValueError('Trang không hợp lệ hoặc thuộc held-out')
    pages = [page for page in state['pages'] if page['page_id'] == identifier]
    if len(pages) != 1:
        raise ValueError('Không tìm thấy đúng một trang trong project')
    page = pages[0]
    if page.get('held_out'):
        raise ValueError('Trang thuộc held-out')
    manifest_path = Path(page['manifest'])
    image = manifest_path.parent / 'original.png'
    if not image.is_file() or sha256_file(image) != page.get('image_digest'):
        raise ValueError('Ảnh nguồn đã đổi; hãy index lại trang')
    manifest = validate_manifest(read_json(manifest_path))
    regions = {row['id']: row['box'] for row in manifest['regions']}
    segments = page['segments']
    indexed = {row['region_id']: row['box'] for row in segments}
    if (len(manifest['regions']) != len(regions) or len(segments) != len(indexed) or indexed != regions
            or len({row['id'] for row in segments}) != len(segments)):
        raise ValueError('ID hoặc geometry đã đổi; hãy index lại trang')
    rows = [row for row in segments if row.get('source_status') != 'excluded'
            and isinstance(row.get('jp'), str) and row['jp'].strip()]
    if any(service.revision(row['jp']) != row.get('source_revision') for row in rows):
        raise ValueError('OCR và source revision không khớp')
    return page, rows, image, service.digest(manifest)


def propose(request):
    if request.get('authorized') is not True:
        raise ValueError('Cần xác nhận quyền sử dụng bản tham chiếu và cặp trang')
    scope = [request.get(key) for key in ('series', 'target_edition', 'reference_edition')]
    if not all(isinstance(value, str) and value.strip() for value in scope):
        raise ValueError('Cần tên series và hai edition')
    series, target_edition, reference_edition = (value.strip() for value in scope)
    if target_edition == reference_edition:
        raise ValueError('Mỗi bên cần tên edition riêng')
    exclusions = protected_pages()
    target = _project(request['project'])
    reference = _project(request['reference'])
    if target[0] == reference[0]:
        raise ValueError('Hãy chọn hai project riêng')
    target_page, left, target_image, target_manifest = _page(target, request['target_page'], exclusions)
    reference_page, right, reference_image, reference_manifest = _page(reference, request['reference_page'], exclusions)
    _, state, _ = reference
    if not state['runs']:
        raise ValueError('Project tham chiếu chưa có lượt dịch')
    run = state['runs'][-1]
    current = {row['id']: row for page in state['pages'] for row in page['segments']}
    if state['profiles'][-1]['revision'] != run['profile_revision']:
        raise ValueError('Profile bản tham chiếu đã đổi')
    # Semantic text already signed off by an editor. Lettering and auto-accept are separate.
    ref_ids = {row['id'] for row in right}
    approved = {}
    for group in run['groups']:
        if group['status'] != 'completed' or not all(
                service.same_source(row, current.get(row['id']), allow_model_exclusion=True)
                for row in group['context']):
            continue
        for result in group['results']:
            rid = result['id']
            if (rid in ref_ids and result['status'] == 'human_approved'
                    and service.same_source(result, current[rid]) and 'no_dialogue' not in result.get('flags', [])
                    and isinstance(result.get('semantic_translation'), str) and result['semantic_translation'].strip()):
                if rid in approved:
                    raise ValueError('Bản tham chiếu có kết quả trùng ID')
                approved[rid] = result['semantic_translation']
    right = [row for row in right if row['id'] in approved]
    if not approved:
        raise ValueError('Trang tham chiếu không có bản dịch đã được editor xác nhận và còn khớp nguồn')
    similarity = None
    if request.get('semantic') is True and left:
        if len(left) + len(right) > 128:
            raise ValueError('E5 nhận tối đa 128 vùng cho một cặp trang; có thể đối chiếu bằng OCR')
        from ..alignment_assist import encode
        vectors = encode([row['jp'] for row in left + right])
        scores = vectors[:len(left)] @ vectors[len(left):].T
        similarity = {(a['id'], b['id']): float(scores[i, j].clip(-1, 1))
                      for i, a in enumerate(left) for j, b in enumerate(right)}

    def items(project, page, segments, edition):
        return [ReferenceItem(id=row['id'], series=series, edition=edition, level='region',
                              parent_id=page['page_id'], volume=project[2], page=page['page_id'],
                              ordinal=row['order'], revision=row['source_revision'], source_text=row['jp'])
                for row in segments]

    proposal = propose_alignment(items(target, target_page, left, target_edition),
                                 items(reference, reference_page, right, reference_edition),
                                 series=series, target_edition=target_edition, reference_edition=reference_edition,
                                 level='region', parent_pairs={target_page['page_id']: reference_page['page_id']},
                                 similarity=similarity)
    source = {row['id']: row for row in left}
    texts = {row['id']: row['jp'] for row in right}
    for pair in proposal['pairs']:
        pair['target_ocr'] = source[pair['target_id']]['jp']
        pair['target_region'] = source[pair['target_id']]['region_id']
        pair['reference_ocr'] = texts[pair['reference_id']]
        pair['translation'] = approved[pair['reference_id']]
    proposal.update(target_page=target_page['page_id'], reference_page=reference_page['page_id'],
                    reference_run=run['id'], series=series, target_edition=target_edition,
                    reference_edition=reference_edition, matcher='ocr_e5' if similarity is not None else 'ocr')
    proposal['revision'] = service.digest([
        proposal, target_page['image_digest'], reference_page['image_digest'],
        target_manifest, reference_manifest,
        [(row['id'], row['source_revision']) for row in left],
        [(row['id'], row['source_revision']) for row in right],
    ])
    return {**proposal, 'target_image': str(target_image), 'reference_image': str(reference_image)}


def record(request):
    proposal = propose(request)
    if request.get('revision') != proposal['revision']:
        raise ValueError('Đề xuất đã đổi; hãy đối chiếu lại hai project')
    reviewer = request.get('reviewer')
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise ValueError('Cần tên người kiểm tra')
    candidates = {row['target_id']: row for row in proposal['pairs']}
    decisions = request.get('decisions')
    if not isinstance(decisions, list) or not decisions or len(decisions) > len(candidates):
        raise ValueError('Chọn các cặp cần ghi quyết định')
    reviewed = {}
    for decision in decisions:
        candidate = candidates.get(decision.get('target_id'))
        action = decision.get('action')
        if candidate is None or action not in ('accept', 'reject') or candidate['target_id'] in reviewed:
            raise ValueError('Quyết định không hợp lệ hoặc bị trùng')
        text = decision.get('text', candidate['translation'])
        if action == 'accept' and (not isinstance(text, str) or not text.strip() or len(text) > 4000):
            raise ValueError('Nội dung ứng viên không hợp lệ')
        reviewed[candidate['target_id']] = {**candidate, 'action': action,
                                             'text': text.strip() if action == 'accept' else None}
    receipt = {key: proposal[key] for key in ('revision', 'series', 'target_edition', 'reference_edition', 'matcher',
                                              'target_page', 'reference_page', 'reference_run')}
    receipt.update(schema=1, kind='reference_review_record_only', reviewer=reviewer.strip(),
                   decisions=list(reviewed.values()))
    output = Path(request['output'])
    if output.suffix.lower() != '.json' or output.name.casefold() == 'key.json':
        raise ValueError('Biên nhận phải có đuôi .json')
    # Publish a complete file exclusively. A failed retry cannot overwrite an older review.
    with NamedTemporaryFile(mode='w', encoding='utf-8', dir=output.parent, prefix='.reference-') as staged:
        json.dump(receipt, staged, ensure_ascii=False, indent=2, allow_nan=False)
        staged.flush()
        os.fsync(staged.fileno())
        os.link(staged.name, output)
    return {'receipt': str(output), 'decisions': len(reviewed)}
