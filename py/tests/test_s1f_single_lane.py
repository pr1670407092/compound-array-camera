from tools.s1f_single_lane import run


def test_s1f_cal_and_synthetic():
    res = run(quick=True)
    cal = res["cal"]
    assert abs(cal["ae_gain_delta_uncorrected_pct"] - (-2.72)) < 0.1
    assert abs(cal["ae_gain_delta_corrected_pct"] - (-6.46)) < 0.1

    gain = {(r["spread"], r["color_spread"]): r for r in res["gain"]}
    r = gain[(0.10, 0.0)]
    assert r["ae_gain_delta_uncorrected_pct"] < -0.5
    assert abs(r["ae_gain_delta_corrected_pct"]) < 0.05

    c = gain[(0.0, 0.10)]
    assert c["awb_angle_uncorrected_deg"]["WP-P99-rtl"] > 1.0
    assert abs(c["awb_angle_corrected_deg"]["WP-P99-rtl"]) < 0.05

    fov = res["fov"][0]
    assert fov["af_fv_lane_spread_pct"] > 10.0
