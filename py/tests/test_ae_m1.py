"""S1-C: AE post-update clamp, Bayer meter and M1 parity."""

import numpy as np

from a3bench import ae, color
from golden.ae_ref import ae_ctrl_simple, ae_hist_rtl


def _st(sum_v, count):
    return {"sum": sum_v, "count": count}


def test_ae_m1_clamps_after_update():
    count = 4096
    total = 0x7333 * count
    assert ae_ctrl_simple(int(0.1 * total), count, 0x7000) == 0x8000
    assert ae_ctrl_simple(int(2.0 * total), count, 0x0500) == 0x0400
    ctrl = ae.StepM1()
    ctrl.g = 0x7000
    ctrl.update(_st(int(0.1 * total), count))
    assert ctrl.g == 0x8000


def test_ae_m1_sequence_matches_golden():
    gain = 0x1000
    ctrl = ae.StepM1()
    for k in range(20):
        level = 0xA000 if k < 10 else 0x2000
        gain = ae_ctrl_simple(level * 4096, 4096, gain)
        g = int(round(ctrl.update(_st(level * 4096, 4096)) * 4096))
        assert g == gain
    assert 0x0400 <= gain <= 0x8000


def test_bayer_meter_matches_ae_hist():
    rgb = np.clip(color.expose(color.make_patch_scene(patch=32, border=0),
                               color.planckian_linear_rgb(4000), 0.8), 0.0, 1.0)
    u16, _ = color.capture_u16(rgb, shot_gain=0.0, read_sigma=0.0,
                               rng=np.random.default_rng(0), clip=1.0)
    mosaic, _ = color.mosaic_rggb(u16.astype(np.float64) / 65535.0)
    m = np.rint(mosaic * 65535.0).astype(np.uint16)
    st = ae.meter_stats(m)
    h = ae_hist_rtl(m)
    assert int(st["sum"]) == h["sum"]
    assert int(st["count"]) == h["count"]
    assert int(round(st["clip"] * st["count"])) == h["clip"]
    assert int(round(st["p50"] * 65535)) == h["p50"]
    assert int(round(st["p99"] * 65535)) == h["p99"]


def test_bayer_steady_gain_within_one_percent():
    seq_i = ae.run_bayer_sequence("hue", "step2", "M1", frames=50, temp=4000, meter="bayer")
    seq_f = ae.run_bayer_sequence("hue", "step2", "M1-Float", frames=50, temp=4000, meter="bayer")
    gi = ae.steady_gain(seq_i)
    gf = ae.steady_gain(seq_f)
    assert abs(gi / gf - 1.0) < 0.01
    assert 0.25 <= min(r["next_gain"] for r in seq_i)
    assert max(r["next_gain"] for r in seq_i) <= 8.0
