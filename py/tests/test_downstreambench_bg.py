"""Tests for the stage-3 background-suppression benchmark."""

from __future__ import annotations

import json

import numpy as np
import pytest

from downstreambench import bg, run_bg
from trackbench import synth


def _random_frames(t: int = 12, h: int = 32, w: int = 32, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return rng.integers(0, 4096, size=(t, h, w), dtype=np.uint16)


@pytest.mark.parametrize("key", bg.METHOD_KEYS)
def test_score_maps_shape_and_finite(key: str) -> None:
    frames = _random_frames()
    maps = bg.score_maps(key, frames, start=9)
    assert len(maps) == 3
    for m in maps:
        assert m.shape == frames.shape[1:]
        assert np.isfinite(m).all()


@pytest.mark.parametrize("key", bg.METHOD_KEYS)
def test_calibration_thresholds_finite(key: str) -> None:
    yy, xx = np.mgrid[0:48, 0:48]
    img = (200.0 + 3.0 * xx + 2.0 * yy).astype(np.float32)
    b = synth.Background(
        name=f"tiny_{key}", image=img, source_mode="test", path="", scale=1.0
    )
    noise, _ = synth.make_noise_frames(b, n_frames=12, seed=synth.CAL_SEED)
    cal = bg.calibrate_background(b.name, noise)
    rec = cal["methods"][key]
    assert np.isfinite(rec["threshold"])
    assert np.isfinite(rec["roc_floor"])
    assert rec["roc_scale"] > 0
    assert rec["n_samples"] > 0


def test_iir_and_vibe_on_ramp() -> None:
    t, h, w = 14, 40, 40
    col = (60.0 + 3.0 * np.arange(w, dtype=np.float32))[None, :]
    base = np.repeat(col, h, axis=0)
    rng = np.random.default_rng(1)
    frames = np.repeat(base[None], t, axis=0)
    frames += rng.normal(0.0, 1.0, size=frames.shape).astype(np.float32)
    frames = frames.astype(np.float32)
    frames[9:, 18:23, 18:23] += 300.0  # target appears at frame 9

    iir = bg.iir_score_maps(frames, alpha=0.1, start=9)
    assert iir[0][20, 20] > 100.0
    assert np.median(np.abs(iir[0])) < 20.0

    vibe = bg.vibe_score_maps(frames, start=9, seed=0)
    assert vibe[0][20, 20] > 100.0
    assert np.median(vibe[0]) < 0.0


def test_quick_run_json_schema(tmp_path) -> None:
    run_bg.main(["--quick", "--outdir", str(tmp_path)])
    path = tmp_path / "bg_results_quick.json"
    assert path.exists()
    assert not (tmp_path / "bg_results.json").exists()
    data = json.loads(path.read_text(encoding="utf-8"))
    assert set(data) >= {
        "meta", "methods", "calibration", "detection", "roc",
        "runtime_sec", "selection",
    }
    assert set(data["meta"]) >= {
        "backgrounds", "snrs", "seeds", "n_frames", "eval_start", "pfa", "note",
    }
    keys = {m["key"] for m in data["methods"]}
    assert keys == set(bg.METHOD_KEYS)
    assert len(data["calibration"]) == 1
    for cal in data["calibration"].values():
        for key in bg.METHOD_KEYS:
            assert np.isfinite(cal["methods"][key]["threshold"])
    tag = f"{data['meta']['snrs'][0]:g}"
    for key in bg.METHOD_KEYS:
        rec = data["detection"][key][tag]
        assert {"pd", "fa_per_frame", "rmse", "detections_per_frame", "pd_at_fa1"} <= set(rec)
        assert {"auc", "cap_fa_per_frame"} <= set(data["roc"][key][tag])
        assert key in data["runtime_sec"]
        assert key in data["memory_bytes"]
        assert data["memory_bytes"][key] > 0
    assert data["selection"]["main"] in keys
    assert data["selection"]["backup"] in keys
    assert (tmp_path / "bg_pd_vs_snr.png").exists()
    assert (tmp_path / "bg_auc_vs_snr.png").exists()
    assert (tmp_path / "bg_runtime.png").exists()
