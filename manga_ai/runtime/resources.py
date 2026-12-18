"""Bounded-memory file and image readers."""
from functools import lru_cache
import hashlib
import os


@lru_cache(maxsize=512)
def _sha256_cached(resolved, dev, ino, size, mtime_ns, ctime_ns):
    digest = hashlib.sha256()
    with open(resolved, 'rb') as stream:
        for chunk in iter(lambda: stream.read(4 * 1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_file(path, *, uncached=False):
    text = os.fspath(path)
    if not uncached:
        try:
            st = os.stat(text)
            if st.st_size >= 0:
                return _sha256_cached(os.path.realpath(text), st.st_dev, st.st_ino,
                                      st.st_size, st.st_mtime_ns, st.st_ctime_ns)
        except OSError:
            pass
    digest = hashlib.sha256()
    with open(text, 'rb') as stream:
        for chunk in iter(lambda: stream.read(4 * 1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


sha256_file.cache_clear = _sha256_cached.cache_clear


def read_rgb(path):
    import numpy as np
    from PIL import Image
    with Image.open(path) as image:return np.array(image.convert('RGB'))


def read_gray(path):
    import numpy as np
    from PIL import Image
    with Image.open(path) as image:return np.array(image.convert('L'))
