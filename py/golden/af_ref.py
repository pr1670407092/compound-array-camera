"""Bit-exact models of the stage-1 AF focus-value, normalization and search."""

import numpy as np

from .awb_ref import log2_u64


def _s20(v):
    v &= 0xFFFFF
    return v - 0x100000 if v & 0x80000 else v


def af_fv_rtl(img, metric=0, roi=None):
    """Replicates win3x3 + af_fv: outputs cover centers 0..W-2, 0..H-2."""
    img = np.asarray(img, dtype=np.uint16)
    h, w = img.shape
    oy = np.arange(h - 1)
    ox = np.arange(w - 1)
    ym = np.clip(oy - 1, 0, h - 1)
    yp = np.clip(oy + 1, 0, h - 1)
    xm = np.clip(ox - 1, 0, w - 1)
    xp = np.clip(ox + 1, 0, w - 1)

    def g(yy, xx):
        return img[np.ix_(yy, xx)].astype(np.int64)

    w00, w01, w02 = g(ym, xm), g(ym, ox), g(ym, xp)
    w10, w11, w12 = g(oy, xm), g(oy, ox), g(oy, xp)
    w20, w21, w22 = g(yp, xm), g(yp, ox), g(yp, xp)

    gx = (w02 + 2 * w12 + w22) - (w00 + 2 * w10 + w20)
    gy = (w20 + 2 * w21 + w22) - (w00 + 2 * w01 + w02)
    lap = w01 + w10 + w12 + w21 - 4 * w11
    br = w12 - w10

    if metric == 0:
        sel = gx * gx + gy * gy
    elif metric == 1:
        sel = lap * lap
    elif metric == 2:
        sel = br * br
    else:
        sel = np.abs(gx) + np.abs(gy)

    if roi is None:
        x0, y0, rw, rh = 0, 0, w - 1, h - 1
    else:
        x0, y0, rw, rh = roi
    mask = (ox >= x0) & (ox < x0 + rw) & (oy[:, None] >= y0) & (oy[:, None] < y0 + rh)

    return {
        "sum_fv": int(sel[mask].sum()) & ((1 << 56) - 1),
        "sum_y": int(w11[mask].sum()) & ((1 << 40) - 1),
        "sum_lap": int(lap[mask].sum()),
        "count": int(mask.sum()) & ((1 << 24) - 1),
    }


def af_luma2x2_rtl(img):
    """Bit-exact model of py/rtl/af_luma2x2.v.

    Integer 2x2 box average with round-half-up, ``(a+b+c+d+2)>>2``, matching
    the RTL.  The odd last row/column are discarded (511x255 -> 255x127).
    This is luma-equivalent for an RGGB cell (two G, one R, one B).
    """
    a = np.asarray(img, dtype=np.uint32)
    if a.ndim != 2:
        raise ValueError(f"af_luma2x2_rtl expects a 2-D image, got {a.shape}")
    h, w = a.shape
    h -= h % 2
    w -= w % 2
    a = a[:h, :w]
    q = (a[0::2, 0::2] + a[0::2, 1::2] + a[1::2, 0::2] + a[1::2, 1::2] + 2) >> 2
    return q.astype(np.uint16)


def af_fv_bayer_rtl(img, metric=0, roi=None):
    """RTL AF pipeline on a Bayer frame: 2x2 luma prefilter, then af_fv.

    ``roi`` is in the prefiltered win3x3 output coordinates (for a 511x255
    tap that is 254x126 at most; the top-level ROI is (64,0,126,126)).
    """
    return af_fv_rtl(af_luma2x2_rtl(img), metric=metric, roi=roi)


def af_norm_rtl(sum_fv, sum_y, count, log_lut):
    if sum_y == 0 or count == 0:
        return -32768
    lf = log2_u64(int(sum_fv), log_lut)
    ly = log2_u64(int(sum_y), log_lut)
    lc = log2_u64(int(count), log_lut)
    return _s20(lf - (ly << 1) + lc)


def af_search_rtl(fv_values, mode):
    """Returns (best_pos, steps, fail) for one 9-level focus stack."""
    fv = [int(v) for v in fv_values]
    if mode == 0:
        seen = list(range(9))
        steps = 9
    else:
        best = fv[0]
        base = 0
        if fv[4] > best:
            best, base = fv[4], 4
        if fv[8] > best:
            best, base = fv[8], 8
        if base == 0:
            extra = [1]
        elif base == 8:
            extra = [7]
        else:
            extra = [3, 5]
        seen = sorted({0, 4, 8, *extra})
        steps = 5

    best = -32768
    best_i = 0
    for i in seen:
        if fv[i] > best:
            best, best_i = fv[i], i
    return best_i, steps, int(best == -32768)
