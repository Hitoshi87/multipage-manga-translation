"""Optional on-device MAGI character links. No provider calls or role writes."""
from pathlib import Path
from ..runtime.resources import sha256_file


def detect(page, net):
    """Get aligned boxes, dialogue scores, links and character descriptors in one pass."""
    import torch
    import numpy as np
    from PIL import Image
    from transformers.image_transforms import center_to_corners_format
    image = checked_image(page)
    with Image.open(image) as im:
        w, h = im.size
        im.thumbnail((1600, 1600))
        rgb = np.array(im.convert('RGB'))
    rh, rw = rgb.shape[:2]
    with torch.inference_mode():
        inputs = net.move_to_device(net.processor.preprocess_inputs_for_detection([rgb]))
        output = net._get_detection_transformer_output(**inputs)
        scores, boxes = net._get_predicted_bboxes_and_classes(output)
        scores, labels = scores.max(-1)
        scores = scores.sigmoid()
        boxes = center_to_corners_format(boxes)
        px = boxes * boxes.new_tensor([rw, rh, rw, rh])
        chars = net.processor._get_indices_of_characters_to_keep(scores, labels, px, .35)[0]
        texts = net.processor._get_indices_of_texts_to_keep(scores, labels, px, .25)[0]
        panels = net.processor._get_indices_of_panels_to_keep(scores, labels, px, .2)[0]
        tokens = net._get_predicted_obj_tokens(output)[0]
        confidence = net.is_this_text_a_dialogue(tokens[texts]).sigmoid().flatten()
        links = net._get_text_character_affinity_matrices(
            [tokens[chars]], [tokens[texts]], net._get_predicted_t2c_tokens(output), apply_sigmoid=True)[0]
        features = []
        if len(chars):
            crops = net.predict_crop_embeddings([rgb], [px[0][chars]], batch_size=8)[0]
            features = torch.nn.functional.normalize(crops).tolist()
        original = (boxes[0].clamp(0, 1) * boxes.new_tensor([w, h, w, h])).round().int()
        return dict(characters=original[chars].tolist(), texts=original[texts].tolist(),
                    panels=original[panels].tolist(), confidence=confidence.tolist(),
                    links=links.tolist(), features=features)


def checked_image(page):
    image = Path(page['manifest']).parent / 'original.png'
    if not image.is_file() or not page.get('image_digest') or sha256_file(image) != page['image_digest']:
        raise ValueError('Ảnh nguồn đã thay đổi, cần index lại.')
    return image


def _center(box):
    return ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)


def _area(box):
    return max(0, box[2]-box[0]) * max(0, box[3]-box[1])


def _iou(a, b):
    common = _area([max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])])
    return common / max(1, _area(a) + _area(b) - common)


def _panel(box, panels):
    x, y = _center(box)
    candidates = [i for i, p in enumerate(panels) if p[0] <= x <= p[2] and p[1] <= y <= p[3]]
    return min(candidates, key=lambda i: _area(panels[i]), default=None)


def _tail(outline, box, people):
    """A narrow, protruding contour tip can corroborate a link, never name a person."""
    from math import hypot
    if len(outline) < 7:
        return None
    cx, cy = _center(box)
    scale = max(box[2]-box[0], box[3]-box[1])
    votes = set()
    for i, (x, y) in enumerate(outline):
        ax, ay = outline[i-2]
        bx, by = outline[(i+2) % len(outline)]
        u, v = hypot(ax-x, ay-y), hypot(bx-x, by-y)
        if min(u, v) < .045 * scale or min(u, v) == 0:
            continue
        if ((ax-x)*(bx-x)+(ay-y)*(by-y))/(u*v) < .5:
            continue
        dx, dy = x-cx, y-cy
        if hypot(dx, dy) < max(hypot(ax-cx, ay-cy), hypot(bx-cx, by-cy)) + .035*scale:
            continue
        for j, person in people.items():
            px, py = _center(person)
            if (px-x)*dx+(py-y)*dy > .92*hypot(dx, dy)*hypot(px-x, py-y):
                votes.add(j)
    return next(iter(votes)) if len(votes) == 1 else None


