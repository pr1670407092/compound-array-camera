"""Offline accuracy/resource check for the frozen 4096x4096 scaling rule.

Python only (no RTL, no bitstream).  Builds the 65x65 Q8.8 node table from an
analytic inverse-radial lens model, reconstructs the per-pixel source
coordinate with the same Q8.8 bilinear arithmetic as mesh_bilinear_lane.v
(evaluated on a regular sample grid), and reports p99/max coordinate error.

Usage (from py/):
  uv run python -m tools.res_scale_check --lane 4096 4096
  uv run python -m tools.res_scale_check --lane 4096 4096 --k1 0.045

Writes py/data/mesh_nodes/res_scale_4096.json (or OUT for another --lane).
Gates: p99 <= 0.10 px, max <= 0.20 px (primary 65x65@64).  If a 0.05 px p99
is required, the documented fallback is 129x129 nodes at 32 px.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from golden.scaling import lane_scale, resource_bits
from hiresbench.stitch import inverse_radial

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "mesh_nodes"

P99_GATE = 0.10
MAX_GATE = 0.20


def _nodes(scale, k1, k2):
    """Inverse-radial source coordinates at the ideal node grid (Q8.8)."""
    gx = scale.sx * np.arange(scale.nx)[None, :]
    gy = scale.sy * np.arange(scale.ny)[:, None]
    gx = gx + np.zeros((scale.ny, 1))
    gy = gy + np.zeros((1, scale.nx))
    cx, cy = (scale.w - 1) / 2.0, (scale.h - 1) / 2.0
    sx, sy = inverse_radial(gx, gy, cx, cy, k1, k2)
    return np.rint(sx * 256).astype(np.int64), np.rint(sy * 256).astype(np.int64)


def _reconstruct(sxq, syq, xs, ys, sx, sy):
    """mesh_bilinear_lane.v coordinate interpolation, evaluated at samples."""
    shift_x = sx.bit_length() - 1
    shift_y = sy.bit_length() - 1
    gx = xs >> shift_x
    gy = ys >> shift_y
    fxv = xs & (sx - 1)
    fyv = ys & (sy - 1)

    sx00 = sxq[gy, gx]
    sx01 = sxq[gy, gx + 1]
    sx10 = sxq[gy + 1, gx]
    sx11 = sxq[gy + 1, gx + 1]
    sy00 = syq[gy, gx]
    sy01 = syq[gy, gx + 1]
    sy10 = syq[gy + 1, gx]
    sy11 = syq[gy + 1, gx + 1]

    wxs = sx - fxv
    wys = sy - fyv
    shift = shift_x + shift_y
    topx = (sx00 * wxs + sx01 * fxv) * wys + (sx10 * wxs + sx11 * fxv) * fyv
    topy = (sy00 * wxs + sy01 * fxv) * wys + (sy10 * wxs + sy11 * fxv) * fyv
    return (topx >> shift) / 256.0, (topy >> shift) / 256.0


def run(w=4096, h=4096, k1=0.03, k2=0.005, samples_per_cell=8, outdir=OUT):
    sc = lane_scale(w, h)
    sxq, syq = _nodes(sc, k1, k2)

    step_x = max(sc.sx // samples_per_cell, 1)
    step_y = max(sc.sy // samples_per_cell, 1)
    xs = np.arange(0, w, step_x, dtype=np.int64)
    ys = np.arange(0, h, step_y, dtype=np.int64)
    if xs[-1] != w - 1:
        xs = np.append(xs, w - 1)
    if ys[-1] != h - 1:
        ys = np.append(ys, h - 1)
    gxs, gys = np.meshgrid(xs, ys)

    cx, cy = (w - 1) / 2.0, (h - 1) / 2.0
    ex, ey = inverse_radial(gxs.astype(np.float64), gys.astype(np.float64), cx, cy, k1, k2)
    rx, ry = _reconstruct(sxq, syq, gxs, gys, sc.sx, sc.sy)
    err = np.hypot(rx - ex, ry - ey)
    p99 = float(np.percentile(err, 99))
    mx = float(np.max(err))

    res = {
        "lane": [w, h],
        "scale": sc.as_dict(),
        "model": {"kind": "inverse_radial", "k1": float(k1), "k2": float(k2)},
        "samples": int(gxs.size),
        "samples_per_cell": int(samples_per_cell),
        "p99_px": p99,
        "max_px": mx,
        "gates": {"p99_px": P99_GATE, "max_px": MAX_GATE},
        "pass": bool(p99 <= P99_GATE and mx <= MAX_GATE),
        "resource_bits": resource_bits(sc),
        "fallback": "129x129 nodes at 32 px if a 0.05 px p99 gate is required",
        "bitstream": "not attempted (frame ROM ~7282 RAMB36/lane; topbuf 441)",
    }
    outdir.mkdir(parents=True, exist_ok=True)
    name = f"res_scale_{w}x{h}.json" if (w, h) != (4096, 4096) else "res_scale_4096.json"
    (outdir / name).write_text(json.dumps(res, indent=2), encoding="utf-8")
    return res, outdir / name


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--lane", nargs=2, type=int, default=(4096, 4096), metavar=("W", "H"))
    ap.add_argument("--k1", type=float, default=0.03)
    ap.add_argument("--k2", type=float, default=0.005)
    ap.add_argument("--samples-per-cell", type=int, default=8)
    ap.add_argument("--outdir", type=Path, default=OUT)
    args = ap.parse_args(argv)

    res, path = run(args.lane[0], args.lane[1], args.k1, args.k2,
                    args.samples_per_cell, args.outdir)
    print(json.dumps({k: res[k] for k in ("lane", "p99_px", "max_px", "pass")}, indent=2))
    print(f"wrote {path}")
    if not res["pass"]:
        print("RES_SCALE_FAIL")
        return 1
    print("RES_SCALE_PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
