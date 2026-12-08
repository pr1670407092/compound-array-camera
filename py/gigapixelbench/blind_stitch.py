"""Blind 4x4 (16-lane) stitch: phase registration + overlap photometric fit.

This is the non-oracle counterpart to ``pipeline.run_stitch``.  Only the
global pose of lane (0, 0) is taken from the simulator; every relative
translation and every lane gain/offset is estimated from overlap pixels.
Sensor calibration (column FPN, vignetting, dead pixels) is assumed known,
as it would be from a factory calibration.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from golden.scenes import add_targets
from hiresbench.arraygen import ArrayConfig, load_canvas, make_array
from hiresbench.blend import stitch_weighted
from hiresbench.metrics import peak_preservation, psnr, seam_error_step, ssim
from hiresbench.photometric import apply_gain_offset, estimate_gain_offset
from hiresbench.register import estimate_translation_pair
from hiresbench.stitch import correct_lane

from .pipeline import pick_image


def _pair_h(M_pair: np.ndarray, cfg: ArrayConfig, axis: str) -> np.ndarray:
    H = np.eye(3)
    H[:2, :] = M_pair
    if axis == "x":
        H[0, 2] += cfg.lane_w - cfg.overlap
    else:
        H[1, 2] += cfg.lane_h - cfg.overlap
    return H


def _add_targets(canvas: np.ndarray, rng: np.random.Generator, n: int = 24, peak: float = 900.0):
    h, w = canvas.shape
    targets = []
    for _ in range(n):
        x = int(rng.integers(32, w - 32))
        y = int(rng.integers(32, h - 32))
        targets.append((x, y, float(rng.uniform(1.8, 3.0))))
    return np.clip(np.rint(add_targets(canvas, targets, peak=peak)), 0, 65535).astype(np.uint16), targets


@dataclass
class BlindResult:
    out: np.ndarray
    gt: np.ndarray
    valid: np.ndarray
    targets: list[tuple[int, int, float]]
    metrics: dict
    cfg: ArrayConfig


def run_blind_stitch(
    lane: int = 512,
    overlap: int = 64,
    grid: int = 4,
    seed: int = 7,
    n_targets: int = 24,
    peak: float = 900.0,
    image: Path | None = None,
) -> BlindResult:
    t0 = time.time()
    cfg = ArrayConfig(grid_x=grid, grid_y=grid, lane_w=lane, lane_h=lane, overlap=overlap, seed=seed)
    src = Path(image) if image else pick_image(seed)
    canvas = load_canvas(src, cfg, white=65535.0)
    rng = np.random.default_rng(seed + 303)
    canvas, targets = _add_targets(canvas, rng, n=n_targets, peak=peak)
    arr = make_array(canvas, cfg, rng=rng, distort=False, sensor=True, photometric=True)
    lanes = arr["lanes"]
    base = [correct_lane(x["img"], x, photo=False) for x in lanes]

    # Relative translations from overlap phase correlation.
    Hx: dict[tuple[int, int], np.ndarray] = {}
    Hy: dict[tuple[int, int], np.ndarray] = {}
    for iy in range(grid):
        for ix in range(grid):
            i = iy * grid + ix
            if ix + 1 < grid:
                M, resp, _ = estimate_translation_pair(base[i], base[i + 1], overlap, "x")
                Hx[(ix, iy)] = _pair_h(M, cfg, "x")
            if iy + 1 < grid:
                M, resp, _ = estimate_translation_pair(base[i], base[i + grid], overlap, "y")
                Hy[(ix, iy)] = _pair_h(M, cfg, "y")

    # Chain poses from lane (0, 0); the absolute pose of that lane is the
    # simulator's global anchor (otherwise the canvas frame is arbitrary).
    Ms: list[np.ndarray] = [np.eye(2, 3)] * (grid * grid)
    Ms[0] = np.asarray(lanes[0]["M"], dtype=np.float64).copy()
    for iy in range(grid):
        for ix in range(grid):
            i = iy * grid + ix
            if i == 0:
                continue
            if ix > 0:
                Ms[i] = (np.vstack([Ms[i - 1], [0, 0, 1]]) @ Hx[(ix - 1, iy)])[:2, :]
            else:
                Ms[i] = (np.vstack([Ms[i - grid], [0, 0, 1]]) @ Hy[(ix, iy - 1)])[:2, :]

    # Relative photometric fits, chained from lane (0, 0).
    gains = [1.0] * (grid * grid)
    offsets = [0.0] * (grid * grid)
    for iy in range(grid):
        for ix in range(grid):
            i = iy * grid + ix
            if i == 0:
                continue
            if ix > 0:
                g, o = estimate_gain_offset(base[i - 1][:, -overlap:], base[i][:, :overlap])
                gains[i] = gains[i - 1] * g
                offsets[i] = gains[i - 1] * o + offsets[i - 1]
            else:
                g, o = estimate_gain_offset(base[i - grid][-overlap:, :], base[i][:overlap, :])
                gains[i] = gains[i - grid] * g
                offsets[i] = gains[i - grid] * o + offsets[i - grid]

    corrected = [apply_gain_offset(img, g, o) for img, g, o in zip(base, gains, offsets)]
    out, valid = stitch_weighted(corrected, Ms, cfg, feather=overlap)

    mask = valid.copy()
    mask[:4, :] = False
    mask[-4:, :] = False
    mask[:, :4] = False
    mask[:, -4:] = False
    seam = float(seam_error_step(out, canvas, cfg.seam_x(), cfg.seam_y()))
    metrics = {
        "image": str(src),
        "grid": grid,
        "lane": lane,
        "overlap": overlap,
        "canvas": [int(cfg.canvas_h), int(cfg.canvas_w)],
        "psnr": float(psnr(out, canvas, mask)),
        "ssim": float(ssim(out, canvas, mask)),
        "seam_step": seam,
        "seam_pct": 100.0 * seam / max(float(np.mean(canvas[mask])), 1.0),
        "peak": float(peak_preservation(out, canvas, targets)),
        "targets": [[int(x), int(y), float(s)] for x, y, s in targets],
        "elapsed_s": time.time() - t0,
    }
    return BlindResult(out, canvas, valid, targets, metrics, cfg)


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--lane", type=int, default=512)
    ap.add_argument("--overlap", type=int, default=64)
    ap.add_argument("--outdir", default="G:/python-G/phd/photo/py/data/gigapixelbench/blind")
    args = ap.parse_args()
    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    res = run_blind_stitch(lane=args.lane, overlap=args.overlap)
    cv2.imwrite(str(outdir / "stitched.png"), res.out)
    cv2.imwrite(str(outdir / "ground_truth.png"), res.gt)
    (outdir / "metrics.json").write_text(json.dumps(res.metrics, indent=2), encoding="utf-8")
    print(json.dumps(res.metrics, indent=2))


if __name__ == "__main__":
    main()
