"""S1-D: AF same-window comparison (Bayer raw vs luma, 2x2 prefilter)."""

from pathlib import Path

import numpy as np

from a3bench import af
from golden.af_ref import af_fv_bayer_rtl, af_fv_rtl, af_luma2x2_rtl

C05 = Path(__file__).resolve().parents[1] / "data" / "board" / "C05" / "laneL.mem"


def test_window_geometry():
    img = np.zeros((256, 512), dtype=np.uint16)
    x0, y0, rw, rh = af.RTL_AF_ROI
    assert (rw, rh) == (254, 254)
    # output (c, r) is the centre input pixel (c, r)
    assert x0 + rw <= 512 and y0 + rh <= 256


def test_window_geometry_2x2():
    # The AF tap is 511x255 -> prefilter 255x127 -> win3x3 254x126.
    x0, y0, rw, rh = af.RTL_AF_ROI_2X2
    assert (x0, y0, rw, rh) == (64, 0, 126, 126)
    lw, lh = af.RTL_LANE_WH
    assert x0 + rw <= (lw // 2) - 1 and y0 + rh <= (lh // 2) - 1


def test_luma2x2_rtl_reference():
    # 3x3 -> the odd last row/column are discarded, leaving one 2x2 cell.
    a = np.array([[1, 2, 3],
                  [4, 5, 6],
                  [7, 8, 9]], dtype=np.uint16)
    out = af_luma2x2_rtl(a)
    assert out.shape == (1, 1)
    assert out.dtype == np.uint16
    assert int(out[0, 0]) == ((1 + 2 + 4 + 5 + 2) >> 2)
    # Round-half-up: (0+0+1+1+2)>>2 = 1, not floor(2/4) = 0.
    b = np.array([[0, 0],
                  [1, 1]], dtype=np.uint16)
    assert int(af_luma2x2_rtl(b)[0, 0]) == 1
    # Even dimensions: 4x2 -> 2x1 (no discarded column, one discarded row pair
    # is impossible here, so both row pairs are used).
    c = np.zeros((4, 2), dtype=np.uint16)
    c[2:, :] = 8
    assert np.array_equal(af_luma2x2_rtl(c), np.array([[0], [8]], dtype=np.uint16))


def test_c05_prefilter_pipeline_45_to_30():
    """The C05 lane tap 511x255 through 2x2 + af_fv reproduces the 45->30 fix."""
    vals = np.array([int(x, 16) for x in C05.read_text(encoding="ascii").split()],
                    dtype=np.uint16)
    img = vals.reshape(256, 512)[:255, :511]
    assert af_luma2x2_rtl(img).shape == (127, 255)
    r = af_fv_bayer_rtl(img, metric=0, roi=(64, 0, 126, 126))
    assert r["sum_fv"] == 130207545372
    assert r["sum_y"] == 294092297
    assert r["count"] == 15876
    assert ((r["sum_fv"] >> 32) & 0xFFFF) == 30
    # Raw Bayer (no prefilter) is the old 45 monitor value on the same tap.
    raw = af_fv_rtl(img, metric=0, roi=(128, 0, 254, 254))
    assert ((raw["sum_fv"] >> 32) & 0xFFFF) == 45


def test_luma_peak_at_focus_level():
    r = af.window_compare("hue", 6500.0)
    assert r["peak_luma"] == 4
    assert r["peak_bayer"] == 4
    assert len(r["curve_bayer"]) == 9


def test_bayer_level_bias_and_prefilter():
    raw = [af.window_compare(s, t) for s in ("macbeth", "hue") for t in (4000.0, 6500.0)]
    pre = [af.window_compare(s, t, prefilter="2x2")
           for s in ("macbeth", "hue") for t in (4000.0, 6500.0)]
    assert all(r["peak_bayer"] == r["peak_luma"] == 4 for r in raw + pre)
    # Raw Bayer has a CFA-texture FV floor (+8..20%); the 2x2 box prefilter
    # removes most of it (-11..-4%), with the peak position unchanged.
    assert max(r["peak_ratio"] for r in raw) > 1.1
    assert all(0.85 <= r["peak_ratio"] <= 1.0 for r in pre)
    raw_bias = np.mean([abs(r["peak_ratio"] - 1.0) for r in raw])
    pre_bias = np.mean([abs(r["peak_ratio"] - 1.0) for r in pre])
    assert pre_bias < raw_bias * 0.6
    assert (af.RTL_AF_ROI_2X2[2], af.RTL_AF_ROI_2X2[3]) == (126, 126)
