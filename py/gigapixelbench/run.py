"""Run the 16-lane stitch and the 1 GP 2:1/3:1/4:1 compression comparison."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .compression import compress_gp
from .pipeline import OUT, build_gp_canvas, run_stitch, save_stitch_assets


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lane", type=int, default=2048)
    ap.add_argument("--overlap", type=int, default=64)
    ap.add_argument("--grid", type=int, default=4)
    ap.add_argument("--side", type=int, default=32000)
    ap.add_argument("--tile", type=int, default=4096)
    ap.add_argument("--noise", type=float, default=6.0)
    ap.add_argument("--ratios", default="2,3,4")
    ap.add_argument("--outdir", default=str(OUT))
    ap.add_argument("--stitch-only", action="store_true")
    args = ap.parse_args()
    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    ratios = tuple(float(x) for x in args.ratios.split(","))

    print("stitching 16 lanes ...")
    st = run_stitch(lane=args.lane, overlap=args.overlap, grid=args.grid)
    print(json.dumps(st.metrics, indent=2))
    save_stitch_assets(st, outdir)

    if args.stitch_only:
        return
    print("building 1 GP canvas ...")
    canvas_path, targets, meta = build_gp_canvas(
        st.out, outdir / "gp_canvas.npy", side=args.side, noise_sigma=args.noise
    )
    print(json.dumps(meta, indent=2))
    print("compressing tiles ...")
    payload = compress_gp(canvas_path, side=args.side, outdir=outdir, ratios=ratios, tile=args.tile, targets=targets)
    summary = {"stitch": st.metrics, "gp_canvas": meta, "compression": payload}
    (outdir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("wrote", outdir / "summary.json")


if __name__ == "__main__":
    main()
