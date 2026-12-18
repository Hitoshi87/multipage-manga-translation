"""Recover printed text on Japanese pages where the dialogue detector found nothing."""

from difflib import SequenceMatcher
import re
import unicodedata

import cv2
import numpy as np


_JAPANESE = re.compile(r'[ぁ-ヺー々一-龯]')


def _letters(value):
    return ''.join(c for c in unicodedata.normalize('NFKC', value) if c.isalnum())


def _japanese(value):
    return ''.join(_JAPANESE.findall(value))


def _agrees(value, words):
    primary = _japanese(value)
    secondary = _japanese(''.join(w['text'] for w in words if w['confidence'] >= 55))
    blocks = SequenceMatcher(None, primary, secondary, autojunk=False).get_matching_blocks()
    return max(block.size for block in blocks) >= 3 and sum(block.size for block in blocks) >= len(primary) * .55


def _groups(rgb, mask):
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    inverted = float(np.median(gray)) < 128.0
    dark = (gray > 75) if inverted else (gray < 180)
    ink = (mask > 0) & dark
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (25, 25))
    _, labels, stats, _ = cv2.connectedComponentsWithStats(cv2.dilate(mask, kernel))
    for label, (a, b, w, h, _) in enumerate(stats[1:], 1):
        if max(w, h) < 58 or w * h > gray.size * .20:
            continue
        support = ink[b:b+h, a:a+w] & (labels[b:b+h, a:a+w] == label)
        pixels = np.count_nonzero(support)
        if pixels < 180:
            continue
        yy, xx = np.nonzero(support)
        x, right = max(0, a + int(xx.min()) - 8), min(gray.shape[1], a + int(xx.max()) + 9)
        y, bottom = max(0, b + int(yy.min()) - 8), min(gray.shape[0], b + int(yy.max()) + 9)
        window = dark[y:bottom, x:right]
        ratio = pixels / max(1, np.count_nonzero(window))
        width, height = right - x, bottom - y
        if ratio >= .45 and max(width, height) >= 65:
            yield [int(x), int(y), int(width), int(height)], ratio, pixels


def recover(rgb, languages, cancel=None):
    """Return review-only regions supported by text pixels and local readings."""
    from .baberu_ocr import read
    from .comic_text_ai import uncovered_regions
    from .engine import Cancelled, check_cancel, ocr_words
    from .model_preview import ctd_mask

    check_cancel(cancel)
    try:
        mask = ctd_mask(rgb)
    except (ImportError, OSError, RuntimeError):
        return []
    proposals = sorted(_groups(rgb, mask), key=lambda item: -item[2])[:12]
    output = []
    for box, support, _ in proposals:
        check_cancel(cancel)
        x, y, w, h = box
        crop = rgb[y:y+h, x:x+w]
        try:
            value = read(crop, cancel=cancel).strip()
        except Cancelled:
            raise
        except (ImportError, OSError, RuntimeError):
            return output
        letters = _letters(value)
        if len(_japanese(letters)) < 3:
            continue
        vertical = h >= 1.45*w and 'jpn_vert' in languages
        language = 'jpn_vert' if vertical or 'jpn' not in languages else 'jpn'
        try:
            words = ocr_words(crop, language, 5 if language == 'jpn_vert' else 6, 4)
        except RuntimeError:
            words = []
        confirmed = _agrees(letters, words)
        # Bold display type can defeat word OCR. A consistently read title
        # with broad mask support is still useful as a review-only proposal.
        if not confirmed and support >= .65 and len(letters) >= 5 and max(w, h) >= 160:
            check_cancel(cancel)
            enlarged = rgb[max(0, y-5):y+h+5, max(0, x-5):x+w+5]
            try:
                confirmed = _letters(read(enlarged, cancel=cancel)) == letters
            except Cancelled:
                raise
            except (ImportError, OSError, RuntimeError):
                return output
        if not confirmed:
            continue
        region = uncovered_regions([{'box':box, 'confidence':0, 'kind':'free_text'}], output)
        if region:
            region[0].update(source=value, ocr_status='printed_text',
                             ocr_evidence={'source':'baberu_printed_consensus'},
                             warnings=['Chữ ngoài bóng được phát hiện lại; kiểm tra nguồn và clean tay'])
            output.extend(region)
    return output
