"""Bounded-memory file and image readers."""
from functools import lru_cache
import hashlib
import os
import stat
import time

_RACY_WINDOW_NS = 2_000_000_000


class _StaleStat(Exception):
    pass


def _digest_stream(stream):
    digest = hashlib.sha256()
    for chunk in iter(lambda: stream.read(4 * 1024 * 1024), b''):
        digest.update(chunk)
    return digest.hexdigest()


@lru_cache(maxsize=512)
def _sha256_cached(resolved, dev, ino, size, mtime_ns, ctime_ns):
    with open(resolved, 'rb') as stream:
        fst = os.fstat(stream.fileno())
        if (fst.st_dev, fst.st_ino, fst.st_size, fst.st_mtime_ns) != (dev, ino, size, mtime_ns):
            raise _StaleStat
        return _digest_stream(stream)


def sha256_file(path, *, uncached=False):
    text = os.fspath(path)
    if not uncached:
        try:
            st = os.stat(text)
            now_ns = time.time_ns()
            if (stat.S_ISREG(st.st_mode)
                    and st.st_size >= 0
                    and now_ns - st.st_mtime_ns >= _RACY_WINDOW_NS
                    and now_ns - st.st_ctime_ns >= _RACY_WINDOW_NS):
                return _sha256_cached(os.path.realpath(text), st.st_dev, st.st_ino,
                                      st.st_size, st.st_mtime_ns, st.st_ctime_ns)
        except (OSError, _StaleStat):
            pass
    with open(text, 'rb') as stream:
        return _digest_stream(stream)


sha256_file.cache_clear = _sha256_cached.cache_clear


def read_rgb(path):
    import numpy as np
    from PIL import Image
    with Image.open(path) as image:return np.array(image.convert('RGB'))


def read_gray(path):
    import numpy as np
    from PIL import Image
    with Image.open(path) as image:return np.array(image.convert('L'))
