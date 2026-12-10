"""Read the frozen evaluation split. Extra exclusion lists can only extend it."""
from pathlib import Path
import hashlib
import json

DEFAULT_EVAL_PAGES_PATH = Path(__file__).resolve().parents[1] / 'tools/eval_pages.json'
SPLIT_SHA256 = 'b064fc44d8f80d23ad98a0fbd553fdeb7eef88105dead95e8304dcd82f8fdfbf'


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate held-out volume')
        result[key] = value
    return result


def validate_pages(mapping, *, from_json=False):
    if not isinstance(mapping, dict):
        raise ValueError('Invalid held-out schema: expected an object of volume/page lists')
    result = {}
    for volume, pages in mapping.items():
        if not isinstance(volume, str) or not volume.isascii() or not volume.isdecimal() or volume != str(int(volume)):
            raise ValueError('Invalid held-out volume')
        if not isinstance(pages, list if from_json else (list, set)):
            raise ValueError('Invalid held-out page list')
        if any(not isinstance(p, str) or not p.strip() or p.strip() != p or
               p in ('.','..') or '/' in p or '\\' in p for p in pages):
            raise ValueError('Invalid held-out page')
        result[volume] = set(pages)
    return result


def load_held_out_pages(path=None):
    path = Path(path) if path is not None else DEFAULT_EVAL_PAGES_PATH
    raw = path.read_bytes()  # Missing/unreadable policy is an error.
    mapping = json.loads(raw.decode('utf-8-sig'), object_pairs_hook=_unique_keys)
    pages = validate_pages(mapping, from_json=True)
    if path.resolve() == DEFAULT_EVAL_PAGES_PATH.resolve():
        if hashlib.sha256(raw.replace(b'\r\n', b'\n')).hexdigest() != SPLIT_SHA256:
            raise ValueError('Frozen held-out manifest checksum mismatch')
    return pages


def protected_pages(extra=None, path=None):
    result = load_held_out_pages()
    if path is not None and Path(path).resolve() != DEFAULT_EVAL_PAGES_PATH.resolve():
        additional = load_held_out_pages(path)
        for volume, pages in additional.items():
            result.setdefault(volume, set()).update(pages)
    if extra is not None:
        for volume, pages in validate_pages(extra).items():
            result.setdefault(volume, set()).update(pages)
    return result


def page_key(page):
    stem = Path(str(page)).stem
    return stem.zfill(3) if stem.isascii() and stem.isdecimal() else stem


def is_held_out(mapping, volume, page):
    key = page_key(page)
    volume = str(volume).strip()
    if volume.isascii() and volume.isdecimal():
        volume = str(int(volume))
    return any(page_key(p) == key for p in mapping.get(volume, ()))
