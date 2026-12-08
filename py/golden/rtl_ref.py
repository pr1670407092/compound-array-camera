"""Bit-exact Python models of the stage-1 RTL arithmetic.

These functions mirror the Verilog pipelines pixel for pixel.  They are the
reference for the xsim co-simulation; ``golden.correct`` remains the
floating-point quality model used by the case metrics.
"""

import numpy as np

from .fixed import sat_u16


def sat_u16_signed(v):
    v = np.asarray(v, dtype=np.int64)
    return np.clip(v, 0, 65535).astype(np.uint16)


def vignette_grid_q16(vmap, nodes=64):
    """Sample 1/vmap on the node grid and quantise to Q1.16, as exported."""
    h, w = vmap.shape
    inv = 1.0 / np.asarray(vmap, dtype=np.float64)
    sy, sx = h / nodes, w / nodes
    ys = np.minimum((np.arange(nodes) * sy).astype(np.int64), h - 1)
    xs = np.minimum((np.arange(nodes) * sx).astype(np.int64), w - 1)
    grid = np.rint(inv[np.ix_(ys, xs)] * 65536.0).astype(np.int64)
    return np.clip(grid, 0, 4 * 65536)


def _vignette_eval(img, grid, gx, gy, fx, fy, nodes):
    gx1 = np.minimum(gx + 1, nodes - 1)
    gy1 = np.minimum(gy + 1, nodes - 1)
    g00 = grid[gy[:, None], gx[None, :]]
    g01 = grid[gy[:, None], gx1[None, :]]
    g10 = grid[gy1[:, None], gx[None, :]]
    g11 = grid[gy1[:, None], gx1[None, :]]
    top = g00 * (8 - fx)[None, :] + g01 * fx[None, :]
    bot = g10 * (8 - fx)[None, :] + g11 * fx[None, :]
    gq = (top * (4 - fy)[:, None] + bot * fy[:, None]) >> 5
    prod = img.astype(np.int64) * gq
    return sat_u16_signed((prod + 32768) >> 16)


def vignette_rtl_current(img, grid, nodes=64):
    """Model of the current RTL: the last cell is addressed as node N-2."""
    h, w = img.shape
    x = np.arange(w)
    y = np.arange(h)
    step_x, step_y = w // nodes, h // nodes
    gx = np.where(x >= w - step_x, nodes - 2, x // step_x)
    gy = np.where(y >= h - step_y, nodes - 2, y // step_y)
    fx = x & (step_x - 1)
    fy = y & (step_y - 1)
    return _vignette_eval(img, grid, gx, gy, fx, fy, nodes)


def vignette_rtl_fixed(img, grid, nodes=64):
    """Model of the intended clamp-to-last-node mapping."""
    h, w = img.shape
    x = np.arange(w)
    y = np.arange(h)
    step_x, step_y = w // nodes, h // nodes
    gx = np.minimum(x // step_x, nodes - 1)
    gy = np.minimum(y // step_y, nodes - 1)
    fx = np.where(gx >= nodes - 1, 0, x & (step_x - 1))
    fy = np.where(gy >= nodes - 1, 0, y & (step_y - 1))
    return _vignette_eval(img, grid, gx, gy, fx, fy, nodes)


def photometric_rtl(img, gain_q12, offset):
    """y = sat((x * gain_q12 + offset * 4096 + 2048) >> 12)."""
    prod = img.astype(np.int64) * int(gain_q12)
    rnd = prod + int(offset) * 4096 + 2048
    maxq = 65535 * 4096
    out = np.where(rnd < 0, 0, np.where(rnd > maxq, 65535, rnd >> 12))
    return out.astype(np.uint16)


def awb_gain_rtl(img, gain_r_q12, gain_b_q12, enable=True):
    """Per-Bayer-phase Q4.12 gain with round-half-up and saturation."""
    h, w = img.shape
    yy, xx = np.mgrid[0:h, 0:w]
    phase = ((yy & 1) << 1) | (xx & 1)
    g = np.full((h, w), 4096, dtype=np.int64)
    g = np.where(phase == 0, int(gain_r_q12), g)
    g = np.where(phase == 3, int(gain_b_q12), g)
    if not enable:
        return img.astype(np.uint16).copy()
    prod = img.astype(np.int64) * g
    out = (prod + 2048) >> 12
    return sat_u16_signed(out)


def sim_exposure_rtl(img, gain_q12):
    """sim_exposure: Q4.12 gain, round-half-up, saturate."""
    prod = img.astype(np.int64) * int(gain_q12)
    out = (prod + 2048) >> 12
    return sat_u16_signed(out)


def feather_rtl(left, right, wq, overlap):
    """Model of stitch_rowbuf for one row (left/right are 1-D W-pixel rows).

    RTL never writes column W-1 of either row buffer (the 3x3 window cannot
    produce the last column), so those entries are don't-care; the blend
    weight at the last overlap column is zero, and the final output column
    is invalid and must be excluded from comparisons.
    """
    w = left.shape[0]
    wout = 2 * w - overlap
    out = np.zeros(wout, dtype=np.uint16)
    l = left.astype(np.int64)
    r = right.astype(np.int64)
    out[: w - overlap] = l[: w - overlap].astype(np.uint16)
    for c in range(overlap):
        x = (w - overlap) + c
        diff = l[x] - r[c]
        blend2 = ((diff * int(wq[c]) + 32768) >> 16) + r[c]
        out[x] = 0 if blend2 < 0 else (65535 if blend2 > 65535 else blend2)
    out[w:] = r[overlap:w].astype(np.uint16)
    return out
