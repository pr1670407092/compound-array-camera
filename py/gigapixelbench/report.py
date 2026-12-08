"""Summarize the stitch and compression metrics into a table and chart."""

from __future__ import annotations

import json
import math
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt


def main(outdir: Path) -> None:
    summary_path = outdir / "summary.json"
    metrics_path = outdir / "compress_metrics.json"
    if summary_path.exists():
        data = json.loads(summary_path.read_text(encoding="utf-8"))
        st = data["stitch"]
        comp = data["compression"]
    else:
        st = json.loads((outdir / "stitch_metrics.json").read_text(encoding="utf-8"))
        comp = json.loads(metrics_path.read_text(encoding="utf-8"))
    rows = comp["results"]
    print("| ratio | actual | PSNR(16-bit) | PSNR(12-bit) | SSIM | mean abs | max err | peak |")
    print("|---:|---:|---:|---:|---:|---:|---:|---:|")
    for r in rows:
        p12 = r["psnr"] - 20.0 * math.log10(65535.0 / 4095.0)
        print(
            f"| {r['ratio_target']:g}:1 | {r['ratio_actual']:.2f}:1 | {r['psnr']:.2f} dB | "
            f"{p12:.2f} dB | {r['ssim']:.6f} | {r['mean_abs']:.2f} LSB | {r['max_err']} LSB | {r['peak_ratio']:.4f} |"
        )
    print()
    print(
        f"stitch: PSNR {st['psnr']:.2f} dB, SSIM {st['ssim']:.6f}, "
        f"seam step {st['seam_step']:.2f} ({st['seam_pct']:.2f}%), canvas {st['canvas']}"
    )
    ratios = [f"{r['ratio_target']:g}:1" for r in rows]
    fig, axes = plt.subplots(1, 3, figsize=(12, 3.6))
    axes[0].bar(ratios, [r["psnr"] for r in rows], color="#2a78d6")
    axes[0].set_title("PSNR (dB)")
    axes[1].bar(ratios, [r["ssim"] for r in rows], color="#eb6834")
    axes[1].set_title("SSIM")
    axes[2].bar(ratios, [r["max_err"] for r in rows], color="#6250d6")
    axes[2].set_title("max abs error (LSB)")
    for ax in axes:
        ax.grid(axis="y", alpha=0.2)
    fig.tight_layout()
    out = outdir / "compress_summary.png"
    fig.savefig(out, dpi=160)
    plt.close(fig)
    print("wrote", out)


if __name__ == "__main__":
    import sys

    main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path("data/gigapixelbench"))
