"""Normalize OCR without inventing speaker attribution or OCR confidence."""
import hashlib
import re
import unicodedata
import uuid

SENTINELS = frozenset(('[OCR chưa đọc được]', '[AI tìm thấy chữ — cần kiểm tra]', 'Vùng thủ công'))


def revision(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def is_sentinel(text):
    return not isinstance(text, str) or not text.strip() or text.strip() in SENTINELS


def eligible_source_status(status, *, allow_unverified=False, allow_user_corrected=False):
    """Return True if status may supply context/roles/memory evidence.

    Never admits 'excluded', 'blocked_source', or unknown/empty statuses.
    """
    if status == 'verified':
        return True
    if allow_unverified:
        return status in ('user_corrected', 'unreviewed')
    if allow_user_corrected:
        return status == 'user_corrected'
    return False


def classify_ocr_diff(primary_text, alternative_text):
    """Distinguish formatting/punctuation differences from substantive OCR disagreement.

    Never mutates either input; raw texts remain intact for audit.
    """
    a = primary_text if isinstance(primary_text, str) else ''
    b = alternative_text if isinstance(alternative_text, str) else ''
    if a == b:
        return 'exact'
    norm_a = re.sub(r'[\s\u3000]+', '', unicodedata.normalize('NFKC', a))
    norm_b = re.sub(r'[\s\u3000]+', '', unicodedata.normalize('NFKC', b))
    if norm_a == norm_b:
        return 'formatting_only'
    alnum_a = ''.join(c for c in norm_a if c.isalnum())
    alnum_b = ''.join(c for c in norm_b if c.isalnum())
    if alnum_a == alnum_b:
        return 'punctuation_only'
    return 'substantive'


def visual_ocr_status(segment, *, page=None, manifest_box=None, require_crop_geometry=False):
    """Verify source_revision, image_digest, crop geometry and provenance for visual_ocr."""
    visual = segment.get('visual_ocr') if isinstance(segment, dict) else None
    if not isinstance(visual, dict):
        return {'present': False, 'valid': False, 'reasons': [], 'diff_kind': None}
    reasons = []
    if visual.get('status') != 'proposed':
        reasons.append('invalid_visual_status')
    if not isinstance(visual.get('origin'), str) or not visual.get('origin').strip():
        reasons.append('missing_visual_provenance')
    if visual.get('based_on_revision') != segment.get('source_revision'):
        reasons.append('stale_source_revision')
    if page is not None:
        page_digest = page.get('image_digest')
        if not page_digest or visual.get('image_digest') != page_digest:
            reasons.append('stale_image_digest')
    elif not visual.get('image_digest'):
        reasons.append('missing_image_digest')

    seg_box = segment.get('box')
    vis_box = visual.get('box')
    if vis_box is not None:
        if (not isinstance(vis_box, list) or len(vis_box) != 4
                or (isinstance(seg_box, list) and list(vis_box) != list(seg_box))):
            reasons.append('stale_crop_geometry')
    elif require_crop_geometry:
        reasons.append('missing_crop_geometry')

    if manifest_box is not None and isinstance(seg_box, list) and list(manifest_box) != list(seg_box):
        reasons.append('manifest_crop_mismatch')

    diff_kind = None
    main_text = visual.get('main_text')
    if isinstance(main_text, str) and isinstance(segment.get('jp'), str):
        diff_kind = classify_ocr_diff(segment['jp'], main_text)
    return {'present': True, 'valid': not reasons, 'reasons': reasons, 'diff_kind': diff_kind}


def valid_visual_ocr(segment, *, page=None, manifest_box=None, require_crop_geometry=False):
    check = visual_ocr_status(
        segment,
        page=page,
        manifest_box=manifest_box,
        require_crop_geometry=require_crop_geometry,
    )
    if check['present'] and check['valid']:
        return segment['visual_ocr']
    return None


def normalize(manifest, page_id):
    result = []
    for order, region in enumerate(manifest['regions']):
        text = region.get('source', '')
        if not isinstance(text, str):
            raise ValueError('Invalid OCR source')
        blocked = not text.strip() or text.strip() in SENTINELS
        box = region.get('box')
        owners = []
        if isinstance(box, list) and len(box) == 4:
            cx, cy = box[0] + box[2]/2, box[1] + box[3]/2
            for idx, panel in enumerate(manifest.get('panels') or []):
                if len(panel)==4 and panel[0]-3 <= cx <= panel[0]+panel[2]+3 and panel[1]-3 <= cy <= panel[1]+panel[3]+3:
                    owners.append((panel[2]*panel[3],idx))
        panel_index = min(owners)[1] if owners else None
        printed = region.get('ocr_status') == 'printed_text'
        ocr_source = (region.get('ocr_evidence') or {}).get('source')
        origin = 'unknown'
        if region.get('ocr_status') == 'punctuation_geometry':
            origin = 'geometry'
        elif printed:
            origin = ocr_source or 'unknown'
        elif region.get('ocr_method') or ocr_source == 'tesseract':
            origin = 'tesseract'
        result.append({'id': 'seg_' + uuid.uuid4().hex,
                       'page_id': page_id, 'region_id': region['id'], 'order': order,
                       'panel_id': str(page_id) + ':panel_' + str(panel_index+1) if panel_index is not None else None,
                       'panel_status': 'predicted' if panel_index is not None else 'unknown',
                       'raw_ocr': text, 'jp': None if blocked else text, 'source_revision': revision(text),
                       'source_status': 'blocked_source' if blocked else 'unreviewed',
                       'ocr_evidence': {'origin': origin,
                           'method': region.get('ocr_method'),
                           'confidence': None if printed or origin == 'geometry' else ((region.get('ocr_evidence') or {}).get('mean_word_confidence') if region.get('ocr_status') == 'unconfirmed' else region.get('confidence')),
                           'confidence_scale': None if printed else 'tesseract_word_mean_0_100',
                           'warnings': list(region.get('warnings') or [])},
                       'speaker': {'status': 'unknown', 'candidate': None},
                       'addressee': {'status': 'unknown', 'candidate': None}})
    return result
