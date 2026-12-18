"""Conservative local reconstruction of RGB pixels inside a supplied text mask."""

import cv2
import numpy as np


def _context(rgb, mask, interior):
    if rgb.dtype != np.uint8 or rgb.ndim != 3 or rgb.shape[2] != 3 or mask.shape != rgb.shape[:2]:
        return None
    if interior is not None and interior.shape != mask.shape:
        return None
    x, y, w, h = cv2.boundingRect((mask != 0).astype(np.uint8))
    if not w or not h:
        return None
    ys = slice(max(0, y - 44), min(mask.shape[0], y + h + 44))
    xs = slice(max(0, x - 44), min(mask.shape[1], x + w + 44))
    hole = mask[ys, xs] != 0
    inside = np.ones_like(hole) if interior is None else interior[ys, xs] != 0
    # Require a continuous margin, including at the crop and balloon boundaries.
    margin = cv2.erode(inside.astype(np.uint8), np.ones((9, 9), np.uint8),
                       borderType=cv2.BORDER_CONSTANT, borderValue=0)
    if np.any(hole & (margin == 0)) or np.count_nonzero(hole) > inside.sum() * .45:
        return None
    distance = cv2.distanceTransform((~hole).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    check = inside & ~hole & (distance <= 4)
    train = inside & (distance > 4) & (distance <= 40)
    if train.sum() < 100 or check.sum() < 24:
        return None
    return rgb[ys, xs], hole, train, check, ys, xs


def _sample(where, limit):
    rows, cols = np.nonzero(where)
    if len(rows) <= limit:
        return rows, cols
    indices = np.random.default_rng(0).choice(len(rows), limit, replace=False)
    return rows[indices], cols[indices]


def _noise_floor(errors):
    # Only the broad central residual can relax a threshold. A few strong
    # residuals (e.g. ink along a margin) cannot increase it.
    return float(np.clip(np.quantile(errors, .80) - 1, 0, 5))


def _acceptable(crop, where, expected, noise):
    residual = crop[where].astype(float) - expected
    error = np.abs(residual).max(axis=1)
    if np.quantile(error, .99) > 7 + 1.4 * noise or error.max() > 16 + 2 * noise:
        return False
    # Compression ringing is usually short or alternates sign. Refuse a
    # continuous signed deviation near the hole even within the peak cap.
    coherent = max(8, 5 + 1.6 * noise)
    signed = residual[np.arange(len(residual)), np.abs(residual).argmax(axis=1)]
    for sign in (-1, 1):
        streaks = np.zeros(where.shape, np.uint8)
        streaks[where] = signed * sign > coherent
        for kernel in (np.ones((1, 9), np.uint8), np.ones((9, 1), np.uint8),
                       np.eye(9, dtype=np.uint8), np.fliplr(np.eye(9, dtype=np.uint8)).copy()):
            if cv2.morphologyEx(streaks, cv2.MORPH_OPEN, kernel, borderType=cv2.BORDER_CONSTANT,
                                borderValue=0).any():
                return False
    return True


def restore_flat(rgb, mask, interior=None):
    """Return a copy filled with a verified uniform RGB tone (e.g. gray/cream/dark), or None."""
    context = _context(rgb, mask, interior)
    if context is None:
        return None
    crop, hole, train, check, ys, xs = context
    samples = crop[train].astype(float)
    if np.max(np.std(samples, axis=0)) > 6.0:
        return None
    color = np.median(samples, axis=0)
    train_fit = np.broadcast_to(color, samples.shape)
    noise = _noise_floor(np.abs(samples - train_fit).max(axis=1))
    if not _acceptable(crop, train, train_fit, noise):
        return None
    check_fit = np.broadcast_to(color, (int(check.sum()), 3))
    if not _acceptable(crop, check, check_fit, noise):
        return None
    result = rgb.copy()
    result[ys, xs][hole] = np.rint(color).clip(0, 255).astype(np.uint8)
    return result


def restore_gradient(rgb, mask, interior=None):
    """Return a copy with an affine RGB gradient restored, or None."""
    context = _context(rgb, mask, interior)
    if context is None:
        return None
    crop, hole, train, check, ys, xs = context

    def terms(rows, cols):
        return np.column_stack((np.ones(len(rows)), cols / crop.shape[1], rows / crop.shape[0]))

    rows, cols = _sample(train, 4096)
    design = terms(rows, cols)
    fit, _, rank, _ = np.linalg.lstsq(design, crop[rows, cols].astype(float), rcond=None)
    if rank != 3 or np.abs(fit[1:]).max() < 5:
        return None
    training_fit = terms(*np.nonzero(train)) @ fit
    noise = _noise_floor(np.abs(crop[train] - training_fit).max(axis=1))
    if not _acceptable(crop, train, training_fit, noise):
        return None
    if not _acceptable(crop, check, terms(*np.nonzero(check)) @ fit, noise):
        return None
    fill = terms(*np.nonzero(hole)) @ fit
    if fill.min() < -2 or fill.max() > 257:
        return None
    result = rgb.copy()
    result[ys, xs][hole] = np.rint(fill).clip(0, 255).astype(np.uint8)
    return result


def _repeat_vectors(crop, train):
    rows, cols = _sample(train, 2048)
    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY).astype(np.int16)
    values = gray[rows, cols]
    h, w = gray.shape
    candidates = []
    for dy in range(19):
        for dx in range(-18, 19):
            if dx * dx + dy * dy < 9 or (dy == 0 and dx < 0):
                continue
            yy, xx = rows + dy, cols + dx
            valid = (yy < h) & (xx >= 0) & (xx < w)
            valid[valid] = train[yy[valid], xx[valid]]
            if valid.sum() < 100:
                continue
            difference = np.abs(values[valid] - gray[yy[valid], xx[valid]])
            mean = difference.mean()
            if mean <= 8.25:
                candidates.append((mean, dx, dy, difference.astype(np.uint8)))
    if not candidates:
        return []
    best = sorted(candidates, key=lambda candidate: candidate[0])[:6]
    noise = float(np.median([_noise_floor(candidate[3]) for candidate in best]))
    repeats = [(dx, dy) for mean, dx, dy, difference in candidates
               if mean <= 2 + 1.25 * noise and np.count_nonzero(difference > 8 + 2 * noise) <= len(difference) * .015]
    return sorted(repeats, key=lambda v: v[0] ** 2 + v[1] ** 2)


