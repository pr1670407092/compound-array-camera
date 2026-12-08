"""Export Q8.8 mesh node tables from a lens calibration.

Default nodes sit at x = 16*i (i=0..32) and y = 8*j (j=0..32), covering the
512x256 lane exactly.  The .mem values are signed 24-bit two's-complement
source coordinates in Q8.8, matching py/rtl/mesh_bilinear_lane.v.  Use
--lane W H for another resolution; the spacing/nodes/overlap follow the
frozen rule in golden/scaling.py (e.g. 1024x512 -> 32/16, 33x33).

``--identity --phase DX DY`` (or ``--affine``) is the lane-local registration
path: node coordinates are quantize(grid + S) where S is the estimated
displacement of the right lane relative to the left.  Pure --identity is
bit-identical to the historical output.

Usage (from py/):
  uv run python -m tools.export_mesh_nodes --simulate 0.03 0.005 --check
  uv run python -m tools.export_mesh_nodes --oracle 0.03 0.005
  uv run python -m tools.export_mesh_nodes --identity
  uv run python -m tools.export_mesh_nodes --identity --phase 2.9516 1.9999
  uv run python -m tools.export_mesh_nodes --lane 1024 512 --identity
  uv run python -m tools.export_mesh_nodes --calib data/mesh_nodes/calib.json

Production default is a 15x8 checkerboard of 32 px squares (14x7 inner
corners).  Use --square 38 --sx 8 --sy 6 for the legacy coarse target.
In --calib mode the source JSON is copied to OUT/calib.json so the output
directory is self-contained; --affine/--phase are recorded in meta.json.
--calib coefficients are resolution-bound: the normalization uses (W-1)/2,
so recalibrate (or rescale in normalized coordinates) for another lane size.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path

import cv2
import numpy as np

from golden.scaling import lane_scale
from hiresbench.arraygen import ArrayConfig
from hiresbench.calibrate import (
    PRODUCTION_SQUARE,
    PRODUCTION_SX,
    PRODUCTION_SY,
    calibrate_lane,
    eval_mesh_poly,
)
from hiresbench.stitch import inverse_radial

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "data" / "mesh_nodes"
W, H = 512, 256


def _distort_coords(x, y, k1, k2, w=W, h=H):
    x = np.asarray(x, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    cx, cy = (w - 1) / 2.0, (h - 1) / 2.0
    nx = (x - cx) / max(cx, 1.0)
    ny = (y - cy) / max(cy, 1.0)
    r2 = nx * nx + ny * ny
    radial = 1.0 + k1 * r2 + k2 * r2 * r2
    return cx + (x - cx) * radial, cy + (y - cy) * radial


def _inverse_distort_coords(x, y, k1, k2, w=W, h=H, iters=8):
    """True inverse radial map: ideal coordinate -> observed source coordinate."""
    cx, cy = (w - 1) / 2.0, (h - 1) / 2.0
    return inverse_radial(x, y, cx, cy, k1, k2, iters=iters)


def _grid_nodes(w=W, h=H):
    sc = lane_scale(w, h)
    return sc.sx * np.arange(sc.nx)[None, :], sc.sy * np.arange(sc.ny)[:, None]


def quantize(coords):
    return np.rint(np.asarray(coords) * 256).astype(np.int64)


def apply_affine(x, y, affine=None, phase=(0.0, 0.0)):
    """Compose an optional 2x3 affine and a translation in ideal-lane coords."""
    x = np.asarray(x, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    if affine is not None:
        a = np.asarray(affine, dtype=np.float64).reshape(2, 3)
        x, y = a[0, 0] * x + a[0, 1] * y + a[0, 2], a[1, 0] * x + a[1, 1] * y + a[1, 2]
    return x + float(phase[0]), y + float(phase[1])


def nodes_from_calib(calib, affine=None, phase=(0.0, 0.0), w=W, h=H):
    gx, gy = _grid_nodes(w, h)
    nx, ny = gx.shape[1], gy.shape[0]
    u = gx + np.zeros((ny, 1))
    v = gy + np.zeros((1, nx))
    u, v = apply_affine(u, v, affine, phase)
    sx, sy = eval_mesh_poly(calib, u, v)
    return quantize(sx), quantize(sy)


def oracle_nodes(k1, k2, w=W, h=H):
    gx, gy = _grid_nodes(w, h)
    nx, ny = gx.shape[1], gy.shape[0]
    sx, sy = _inverse_distort_coords(gx + np.zeros((ny, 1)), gy + np.zeros((1, nx)),
                                     k1, k2, w, h)
    return quantize(sx), quantize(sy)


def identity_nodes(w=W, h=H):
    gx, gy = _grid_nodes(w, h)
    sx = np.broadcast_to(gx * 256, gy.shape[0:1] + gx.shape[1:]).astype(np.int64)
    sy = np.broadcast_to(gy * 256, gy.shape[0:1] + gx.shape[1:]).astype(np.int64)
    return sx, sy


def identity_affine_nodes(affine=None, phase=(0.0, 0.0), w=W, h=H):
    """quantize(grid + affine/phase): lane-local registration node table."""
    gx, gy = _grid_nodes(w, h)
    nx, ny = gx.shape[1], gy.shape[0]
    u, v = apply_affine(gx + np.zeros((ny, 1)), gy + np.zeros((1, nx)), affine, phase)
    return quantize(u), quantize(v)


def save_s24(path, arr):
    with open(path, "w", encoding="ascii") as f:
        for v in np.asarray(arr).reshape(-1):
            f.write(f"{int(v) & 0xFFFFFF:06x}\n")


def load_calib(path):
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    d["coef"] = np.asarray(d["coef"], dtype=np.float64)
    d["shape"] = tuple(d["shape"])
    return d


def save_calib(path, calib):
    d = {
        "version": 1,
        "degree": int(calib["degree"]),
        "shape": list(calib["shape"]),
        "cx": float(calib["cx"]),
        "cy": float(calib["cy"]),
        "coef": np.asarray(calib["coef"], dtype=np.float64).tolist(),
        "rms": float(calib["rms"]) if "rms" in calib else None,
        "source": {k: calib[k] for k in ("k1", "k2", "square", "sx", "sy", "n_corners") if k in calib},
    }
    Path(path).write_text(json.dumps(d, indent=2), encoding="utf-8")


def node_bilinear(sxq, syq, w=W, h=H):
    sc = lane_scale(w, h)
    ys, xs = np.mgrid[0:h, 0:w]
    gx = xs >> sc.shift_x
    gy = ys >> sc.shift_y
    fx = (xs & (sc.sx - 1)).astype(np.float64)
    fy = (ys & (sc.sy - 1)).astype(np.float64)
    sx00 = sxq[gy, gx] / 256.0
    sx01 = sxq[gy, gx + 1] / 256.0
    sx10 = sxq[gy + 1, gx] / 256.0
    sx11 = sxq[gy + 1, gx + 1] / 256.0
    sy00 = syq[gy, gx] / 256.0
    sy01 = syq[gy, gx + 1] / 256.0
    sy10 = syq[gy + 1, gx] / 256.0
    sy11 = syq[gy + 1, gx + 1] / 256.0
    wx, wy = sc.sx - fx, sc.sy - fy
    denom = float(sc.sx * sc.sy)
    sx = ((sx00 * wx + sx01 * fx) * wy + (sx10 * wx + sx11 * fx) * fy) / denom
    sy = ((sy00 * wx + sy01 * fx) * wy + (sy10 * wx + sy11 * fx) * fy) / denom
    return sx, sy


def _psnr(a, b):
    d = np.asarray(a, dtype=np.float64) - np.asarray(b, dtype=np.float64)
    mse = float(np.mean(d * d))
    return 10.0 * np.log10(65535.0**2 / max(mse, 1e-30))


def check_nodes(exact_sx, exact_sy, sxq, syq, lane=None, w=W, h=H):
    ys, xs = np.mgrid[0:h, 0:w]
    sx, sy = node_bilinear(sxq, syq, w, h)
    err = np.hypot(sx - exact_sx, sy - exact_sy)
    p99 = float(np.percentile(err, 99))
    mx = float(np.max(err))
    res = {"p99_px": p99, "max_px": mx}
    if lane is not None:
        lane = np.asarray(lane, dtype=np.uint16)
        ref = cv2.remap(lane, exact_sx.astype(np.float32), exact_sy.astype(np.float32),
                        interpolation=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
        got = cv2.remap(lane, sx.astype(np.float32), sy.astype(np.float32),
                        interpolation=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
        sl = (slice(4, -4), slice(4, -4))
        res["e2e_psnr_db"] = _psnr(ref[sl], got[sl])
    return res


def _lane_image(w=W, h=H):
    p = ROOT / "data" / "cases" / "C05" / "laneL.bin"
    if p.exists() and (w, h) == (W, H):
        return np.frombuffer(p.read_bytes(), dtype="<u2").reshape(H, W)
    rng = np.random.default_rng(20261207)
    return rng.integers(0, 65536, size=(h, w), dtype=np.uint16)


def main():
    ap = argparse.ArgumentParser()
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--calib", type=Path)
    src.add_argument("--simulate", nargs=2, type=float, metavar=("K1", "K2"))
    src.add_argument("--oracle", nargs=2, type=float, metavar=("K1", "K2"))
    src.add_argument("--identity", action="store_true")
    ap.add_argument("--outdir", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--lane", nargs=2, type=int, default=(W, H), metavar=("W", "H"),
                    help="lane resolution (default 512 256)")
    ap.add_argument("--square", type=int, default=PRODUCTION_SQUARE)
    ap.add_argument("--sx", type=int, default=PRODUCTION_SX, help="checker squares across")
    ap.add_argument("--sy", type=int, default=PRODUCTION_SY, help="checker squares down")
    ap.add_argument("--degree", type=int, default=3)
    ap.add_argument("--affine", nargs=6, type=float, metavar=("A00", "A01", "A02", "A10", "A11", "A12"),
                    help="phase/ECC affine in ideal-lane coords, applied before calibration")
    ap.add_argument("--phase", nargs=2, type=float, default=(0.0, 0.0), metavar=("DX", "DY"))
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()

    out = args.outdir
    out.mkdir(parents=True, exist_ok=True)
    lw, lh = int(args.lane[0]), int(args.lane[1])
    sc = lane_scale(lw, lh)
    calib = None
    if args.calib:
        calib = load_calib(args.calib)
        dst_calib = out / "calib.json"
        if Path(args.calib).resolve() != dst_calib.resolve():
            shutil.copyfile(args.calib, dst_calib)
        sxq, syq = nodes_from_calib(calib, args.affine, args.phase, lw, lh)
        yy, xx = np.mgrid[0:lh, 0:lw]
        u, v = apply_affine(xx, yy, args.affine, args.phase)
        exact_sx, exact_sy = eval_mesh_poly(calib, u, v)
        mode = "calibrated"
    elif args.simulate:
        k1, k2 = args.simulate
        cfg = ArrayConfig(grid_x=1, grid_y=1, lane_w=lw, lane_h=lh, overlap=0)
        calib = calibrate_lane(k1, k2, cfg, square=args.square, sx=args.sx, sy=args.sy,
                               degree=args.degree)
        calib["square"] = args.square
        calib["sx"] = args.sx
        calib["sy"] = args.sy
        save_calib(out / "calib.json", calib)
        sxq, syq = nodes_from_calib(calib, args.affine, args.phase, lw, lh)
        yy, xx = np.mgrid[0:lh, 0:lw]
        u, v = apply_affine(xx, yy, args.affine, args.phase)
        exact_sx, exact_sy = eval_mesh_poly(calib, u, v)
        mode = "calibrated"
    elif args.oracle:
        k1, k2 = args.oracle
        sxq, syq = oracle_nodes(k1, k2, lw, lh)
        exact_sx, exact_sy = _inverse_distort_coords(
            *np.meshgrid(np.arange(lw), np.arange(lh)), k1, k2, lw, lh)
        mode = "oracle"
    else:
        has_affine = args.affine is not None or any(float(v) != 0.0 for v in args.phase)
        if has_affine:
            sxq, syq = identity_affine_nodes(args.affine, args.phase, lw, lh)
            yy, xx = np.mgrid[0:lh, 0:lw]
            exact_sx, exact_sy = apply_affine(xx, yy, args.affine, args.phase)
            mode = "identity+affine"
        else:
            sxq, syq = identity_nodes(lw, lh)
            exact_sx, exact_sy = np.meshgrid(np.arange(lw), np.arange(lh))
            exact_sx = exact_sx.astype(np.float64)
            exact_sy = exact_sy.astype(np.float64)
            mode = "identity"

    save_s24(out / "sx33q.mem", sxq)
    save_s24(out / "sy33q.mem", syq)
    meta = {
        "mode": mode,
        "shape": [lh, lw],
        "nodes": [sc.ny, sc.nx],
        "spacing": [sc.sy, sc.sx],
        "format": "signed Q8.8 24-bit",
        "scale": {
            "sx": sc.sx, "sy": sc.sy, "shift_x": sc.shift_x, "shift_y": sc.shift_y,
            "nx": sc.nx, "ny": sc.ny, "overlap": sc.overlap, "vover": sc.vover,
            "xw": sc.xw, "yw": sc.yw, "aw": sc.aw, "nw": sc.nw,
            "wout": sc.wout, "hout": sc.hout,
        },
        "sha256": {
            "sx": hashlib.sha256((out / "sx33q.mem").read_bytes()).hexdigest(),
            "sy": hashlib.sha256((out / "sy33q.mem").read_bytes()).hexdigest(),
        },
    }
    if calib is not None:
        rms = calib.get("rms")
        meta["calib_rms_px"] = float(rms) if rms is not None else None
        meta["reproduce_from"] = "calib.json"
        if args.affine is not None:
            meta["affine"] = [float(v) for v in args.affine]
        if any(float(v) != 0.0 for v in args.phase):
            meta["phase"] = [float(v) for v in args.phase]
        # Reload the serialized coefficients and confirm identical nodes.
        out_calib = out / "calib.json"
        again = nodes_from_calib(load_calib(out_calib), args.affine, args.phase,
                                 lw, lh) if out_calib.exists() else None
        if again is not None:
            meta["calib_json_reproducible"] = bool(np.array_equal(again[0], sxq) and np.array_equal(again[1], syq))
    elif mode == "identity+affine":
        if args.affine is not None:
            meta["affine"] = [float(v) for v in args.affine]
        meta["phase"] = [float(v) for v in args.phase]
    (out / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    print(f"wrote {out} mode={mode} lane={lw}x{lh} nodes={sc.nx}x{sc.ny} spacing={sc.sx}/{sc.sy}")
    if args.check:
        lane = None if mode == "identity" else _lane_image(lw, lh)
        res = check_nodes(exact_sx, exact_sy, sxq, syq, lane, lw, lh)
        if mode == "identity":
            idn = identity_nodes(lw, lh)
            res["identity_exact"] = bool(np.array_equal(sxq, idn[0]) and
                                         np.array_equal(syq, idn[1]))
        print(json.dumps(res, indent=2))
        ok = res["p99_px"] <= 0.05 and res["max_px"] <= 0.2
        if "e2e_psnr_db" in res:
            ok = ok and res["e2e_psnr_db"] >= 50.0
        if mode == "identity":
            ok = ok and res["identity_exact"]
        if not ok:
            print("MESH_NODES_FAIL")
            return 1
        print("MESH_NODES_PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
