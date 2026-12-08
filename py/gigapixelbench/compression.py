"""Tile-wise JPEG 2000 proxy for the 2:1 / 3:1 / 4:1 comparison (JPEG XS-like)."""

from __future__ import annotations

import io
import json
import time
from pathlib import Path

import cv2
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from PIL import Image

from hiresbench.metrics import ssim


def _local_peak(img: np.ndarray, x: int, y: int, r: int = 7, ring: int = 21) -> float:
    h, w = img.shape
    x0, x1 = max(0, x - r), min(w, x + r + 1)
    y0, y1 = max(0, y - r), min(h, y + r + 1)
    xa, xb = max(0, x - ring), min(w, x + ring + 1)
    ya, yb = max(0, y - ring), min(h, y + ring + 1)
    inner = float(np.asarray(img[y0:y1, x0:x1], dtype=np.float64).mean())
    outer = float(np.asarray(img[ya:yb, xa:xb], dtype=np.float64).mean())
    return inner - outer


def _crop_box(side: int, targets: list[tuple[int, int, float]], tile: int, size: int = 768) -> tuple[int, int, int, int]:
    size = min(size, tile, side)
    for x, y, _ in targets:
        x0 = int(np.clip(x - size // 2, 0, side - size))
        y0 = int(np.clip(y - size // 2, 0, side - size))
        if x0 // tile == (x0 + size - 1) // tile and y0 // tile == (y0 + size - 1) // tile:
            return x0, y0, size, size
    x0 = int(np.clip(side // 2 - size // 2, 0, side - size))
    y0 = int(np.clip(side // 2 - size // 2, 0, side - size))
    x0 = (x0 // tile) * tile
    y0 = (y0 // tile) * tile
    return int(x0), int(y0), size, size


def compress_gp(
    canvas_path: Path,
    side: int,
    outdir: Path,
    ratios: tuple[float, ...] = (2.0, 3.0, 4.0),
    tile: int = 4096,
    targets: list[tuple[int, int, float]] | None = None,
) -> dict:
    outdir.mkdir(parents=True, exist_ok=True)
    canvas = np.load(canvas_path, mmap_mode="r")
    if canvas.shape != (side, side):
        raise ValueError(f"canvas shape {canvas.shape} != {(side, side)}")
    targets = targets or []
    cx, cy, cw, ch = _crop_box(side, targets, tile)
    crop_orig = np.asarray(canvas[cy : cy + ch, cx : cx + cw], dtype=np.uint16).copy()
    crop_dec: dict[str, np.ndarray] = {}
    crop_diff: dict[str, np.ndarray] = {}
    rows = []
    for ratio in ratios:
        t0 = time.time()
        raw_bytes = 0
        comp_bytes = 0
        sse = 0.0
        sum_abs = 0.0
        max_err = 0
        ssim_sum = 0.0
        ssim_n = 0
        n_pix = 0
        before = []
        after = []
        for y0 in range(0, side, tile):
            for x0 in range(0, side, tile):
                y1, x1 = min(y0 + tile, side), min(x0 + tile, side)
                src = np.asarray(canvas[y0:y1, x0:x1], dtype=np.uint16)
                b = io.BytesIO()
                Image.fromarray(src).save(b, format="JPEG2000", quality_mode="rates", quality_layers=[ratio])
                data = b.getvalue()
                comp_bytes += len(data)
                raw_bytes += src.nbytes
                b.seek(0)
                dec = np.array(Image.open(b))
                if dec.ndim == 3:
                    dec = dec[..., 0]
                dec = dec.astype(np.uint16)
                d = src.astype(np.int32) - dec.astype(np.int32)
                sse += float(np.sum(d.astype(np.float64) ** 2))
                sum_abs += float(np.sum(np.abs(d)))
                max_err = max(max_err, int(np.max(np.abs(d))))
                n_pix += src.size
                ssim_sum += float(ssim(src, dec)) * src.size
                ssim_n += src.size
                if y0 <= cy and cy + ch <= y1 and x0 <= cx and cx + cw <= x1:
                    dec_crop = dec[cy - y0 : cy - y0 + ch, cx - x0 : cx - x0 + cw]
                    crop_dec[f"{ratio:g}"] = dec_crop.copy()
                    crop_diff[f"{ratio:g}"] = np.abs(
                        crop_orig.astype(np.int32) - dec_crop.astype(np.int32)
                    ).astype(np.uint16)
                local = [(x - x0, y - y0, s) for x, y, s in targets if x0 <= x < x1 and y0 <= y < y1]
                for lx, ly, _s in local:
                    before.append(_local_peak(src, lx, ly))
                    after.append(_local_peak(dec, lx, ly))
        psnr = 10.0 * np.log10((65535.0**2) * n_pix / max(sse, 1e-9))
        before_a = np.asarray(before, dtype=np.float64)
        after_a = np.asarray(after, dtype=np.float64)
        keep = before_a > 1.0
        peak_ratio = float(np.mean(after_a[keep] / before_a[keep])) if np.any(keep) else float("nan")
        rows.append(
            {
                "ratio_target": ratio,
                "ratio_actual": raw_bytes / max(comp_bytes, 1),
                "psnr": float(psnr),
                "ssim": float(ssim_sum / max(ssim_n, 1)),
                "mean_abs": float(sum_abs / max(n_pix, 1)),
                "max_err": int(max_err),
                "peak_ratio": peak_ratio,
                "targets": int(len(before)),
                "bytes_raw": int(raw_bytes),
                "bytes_comp": int(comp_bytes),
                "elapsed_s": time.time() - t0,
            }
        )
        print(json.dumps(rows[-1]))
    payload = {"side": side, "pixels": side * side, "tile": tile, "results": rows}
    (outdir / "compress_metrics.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    _plot(crop_orig, crop_dec, crop_diff, rows, outdir / "compress_compare.png")
    return payload


def _plot(orig, dec, diff, rows, path):
    keys = [f"{r['ratio_target']:g}" for r in rows]
    fig, axes = plt.subplots(1, 2 + len(keys), figsize=(4 * (2 + len(keys)), 4.2))
    vmax = 4095 if int(np.max(orig)) <= 8191 else 65535
    axes[0].imshow(orig, cmap="gray", vmin=0, vmax=vmax)
    axes[0].set_title("original")
    for ax, k in zip(axes[1:], keys):
        ax.imshow(dec[k], cmap="gray", vmin=0, vmax=vmax)
        r = next(x for x in rows if f"{x['ratio_target']:g}" == k)
        ax.set_title(f"{k}:1  PSNR {r['psnr']:.1f} dB")
    ax = axes[-1]
    k = keys[-1]
    ax.imshow(diff[k], cmap="magma")
    ax.set_title(f"{k}:1 abs error (max {diff[k].max()})")
    for ax in axes:
        ax.axis("off")
    fig.tight_layout()
    fig.savefig(path, dpi=160)
    plt.close(fig)