def identify(features, references):
    """Compare only to named examples. Require separation from competing identities."""
    import numpy as np
    known = {}
    if not features or not references:
        return known
    scores = np.asarray(features) @ np.asarray([r[1] for r in references]).T
    for index, row in enumerate(scores):
        best = {}
        for (name, _), score in zip(references, row):
            best[name] = max(best.get(name, -1), float(score))
        ranked = sorted(best.items(), key=lambda t: -t[1])
        name, high = ranked[0]
        if (high >= .90 and (len(ranked) == 1 or high - ranked[1][1] >= .025)
                or high >= .83 and len(ranked) > 1 and high - ranked[1][1] >= .06
                and sum(x == name for x, _ in references) >= 2):
            known[index] = name
    return known


def infer(segments, info, references, aliases, outlines):
    """Resolve roles for editor preview. Never propagate a suggestion as a confirmed fact."""
    import re
    from .scene_context import character_candidates, direct_address
    panels = info['panels']
    people = info['characters']
    known = identify(info['features'], references)
    # A close-up may omit the other participant. Only carry a two-person
    # scene when there are no competing named characters on the page.
    cast = set(known.values())
    duo = set()
    if len(cast) == 2:
        for idx in range(len(panels)):
            group = [i for i, b in enumerate(people) if _panel(b, panels) == idx]
            if len(group) == 2 and {known.get(i) for i in group} == cast:
                duo = cast
                break
    results = []
    previous = None
    for row in segments:
        x, y, w, h = row['box']
        box = [x, y, x+w, y+h]
        panel = _panel(box, panels)
        candidates = {}
        for i, person in enumerate(people):
            if panel is not None and _panel(person, panels) == panel and all(
                    _iou(person, other) < .75 for other in candidates.values()):
                candidates[i] = person
        jp = row['jp']
        hints = character_candidates(jp, aliases)
        reasons = []
        speaker = listener = None
        linked = None
        if (row.get('kind') in ('narration', 'caption', 'sfx', 'monologue')
                or re.fullmatch(r'[\s.．…。、っッ！？!?・〜ー]+', jp)
                or jp.lstrip().startswith(('「', '『', '“'))):
            reasons.append('Lời dẫn, độc thoại, lời trích hoặc im lặng')
            previous = None
        else:
            speaker = (hints['speaker'] or {}).get('id')
            listener = (hints['addressee'] or {}).get('id') or direct_address(jp, aliases)
            if speaker:
                reasons.append('Nhãn người nói')
            if listener:
                reasons.append('Gọi tên trực tiếp')
            tail = _tail(outlines.get(row['region_id'], []), box, candidates)
            links = set()
            for rect, affinities in zip(info['texts'], info['links']):
                if not affinities or _iou(box, rect) < .12:
                    continue
                best = max(range(len(affinities)), key=affinities.__getitem__)
                if affinities[best] < .72:
                    continue
                for i, person in candidates.items():
                    if best == i or _iou(person, people[best]) > .75:
                        links.add(i)
            if len(links) == 1 and (tail is None or tail in links):
                linked = next(iter(links))
                reasons.append('MAGI cùng khung · hình ' + str(linked+1))
                if tail is not None:
                    reasons.append('Đuôi bóng cùng hướng')
            elif not links and tail is not None:
                linked = tail
                reasons.append('Đuôi bóng hướng về hình ' + str(tail+1))
            elif links:
                reasons.append('Liên kết hình mâu thuẫn')
            else:
                reasons.append('Thiếu liên kết trong khung')
            visual = known.get(linked)
            if visual and speaker and speaker != visual:
                reasons.append('Nhãn khác hình')
                speaker = None
            elif not speaker and visual and visual != listener:
                speaker = visual
                reasons.append('Khớp mẫu đã gán')
            elif linked is not None and not visual:
                reasons.append('Chưa khớp mẫu')
            if len(candidates) == 2 and linked is not None and speaker and not listener:
                other = next(i for i in candidates if i != linked)
                if known.get(other) and known[other] != speaker:
                    listener = known[other]
                    reasons.append('Người còn lại trong khung đôi')
            aside = '『' in jp or '「' in jp
            if speaker in duo and not listener and len(candidates) == 1 and not aside:
                listener = next(iter(duo - {speaker}))
                reasons.append('Cận cảnh trong trang có cặp đối thoại')
            if len(candidates) > 2:
                reasons.append('Khung nhiều người')
            if (previous and speaker and not listener and len(candidates) == 1 and not aside
                    and row.get('order') == previous[2] + 1 and previous[3] <= 2):
                if previous[0] != speaker and previous[1] in (None, speaker):
                    listener = previous[0]
                    reasons.append('Đổi lượt giữa hai cận cảnh liền nhau')
                elif previous[0] == speaker and previous[1]:
                    listener = previous[1]
                    reasons.append('Cùng người nói tiếp lời')
            if speaker and speaker == listener:
                speaker = listener = None
                reasons.append('Trùng hai vai')
            previous = (speaker, listener, row.get('order', -2), len(candidates)) if speaker and not aside else None
        for key, name in (('speaker', speaker), ('addressee', listener)):
            hints[key] = {'id': name, 'status': 'candidate'} if name else None
        results.append(dict(hints=hints, reasons=reasons, character=linked+1 if linked is not None else None))
    return results


