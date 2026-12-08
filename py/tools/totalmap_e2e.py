"""S2-TOTALMAP: 2-lane mesh->bicubic end-to-end accuracy check.

Builds a controlled 512+512-64 = 960x256 two-lane scene with known lens
distortion, rectifies each lane with 33x33 Q8.8 nodes + 16-tap cubic, hard
stitches the overlap, and compares against the exact-coordinate float warp
and the ground-truth canvas.

Usage (from py/):
  uv run python -m tools.totalmap_e2e --mode oracle --check
  uv run python -m tools.totalmap_e2e --mode calibrated --check
  uv run python -m tools.totalmap_e2e --mode calibrated-coarse   # legacy 8x6@38
  uv run python -m tools.totalmap_e2e --mode all
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from golden.hires_ref import (
    hard_seam_weights,
    mesh_bicubic_lane_rtl,
    mesh_coords_rtl,
    stitch_rowbuf_pp_rtl,
)
from hiresbench.arraygen import ArrayConfig, _render_lane, add_point_targets, load_canvas
from hiresbench.calibrate import (
    PRODUCTION_SQUARE,
    PRODUCTION_SX,
    PRODUCTION_SY,
    calibrate_lane,
    eval_mesh_poly,
)
from hiresbench.metrics import peak_preservation, psnr, seam_error_step
from hiresbench.stitch import inverse_radial
from tools.export_mesh_nodes import quantize

ROOT = Path(__file__).resolve().parents[1]
W, H = 512, 256
OV = 64
SEAM = W - OV // 2  # 480, overlap midpoint
GEHLER = ROOT.parent / "datasets" / "raw" / "gehler_shi" / "png"
KERNEL_LANE = ROOT / "data" / "cases" / "C05" / "laneL.bin"
MESH_CALIB = ROOT / "data" / "mesh_nodes" / "calib.json"


def _canvas():
    cfg = ArrayConfig(grid_x=2, grid_y=1, lane_w=W, lane_h=H, overlap=OV, seed=21)
    files = sorted(GEHLER.rglob("*.png")) if GEHLER.exists() else []
    if files:
        canvas = load_canvas(files[0], cfg, black=0.0, white=4095.0)
    else:
        yy, xx = np.mgrid[0:cfg.canvas_h, 0:cfg.canvas_w]
        canvas = (25000 + 6000 * np.sin(xx / 37.0) + 5000 * np.cos(yy / 23.0)
                  + 3000 * np.sin((xx + yy) / 11.0)).clip(0, 65535).astype(np.uint16)
    rng = np.random.default_rng(9001)
    return cfg, *add_point_targets(canvas, rng, cfg, n=12, peak=700.0)


def _scene(cfg, canvas, k_l, k_r):
    ms = [
        np.array([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]),
        np.array([[1.0, 0.0, float(W - OV)], [0.0, 1.0, 0.0]]),
    ]
    return [_render_lane(canvas, cfg, ms[i], k_l[i], k_r[i]) for i in range(2)]


def _node_grid():
    gx = 16 * np.arange(33)[None, :] + np.zeros((33, 1))
    gy = 8 * np.arange(33)[:, None] + np.zeros((1, 33))
    return gx, gy


def _nodes(mode, k1, k2):
    gx, gy = _node_grid()
    if mode == "oracle":
        cx, cy = (W - 1) / 2.0, (H - 1) / 2.0
        ex, ey = inverse_radial(gx, gy, cx, cy, k1, k2, iters=8)
        return quantize(ex), quantize(ey), None
    if mode == "calibrated":
        # Production target: 15x8 squares of 32 px (14x7 inner corners).
        cal = calibrate_lane(k1, k2, ArrayConfig(grid_x=1, grid_y=1, lane_w=W, lane_h=H, overlap=0),
                             square=PRODUCTION_SQUARE, sx=PRODUCTION_SX, sy=PRODUCTION_SY)
        sxq, syq = _nodes_from_calib(cal)
        return sxq, syq, cal
    if mode == "calibrated-coarse":
        # Legacy S2-B target (8x6 squares of 38 px), kept for comparison only.
        cal = calibrate_lane(k1, k2, ArrayConfig(grid_x=1, grid_y=1, lane_w=W, lane_h=H, overlap=0),
                             square=38, sx=8, sy=6)
        sxq, syq = _nodes_from_calib(cal)
        return sxq, syq, cal
    raise ValueError(mode)


def _nodes_from_calib(cal):
    gx, gy = _node_grid()
    ex, ey = eval_mesh_poly(cal, gx, gy)
    return quantize(ex), quantize(ey)


def _lane_metrics(mode, lanes, ks):
    nodes = []
    refs = []
    yy, xx = np.mgrid[0:H, 0:W]
    for lane, (k1, k2) in zip(lanes, ks):
        sxq, syq, cal = _nodes(mode, k1, k2)
        nodes.append((sxq, syq))
        if mode == "oracle":
            cx, cy = (W - 1) / 2.0, (H - 1) / 2.0
            ex, ey = inverse_radial(xx.astype(np.float64), yy.astype(np.float64), cx, cy, k1, k2, 8)
        else:
            ex, ey = eval_mesh_poly(cal, xx.astype(np.float64), yy.astype(np.float64))
        refs.append(cv2.remap(lane, ex.astype(np.float32), ey.astype(np.float32),
                              interpolation=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE))
    outs = [mesh_bicubic_lane_rtl(lane, *node) for lane, node in zip(lanes, nodes)]
    wgt = hard_seam_weights(OV)
    out = stitch_rowbuf_pp_rtl(outs[0], outs[1], wgt)
    ref = stitch_rowbuf_pp_rtl(refs[0], refs[1], wgt)
    return out, ref


def kernel_check():
    """Natural-image kernel check: 8-bit-phase RTL model vs exact float coords."""
    from tools.export_mesh_nodes import load_calib

    if KERNEL_LANE.exists():
        lane = np.frombuffer(KERNEL_LANE.read_bytes(), dtype="<u2").reshape(H, W)
    else:
        lane = np.random.default_rng(20261207).integers(0, 65536, size=(H, W), dtype=np.uint16)
    if MESH_CALIB.exists():
        cal = load_calib(MESH_CALIB)
        sxq, syq = _nodes_from_calib(cal)
    else:
        cal = calibrate_lane(0.02, 0.002, ArrayConfig(grid_x=1, grid_y=1, lane_w=W, lane_h=H, overlap=0),
                             square=PRODUCTION_SQUARE, sx=PRODUCTION_SX, sy=PRODUCTION_SY)
        sxq, syq = _nodes_from_calib(cal)
    out = mesh_bicubic_lane_rtl(lane, sxq, syq)
    # Kernel-only check: use the quantized Q8.8 mesh coordinate field on both
    # sides, so the metric isolates the cubic weights from coordinate error.
    sx_q, sy_q = mesh_coords_rtl(sxq, syq, W, H)
    ref = cv2.remap(lane, (sx_q / 256.0).astype(np.float32), (sy_q / 256.0).astype(np.float32),
                    interpolation=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    mask = np.ones((H, W), dtype=bool)
    mask[:4, :] = mask[-4:, :] = False
    mask[:, :4] = mask[:, -4:] = False
    diff = np.abs(out.astype(np.int64) - ref.astype(np.int64))
    return {
        "psnr_db": float(psnr(out, ref, mask)),
        "p99_9_dn": float(np.percentile(diff[mask], 99.9)),
        "max_dn": int(diff[mask].max()),
    }


def run(mode, cfg, canvas, positions, lanes, ks, kernel):
    out, ref = _lane_metrics(mode, lanes, ks)
    mask = np.ones(canvas.shape, dtype=bool)
    mask[:4, :] = mask[-4:, :] = False
    mask[:, :4] = mask[:, -4:] = False

    e2e_psnr = psnr(out, canvas, mask)
    e2e_seam = seam_error_step(out, canvas, [SEAM], [0])
    e2e_peak = peak_preservation(out, canvas, positions)
    node_psnr = psnr(out, ref, mask)
    diff = np.abs(out.astype(np.int64) - ref.astype(np.int64))
    p999 = float(np.percentile(diff[mask], 99.9))
    maxdiff = int(diff[mask].max())
    seamdiff = seam_error_step(out, ref, [SEAM], [0])
    peakdelta = abs(e2e_peak - peak_preservation(ref, canvas, positions))

    gates = [
        {"name": "kernel_natural_psnr_db", "value": kernel["psnr_db"], "limit": 50.0,
         "pass": bool(kernel["psnr_db"] >= 50.0)},
        {"name": "kernel_natural_p99_9_dn", "value": kernel["p99_9_dn"], "limit": 8.0,
         "pass": bool(kernel["p99_9_dn"] <= 8.0)},
        {"name": "kernel_seam_diff_dn", "value": float(seamdiff), "limit": 1.0,
         "pass": bool(seamdiff <= 1.0)},
        {"name": "kernel_peak_delta", "value": float(peakdelta), "limit": 0.01,
         "pass": bool(peakdelta <= 0.01)},
    ]
    if mode == "oracle":
        gates += [
            {"name": "e2e_psnr_db", "value": float(e2e_psnr), "limit": 55.0, "pass": bool(e2e_psnr >= 55.0)},
            {"name": "e2e_seam_dn", "value": float(e2e_seam), "limit": 10.0, "pass": bool(e2e_seam <= 10.0)},
            {"name": "e2e_peak", "value": float(e2e_peak), "limit": 0.95, "pass": bool(e2e_peak >= 0.95)},
        ]
    else:
        gates += [
            {"name": "e2e_psnr_db", "value": float(e2e_psnr), "limit": 50.0, "pass": bool(e2e_psnr >= 50.0)},
            {"name": "e2e_seam_dn", "value": float(e2e_seam), "limit": 12.0, "pass": bool(e2e_seam <= 12.0)},
            {"name": "e2e_peak", "value": float(e2e_peak), "limit": 0.90, "pass": bool(e2e_peak >= 0.90)},
        ]
    return {
        "mode": mode,
        "e2e": {"psnr_db": float(e2e_psnr), "seam_dn": float(e2e_seam), "peak": float(e2e_peak)},
        "scene_vs_float": {"psnr_db": float(node_psnr), "p99_9_dn": p999, "max_dn": maxdiff,
                           "seam_diff_dn": float(seamdiff), "peak_delta": float(peakdelta)},
        "kernel_natural": kernel,
        "gates": gates,
        "pass": all(g["pass"] for g in gates),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["oracle", "calibrated", "calibrated-coarse", "all"], default="all")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--json", type=Path)
    args = ap.parse_args()

    cfg, canvas, positions = _canvas()
    # Nominal distortion for the gated run; the coarse 8x6@38 target is
    # available via calibrated-coarse for the seam comparison.
    ks = [(0.020, 0.002), (0.022, 0.001)]
    lanes = _scene(cfg, canvas, (ks[0][0], ks[1][0]), (ks[0][1], ks[1][1]))
    kernel = kernel_check()
    modes = ["oracle", "calibrated"] if args.mode == "all" else [args.mode]
    results = [run(m, cfg, canvas, positions, lanes, ks, kernel) for m in modes]
    for r in results:
        print(json.dumps(r, indent=2))
    if args.json:
        args.json.write_text(json.dumps(results, indent=2), encoding="utf-8")
    if args.check and not all(r["pass"] for r in results):
        print("TOTALMAP_E2E_FAIL")
        return 1
    if args.check:
        print("TOTALMAP_E2E_PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
