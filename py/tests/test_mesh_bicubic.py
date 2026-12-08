"""S2-TOTALMAP: mesh Q8.8 -> 16-tap cubic kernel checks."""

from pathlib import Path

import cv2
import numpy as np

from golden.hires_ref import (
    bicubic_weight_table,
    mesh_bicubic_lane_rtl,
    mesh_coords_rtl,
)
from tools.export_mesh_nodes import identity_nodes, load_calib, nodes_from_calib

ROOT = Path(__file__).resolve().parents[1]
W, H = 512, 256


def _lane():
    p = ROOT / "data" / "cases" / "C05" / "laneL.bin"
    return np.frombuffer(p.read_bytes(), dtype="<u2").reshape(H, W)


def test_identity_mesh_reproduces_lane():
    img = _lane()
    sxq, syq = identity_nodes()
    out = mesh_bicubic_lane_rtl(img, sxq, syq)
    assert np.array_equal(out, img)


def test_weight_table_phase_zero():
    wt = bicubic_weight_table()
    assert wt.shape == (256, 4)
    assert np.array_equal(wt[0], np.array([0, 65536, 0, 0]))


def test_natural_kernel_accuracy():
    img = _lane()
    cal = load_calib(ROOT / "data" / "mesh_nodes" / "calib.json")
    sxq, syq = nodes_from_calib(cal)
    out = mesh_bicubic_lane_rtl(img, sxq, syq)
    sx_q, sy_q = mesh_coords_rtl(sxq, syq, W, H)
    ref = cv2.remap(
        img,
        (sx_q / 256.0).astype(np.float32),
        (sy_q / 256.0).astype(np.float32),
        interpolation=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REPLICATE,
    )
    mask = np.ones((H, W), dtype=bool)
    mask[:4, :] = mask[-4:, :] = False
    mask[:, :4] = mask[:, -4:] = False
    diff = np.abs(out.astype(np.int64) - ref.astype(np.int64))[mask]
    mse = float(np.mean(diff.astype(np.float64) ** 2))
    psnr = 10.0 * np.log10(65535.0**2 / max(mse, 1e-30))
    assert psnr >= 50.0
    assert float(np.percentile(diff, 99.9)) <= 8.0


def test_oracle_e2e_gates():
    from tools.totalmap_e2e import _canvas, _scene, kernel_check, run

    cfg, canvas, positions = _canvas()
    ks = [(0.020, 0.002), (0.022, 0.001)]
    lanes = _scene(cfg, canvas, (ks[0][0], ks[1][0]), (ks[0][1], ks[1][1]))
    res = run("oracle", cfg, canvas, positions, lanes, ks, kernel_check())
    assert res["pass"], res
