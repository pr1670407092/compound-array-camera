"""S2-D: horizontal midpoint hard seam and vertical hard seam models."""

import numpy as np

from golden.hires_ref import (
    hard_seam_weights,
    stitch_rowbuf_pp_rtl,
    vertical_stitch_hard_rtl,
)


def test_horizontal_hard_seam_is_midpoint_step():
    rng = np.random.default_rng(7)
    lane_l = rng.integers(0, 65536, size=(4, 512), dtype=np.uint16)
    lane_r = rng.integers(0, 65536, size=(4, 512), dtype=np.uint16)
    wgt = hard_seam_weights(64)
    out = stitch_rowbuf_pp_rtl(lane_l, lane_r, wgt).astype(np.int64)
    assert np.array_equal(out[:, :448], lane_l[:, :448])
    assert np.array_equal(out[:, 448:480], lane_l[:, 448:480])
    assert np.array_equal(out[:, 480:], lane_r[:, 32:])
    # No blended value survives: every overlap word comes from one lane.
    ov = out[:, 448:480]
    assert np.all((ov == lane_l[:, 448:480]) | (ov == lane_r[:, :32]))


def test_vertical_hard_seam_cut():
    rng = np.random.default_rng(11)
    top = rng.integers(0, 65536, size=(255, 16), dtype=np.uint16)
    bot = rng.integers(0, 65536, size=(255, 16), dtype=np.uint16)
    out = vertical_stitch_hard_rtl(top, bot, vstart=193, vover=62)
    assert np.array_equal(out[:224], top[:224])
    assert np.array_equal(out[224:], bot[224:])


def test_horizontal_hard_seam_overlap_128():
    """Frozen OVERLAP=128 rule: seam at 64 px into the overlap (canvas 4032)."""
    rng = np.random.default_rng(13)
    lane_l = rng.integers(0, 65536, size=(4, 512), dtype=np.uint16)
    lane_r = rng.integers(0, 65536, size=(4, 512), dtype=np.uint16)
    wgt = hard_seam_weights(128)
    out = stitch_rowbuf_pp_rtl(lane_l, lane_r, wgt).astype(np.int64)
    # WOUT=896: left 0..383, overlap 384..511, right 512..895.
    assert np.array_equal(out[:, :448], lane_l[:, :448])
    assert np.array_equal(out[:, 448:512], lane_r[:, 64:128])
    assert np.array_equal(out[:, 512:], lane_r[:, 128:])
    ov = out[:, 384:512]
    assert np.all((ov == lane_l[:, 384:512]) | (ov == lane_r[:, :128]))


def test_vertical_rule_1024x512_and_4096():
    """Frozen VOVER=OVERLAP-2 rule consumed only by quad_totalmap_top."""
    from golden.scaling import lane_scale

    # 1024x512: HTOP=511, VOVER=62 -> HOUT=960, VSTART=449, switch at 480.
    sc = lane_scale(1024, 512)
    htop, vover = sc.h - 1, sc.vover
    vstart = htop - vover
    assert (htop, vover, vstart) == (511, 62, 449)
    assert 2 * htop - vover == 960
    assert vstart + vover // 2 == 480

    # 4096x4096: HTOP=4095, VOVER=126 -> HOUT=8064, VSTART=3969, switch 4032.
    sc = lane_scale(4096, 4096)
    htop, vover = sc.h - 1, sc.vover
    vstart = htop - vover
    assert (htop, vover, vstart) == (4095, 126, 3969)
    assert 2 * htop - vover == 8064
    assert vstart + vover // 2 == 4032

    # The model's hard seam follows the same switches for a small synthetic case.
    top = np.arange(htop * 4, dtype=np.uint16).reshape(htop, 4)
    bot = (top + 7).astype(np.uint16)
    out = vertical_stitch_hard_rtl(top, bot, vstart=vstart, vover=vover)
    assert np.array_equal(out[:vstart + vover // 2], top[:vstart + vover // 2])
    assert np.array_equal(out[vstart + vover // 2:], bot[vstart + vover // 2:])