def cache_file(root, page):
    from .series_context import _resolve
    from .service import digest
    return _resolve(root, '.mmt-visual/' + digest(['magi-v1', page['image_digest']]) + '.json')


def _eligible(state, binding):
    from ..held_out import protected_pages, is_held_out
    protected = protected_pages()
    for page in sorted(state['pages'], key=lambda p: p['ordinal']):
        entry = binding['pages'].get(page['page_id'])
        if (entry and entry['ordinal'] == page['ordinal']
                and not is_held_out(protected, entry['position'][0], entry['source_page'])
                and not is_held_out(protected, entry['position'][0], page['page_id'])):
            yield page


def _samples(page, binding):
    entry = binding['pages'][page['page_id']]
    return [item for item in page.get('visual_references', [])
            if item['scope'] == [binding[k] for k in ('series', 'edition', 'order_revision')]
            and item['position'] == entry['position'] and item['image_digest'] == page['image_digest']]


def revision_for(state, binding, page):
    from .service import digest
    history = []
    for p in _eligible(state, binding):
        if p['ordinal'] > page['ordinal']:
            break
        samples = _samples(p, binding)
        if samples or p is page:
            checked_image(p)
            history.append([p['page_id'], samples])
    return digest([page['image_digest'], binding['pages'][page['page_id']], history,
                   [binding[k] for k in ('series', 'edition', 'order_revision')],
                   [(s['id'], s['box'], s['source_revision'], s['source_status']) for s in page['segments']]])


def _features(root, page, models):
    from ..io import read_json, write_json
    path = cache_file(root, page)
    if path.is_file():
        data = read_json(path)
        if data['image_digest'] == page['image_digest']:
            return data
    if not models:
        try:
            from ..magi_layout import _load_roles_model
            models.append(_load_roles_model())
        except (ImportError, OSError, RuntimeError) as exc:
            raise ValueError('Cần MAGI đầy đủ tại máy. Có thể dùng pre-scan OCR riêng.') from exc
    data = dict(detect(page, models[0]), image_digest=page['image_digest'])
    write_json(path, data)
    return data


def _reference_vectors(pages, target, binding, root, models):
    for page in pages:
        if page['ordinal'] > target['ordinal']:
            break
        samples = _samples(page, binding)
        if not samples:
            continue
        data = _features(root, page, models)
        for sample in samples:
            index = sample['number'] - 1
            if 0 <= index < len(data['characters']) and sample['box'] == data['characters'][index]:
                yield sample['identity'], data['features'][index]


