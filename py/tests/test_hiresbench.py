import numpy as np
import cv2

from hiresbench import arraygen, metrics, photometric, register, stitch


def _scene(cfg):
    yy, xx = np.mgrid[0 : cfg.canvas_h, 0 : cfg.canvas_w].astype(np.float64)
    base = 30000.0 + 2500.0 * np.sin(xx / 9.0) + 2000.0 * np.cos(yy / 13.0)
    base += 800.0 * np.sin((xx + yy) / 21.0)
    return np.clip(np.rint(base), 0, 65535).astype(np.uint16)


def test_array_shapes_and_gt_affine():
    cfg = arraygen.ArrayConfig(grid_x=2, grid_y=2, lane_w=64, lane_h=64, overlap=16, seed=1)
    arr = arraygen.make_array(
        _scene(cfg), cfg, np.random.default_rng(1),
        distort=False, sensor=False, photometric=False, column=False,
    )
    assert len(arr["lanes"]) == 4
    assert arr["gt"].shape == (cfg.canvas_h, cfg.canvas_w)
    lane = arr["lanes"][3]
    assert lane["img"].shape == (64, 64)
    assert lane["M"].shape == (2, 3)


def test_stitch_recovers_gt_with_known_affines():
    cfg = arraygen.ArrayConfig(grid_x=2, grid_y=2, lane_w=64, lane_h=64, overlap=16, seed=2)
    gt = _scene(cfg)
    arr = arraygen.make_array(
        gt, cfg, np.random.default_rng(2),
        distort=False, sensor=False, photometric=False, column=False,
    )
    out, valid = stitch.stitch_weighted(
        [x["img"] for x in arr["lanes"]],
        [x["M"] for x in arr["lanes"]],
        cfg,
        feather=8,
    )
    assert valid.mean() > 0.95
    assert metrics.psnr(out, gt, valid) > 50.0


def test_phase_translation_pair():
    rng = np.random.default_rng(4)
    canvas = (rng.random((160, 200)) * 20000 + 30000).astype(np.float32)
    a = canvas[20:120, 10:110].astype(np.uint16)
    b = canvas[23:123, 70:170].astype(np.uint16)
    M, resp, shift = register.estimate_translation_pair(a, b, 40, "x")
    dx, dy = shift
    assert abs(dy + 3.0) < 0.5
    assert abs(dx) < 0.5
    assert resp > 0.5
    assert M.shape == (2, 3)


def test_photometric_estimator_recovers_gain_offset():
    rng = np.random.default_rng(5)
    ref = (rng.random((64, 64)) * 20000 + 30000).astype(np.float32)
    mov = (ref - 120.0) / 0.9
    g, o = photometric.estimate_gain_offset(ref, mov)
    assert abs(g - 0.9) < 0.01
    assert abs(o - 120.0) < 5.0
