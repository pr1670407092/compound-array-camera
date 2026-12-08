"""S2-B: Q8.8 mesh node export and bilinear accuracy."""

import json

import numpy as np

from golden.hires_ref import mesh_bilinear_lane_rtl
from tools.export_mesh_nodes import (
    _distort_coords,
    _inverse_distort_coords,
    check_nodes,
    identity_nodes,
    nodes_from_calib,
    oracle_nodes,
    save_calib,
    load_calib,
)


def test_identity_nodes_exact():
    sxq, syq = identity_nodes()
    assert sxq.shape == (33, 33)
    assert np.array_equal(sxq[0], 16 * np.arange(33) * 256)
    assert np.array_equal(syq[:, 0], 8 * np.arange(33) * 256)


def test_oracle_nodes_meet_accuracy():
    sxq, syq = oracle_nodes(0.03, 0.005)
    yy, xx = np.mgrid[0:256, 0:512]
    ex, ey = _inverse_distort_coords(xx, yy, 0.03, 0.005)
    res = check_nodes(ex, ey, sxq, syq)
    assert res["p99_px"] <= 0.05
    assert res["max_px"] <= 0.2


def test_calib_json_roundtrip(tmp_path):
    # Fit the exact distortion surface on a coarse grid, then round-trip it.
    gx, gy = np.meshgrid(np.linspace(0, 511, 48), np.linspace(0, 255, 32))
    u, v = _distort_coords(gx, gy, 0.03, 0.005)
    from hiresbench.calibrate import fit_mesh_poly

    calib = fit_mesh_poly(
        np.stack([gx.ravel(), gy.ravel()], axis=1),
        np.stack([u.ravel(), v.ravel()], axis=1),
        (256, 512),
        degree=3,
    )
    calib.update({"rms": 0.125, "square": 32, "sx": 15, "sy": 8})
    p = tmp_path / "calib.json"
    save_calib(p, calib)
    back = load_calib(p)
    a = nodes_from_calib(calib)
    b = nodes_from_calib(back)
    assert np.array_equal(a[0], b[0]) and np.array_equal(a[1], b[1])
    assert back["rms"] == 0.125
    assert (back["source"]["square"], back["source"]["sx"], back["source"]["sy"]) == (32, 15, 8)


def test_production_dense_target_covers_frame():
    from hiresbench.arraygen import ArrayConfig
    from hiresbench.calibrate import (
        PRODUCTION_SQUARE,
        PRODUCTION_SX,
        PRODUCTION_SY,
        calibrate_lane,
        eval_mesh_poly,
    )

    cfg = ArrayConfig(grid_x=1, grid_y=1, lane_w=512, lane_h=256, overlap=0)
    cal = calibrate_lane(0.03, 0.005, cfg, square=PRODUCTION_SQUARE,
                         sx=PRODUCTION_SX, sy=PRODUCTION_SY)
    assert (PRODUCTION_SQUARE, PRODUCTION_SX, PRODUCTION_SY) == (32, 15, 8)
    assert cal["n_corners"] == (PRODUCTION_SX - 1) * (PRODUCTION_SY - 1) == 98

    sxq, syq = nodes_from_calib(cal)
    yy, xx = np.mgrid[0:256, 0:512]
    ex, ey = eval_mesh_poly(cal, xx.astype(np.float64), yy.astype(np.float64))
    res = check_nodes(ex, ey, sxq, syq)
    assert res["p99_px"] <= 0.05
    assert res["max_px"] <= 0.2


def test_checked_in_production_nodes_are_dense():
    from tools.export_mesh_nodes import DEFAULT_OUT, eval_mesh_poly

    cal = load_calib(DEFAULT_OUT / "calib.json")
    src = cal["source"]
    assert (src["square"], src["sx"], src["sy"]) == (32, 15, 8)
    assert src["n_corners"] == 98
    assert cal["rms"] is not None
    meta = json.loads((DEFAULT_OUT / "meta.json").read_text(encoding="utf-8"))
    assert meta["calib_json_reproducible"] is True
    assert meta["calib_rms_px"] is not None

    sxq, syq = nodes_from_calib(cal)
    yy, xx = np.mgrid[0:256, 0:512]
    ex, ey = eval_mesh_poly(cal, xx.astype(np.float64), yy.astype(np.float64))
    res = check_nodes(ex, ey, sxq, syq)
    assert res["p99_px"] <= 0.05
    assert res["max_px"] <= 0.2


def test_calib_mode_copies_metadata_and_records_phase(tmp_path, monkeypatch):
    import sys

    from tools.export_mesh_nodes import DEFAULT_OUT

    cal = load_calib(DEFAULT_OUT / "calib.json")
    src = tmp_path / "source_calib.json"
    save_calib(src, cal)
    out = tmp_path / "out"
    monkeypatch.setattr(sys, "argv", [
        "export_mesh_nodes", "--calib", str(src), "--phase", "2.5", "-1.5",
        "--outdir", str(out),
    ])
    from tools import export_mesh_nodes

    assert export_mesh_nodes.main() == 0
    assert (out / "calib.json").exists()
    meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
    assert meta["phase"] == [2.5, -1.5]
    assert meta["calib_json_reproducible"] is True
    assert meta["calib_rms_px"] == cal["rms"]


def test_calib_mode_accepts_null_rms(tmp_path, monkeypatch):
    import sys

    from tools.export_mesh_nodes import DEFAULT_OUT

    cal = load_calib(DEFAULT_OUT / "calib.json")
    cal.pop("rms")
    src = tmp_path / "source_calib.json"
    save_calib(src, cal)
    out = tmp_path / "out"
    monkeypatch.setattr(sys, "argv", [
        "export_mesh_nodes", "--calib", str(src), "--outdir", str(out),
    ])
    from tools import export_mesh_nodes

    assert export_mesh_nodes.main() == 0
    meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
    assert meta["calib_rms_px"] is None
    assert meta["calib_json_reproducible"] is True


def test_exported_identity_matches_rtl_reference():
    sxq, syq = identity_nodes()
    img = np.arange(512 * 256, dtype=np.int64).reshape(256, 512) % 65536
    out = mesh_bilinear_lane_rtl(img.astype(np.uint16), sxq, syq)
    assert np.array_equal(out, img.astype(np.uint16))
