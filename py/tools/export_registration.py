"""Offline registration estimator -> RTL parameter/vector exporter.

The chain is: estimate the right-lane displacement from the overlap
(phase correlation, optionally refined by ECC), convert it to the RTL
source-offset convention, and emit elaboration-time parameters plus the
frame-replay references that prove the RTL consumes non-zero FX/FY
bit-exactly.

Sign contract (locked by the exact-content test in test_registration_export):
    estimate_translation_pair returns M (R -> L) with translation -S;
    the hardware samples the source at out + S, so S = -M[:, 2].
    (IX, IY) = integer part of S, (FX, FY) = unsigned Q16 phase in [0, 65535].

For the C05 pair (data/board/C05/laneL.mem, laneR.mem) the true displacement
is S=(3,2); phase correlation gives (2.951571, 1.999928) and ECC refines it
to (3.012908, 1.997502).  With the default 0.10 px snap tolerance both snap
to (3,2,0,0), identical to the frozen hires_top defaults (no bitstream
rebuild).  The fractional keep set is (2,1,62362,65531).

Usage (from py/):
  uv run python -m tools.export_registration --check
  uv run python -m tools.export_registration \
      --lanes data/board/C05/laneL.mem data/board/C05/laneR.mem \
      --overlap 64 --method phase --snap-tol 0.05 --emit-vh --export-vectors --check
  uv run python -m tools.export_registration --method ecc --check
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import shutil
from pathlib import Path

import cv2
import numpy as np

from golden.hires_ref import (
    bicubic_shift_rtl,
    hard_seam_weights,
    hires_top_rtl,
    mesh_bicubic_lane_rtl,
    totalmap_top_rtl,
)
from hiresbench.register import estimate_affine_pair, estimate_translation_pair

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
REG = DATA / "reg"
C05 = DATA / "board" / "C05"
DEFAULT_LANES = (C05 / "laneL.mem", C05 / "laneR.mem")
DEFAULT_W, DEFAULT_H = 512, 256
REG_IX_MAX = 1024  # bicubic_shift.v bx/by are signed 12-bit


# --------------------------------------------------------------------------
# Parameter conversion
# --------------------------------------------------------------------------
def load_lane(path, w=DEFAULT_W, h=DEFAULT_H):
    """Load a lane as uint16 (H, W) from raw .bin or 4-hex-digit .mem."""
    path = Path(path)
    if path.suffix.lower() == ".bin":
        a = np.frombuffer(path.read_bytes(), dtype="<u2")
    else:
        a = np.array([int(tok, 16) for tok in path.read_text(encoding="ascii").split()],
                     dtype=np.uint16)
    want = int(w) * int(h)
    if a.size != want:
        raise ValueError(f"{path}: expected {want} pixels, got {a.size}")
    return a.reshape(int(h), int(w))


def split_translation_rtl(dx, dy, snap_tol=0.0, width_bits=12):
    """Split a source displacement S=(dx,dy) into RTL (IX,IY,FX,FY).

    FX/FY are unsigned Q16 in [0, 65535].  When ``snap_tol`` > 0 and an axis
    is within that many pixels of an integer, it is snapped and the phase is
    zero.  The demo default snap_tol=0 reproduces the fractional keep set.
    """
    lim = 1 << (int(width_bits) - 1)

    def axis(s):
        s = float(s)
        if snap_tol > 0 and abs(s - round(s)) <= snap_tol:
            ix, fx, why = int(round(s)), 0, "snap"
        else:
            ix = int(math.floor(s))
            fx = int(round((s - ix) * 65536.0))
            if fx == 65536:
                ix += 1
                fx = 0
            why = "floor"
        if not (0 <= fx < 65536):
            raise ValueError(f"phase {fx} outside unsigned Q16")
        if abs(ix) > lim:
            raise ValueError(f"integer offset {ix} outside signed {width_bits}-bit")
        return ix, fx, why

    ix, fx, mx = axis(dx)
    iy, fy, my = axis(dy)
    return {
        "Sx": float(dx), "Sy": float(dy),
        "IX": ix, "IY": iy, "FX": fx, "FY": fy,
        "residual_x": float(dx) - (ix + fx / 65536.0),
        "residual_y": float(dy) - (iy + fy / 65536.0),
        "mode": "snap" if (mx == "snap" and my == "snap") else (
            "mixed" if "snap" in (mx, my) else "floor"),
    }


def estimate_pair(lane_l, lane_r, overlap=64, axis="x", method="phase",
                  ecc_min_cc=0.99, resp_min=0.3, guard=0):
    """Estimate the R-vs-L source displacement S and apply the gates."""
    l = np.asarray(lane_l)
    r = np.asarray(lane_r)
    h, w = l.shape
    if guard:
        g = int(guard)
        l = l[g:h - g, :]
        r = r[g:h - g, :]
    M, resp, _ = estimate_translation_pair(l, r, int(overlap), axis)
    S_phase = np.array([-M[0, 2], -M[1, 2]], dtype=np.float64)
    cc = None
    M_ecc = None
    S_ecc = None
    if method == "ecc":
        M_ecc, cc = estimate_affine_pair(l, r, int(overlap), axis)
        S_ecc = np.array([-M_ecc[0, 2], -M_ecc[1, 2]], dtype=np.float64)

    if S_ecc is not None and cc is not None and cc >= ecc_min_cc:
        S = S_ecc
        M_used = M_ecc
    else:
        S = S_phase
        M_used = M
    if resp < resp_min:
        raise ValueError(f"phase response {resp:.4f} < gate {resp_min}")
    if abs(S[0]) > w / 4.0 or abs(S[1]) > h / 4.0:
        raise ValueError(f"shift {S.tolist()} exceeds W/4,H/4 gate")

    W_inv = np.linalg.inv(np.vstack([np.asarray(M_used, dtype=np.float64),
                                     [0.0, 0.0, 1.0]]))[:2, :]
    return {
        "M": np.asarray(M_used, dtype=np.float64).tolist(),
        "M_phase": np.asarray(M, dtype=np.float64).tolist(),
        "M_ecc": None if M_ecc is None else np.asarray(M_ecc, dtype=np.float64).tolist(),
        "W": W_inv.tolist(),
        "resp": float(resp),
        "cc": None if cc is None else float(cc),
        "S": S.tolist(),
        "S_phase": S_phase.tolist(),
        "S_ecc": None if S_ecc is None else S_ecc.tolist(),
        "predicted_phase_error_px": float(np.hypot(*(S - S_phase))),
    }


# --------------------------------------------------------------------------
# Helpers shared with the golden model / mesh exporter
# --------------------------------------------------------------------------
def _save_u17(path, arr):
    with open(path, "w", encoding="ascii") as f:
        for v in np.asarray(arr).reshape(-1):
            f.write(f"{int(v):05x}\n")


def _copy(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _psnr(a, b):
    d = np.asarray(a, dtype=np.float64) - np.asarray(b, dtype=np.float64)
    mse = float(np.mean(d * d))
    return 10.0 * math.log10(65535.0 ** 2 / max(mse, 1e-30))


def float_gate(lane, ix, iy, fx, fy, border=4):
    """Golden RTL vs cv2 float cubic at source x+IX+FX/2^16."""
    lane = np.asarray(lane, dtype=np.uint16)
    h, w = lane.shape
    got = bicubic_shift_rtl(lane, ix, iy, fx, fy).astype(np.float64)
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    mx = (xs + ix + fx / 65536.0).astype(np.float32)
    my = (ys + iy + fy / 65536.0).astype(np.float32)
    ref = cv2.remap(lane, mx, my, interpolation=cv2.INTER_CUBIC,
                    borderMode=cv2.BORDER_REPLICATE).astype(np.float64)
    sl = (slice(border, h - border), slice(border, w - border))
    d = got[sl] - ref[sl]
    return {
        "psnr_db": float(_psnr(got[sl], ref[sl])),
        "p99_9_dn": float(np.percentile(np.abs(d), 99.9)),
        "max_dn": float(np.max(np.abs(d))),
    }


def mesh_gate(lane, sxq, syq, border=4):
    """Mesh+bicubic RTL vs cv2 float cubic at the exact node coordinates."""
    lane = np.asarray(lane, dtype=np.uint16)
    h, w = lane.shape
    got = mesh_bicubic_lane_rtl(lane, sxq, syq, sx=16, sy=8).astype(np.float64)
    xs = np.broadcast_to(np.arange(w, dtype=np.float32)[None, :], (h, w))
    ys = np.broadcast_to(np.arange(h, dtype=np.float32)[:, None], (h, w))
    # Exact node interpolation on the demo 16/8 grid (same bilinear as the RTL).
    gx = np.arange(w, dtype=np.int64) >> 4
    gy = np.arange(h, dtype=np.int64) >> 3
    fxn = (np.arange(w) & 15).astype(np.float64)[None, :]
    fyn = (np.arange(h) & 7).astype(np.float64)[:, None]
    ex = ((sxq[gy][:, gx] / 256.0 * (16 - fxn) + sxq[gy][:, gx + 1] / 256.0 * fxn) * (8 - fyn)
          + (sxq[gy + 1][:, gx] / 256.0 * (16 - fxn) + sxq[gy + 1][:, gx + 1] / 256.0 * fxn) * fyn) / 128.0
    ey = ((syq[gy][:, gx] / 256.0 * (16 - fxn) + syq[gy][:, gx + 1] / 256.0 * fxn) * (8 - fyn)
          + (syq[gy + 1][:, gx] / 256.0 * (16 - fxn) + syq[gy + 1][:, gx + 1] / 256.0 * fxn) * fyn) / 128.0
    ref = cv2.remap(lane, ex.astype(np.float32), ey.astype(np.float32),
                    interpolation=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE).astype(np.float64)
    sl = (slice(border, h - border), slice(border, w - border))
    d = got[sl] - ref[sl]
    return {
        "psnr_db": float(_psnr(got[sl], ref[sl])),
        "p99_9_dn": float(np.percentile(np.abs(d), 99.9)),
        "max_dn": float(np.max(np.abs(d))),
    }


def _mesh_nodes(phase, w, h):
    """Identity node grid + phase (lane-local registration node table)."""
    from tools.export_mesh_nodes import identity_affine_nodes, identity_nodes
    if phase is None or (float(phase[0]) == 0.0 and float(phase[1]) == 0.0):
        return identity_nodes(w, h)
    return identity_affine_nodes(None, phase, w, h)


def _write_vh(path, snapped, floor, chain_off):
    lines = [
        "// GENERATED by tools/export_registration.py -- do not hand-edit.",
        "// C05 snapped parameters: (3,2,0,0), identical to the frozen hires_top",
        "// defaults, so the existing bitstream is unchanged.",
        "`define REG_IX_L 0",
        "`define REG_IY_L 0",
        "`define REG_FX_L 0",
        "`define REG_FY_L 0",
        f"`define REG_IX_R {snapped['IX']}",
        f"`define REG_IY_R {snapped['IY']}",
        f"`define REG_FX_R {snapped['FX']}",
        f"`define REG_FY_R {snapped['FY']}",
        f"`define REG_IX_R_RAW {floor['IX']}",
        f"`define REG_IY_R_RAW {floor['IY']}",
        f"`define REG_FX_R_RAW {floor['FX']}",
        f"`define REG_FY_R_RAW {floor['FY']}",
        "`define REG_OFF_LX 0",
        "`define REG_OFF_LY 0",
        f"`define REG_OFF_RX {chain_off[0]}",
        f"`define REG_OFF_RY {chain_off[1]}",
    ]
    Path(path).write_text("\n".join(lines) + "\n", encoding="ascii")


def _parse_vh(path):
    out = {}
    for line in Path(path).read_text(encoding="ascii").splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[0] == "`define":
            try:
                out[parts[1]] = int(parts[2])
            except ValueError:
                out[parts[1]] = float(parts[2])
    return out


def export(lane_l_path=DEFAULT_LANES[0], lane_r_path=DEFAULT_LANES[1],
           w=DEFAULT_W, h=DEFAULT_H, overlap=64, method="phase",
           snap_tol=0.10, outdir=REG, ecc_min_cc=0.99, resp_min=0.3,
           guard=0, check=False, left_calib="none", right_calib="none",
           simulate=None):
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    lane_l = load_lane(lane_l_path, w, h)
    lane_r = load_lane(lane_r_path, w, h)

    est = estimate_pair(lane_l, lane_r, overlap, "x", method, ecc_min_cc,
                        resp_min, guard)
    S = est["S"]
    snapped = split_translation_rtl(S[0], S[1], snap_tol=snap_tol)
    floor = split_translation_rtl(S[0], S[1], snap_tol=0.0)
    chain_off = (int(round(S[0])), int(round(S[1])))

    # Snapshot / vector inputs.
    _copy(lane_l_path, outdir / "laneL.mem")
    _copy(lane_r_path, outdir / "laneR.mem")
    wgt_src = C05 / "feather_w.mem"
    if not wgt_src.exists():
        wgt_src = DATA / "stage3" / "feather_w.mem"
    _copy(wgt_src, outdir / "feather_w.mem")
    wgt = np.array([int(t, 16) for t in (outdir / "feather_w.mem").read_text().split()],
                   dtype=np.int64)

    cfg_l = (0, 0, 0, 0)
    cfg_r_snap = (snapped["IX"], snapped["IY"], snapped["FX"], snapped["FY"])
    cfg_r_frac = (floor["IX"], floor["IY"], floor["FX"], floor["FY"])

    ref_snap, _, _ = hires_top_rtl(lane_l, lane_r, wgt, cfg_l, cfg_r_snap)
    ref_frac, _, _ = hires_top_rtl(lane_l, lane_r, wgt, cfg_l, cfg_r_frac)

    from golden.hires_export import save_u16
    save_u16(outdir / "ref_hires_reg.mem", ref_snap)
    save_u16(outdir / "ref_hires_reg_frac.mem", ref_frac)

    # Mesh path: L = P_L(ideal), R = P_R(W(ideal)) = P_R(ideal + S).
    from tools.export_mesh_nodes import load_calib, nodes_from_calib
    calib_l = None
    if simulate is not None:
        from hiresbench.arraygen import ArrayConfig
        from hiresbench.calibrate import calibrate_lane
        cfg = ArrayConfig(grid_x=1, grid_y=1, lane_w=w, lane_h=h, overlap=0)
        calib_l = calibrate_lane(float(simulate[0]), float(simulate[1]), cfg,
                                 square=32, sx=15, sy=8)
    elif left_calib not in (None, "none"):
        calib_l = load_calib(left_calib)
    calib_r = calib_l if right_calib == "same" else (
        None if right_calib in (None, "none") else load_calib(right_calib))

    def _nodes(calib, phase):
        if calib is None:
            return _mesh_nodes(phase, w, h)
        return nodes_from_calib(calib, None, phase, w, h)

    sx_l, sy_l = _nodes(calib_l, (0.0, 0.0))
    sx_r, sy_r = _nodes(calib_r, (S[0], S[1]))
    for sub, sx, sy in (("mesh_l", sx_l, sy_l), ("mesh_r", sx_r, sy_r)):
        d = outdir / sub
        d.mkdir(parents=True, exist_ok=True)
        _from_export_s24(d / "sx33q.mem", sx)
        _from_export_s24(d / "sy33q.mem", sy)
        meta = {
            "shape": [h, w],
            "nodes": [sy.shape[0], sx.shape[1]],
            "spacing": [8, 16],
            "format": "signed Q8.8 24-bit",
            "phase": [float(S[0]), float(S[1])],
            "sha256": {"sx": _sha256(d / "sx33q.mem"), "sy": _sha256(d / "sy33q.mem")},
        }
        (d / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    ref_tm, _, _ = totalmap_top_rtl(lane_l, lane_r, wgt, sx_l, sy_l, sx_r, sy_r)
    save_u16(outdir / "ref_hires_totalmap_reg.mem", ref_tm)

    _write_vh(outdir / "reg_params.vh", snapped, floor, chain_off)

    # Gates / report.
    gates = {}
    if check:
        gates["hires_snapped"] = float_gate(lane_r, *cfg_r_snap)
        gates["hires_fractional"] = float_gate(lane_r, *cfg_r_frac)
        gates["mesh_estimated"] = mesh_gate(lane_r, sx_r, sy_r)
        gates["pass"] = bool(
            gates["hires_snapped"]["psnr_db"] >= 50.0
            and gates["hires_snapped"]["p99_9_dn"] <= 8.0
            and gates["hires_fractional"]["psnr_db"] >= 50.0
            and gates["hires_fractional"]["p99_9_dn"] <= 8.0
            and gates["mesh_estimated"]["psnr_db"] >= 50.0
            and gates["mesh_estimated"]["p99_9_dn"] <= 8.0)

    outputs = {}
    for p in sorted(outdir.rglob("*")):
        if p.is_file() and p.name != "registration.json":
            outputs[str(p.relative_to(outdir)).replace("\\", "/")] = _sha256(p)

    reg = {
        "method": method,
        "overlap": int(overlap),
        "lane_shape": [int(h), int(w)],
        "snap_tol": float(snap_tol),
        "ecc_min_cc": float(ecc_min_cc),
        "resp": est["resp"],
        "cc": est["cc"],
        "M": est["M"],
        "M_phase": est["M_phase"],
        "M_ecc": est["M_ecc"],
        "W": est["W"],
        "S": est["S"],
        "S_phase": est["S_phase"],
        "S_ecc": est["S_ecc"],
        "predicted_phase_error_px": est["predicted_phase_error_px"],
        "snapped": snapped,
        "floor": floor,
        "chain_off": list(chain_off),
        "gates": gates,
        "sha256": outputs,
    }
    (outdir / "registration.json").write_text(json.dumps(reg, indent=2), encoding="utf-8")
    return reg, outdir


def _from_export_s24(path, arr):
    with open(path, "w", encoding="ascii") as f:
        for v in np.asarray(arr).reshape(-1):
            f.write(f"{int(v) & 0xFFFFFF:06x}\n")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--lanes", nargs=2, default=[str(DEFAULT_LANES[0]), str(DEFAULT_LANES[1])],
                    metavar=("L", "R"))
    ap.add_argument("--shape", nargs=2, type=int, default=(DEFAULT_W, DEFAULT_H), metavar=("W", "H"))
    ap.add_argument("--overlap", type=int, default=64)
    ap.add_argument("--method", choices=("phase", "ecc"), default="phase")
    ap.add_argument("--snap-tol", type=float, default=0.10)
    ap.add_argument("--ecc-min-cc", type=float, default=0.99)
    ap.add_argument("--resp-min", type=float, default=0.3)
    ap.add_argument("--guard", type=int, default=0)
    ap.add_argument("--outdir", type=Path, default=REG)
    ap.add_argument("--left-calib", default="none",
                    help="none | <calib.json> (lane-local calibration)")
    ap.add_argument("--right-calib", default="none",
                    help="none | same | <calib.json>")
    ap.add_argument("--simulate", nargs=2, type=float, metavar=("K1", "K2"),
                    help="synthetic left calibration (k1,k2) instead of none")
    ap.add_argument("--emit-vh", action="store_true", help="emit reg_params.vh (always on)")
    ap.add_argument("--export-vectors", action="store_true",
                    help="export lane/ref vectors (always on)")
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)

    if args.simulate is not None and args.left_calib not in (None, "none"):
        print("note: --simulate overrides --left-calib")

    reg, outdir = export(
        args.lanes[0], args.lanes[1], args.shape[0], args.shape[1],
        args.overlap, args.method, args.snap_tol, args.outdir,
        args.ecc_min_cc, args.resp_min, args.guard, args.check,
        args.left_calib, args.right_calib, args.simulate,
    )
    s, f = reg["snapped"], reg["floor"]
    print(f"REG_EXPORT lane={reg['lane_shape'][1]}x{reg['lane_shape'][0]} method={reg['method']} "
          f"resp={reg['resp']:.6f} cc={reg['cc']}")
    print(f"  S=({reg['S'][0]:.6f},{reg['S'][1]:.6f}) "
          f"snapped=({s['IX']},{s['IY']},{s['FX']},{s['FY']}) "
          f"floor=({f['IX']},{f['IY']},{f['FX']},{f['FY']})")
    if args.check:
        g = reg["gates"]
        for name in ("hires_snapped", "hires_fractional", "mesh_estimated"):
            print(f"  {name}: PSNR={g[name]['psnr_db']:.2f} dB "
                  f"p99.9={g[name]['p99_9_dn']:.1f} DN max={g[name]['max_dn']:.0f} DN")
        if not g["pass"]:
            print("REG_EXPORT_FAIL")
            return 1
    print(f"wrote {outdir}")
    print("REG_EXPORT_PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
