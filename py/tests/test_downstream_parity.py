"""Downstream stage 3/4 L2 helpers: fast detector and fixed-point kernels."""

import numpy as np

from downstreambench import parity
from golden.downstream_ref import (
    ccl_rtl,
    detect_components_np,
    downsample2_rtl,
    matched5_rtl,
)


def _unpack(rec):
    peak = rec & ((1 << 27) - 1)
    xmin = (rec >> 27) & 0x1FF
    xmax = (rec >> 36) & 0x1FF
    ymin = (rec >> 45) & 0xFF
    ymax = (rec >> 53) & 0xFF
    area = (rec >> 61) & 0x3FFFF
    cx_q4 = (rec >> 79) & 0x1FFF
    cy_q4 = (rec >> 92) & 0xFFF
    return peak, area, cx_q4, cy_q4, xmin, xmax, ymin, ymax


def test_fast_detector_matches_ccl_top4():
    rng = np.random.default_rng(20261212)
    for trial in range(6):
        s = rng.integers(-80, 600, size=(32, 48), dtype=np.int64)
        # Add a few blobs so the top-4 path is exercised.
        for _ in range(5):
            y, x = rng.integers(0, 32), rng.integers(0, 48)
            s[y, x] += 800
        thr = 300
        _, packed, overflow = ccl_rtl(s, thr, max_runs=256, max_labels=256)
        assert overflow == 0
        ref = [_unpack(p) for p in packed if (p & ((1 << 27) - 1)) != 0]
        got = detect_components_np(s, thr, top_k=4, centroid_frac_bits=4)
        assert len(got) == len(ref)
        for (cx, cy, peak, area, _), (rp, ra, rcx, rcy, *_ ) in zip(got, ref):
            assert int(peak) == rp
            assert int(area) == ra
            assert int(round(cx * 16)) == rcx
            assert int(round(cy * 16)) == rcy


def test_fast_detector_matches_ccl_top8():
    s = np.zeros((48, 64), dtype=np.int64)
    peaks = [800, 760, 720, 680, 640, 600, 560, 520]
    for i, peak in enumerate(peaks):
        s[4 + 8 * (i // 4), 4 + 12 * (i % 4)] = peak
    _, packed, overflow = ccl_rtl(s, 100, n_roi=8)
    assert overflow == 0
    ref = [_unpack(p) for p in packed]
    assert [r[0] for r in ref] == peaks
    got = detect_components_np(s, 100, top_k=8, centroid_frac_bits=4)
    assert len(got) == len(ref)
    for (cx, cy, peak, area, _), (rp, ra, rcx, rcy, *_ ) in zip(got, ref):
        assert int(peak) == rp
        assert int(area) == ra
        assert int(round(cx * 16)) == rcx
        assert int(round(cy * 16)) == rcy


def test_downsample_floor_within_one_dn():
    rng = np.random.default_rng(9)
    img = rng.integers(0, 4096, size=(64, 64), dtype=np.uint16)
    fixed = downsample2_rtl(img)
    ref = parity.downsample2_mean(img[None])[0]
    assert np.max(np.abs(fixed.astype(np.int64) - ref)) <= 1


def test_matched_filter_shift_and_kernel():
    h = w = 64
    yy, xx = np.mgrid[0:h, 0:w]
    x0, y0 = 30, 28
    s = np.rint(10000 * np.exp(-((xx - x0) ** 2 + (yy - y0) ** 2) / 2.0)).astype(np.int64)
    m = matched5_rtl(s)
    comps = detect_components_np(m, 10, top_k=4, centroid_frac_bits=4)
    assert comps
    cx, cy = comps[0][0] - 2.0, comps[0][1] - 2.0
    assert abs(cx - x0) <= 0.1 and abs(cy - y0) <= 0.1

    q6 = np.array([[-4] * 5, [-4, -3, 5, -3, -4], [-4, 5, 56, 5, -4],
                   [-4, -3, 5, -3, -4], [-4] * 5], dtype=np.float64) / 64.0
    g = parity.KERNELS["gauss5"]
    cos = float((q6 * g).sum() / (np.linalg.norm(q6) * np.linalg.norm(g)))
    assert cos >= 0.999
