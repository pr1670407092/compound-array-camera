"""S1-B: AWB threshold, SoG exponent, zero-effective hold and WP-P99 parity."""

import numpy as np

from a3bench import awb, color
from a3bench.metrics import angular_error_deg
from golden.awb_ref import awb_ctrl_log, awb_stats_rtl


def _luts():
    log_lut = [int(round(np.log2(1.0 + i / 256.0) * 256.0)) for i in range(257)]
    exp_lut = [int(round(2.0 ** (i / 256.0) * 65536.0)) for i in range(256)]
    pow_lut = [int(round((i / 255.0) ** 6 * (1 << 32))) for i in range(256)]
    return log_lut, exp_lut, pow_lut


def test_threshold_boundary_matches_research_mask():
    img = np.zeros((8, 8), dtype=np.uint16)
    img[0::2, 0::2] = 0x0083
    img[0::2, 1::2] = 0x0084
    img[1::2, 0::2] = 0xFAE0
    img[1::2, 1::2] = 0xFAE1
    st = awb_stats_rtl(img, [0] * 256)
    assert st["cnt_r"] == 0 and st["wp_r"] == 0
    assert st["cnt_gr"] == 16 and st["cnt_gb"] == 16
    assert st["cnt_b"] == 0 and st["clip_b"] == 16
    assert st["clip_r"] == 0 and st["clip_gr"] == 0 and st["clip_gb"] == 0


def test_sog_exponent_has_no_gain_bias():
    log_lut, exp_lut, _ = _luts()
    vals = {"r": 0x2000, "gr": 0x4000, "gb": 0x4000, "b": 0x1000}
    n = 4096
    st = {}
    for name, v in vals.items():
        b = v >> 8
        st[f"sum_{name}"] = n * v
        st[f"cnt_{name}"] = n
        st[f"sog_sum_{name}"] = n * (b**6)
        st[f"sog_cnt_{name}"] = n
        st[f"wp_{name}"] = b * 257
    _, _, tr, tb, ze = awb_ctrl_log(1, st, 0x1000, 0x1000, log_lut, exp_lut)
    assert ze == 0
    assert abs(tr / 8192.0 - 1.0) < 0.005
    assert abs(tb / 16384.0 - 1.0) < 0.005


def test_zero_effective_holds_previous_gain():
    log_lut, exp_lut, _ = _luts()
    names = ("r", "gr", "gb", "b")
    dark = {f"{k}_{n}": 0 for k in ("sum", "cnt", "sog_sum", "sog_cnt", "wp") for n in names}
    for method in (0, 1, 2):
        nr, nb, _, _, ze = awb_ctrl_log(method, dark, 0x1200, 0x1600, log_lut, exp_lut)
        assert ze == 1
        assert (nr, nb) == (0x1200, 0x1600)


def test_wp99_rtl_bins_match_interpolated_quantile():
    for temp in (3000, 6500):
        refl = color.make_hue_scene(patch=32)[:128, :128]
        illum = color.planckian_linear_rgb(temp)
        exposure = 0.35 / max(float((refl * illum).mean()), 1e-6)
        rgb = np.rint(np.clip(color.expose(refl, illum, exposure), 0.0, 0.995) * 65535) / 65535.0
        mosaic, _ = color.mosaic_rggb(rgb)
        e_rtl = awb.bayer_wp99_rtl(mosaic)
        e_pct = awb.bayer_wp99_percentile(mosaic)
        d = abs(float(angular_error_deg(e_rtl, illum)) - float(angular_error_deg(e_pct, illum)))
        assert d < 0.2


def test_sequence_metrics_recover_alpha_and_latch():
    rows = []
    prev = 4096
    for _ in range(60):
        rows.append({"gain_r": prev, "gain_b": prev, "target_r": 8192,
                     "target_b": 8192, "zero_eff": 0})
        prev = prev + ((8192 - prev) >> 3)
    m = awb.sequence_metrics(rows)
    assert 0.12 <= m["alpha"]["r"] <= 0.13
    assert m["deadband_holds"]["r"] > 0
    assert m["frame_latch"] == 1