def workbench(store, project, binding, request, *, allow_unverified=False, storage_root=None):
    from pathlib import Path
    from ..io import read_json
    from . import service, series_context, vision
    from .series_memory import Scope, Position
    from .evidence import eligible_source_status, is_sentinel, revision
    state = service.load(project)
    root = project.parent
    evidence_root = Path(storage_root).resolve() if storage_root is not None else root
    pages = list(_eligible(state, binding))
    page = next((p for p in pages if p['page_id'] == request['page_id']), None)
    if page is None:
        raise ValueError('Trang chưa đăng ký, đổi thứ tự hoặc thuộc bộ được bảo vệ.')
    version = revision_for(state, binding, page)
    models = []
    info = _features(root, page, models)
    pos = binding['pages'][page['page_id']]
    scope = Scope(binding['series'], binding['edition'], binding['order_revision'])
    samples = _samples(page, binding)
    if request['action'] == 'visual_reference':
        number = request['number']
        actor = request['editor'].strip()
        name = request['identity'].strip()
        if (not actor or len(name) > 120 or name.casefold() == 'unknown'
                or type(number) is not int or not 1 <= number <= len(info['characters'])):
            raise ValueError('Kiểm tra số hình, người duyệt và ID nhân vật.')
        if request['visual_revision'] != version:
            raise ValueError('Hình hoặc mẫu đã đổi, cần quét lại.')
        refs = [s for s in page.get('visual_references', []) if s not in samples or s['number'] != number]
        if name:
            refs.append(dict(scope=[scope.series, scope.edition, scope.order_revision], position=pos['position'],
                             number=number, box=info['characters'][number-1], identity=name, editor=actor,
                             image_digest=page['image_digest']))
        page['visual_references'] = refs
        service.save(project, state)
        return {'status': 'saved'}

    # Optional warm-up amortizes a full checkpoint load across a bounded batch.
    if request.get('warm') is True:
        start = pages.index(page)
        for other in pages[start+1:start+12]:
            _features(root, other, models)
    refs = list(_reference_vectors(pages, page, binding, root, models))
    source = checked_image(page)
    manifest = read_json(page['manifest'])
    outlines = {r['id']: r.get('outline') or [] for r in manifest['regions']}
    preview = series_context._resolve(root, '.mmt-visual/' + version + '.png')
    if not preview.exists():
        vision.role_preview(preview, source, info['characters'], page['segments'])
    revisions = series_context._evidence_revisions(evidence_root, binding, service.load,
                                                   verified_only=not allow_unverified,
                                                   allow_unverified=allow_unverified)
    from ..held_out import protected_pages
    with store.transaction():
        memory_revision = store.revision
        aliases = store.character_names(scope, Position(*pos['position']), revisions,
                                        protected_pages(series=scope.series))
    rows = [s for s in page['segments'] if not is_sentinel(s.get('jp')) and s['source_status'] != 'excluded']
    output = []
    for row, proposal in zip(rows, infer(rows, info, refs, aliases, outlines), strict=True):
        verified = (eligible_source_status(row['source_status'], allow_unverified=allow_unverified)
                    and revision(row['jp']) == row['source_revision'] == pos['revisions'].get(row['id']))
        roles = {k: series_context._confirmed(row, k, scope=scope, allow_unverified=allow_unverified)
                 for k in ('speaker', 'addressee')}
        output.append(dict(proposal, **roles, page_id=page['page_id'], region_id=row['region_id'],
                           segment_id=row['id'], source_revision=row['source_revision'], text=row['jp'],
                           verified=verified, source_status=row['source_status'],
                           source_unverified=row['source_status'] != 'verified', visual_revision=version))
    return dict(rows=output, preview=str(preview), revision=memory_revision, visual_revision=version,
                references=len(refs), people=len(info['characters']),
                labels={str(s['number']): s['identity'] for s in samples})
