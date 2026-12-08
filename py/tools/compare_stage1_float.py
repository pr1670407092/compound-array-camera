"""L2 comparison: C-CAL research-float chain vs the RTL fixed-point chain.

The C-CAL input already contains C02 dead pixels, C03 column FPN, C04 vignette
and C06 right-lane photometric offset.  This tool feeds the same input through
a float reference (using the original float calibration parameters) and
through the exported fixed-point tables used by RTL, then reports per-stage
and end-to-end differences.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

PROJECT = Path(__file__).resolve().parents[1]
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))

from golden.correct import bad_pixel_correct  # noqa: E402
from golden.metrics import psnr  # noqa: E402
from golden.rtl_ref import feather_rtl, photometric_rtl, vignette_rtl_fixed  # noqa: E402

ROOT = PROJECT
CASES = ROOT / "data" / "cases"
CAL = ROOT / "data" / "stage1" / "chain" / "CAL"
W = 512
H = 256
OVERLAP = 64
WOUT = 2 * W - OVERLAP
NODES = 64


def _read_hex(path: Path, digits: int) -> np.ndarray:
    vals = [int(line.strip(), 16) for line in path.read_text(encoding="ascii").splitlines() if line.strip()]
    return np.asarray(vals, dtype=np.int64)


def _read_u16(path: Path) -> np.ndarray:
    return np.frombuffer(path.read_bytes(), dtype="<u2").astype(np.int64)


def _q_half_up(x: np.ndarray) -> np.ndarray:
    return np.clip(np.floor(np.asarray(x, dtype=np.float64) + 0.5), 0, 65535).astype(np.uint16)


def _stats(a, b, mask=None) -> dict:
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    if mask is not None:
        a = a[mask]
        b = b[mask]
    d = a - b
    return {
        "max_abs": float(np.max(np.abs(d))) if d.size else 0.0,
        "mean_abs": float(np.mean(np.abs(d))) if d.size else 0.0,
        "rms": float(np.sqrt(np.mean(d * d))) if d.size else 0.0,
        "psnr_db": float(psnr(a, b)),
    }


def _float_nuc(img, bias, gain):
    return (np.asarray(img, dtype=np.float64) - bias[None, :]) / gain[None, :]


def _float_vig(img, vmap):
    return np.asarray(img, dtype=np.float64) / vmap


def _float_vig_grid(img, vmap, nodes=64):
    """Float bilinear on the same node grid the RTL uses (nodes at 0, step, ...)."""
    inv = 1.0 / np.asarray(vmap, dtype=np.float64)
    h, w = inv.shape
    sy, sx = h / nodes, w / nodes
    ys = np.minimum((np.arange(nodes) * sy).astype(np.int64), h - 1)
    xs = np.minimum((np.arange(nodes) * sx).astype(np.int64), w - 1)
    grid = inv[np.ix_(ys, xs)]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
    y0 = np.minimum((yy / sy).astype(np.int64), nodes - 1)
    x0 = np.minimum((xx / sx).astype(np.int64), nodes - 1)
    y1 = np.minimum(y0 + 1, nodes - 1)
    x1 = np.minimum(x0 + 1, nodes - 1)
    wy = np.clip(yy / sy - y0, 0.0, 1.0)
    wx = np.clip(xx / sx - x0, 0.0, 1.0)
    g = (
        grid[y0, x0] * (1 - wy) * (1 - wx)
        + grid[y0, x1] * (1 - wy) * wx
        + grid[y1, x0] * wy * (1 - wx)
        + grid[y1, x1] * wy * wx
    )
    return np.asarray(img, dtype=np.float64) * g


def _float_photo(img, gain=1.0 / 0.92, offset=120.0):
    return (np.asarray(img, dtype=np.float64) - offset) * gain


def _float_stitch(left, right):
    out = np.zeros((H - 1, WOUT), dtype=np.float64)
    out[:, : W - OVERLAP] = left[: H - 1, : W - OVERLAP]
    c = np.arange(OVERLAP, dtype=np.float64)
    alpha = 1.0 - c / (OVERLAP - 1)
    out[:, W - OVERLAP : W] = (
        left[: H - 1, W - OVERLAP : W] * alpha[None, :]
        + right[: H - 1, :OVERLAP] * (1.0 - alpha)[None, :]
    )
    out[:, W:] = right[: H - 1, OVERLAP:]
    return out


def main() -> int:
    lane_l = _read_hex(CAL / "laneL.mem", 4).reshape(H, W).astype(np.uint16)
    lane_r = _read_hex(CAL / "laneR.mem", 4).reshape(H, W).astype(np.uint16)
    dead_l = _read_hex(CAL / "deadL.mem", 1).reshape(H, W)
    dead_r = _read_hex(CAL / "deadR.mem", 1).reshape(H, W)
    dead_l_table = np.argwhere(dead_l != 0)
    dead_r_table = np.argwhere(dead_r != 0)
    # bad_pixel_correct expects (x, y); argwhere is (y, x).
    dead_l_table = dead_l_table[:, ::-1].astype(np.int32)
    dead_r_table = dead_r_table[:, ::-1].astype(np.int32)

    bias_l = np.load(CASES / "C03" / "laneL_bias.npy")
    bias_r = np.load(CASES / "C03" / "laneR_bias.npy")
    gain_l = np.load(CASES / "C03" / "laneL_gain.npy")
    gain_r = np.load(CASES / "C03" / "laneR_gain.npy")
    vmap = np.load(CASES / "C04" / "vignette_map.npy")

    # Fixed-point tables as exported to RTL.
    grid_fixed = _read_hex(CAL / "vmapL.mem", 5).reshape(NODES, NODES)
    ref_fixed = _read_hex(CAL / "ref.mem", 4).reshape(H - 1, WOUT).astype(np.uint16)

    # Float reference chain.
    f_l = bad_pixel_correct(lane_l, dead_l_table)
    f_r = bad_pixel_correct(lane_r, dead_r_table)
    bpc_l, bpc_r = f_l.copy(), f_r.copy()
    f_l = _float_nuc(f_l, bias_l, gain_l)
    f_r = _float_nuc(f_r, bias_r, gain_r)
    nuc_l, nuc_r = f_l.copy(), f_r.copy()
    vig_grid_l = _float_vig_grid(nuc_l, vmap)
    vig_grid_r = _float_vig_grid(nuc_r, vmap)
    f_l = _float_vig(f_l, vmap)
    f_r = _float_vig(f_r, vmap)
    vig_l, vig_r = f_l.copy(), f_r.copy()
    f_r = _float_photo(f_r)
    photo_l, photo_r = f_l.copy(), f_r.copy()
    float_out = _float_stitch(photo_l, photo_r)

    # Fixed chain stages, for attribution.
    fixed_l = bad_pixel_correct(lane_l, dead_l_table)
    fixed_r = bad_pixel_correct(lane_r, dead_r_table)
    fixed_bpc_l, fixed_bpc_r = fixed_l.copy(), fixed_r.copy()
    # Use the actual exported Q16 gain/bias tables for NUC.
    def _read_i16(path: Path) -> np.ndarray:
        v = _read_hex(path, 4)
        return np.where(v >= 0x8000, v - 0x10000, v)

    nb_l = _read_i16(CAL / "nucbL.mem")
    ng_l = _read_hex(CAL / "nucgL.mem", 5)
    nb_r = _read_i16(CAL / "nucbR.mem")
    ng_r = _read_hex(CAL / "nucgR.mem", 5)
    def _nuc_fixed(img, nb, ng):
        diff = img.astype(np.int64) - nb[None, :].astype(np.int64)
        return np.clip((diff * ng[None, :] + 32768) >> 16, 0, 65535).astype(np.uint16)
    fixed_l = _nuc_fixed(fixed_bpc_l, nb_l, ng_l)
    fixed_r = _nuc_fixed(fixed_bpc_r, nb_r, ng_r)
    fixed_nuc_l, fixed_nuc_r = fixed_l.copy(), fixed_r.copy()
    fixed_l = vignette_rtl_fixed(fixed_l, grid_fixed, NODES)
    fixed_r = vignette_rtl_fixed(fixed_r, grid_fixed, NODES)
    fixed_vig_l, fixed_vig_r = fixed_l.copy(), fixed_r.copy()
    # Same-input isolation: quantisation of the grid evaluation only.
    vig_quant_l = _stats(
        _q_half_up(_float_vig_grid(fixed_nuc_l, vmap)),
        vignette_rtl_fixed(fixed_nuc_l, grid_fixed, NODES),
    )
    vig_quant_r = _stats(
        _q_half_up(_float_vig_grid(fixed_nuc_r, vmap)),
        vignette_rtl_fixed(fixed_nuc_r, grid_fixed, NODES),
    )
    fixed_r = photometric_rtl(fixed_r, 4452, -130)
    fixed_photo_l, fixed_photo_r = fixed_l.copy(), fixed_r.copy()
    # Isolate the Q4.12 photometric gain/offset quantisation on a common input.
    photo_quant_r = _stats(
        _q_half_up(_float_photo(fixed_vig_r)),
        photometric_rtl(fixed_vig_r, 4452, -130),
    )
    fixed_out = np.zeros((H - 1, WOUT), dtype=np.uint16)
    wq = [int(round((1.0 - c / (OVERLAP - 1)) * 65536)) for c in range(OVERLAP)]
    for y in range(H - 1):
        fixed_out[y] = feather_rtl(fixed_photo_l[y], fixed_photo_r[y], wq, OVERLAP)

    # Per-stage L2: float chain quantised once per stage vs fixed RTL stage.
    stage = {
        "bpc_left": _stats(_q_half_up(bpc_l), fixed_bpc_l),
        "bpc_right": _stats(_q_half_up(bpc_r), fixed_bpc_r),
        "nuc_left": _stats(_q_half_up(nuc_l), fixed_nuc_l),
        "nuc_right": _stats(_q_half_up(nuc_r), fixed_nuc_r),
        "vignette_left": _stats(_q_half_up(vig_l), fixed_vig_l),
        "vignette_right": _stats(_q_half_up(vig_r), fixed_vig_r),
        "vignette_grid_left": _stats(_q_half_up(vig_grid_l), fixed_vig_l),
        "vignette_grid_right": _stats(_q_half_up(vig_grid_r), fixed_vig_r),
        "vignette_quant_left": vig_quant_l,
        "vignette_quant_right": vig_quant_r,
        "vignette_grid_approx_left": _stats(vig_grid_l, vig_l),
        "vignette_grid_approx_right": _stats(vig_grid_r, vig_r),
        "photo_left": _stats(_q_half_up(photo_l), fixed_photo_l),
        "photo_right": _stats(_q_half_up(photo_r), fixed_photo_r),
        "photo_quant_right": photo_quant_r,
        "end_to_end": _stats(float_out, fixed_out),
    }
    # Exclude the one-column BPC border and the last column, as in L1.
    interior = np.zeros((H - 1, WOUT), dtype=bool)
    interior[:, 1 : WOUT - 1] = True
    stage["end_to_end_interior"] = _stats(float_out, fixed_out, interior)

    gt = _read_u16(CASES / "C02" / "gt_base.bin").reshape(H, WOUT)[: H - 1]
    l3 = _stats(fixed_out, gt, interior)
    report = {
        "case": "CAL",
        "shape": [H, W],
        "output": [H - 1, WOUT],
        "stages": stage,
        "l3_fixed_vs_gt_interior": l3,
        "note": "float reference uses original float bias/gain/vmap; fixed uses exported Q16 tables",
    }
    (CAL / "l2.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))

    failures = []
    if stage["bpc_left"]["max_abs"] != 0 or stage["bpc_right"]["max_abs"] != 0:
        failures.append("bpc not exact")
    if stage["nuc_left"]["max_abs"] > 1 or stage["nuc_right"]["max_abs"] > 1:
        failures.append("nuc max_abs > 1")
    if stage["photo_quant_right"]["max_abs"] > 8:
        failures.append("photo quant max_abs > 8")
    if stage["end_to_end_interior"]["psnr_db"] < 45:
        failures.append("end-to-end PSNR < 45 dB")
    if failures:
        print("L2_FAIL " + "; ".join(failures))
        return 1
    print("L2_PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
