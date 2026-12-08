"""16-lane array stitch plus a 1 GP compression test canvas."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from hiresbench.arraygen import ArrayConfig, add_point_targets, load_canvas, make_array
from hiresbench.blend import stitch_weighted
from hiresbench.metrics import peak_preservation, psnr, seam_error_step, ssim
from hiresbench.stitch import correct_lane

ROOT = Path(__file__).resolve().parents[2]
GEHLER = ROOT / "datasets" / "raw" / "gehler_shi" / "png"
OUT = ROOT / "py" / "data" / "gigapixelbench"


@dataclass
class StitchResult:
    out: np.ndarray
    gt: np.ndarray
    valid: np.ndarray
    targets: list[tuple[int, int, float]]
    metrics: dict
    cfg: ArrayConfig
    elapsed_s: float


def pick_image(seed: int = 0) -> Path:
    files = sorted(GEHLER.rglob("*.png"))
    if not files:
        raise FileNotFoundError(f"no Gehler PNGs under {GEHLER}")
    return files[seed % len(files)]


def run_stitch(
    lane: int = 2048,
    overlap: int = 64,
    grid: int = 4,
    seed: int = 7,
    n_targets: int = 16,
    peak: float = 800.0,
    image: Path | None = None,
) -> StitchResult:
    t0 = time.time()
    cfg = ArrayConfig(grid_x=grid, grid_y=grid, lane_w=lane, lane_h=lane, overlap=overlap, seed=seed)
    src = Path(image) if image else pick_image(seed)
    canvas = load_canvas(src, cfg)
    rng = np.random.default_rng(seed + 101)
    canvas, targets = add_point_targets(canvas, rng, cfg, n=n_targets, peak=peak)
    arr = make_array(canvas, cfg, rng=rng, distort=True, sensor=True, photometric=True)
    corrected = [correct_lane(x["img"], x) for x in arr["lanes"]]
    out, valid = stitch_weighted(corrected, [x["M"] for x in arr["lanes"]], cfg, feather=overlap)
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
    return StitchResult(out, canvas, valid, targets, metrics, cfg, time.time() - t0)


def _target_patch(shape: tuple[int, int], n: int, rng: np.random.Generator) -> list[tuple[int, int, float]]:
    h, w = shape
    out = []
    for _ in range(n):
        x = int(rng.integers(32, w - 32))
        y = int(rng.integers(32, h - 32))
        out.append((x, y, float(rng.uniform(1.8, 3.0))))
    return out


def add_targets_inplace(img: np.ndarray, targets: list[tuple[int, int, float]], peak: float = 900.0) -> None:
    for x, y, sigma in targets:
        r = int(np.ceil(3.0 * sigma))
        x0, x1 = max(0, x - r), min(img.shape[1], x + r + 1)
        y0, y1 = max(0, y - r), min(img.shape[0], y + r + 1)
        yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
        add = peak * np.exp(-((xx - x) ** 2 + (yy - y) ** 2) / (2.0 * sigma * sigma))
        img[y0:y1, x0:x1] = np.clip(img[y0:y1, x0:x1].astype(np.float32) + add, 0, 65535).astype(np.uint16)


def build_gp_canvas(
    stitched: np.ndarray,
    path: Path,
    side: int = 32000,
    noise_sigma: float = 6.0,
    seed: int = 11,
    n_targets: int = 24,
) -> tuple[Path, list[tuple[int, int, float]], dict]:
    """Tile the 16-lane stitch to a 1 GP canvas, add sensor-like noise and targets."""
    path.parent.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    block = side // 4
    if block * 4 != side:
        raise ValueError("side must be divisible by 4")
    base = stitched
    if base.shape != (block, block):
        base = cv2.resize(base, (block, block), interpolation=cv2.INTER_CUBIC)
    mem = np.lib.format.open_memmap(path, mode="w+", dtype=np.uint16, shape=(side, side))
    for by in range(4):
        for bx in range(4):
            blk = base
            if (bx + by) % 2:
                blk = blk[:, ::-1]
            if (bx + 2 * by) % 3 == 1:
                blk = blk[::-1, :]
            if (bx + by) % 3 == 2:
                blk = blk.T
            gain = 1.0 + 0.006 * ((bx + 2 * by) % 5 - 2)
            f = blk.astype(np.float32) * gain + rng.standard_normal(blk.shape, dtype=np.float32) * noise_sigma
            mem[by * block : (by + 1) * block, bx * block : (bx + 1) * block] = np.clip(
                np.rint(f), 0, 65535
            ).astype(np.uint16)
    mem.flush()
    targets = _target_patch((side, side), n_targets, rng)
    for by in range(0, side, 4096):
        for bx in range(0, side, 4096):
            y1, x1 = min(by + 4096, side), min(bx + 4096, side)
            tile = np.asarray(mem[by:y1, bx:x1])
            local = [(x - bx, y - by, s) for x, y, s in targets if bx <= x < x1 and by <= y < y1]
            if local:
                add_targets_inplace(tile, local, peak=900.0)
                mem[by:y1, bx:x1] = tile
    mem.flush()
    meta = {
        "path": str(path),
        "side": side,
        "pixels": side * side,
        "noise_sigma": noise_sigma,
        "targets": [[int(x), int(y), float(s)] for x, y, s in targets],
    }
    (path.parent / "gp_canvas.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return path, targets, meta


def save_stitch_assets(result: StitchResult, outdir: Path) -> dict:
    outdir.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(outdir / "stitched.png"), result.out)
    cv2.imwrite(str(outdir / "ground_truth.png"), result.gt)
    (outdir / "stitch_metrics.json").write_text(json.dumps(result.metrics, indent=2), encoding="utf-8")
    return result.metrics
