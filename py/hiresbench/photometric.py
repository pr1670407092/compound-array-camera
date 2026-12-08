"""Photometric alignment estimators (offline) and appliers."""

from __future__ import annotations

import cv2
import numpy as np


def _valid_pair(ref, mov, lo: float = 128.0, hi: float = 64000.0):
    return (ref > lo) & (mov > lo) & (ref < hi) & (mov < hi)


def estimate_gain_offset(ref, mov, mask=None, lo: float = 128.0, hi: float = 64000.0):
    """Solve ref ~= gain * mov + offset on valid overlap pixels."""
    ref = np.asarray(ref, dtype=np.float64)
    mov = np.asarray(mov, dtype=np.float64)
    if mask is None:
        mask = _valid_pair(ref, mov, lo, hi)
    if int(mask.sum()) < 32:
        return 1.0, 0.0
    x = mov[mask]
    y = ref[mask]
    A = np.stack([x, np.ones_like(x)], axis=1)
    (g, o), *_ = np.linalg.lstsq(A, y, rcond=None)
    if not np.isfinite(g) or not np.isfinite(o):
        return 1.0, 0.0
    return float(np.clip(g, 0.5, 2.0)), float(np.clip(o, -6000.0, 6000.0))


def apply_gain_offset(img, gain: float, offset: float):
    out = np.asarray(img, dtype=np.float64) * gain + offset
    return np.clip(np.rint(out), 0, 65535).astype(np.uint16)


def estimate_pair(lane_a, lane_b, overlap: int, axis: str = "x"):
    if axis == "x":
        a, b = lane_a[:, -overlap:], lane_b[:, :overlap]
    else:
        a, b = lane_a[-overlap:, :], lane_b[:overlap, :]
    return estimate_gain_offset(a, b)


def estimate_tiles(ref, mov, tiles: int = 8, lo: float = 128.0, hi: float = 64000.0):
    """Estimate a tile grid of (gain, offset) in the overlap strip."""
    ref = np.asarray(ref, dtype=np.float64)
    mov = np.asarray(mov, dtype=np.float64)
    h, w = ref.shape
    ty = min(tiles, h)
    tx = min(tiles, w)
    g = np.ones((ty, tx), dtype=np.float64)
    o = np.zeros((ty, tx), dtype=np.float64)
    ys = np.linspace(0, h, ty + 1).astype(int)
    xs = np.linspace(0, w, tx + 1).astype(int)
    for i in range(ty):
        for j in range(tx):
            y0, y1 = ys[i], ys[i + 1]
            x0, x1 = xs[j], xs[j + 1]
            g[i, j], o[i, j] = estimate_gain_offset(ref[y0:y1, x0:x1], mov[y0:y1, x0:x1], lo=lo, hi=hi)
    return g, o


def apply_tile_strip(strip, g, o):
    """Apply a tile grid to an overlap strip, bilinearly interpolating parameters."""
    h, w = strip.shape
    gm = cv2.resize(g.astype(np.float32), (w, h), interpolation=cv2.INTER_LINEAR)
    om = cv2.resize(o.astype(np.float32), (w, h), interpolation=cv2.INTER_LINEAR)
    out = strip.astype(np.float64) * gm + om
    return np.clip(np.rint(out), 0, 65535).astype(np.uint16)


def _poly_features(h: int, w: int, degree: int):
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
    x = (xx / max(w - 1, 1)) * 2.0 - 1.0
    y = (yy / max(h - 1, 1)) * 2.0 - 1.0
    feats = []
    for i in range(degree + 1):
        for j in range(degree + 1 - i):
            feats.append((x**i) * (y**j))
    return np.stack(feats, axis=0)


def estimate_poly(ref, mov, degree: int = 2, lo: float = 128.0, hi: float = 64000.0):
    """Fit ref ~= sum c_ij x^i y^j * mov + offset over the overlap."""
    ref = np.asarray(ref, dtype=np.float64)
    mov = np.asarray(mov, dtype=np.float64)
    mask = _valid_pair(ref, mov, lo, hi)
    if int(mask.sum()) < 128:
        return np.array([1.0] + [0.0] * ((degree + 1) * (degree + 2) // 2 - 1)), 0.0
    F = _poly_features(*ref.shape, degree)
    # Features are gain basis times mov, plus a constant offset.
    A = np.concatenate([(F * mov[None, :, :]).reshape(F.shape[0], -1).T,
                        np.ones((ref.size, 1))], axis=1)
    b = ref.reshape(-1)
    m = mask.reshape(-1)
    coef, *_ = np.linalg.lstsq(A[m], b[m], rcond=None)
    return coef[:-1], float(coef[-1])


def apply_poly(img, coef, offset: float, degree: int = 2):
    F = _poly_features(*img.shape, degree)
    gain = np.tensordot(np.asarray(coef), F, axes=(0, 0))
    out = img.astype(np.float64) * gain + offset
    return np.clip(np.rint(out), 0, 65535).astype(np.uint16)
