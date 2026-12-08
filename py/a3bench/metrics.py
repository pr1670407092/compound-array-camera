"""Metrics shared by AE/AWB/AF experiments."""

from __future__ import annotations

import numpy as np

# sRGB D65
_RGB2XYZ = np.array(
    [
        [0.4124564, 0.3575761, 0.1804375],
        [0.2126729, 0.7151522, 0.0721750],
        [0.0193339, 0.1191920, 0.9503041],
    ],
    dtype=np.float64,
)
_WHITE = np.array([0.95047, 1.0, 1.08883], dtype=np.float64)


def angular_error_deg(est, gt) -> np.ndarray:
    """Angle between estimated and true illuminant RGB vectors, in degrees.

    Inputs are (..., 3); scale-invariant. Negative values are clipped to 0.
    """
    est = np.clip(np.asarray(est, dtype=np.float64), 0.0, None)
    gt = np.clip(np.asarray(gt, dtype=np.float64), 0.0, None)
    ne = np.linalg.norm(est, axis=-1)
    ng = np.linalg.norm(gt, axis=-1)
    cos = np.sum(est * gt, axis=-1) / np.maximum(ne * ng, 1e-12)
    return np.degrees(np.arccos(np.clip(cos, -1.0, 1.0)))


def tri_mean(values) -> float:
    """Tri-mean: mean of lower-quartile mean, median, upper-quartile mean."""
    x = np.sort(np.asarray(values, dtype=np.float64))
    if x.size == 0:
        return float("nan")
    q1, q3 = np.percentile(x, [25, 75])
    lo = x[x <= q1]
    hi = x[x >= q3]
    return float((lo.mean() + np.median(x) + hi.mean()) / 3.0)


def summary_stats(values) -> dict:
    x = np.asarray(values, dtype=np.float64)
    x = x[np.isfinite(x)]
    if x.size == 0:
        return {"n": 0}
    q25, q50, q75, q95 = np.percentile(x, [25, 50, 75, 95])
    return {
        "n": int(x.size),
        "mean": float(x.mean()),
        "median": float(q50),
        "tri_mean": tri_mean(x),
        "p25": float(q25),
        "p75": float(q75),
        "p95": float(q95),
        "max": float(x.max()),
        "iqr": float(q75 - q25),
        "std": float(x.std(ddof=1)) if x.size > 1 else 0.0,
    }


def bootstrap_ci(values, stat=np.median, n_boot: int = 2000, alpha: float = 0.05, seed: int = 0):
    x = np.asarray(values, dtype=np.float64)
    x = x[np.isfinite(x)]
    if x.size < 3:
        return (float("nan"), float("nan"))
    rng = np.random.default_rng(seed)
    draws = rng.choice(x, size=(n_boot, x.size), replace=True)
    stats = np.asarray([stat(d) for d in draws])
    return (float(np.quantile(stats, alpha / 2)), float(np.quantile(stats, 1 - alpha / 2)))


def _srgb_encode(x):
    x = np.clip(np.asarray(x, dtype=np.float64), 0.0, 1.0)
    return np.where(x <= 0.0031308, 12.92 * x, 1.055 * np.power(x, 1 / 2.4) - 0.055)


def _srgb_decode(x):
    x = np.clip(np.asarray(x, dtype=np.float64), 0.0, 1.0)
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)


def linear_rgb_to_xyz(rgb):
    """Linear sRGB (0..1) -> XYZ, D65."""
    rgb = np.asarray(rgb, dtype=np.float64)
    return rgb @ _RGB2XYZ.T


def xyz_to_lab(xyz):
    xyz = np.asarray(xyz, dtype=np.float64) / _WHITE
    eps = 216.0 / 24389.0
    kappa = 24389.0 / 27.0
    f = np.where(xyz > eps, np.cbrt(xyz), (kappa * xyz + 16.0) / 116.0)
    return np.stack([116.0 * f[..., 1] - 16.0, 500.0 * (f[..., 0] - f[..., 1]), 200.0 * (f[..., 1] - f[..., 2])], axis=-1)


def linear_rgb_to_lab(rgb):
    # Display-referred sRGB: gamma encode before the standard matrix.
    return xyz_to_lab(linear_rgb_to_xyz(_srgb_encode(rgb)))


def delta_e00(rgb1, rgb2) -> np.ndarray:
    """CIEDE2000 between two linear-sRGB colours (..., 3)."""
    lab1 = linear_rgb_to_lab(rgb1)
    lab2 = linear_rgb_to_lab(rgb2)
    return delta_e00_lab(lab1, lab2)


