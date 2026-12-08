"""Render a visible 2:1/3:1/4:1 crop from the 1 GP canvas (12-bit display scale)."""

from __future__ import annotations

import io
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from PIL import Image

OUT = Path(__file__).resolve().parents[1] / "data" / "gigapixelbench"
PEAK = 4095.0


def main(outdir: Path = OUT, crop: int = 640) -> None:
    meta = json.loads((outdir / "gp_canvas.json").read_text(encoding="utf-8"))
    side = meta["side"]
    tile = min(4096, side)
    crop = min(crop, side, tile)
    canvas = np.load(outdir / "gp_canvas.npy", mmap_mode="r")

    # Pick the most textured crop among a coarse grid plus the known targets.
    cand = []
    for gy in range(1, 4):
        for gx in range(1, 4):
            cand.append((gx * side // 4, gy * side // 4))
    cand += [(int(x), int(y)) for x, y, _ in meta["targets"][:6]]
    best = None
    for x, y in cand:
        x0 = int(np.clip(x - crop // 2, 0, side - crop))
        y0 = int(np.clip(y - crop // 2, 0, side - crop))
        sm = np.asarray(canvas[y0 : y0 + crop : 8, x0 : x0 + crop : 8], dtype=np.float32)
        score = float(np.std(sm))
        if best is None or score > best[0]:
            best = (score, x0, y0)
    _, x0, y0 = best
    tx, ty = (x0 // tile) * tile, (y0 // tile) * tile
    src_tile = np.asarray(canvas[ty : ty + tile, tx : tx + tile], dtype=np.uint16)
    cx = int(np.clip(x0 - tx, 0, tile - crop))
    cy = int(np.clip(y0 - ty, 0, tile - crop))
    orig = src_tile[cy : cy + crop, cx : cx + crop]
    vmax = max(1.0, float(np.percentile(orig, 99.7)))
    panels = [("original", orig, None)]
    for ratio in (2, 3, 4):
        b = io.BytesIO()
        Image.fromarray(src_tile).save(b, format="JPEG2000", quality_mode="rates", quality_layers=[ratio])
        b.seek(0)
        dec = np.array(Image.open(b))
        if dec.ndim == 3:
            dec = dec[..., 0]
        dec = dec[cy : cy + crop, cx : cx + crop].astype(np.uint16)
        panels.append((f"{ratio}:1", dec, np.abs(orig.astype(np.int32) - dec.astype(np.int32))))
    fig, axes = plt.subplots(2, len(panels), figsize=(4 * len(panels), 8))
    for j, (name, img, diff) in enumerate(panels):
        axes[0, j].imshow(img, cmap="gray", vmin=0, vmax=vmax)
        axes[0, j].set_title(name)
        axes[0, j].axis("off")
        if diff is None:
            axes[1, j].axis("off")
        else:
            im = axes[1, j].imshow(diff, cmap="magma", vmin=0, vmax=max(1.0, float(diff.max())))
            axes[1, j].set_title(f"abs diff (max {int(diff.max())})")
            axes[1, j].axis("off")
    fig.tight_layout()
    out = outdir / "compress_compare_visible.png"
    fig.savefig(out, dpi=170)
    plt.close(fig)
    print(out)


if __name__ == "__main__":
    import sys
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else OUT)
