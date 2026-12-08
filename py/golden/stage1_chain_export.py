"""Export integrated stage-1 (two-lane -> stitch) bit-exact references.

C04 exercises a non-identity 64x64 vignette grid; C06 exercises the Q4.12
photometric correction on the right lane.  Both run at the full 512x256
lane size, so the chain emits 255 stitched rows (the 3x3 window cannot
produce the final source row).
"""

import json
from pathlib import Path

import numpy as np

from .correct import bad_pixel_correct, column_nuc
from .inject import apply_gain_map, photometric, vignette_map
from .metrics import max_abs, psnr
from .rtl_ref import feather_rtl, photometric_rtl, vignette_grid_q16, vignette_rtl_fixed
from .sim_export import dead_bits

ROOT = Path(__file__).resolve().parent.parent
CASES = ROOT / "data" / "cases"
OUT = ROOT / "data" / "stage1" / "chain"
W = 512
H = 256
OVERLAP = 64
WOUT = 2 * W - OVERLAP
NODES = 64
PHOTO_GAIN_Q12 = 4452
PHOTO_OFFSET = -130
assert PHOTO_GAIN_Q12 == round(4096 / 0.92)  # Q4.12 gain of 1/0.92
assert PHOTO_OFFSET == -round(120.0 / 0.92)  # OFFSET = -round(o*g)


def _hex(path, values, digits):
    with open(path, "w", encoding="ascii") as f:
        for v in np.asarray(values).reshape(-1):
            f.write(f"{int(v):0{digits}x}\n")


def _weights():
    return [int(round((1.0 - c / (OVERLAP - 1)) * 65536)) for c in range(OVERLAP)]


def _write_common(d, vmap_l, vmap_r, lane_l, lane_r, ref):
    d.mkdir(parents=True, exist_ok=True)
    _hex(d / "laneL.mem", lane_l, 4)
    _hex(d / "laneR.mem", lane_r, 4)
    _hex(d / "deadL.mem", np.zeros(H * W, dtype=np.uint8), 1)
    _hex(d / "deadR.mem", np.zeros(H * W, dtype=np.uint8), 1)
    _hex(d / "nucbL.mem", np.zeros(W, dtype=np.int64), 4)
    _hex(d / "nucbR.mem", np.zeros(W, dtype=np.int64), 4)
    _hex(d / "nucgL.mem", np.full(W, 65536, dtype=np.int64), 5)
    _hex(d / "nucgR.mem", np.full(W, 65536, dtype=np.int64), 5)
    _hex(d / "vmapL.mem", vignette_grid_q16(vmap_l, NODES), 5)
    _hex(d / "vmapR.mem", vignette_grid_q16(vmap_r, NODES), 5)
    _hex(d / "feather_w.mem", _weights(), 5)
    _hex(d / "ref.mem", ref, 4)


def _stitch(left, right):
    out = np.zeros((H - 1, WOUT), dtype=np.uint16)
    wq = _weights()
    for y in range(H - 1):
        out[y] = feather_rtl(left[y], right[y], wq, OVERLAP)
    return out


def export_c04():
    d = OUT / "C04"
    lane_l = np.frombuffer((CASES / "C04" / "laneL.bin").read_bytes(), dtype="<u2").reshape(H, W)
    lane_r = np.frombuffer((CASES / "C04" / "laneR.bin").read_bytes(), dtype="<u2").reshape(H, W)
    vmap = vignette_map(H, W, corner=0.60)
    grid = vignette_grid_q16(vmap, NODES)
    left = vignette_rtl_fixed(lane_l, grid, NODES)[: H - 1]
    right = vignette_rtl_fixed(lane_r, grid, NODES)[: H - 1]
    ref = _stitch(left, right)
    _write_common(d, vmap, vmap, lane_l, lane_r, ref)
    return ref


def export_c06():
    d = OUT / "C06"
    lane_l = np.frombuffer((CASES / "C06" / "laneL.bin").read_bytes(), dtype="<u2").reshape(H, W)
    lane_r = np.frombuffer((CASES / "C06" / "laneR.bin").read_bytes(), dtype="<u2").reshape(H, W)
    eye = np.ones((H, W), dtype=np.float64)
    left = lane_l[: H - 1].copy()
    right = photometric_rtl(lane_r, PHOTO_GAIN_Q12, PHOTO_OFFSET)[: H - 1]
    ref = _stitch(left, right)
    _write_common(d, eye, eye, lane_l, lane_r, ref)
    return ref


def _inject_composite(lane, gain, bias, vmap, photometric_apply=False):
    """C02 lane -> C03 column FPN -> C04 vignette -> optional C06 right photo."""
    y = np.rint(lane.astype(np.float64) * gain[None, :] + bias[None, :])
    y = np.clip(y, 0, 65535).astype(np.uint16)
    y = apply_gain_map(y, vmap)
    if photometric_apply:
        y = photometric(y, 0.92, 120.0)
    return y


