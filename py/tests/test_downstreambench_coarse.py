"""Tests for the stage-4 coarse detection / ROI benchmark."""

from __future__ import annotations

import json

import numpy as np

from downstreambench import coarse, run_coarse


def test_global_ccl_finds_two_blobs_with_weighted_centroids():
    score = np.zeros((64, 64), dtype=np.float32)
    score[10:13, 20:23] = 10.0
    score[40:42, 50:52] = 6.0
    dets = coarse.detect("global", score, {"thr": 1.0})
    assert len(dets) == 2
    pos = sorted(((d.x, d.y) for d in dets))
    assert np.hypot(pos[0][0] - 21.0, pos[0][1] - 11.0) < 0.1
    assert np.hypot(pos[1][0] - 50.5, pos[1][1] - 40.5) < 0.1
    assert sorted(d.score for d in dets) == [6.0, 10.0]


def test_cfar_scores_are_finite_and_shaped():
    rng = np.random.default_rng(0)
    x = (rng.standard_normal((64, 64)) * 10.0).astype(np.float32)
    for fn in (coarse.ca_cfar_score, coarse.os_cfar_score):
        out = fn(x)
        assert out.shape == x.shape
        assert out.dtype == np.float32
        assert np.isfinite(out).all()

    bright = np.zeros((64, 64), dtype=np.float32)
    bright[32, 32] = 100.0
    assert float(coarse.ca_cfar_score(bright)[32, 32]) > 10.0
    assert float(coarse.os_cfar_score(bright)[32, 32]) > 10.0


def test_dual_threshold_keeps_only_high_confidence_components():
    score = np.zeros((64, 64), dtype=np.float32)
    score[8:11, 8:11] = 10.0
    score[40:43, 40:43] = 5.0
    dets = coarse.detect("dual", score, {"low": 1.0, "high": 8.0})
    assert len(dets) == 1
    assert np.hypot(dets[0].x - 9.0, dets[0].y - 9.0) < 0.1
    assert dets[0].score == 10.0
    # without the high-confidence gate both blobs survive the low threshold
    assert len(coarse.detect("dual", score, {"low": 1.0, "high": 0.0})) == 2


def test_budget_candidates_are_ranked_and_capped():
    score = np.zeros((64, 64), dtype=np.float32)
    score[10:13, 10:13] = 3.0
    score[30:33, 30:33] = 9.0
    score[50:53, 50:53] = 6.0
    cands = coarse.local_max_candidates(score, max_candidates=10)
    assert cands.shape == (2, 3) or cands.shape == (3, 3)
    assert cands.shape[1] == 3
    assert np.all(np.diff(cands[:, 2]) <= 0)
    assert cands[0, 2] == 9.0
    capped = coarse.local_max_candidates(score, max_candidates=1)
    assert capped.shape == (1, 3)
    assert capped[0, 2] == 9.0


def test_quick_benchmark_writes_required_json(tmp_path):
    out = run_coarse.main(["--quick", "--outdir", str(tmp_path)])
    path = tmp_path / "coarse_results_quick.json"
    assert path.exists()
    data = json.loads(path.read_text(encoding="utf-8"))
    assert set(data) >= {
        "meta",
        "methods",
        "detection",
        "budget",
        "calibration",
        "runtime_sec",
        "selection",
    }
    assert out["meta"]["quick"] is True
    keys = {m["key"] for m in data["methods"]}
    assert keys == set(coarse.METHOD_KEYS)
    for key in keys:
        assert key in data["detection"]
        assert "4" in data["detection"][key]
        assert set(data["detection"][key]["4"]) >= {
            "pd",
            "fa_per_frame",
            "roi_per_frame",
            "roi_fraction",
            "data_reduction",
        }
        assert key in data["budget"]
        for b in coarse.BUDGETS:
            assert set(data["budget"][key][str(b)]) >= {
                "pd",
                "roi_per_frame",
                "roi_fraction",
                "data_reduction",
            }
        assert isinstance(data["runtime_sec"][key], float)
    assert data["calibration"]
    assert set(data["selection"]) >= {"main", "backup", "reason"}
    assert data["selection"]["main"] in keys
    assert (tmp_path / "coarse_recall_vs_roi.png").exists()
    assert (tmp_path / "coarse_summary.png").exists()