def restore_screentone(rgb, mask, interior=None):
    """Return a copy filled by matching integer lattice phases, or None."""
    context = _context(rgb, mask, interior)
    if context is None:
        return None
    crop, hole, train, check, ys, xs = context
    colors = crop[train]
    if np.std(cv2.cvtColor(colors.reshape(-1, 1, 3), cv2.COLOR_RGB2GRAY)) < 12:
        return None
    # A rectangular or tilted lattice needs two independent repeat directions.
    repeats = _repeat_vectors(crop, train)
    if not repeats:
        return None
    ax, ay = repeats[0]
    for bx, by in repeats[1:]:
        period = ax * by - ay * bx
        if period:
            break
    else:
        return None
    period = abs(period)

    def phases(where):
        y, x = np.nonzero(where)
        return ((by * x - bx * y) % period) * period + (ax * y - ay * x) % period

    keys, inverse, counts = np.unique(phases(train), return_inverse=True, return_counts=True)
    if len(keys) != period or counts.min() < 3:
        return None
    # Take a real observed RGB sample for each phase, closest to its mean.
    sums = np.column_stack([np.bincount(inverse, channel) for channel in colors.T])
    means = sums / counts[:, None]
    errors = np.abs(colors - means[inverse]).max(axis=1)
    order = np.lexsort((errors, inverse))
    palette = colors[order[np.r_[0, np.cumsum(counts)[:-1]]]]
    training_fit = palette[inverse]
    noise = _noise_floor(np.abs(colors.astype(float) - training_fit).max(axis=1))
    if not _acceptable(crop, train, training_fit, noise):
        return None
    if not _acceptable(crop, check, palette[np.searchsorted(keys, phases(check))], noise):
        return None
    result = rgb.copy()
    result[ys, xs][hole] = palette[np.searchsorted(keys, phases(hole))]
    return result