def export_cal():
    """Composite calibration chain: BPC + column NUC + vignette + right photo."""
    d = OUT / "CAL"
    c02 = CASES / "C02"
    c03 = CASES / "C03"
    c04 = CASES / "C04"

    lane_l = np.frombuffer((c02 / "laneL.bin").read_bytes(), dtype="<u2").reshape(H, W)
    lane_r = np.frombuffer((c02 / "laneR.bin").read_bytes(), dtype="<u2").reshape(H, W)
    dead_l = np.load(c02 / "laneL_dead.npy")
    dead_r = np.load(c02 / "laneR_dead.npy")
    gain_l = np.load(c03 / "laneL_gain.npy")
    gain_r = np.load(c03 / "laneR_gain.npy")
    bias_l = np.load(c03 / "laneL_bias.npy")
    bias_r = np.load(c03 / "laneR_bias.npy")
    vmap = np.load(c04 / "vignette_map.npy")
    grid = vignette_grid_q16(vmap, NODES)

    lane_l = _inject_composite(lane_l, gain_l, bias_l, vmap)
    lane_r = _inject_composite(lane_r, gain_r, bias_r, vmap, photometric_apply=True)

    left = bad_pixel_correct(lane_l, dead_l)
    left = column_nuc(left, bias_l, gain_l)
    left = vignette_rtl_fixed(left, grid, NODES)
    right = bad_pixel_correct(lane_r, dead_r)
    right = column_nuc(right, bias_r, gain_r)
    right = vignette_rtl_fixed(right, grid, NODES)
    right = photometric_rtl(right, PHOTO_GAIN_Q12, PHOTO_OFFSET)
    ref = _stitch(left, right)

    d.mkdir(parents=True, exist_ok=True)
    _hex(d / "laneL.mem", lane_l, 4)
    _hex(d / "laneR.mem", lane_r, 4)
    _hex(d / "deadL.mem", dead_bits(dead_l, H), 1)
    _hex(d / "deadR.mem", dead_bits(dead_r, H), 1)
    _hex(d / "nucbL.mem", np.rint(bias_l).astype(np.int16).view(np.uint16), 4)
    _hex(d / "nucbR.mem", np.rint(bias_r).astype(np.int16).view(np.uint16), 4)
    _hex(d / "nucgL.mem", np.rint((1.0 / gain_l) * 65536).astype(np.uint32), 5)
    _hex(d / "nucgR.mem", np.rint((1.0 / gain_r) * 65536).astype(np.uint32), 5)
    _hex(d / "vmapL.mem", grid, 5)
    _hex(d / "vmapR.mem", grid, 5)
    _hex(d / "feather_w.mem", _weights(), 5)
    _hex(d / "ref.mem", ref, 4)

    gt = np.frombuffer((c02 / "gt_base.bin").read_bytes(), dtype="<u2").reshape(H, WOUT)
    ref_crop = ref[: H - 1]
    gt_crop = gt[: H - 1]
    mask = np.zeros_like(ref_crop, dtype=bool)
    mask[:, 1 : WOUT - 1] = True
    metrics = {
        "l3_psnr_db": float(psnr(ref_crop, gt_crop, mask)),
        "l3_max_abs": int(max_abs(ref_crop, gt_crop, mask)),
        "l3_mask_pixels": int(mask.sum()),
        "dead_pixels": int(len(dead_l) + len(dead_r)),
        "col_gain_min": float(min(gain_l.min(), gain_r.min())),
        "col_gain_max": float(max(gain_l.max(), gain_r.max())),
        "col_bias_min": float(min(bias_l.min(), bias_r.min())),
        "col_bias_max": float(max(bias_l.max(), bias_r.max())),
        "vignette_corner": float(vmap.min()),
        "photo_gain_q12": PHOTO_GAIN_Q12,
        "photo_offset": PHOTO_OFFSET,
    }
    manifest = {
        "case": "CAL",
        "shape": [H, W],
        "output": [H - 1, WOUT],
        "overlap": OVERLAP,
        "vignette_nodes": NODES,
        "ref_checksum": int(ref.astype(np.uint32).sum()),
        "metrics": metrics,
        "sources": ["C02 dead", "C03 column FPN", "C04 vignette", "C06 right photometric"],
    }
    (d / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return ref, metrics


def main():
    r4 = export_c04()
    r6 = export_c06()
    rcal, cal_metrics = export_cal()
    manifest = {
        "shape": [H, W],
        "output": [H - 1, WOUT],
        "overlap": OVERLAP,
        "c04_vig_nodes": NODES,
        "c06_photo_gain_q12": PHOTO_GAIN_Q12,
        "c06_photo_offset": PHOTO_OFFSET,
        "ref_checksum": {
            "C04": int(r4.astype(np.uint32).sum()),
            "C06": int(r6.astype(np.uint32).sum()),
            "CAL": int(rcal.astype(np.uint32).sum()),
        },
        "cal_metrics": cal_metrics,
    }
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
