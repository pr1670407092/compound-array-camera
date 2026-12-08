import numpy as np

from a3bench import ae, af, awb, color
from a3bench.metrics import delta_e00_lab


def test_planckian_trend():
    warm = color.planckian_linear_rgb(2800)
    cool = color.planckian_linear_rgb(7500)
    assert warm[0] / warm[2] > 2.0
    assert cool[2] / cool[0] > 1.15


def test_delta_e00_reference():
    lab1 = np.array([50.0, 2.6772, -79.7751])
    lab2 = np.array([50.0, 0.0, -82.7485])
    assert abs(float(delta_e00_lab(lab1, lab2)) - 2.0425) < 1e-3


def test_gw_and_sog_on_colour_patch():
    refl = color.make_patch_scene()
    illum = color.planckian_linear_rgb(4000)
    rgb = np.clip(color.expose(refl, illum, 1.2), 0.0, 0.98)
    est = awb.estimate_gw(rgb)
    err = awb.evaluate(rgb, illum, "GW")["ang_err"]
    assert err < 8.0
    assert np.all(est > 0)


def test_sog_uses_highlights_on_coloured_background():
    # A mostly green field with a white patch: GW is dragged by the field,
    # SoG p=6 weights the bright neutral patch more strongly.
    refl = color.make_mono_scene(0.33, size=96, rng=np.random.default_rng(0))
    refl[24:72, 24:72] = 0.80
    illum = color.planckian_linear_rgb(6500)
    rgb = np.clip(color.expose(refl, illum, 0.7), 0.0, 0.98)
    gw = awb.evaluate(rgb, illum, "GW")["ang_err"]
    sog = awb.evaluate(rgb, illum, "SoG-p6")["ang_err"]
    assert sog < gw


def test_focus_stack_peak_and_operators():
    base = af.make_texture("natural", size=96, seed=0)
    stack, _ = af.focus_stack(base, levels=9, focus=4, smax=3.0, noise_sigma=0, seed=0)
    for op in ("Tenengrad", "Laplacian", "Brenner"):
        v = af.curve(stack, op)
        assert int(np.argmax(v)) == 4
        m = af.curve_metrics(v, 4)
        assert m["peak_err"] == 0
        assert m["unimodal"] == 1


def test_ae_controllers_converge():
    for name in ("M1", "R1-P", "R1-PI"):
        seq = ae.run_sequence("flat", "step", name, frames=90, seed=0, size=64)
        m = ae.sequence_metrics(seq)
        assert np.isfinite(m["settle"])
        assert m["settle"] < 45
