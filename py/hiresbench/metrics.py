"""Metrics for array-camera stitching experiments."""

from __future__ import annotations

import numpy as np
from scipy.ndimage import uniform_filter

from golden.metrics import peak_preservation as _peak_preservation


def psnr(a, b, mask=None):
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    if mask is not None:
        a = a[mask]
        b = b[mask]
    mse = float(np.mean((a - b) ** 2))
    if mse <= 0:
        return float("inf")
    return 10.0 * np.log10((65535.0**2) / mse)


def ssim(a, b, mask=None, win: int = 7):
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    c1 = (0.01 * 65535.0) ** 2
    c2 = (0.03 * 65535.0) ** 2
    mu_a = uniform_filter(a, win)
    mu_b = uniform_filter(b, win)
    va = uniform_filter(a * a, win) - mu_a * mu_a
    vb = uniform_filter(b * b, win) - mu_b * mu_b
    cov = uniform_filter(a * b, win) - mu_a * mu_b
    num = (2 * mu_a * mu_b + c1) * (2 * cov + c2)
    den = (mu_a * mu_a + mu_b * mu_b + c1) * (va + vb + c2)
    s = num / np.maximum(den, 1e-12)
    if mask is not None:
        s = s[mask]
    return float(np.mean(s))


def registration_error(M_est, M_gt, lane_shape, step: int = 16):
    """RMS/max error (px) of mapped lane grid points between two affines."""
    h, w = lane_shape
    yy, xx = np.mgrid[0:h:step, 0:w:step].astype(np.float64)
    pts = np.stack([xx.ravel(), yy.ravel(), np.ones(xx.size)], axis=1)
    p_est = pts @ np.asarray(M_est, dtype=np.float64).T
    p_gt = pts @ np.asarray(M_gt, dtype=np.float64).T
    d = np.linalg.norm(p_est - p_gt, axis=1)
    return float(np.sqrt(np.mean(d * d))), float(np.max(d))


def seam_error_step(out, gt, seam_x=(), seam_y=(), band: int = 1):
    """Max mean-column/row error step around vertical/horizontal seams."""
    out = np.asarray(out, dtype=np.float64)
    gt = np.asarray(gt, dtype=np.float64)
    err = out - gt
    vals = []
    means = err.mean(axis=0)
    for x in seam_x:
        lo, hi = max(0, int(x) - band), min(len(means), int(x) + band + 1)
        b = means[lo:hi]
        if len(b) > 1:
            vals.append(float(np.max(np.abs(np.diff(b)))))
    means_y = err.mean(axis=1)
    for y in seam_y:
        lo, hi = max(0, int(y) - band), min(len(means_y), int(y) + band + 1)
        b = means_y[lo:hi]
        if len(b) > 1:
            vals.append(float(np.max(np.abs(np.diff(b)))))
    return max(vals) if vals else 0.0


def peak_preservation(out, gt, positions, r: int = 7, ring: int = 15):
    return _peak_preservation(out, gt, positions, r=r, ring=ring)


def photometric_error(out, gt, mask):
    out = np.asarray(out, dtype=np.float64)[mask]
    gt = np.asarray(gt, dtype=np.float64)[mask]
    if out.size == 0:
        return float("nan")
    ratio = np.mean(out) / max(np.mean(gt), 1e-9)
    rmse = float(np.sqrt(np.mean((out - gt) ** 2)))
    return ratio, rmse
