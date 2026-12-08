import numpy as np


def add_dead_pixels(img, frac, rng, include_pair=True):
    h, w = img.shape
    n = max(4, int(round(h * w * frac)))
    xs = rng.integers(0, w, n)
    ys = rng.integers(0, h, n)
    if include_pair:
        x0 = int(rng.integers(0, w - 2))
        y0 = int(rng.integers(0, h - 1))
        xs = np.append(xs, [x0, x0 + 1])
        ys = np.append(ys, [y0, y0])
    vals = np.where(rng.random(len(xs)) < 0.5, 0, 65535).astype(np.uint16)
    out = img.astype(np.uint16).copy()
    out[ys, xs] = vals
    return out, np.stack([xs, ys], axis=1).astype(np.int32)


def column_fpn(img, rng, gain_sigma=0.02, bias_sigma=15.0):
    h, w = img.shape
    gain = 1.0 + rng.normal(0.0, gain_sigma, w)
    bias = rng.normal(0.0, bias_sigma, w)
    out = np.rint(img.astype(np.float64) * gain[None, :] + bias[None, :])
    return np.clip(out, 0, 65535).astype(np.uint16), gain, bias


def vignette_map(h, w, corner=0.60):
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
    cy, cx = (h - 1) / 2.0, (w - 1) / 2.0
    nx = (xx - cx) / max(cx, 1.0)
    ny = (yy - cy) / max(cy, 1.0)
    base = 1.0 / (1.0 + nx * nx + ny * ny) ** 2
    base = base / base.max()
    c = base[0, 0]
    return corner + (1.0 - corner) * (base - c) / (1.0 - c)


def apply_gain_map(img, gmap):
    out = np.rint(img.astype(np.float64) * gmap)
    return np.clip(out, 0, 65535).astype(np.uint16)


def photometric(img, a, b):
    out = np.rint(img.astype(np.float64) * a + b)
    return np.clip(out, 0, 65535).astype(np.uint16)


def add_noise(img, sigma, rng):
    out = img.astype(np.float64) + rng.normal(0.0, sigma, img.shape)
    return np.clip(np.rint(out), 0, 65535).astype(np.uint16)


def split_lanes(base, lane_width, overlap):
    left = base[:, :lane_width].copy()
    right = base[:, lane_width - overlap : 2 * lane_width - overlap].copy()
    return left, right