def delta_e00_lab(lab1, lab2) -> np.ndarray:
    L1, a1, b1 = np.moveaxis(np.asarray(lab1, dtype=np.float64), -1, 0)
    L2, a2, b2 = np.moveaxis(np.asarray(lab2, dtype=np.float64), -1, 0)

    C1 = np.hypot(a1, b1)
    C2 = np.hypot(a2, b2)
    Cm = 0.5 * (C1 + C2)
    G = 0.5 * (1.0 - np.sqrt(Cm**7 / (Cm**7 + 25.0**7 + 1e-30)))
    a1p = (1.0 + G) * a1
    a2p = (1.0 + G) * a2
    C1p = np.hypot(a1p, b1)
    C2p = np.hypot(a2p, b2)

    h1p = np.degrees(np.arctan2(b1, a1p)) % 360.0
    h2p = np.degrees(np.arctan2(b2, a2p)) % 360.0
    h1p = np.where(C1p < 1e-12, 0.0, h1p)
    h2p = np.where(C2p < 1e-12, 0.0, h2p)

    dLp = L2 - L1
    dCp = C2p - C1p
    dh = h2p - h1p
    dh = np.where(dh > 180.0, dh - 360.0, np.where(dh < -180.0, dh + 360.0, dh))
    dh = np.where((C1p * C2p) < 1e-12, 0.0, dh)
    dHp = 2.0 * np.sqrt(C1p * C2p) * np.sin(np.radians(dh) / 2.0)

    Lpm = 0.5 * (L1 + L2)
    Cpm = 0.5 * (C1p + C2p)
    hsum = h1p + h2p
    hdiff = np.abs(h1p - h2p)
    hpm = np.where(
        (C1p * C2p) < 1e-12,
        hsum,
        np.where(
            hdiff <= 180.0,
            0.5 * hsum,
            np.where(hsum < 360.0, 0.5 * (hsum + 360.0), 0.5 * (hsum - 360.0)),
        ),
    )

    T = (
        1.0
        - 0.17 * np.cos(np.radians(hpm - 30.0))
        + 0.24 * np.cos(np.radians(2.0 * hpm))
        + 0.32 * np.cos(np.radians(3.0 * hpm + 6.0))
        - 0.20 * np.cos(np.radians(4.0 * hpm - 63.0))
    )
    dtheta = 30.0 * np.exp(-(((hpm - 275.0) / 25.0) ** 2))
    Rc = 2.0 * np.sqrt(Cpm**7 / (Cpm**7 + 25.0**7 + 1e-30))
    Sl = 1.0 + 0.015 * (Lpm - 50.0) ** 2 / np.sqrt(20.0 + (Lpm - 50.0) ** 2)
    Sc = 1.0 + 0.045 * Cpm
    Sh = 1.0 + 0.015 * Cpm * T
    Rt = -np.sin(np.radians(2.0 * dtheta)) * Rc

    return np.sqrt(
        (dLp / Sl) ** 2
        + (dCp / Sc) ** 2
        + (dHp / Sh) ** 2
        + Rt * (dCp / Sc) * (dHp / Sh)
    )


def rgb_to_uv(rgb) -> np.ndarray:
    """Linear sRGB (..., 3) -> CIE 1976 u'v' chromaticity."""
    xyz = linear_rgb_to_xyz(np.clip(rgb, 0.0, None))
    s = xyz.sum(axis=-1)
    x = xyz[..., 0] / np.maximum(s, 1e-12)
    y = xyz[..., 1] / np.maximum(s, 1e-12)
    den = -2.0 * x + 12.0 * y + 3.0
    up = 4.0 * x / np.maximum(den, 1e-12)
    vp = 9.0 * y / np.maximum(den, 1e-12)
    return np.stack([up, vp], axis=-1)


def delta_uv(est_rgb, gt_rgb) -> np.ndarray:
    return np.linalg.norm(rgb_to_uv(est_rgb) - rgb_to_uv(gt_rgb), axis=-1)


def normalized_illuminant(rgb):
    """Scale an illuminant estimate so G=1 (keeps chromaticity)."""
    rgb = np.clip(np.asarray(rgb, dtype=np.float64), 1e-9, None)
    return rgb / rgb[..., 1:2]


def gains_from_illuminant(est, gt=None):
    """Per-channel white-balance gains: G=1, R=G/R, B=G/B of the illuminant."""
    e = normalized_illuminant(est)
    return np.stack([1.0 / e[..., 0], np.ones_like(e[..., 0]), 1.0 / e[..., 2]], axis=-1)
