from __future__ import annotations

import json

from gigapixelbench.compression import compress_gp
from gigapixelbench.pipeline import build_gp_canvas, run_stitch


def test_gigapixel_fast_flow(tmp_path):
    st = run_stitch(lane=96, overlap=24, grid=4, n_targets=4)
    assert st.metrics["psnr"] > 30.0
    assert st.metrics["ssim"] > 0.9
    assert st.out.ndim == 2

    side = 312
    canvas, targets, meta = build_gp_canvas(
        st.out, tmp_path / "gp.npy", side=side, noise_sigma=3.0, seed=3, n_targets=6
    )
    assert canvas.exists()
    assert meta["pixels"] == side * side
    payload = compress_gp(canvas, side=side, outdir=tmp_path, ratios=(2.0, 4.0), tile=156, targets=targets)
    ratios = [r["ratio_actual"] for r in payload["results"]]
    assert len(ratios) == 2
    assert all(r > 1.0 for r in ratios)
    assert (tmp_path / "compress_metrics.json").exists()
    assert (tmp_path / "compress_compare.png").exists()
