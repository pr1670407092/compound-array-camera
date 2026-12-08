"""Tests for the stage-8 multi-target association benchmark."""

from __future__ import annotations

import json

import numpy as np
import pytest

from downstreambench import assoc, common, run_assoc


def test_gospa_known_cases():
    cutoff, p, alpha = 20.0, 2.0, 2.0
    assert common.gospa([], [], cutoff=cutoff, p=p, alpha=alpha) == 0.0
    exact = common.gospa(
        [(10.0, 10.0, 1.0)], [(10.0, 10.0, 0)], cutoff=cutoff, p=p, alpha=alpha
    )
    assert exact == pytest.approx(0.0)
    miss = common.gospa([], [(10.0, 10.0, 0)], cutoff=cutoff, p=p, alpha=alpha)
    assert miss == pytest.approx(cutoff / np.sqrt(alpha))
    false = common.gospa(
        [(10.0, 10.0, 1.0)], [], cutoff=cutoff, p=p, alpha=alpha
    )
    assert false == pytest.approx(cutoff)


def test_scene_generator_is_deterministic():
    a = assoc.make_scene(0, n_frames=50, n_targets=20)
    b = assoc.make_scene(0, n_frames=50, n_targets=20)
    c = assoc.make_scene(1, n_frames=50, n_targets=20)
    assert len(a.dets) == len(a.truth) == 50
    assert all(d.ndim == 2 and d.shape[1] == 3 for d in a.dets)
    assert all(isinstance(fr, list) for fr in a.truth)
    for frame_a, frame_b in zip(a.dets, b.dets):
        assert np.array_equal(frame_a, frame_b)
    assert any(
        not np.array_equal(frame_a, frame_c)
        for frame_a, frame_c in zip(a.dets, c.dets)
    )
    scores = np.concatenate([d[:, 2] for d in a.dets if len(d)])
    assert set(np.unique(scores)) <= {assoc.TARGET_SCORE, assoc.CLUTTER_SCORE}
    ids = {tid for fr in a.truth for _, _, tid in fr}
    assert len(ids) == 20
    counts = [len(fr) for fr in a.truth]
    assert min(counts) < max(counts)  # entries and/or exits change cardinality


def test_scene_generator_has_close_encounters():
    scene = assoc.make_scene(0, n_frames=50, n_targets=20)
    closest = []
    for frame in scene.truth:
        pts = np.array([[x, y] for x, y, _ in frame], dtype=float)
        dist = np.linalg.norm(pts[:, None, :] - pts[None, :, :], axis=2)
        np.fill_diagonal(dist, np.inf)
        closest.append(float(dist.min()))
    assert min(closest) < 10.0


def _crossing_scene(n_frames: int = 14):
    dets, truth = [], []
    for t in range(n_frames):
        a = np.array([100.0 + 6.0 * t, 200.0])
        b = np.array([184.0 - 6.0 * t, 204.0])
        truth.append([(float(a[0]), float(a[1]), 0), (float(b[0]), float(b[1]), 1)])
        dets.append(np.array([[a[0], a[1], 1.0], [b[0], b[1], 1.0]]))
    return dets, truth


def test_gnn_keeps_ids_through_crossing():
    dets, truth = _crossing_scene()
    est = assoc.run_gnn(dets)
    metrics = assoc.evaluate_frames(est, truth)
    assert metrics.id_switches == 0
    assert metrics.purity == pytest.approx(1.0)
    assert metrics.cardinality_error < 0.5
    final = est[-1]
    assert len(final) == 2
    for x, y, _ in final:
        assert min(np.hypot(x - tx, y - ty) for tx, ty, _ in truth[-1]) < 1.5


def test_jpda_tracks_crossing_without_switches():
    dets, truth = _crossing_scene()
    est = assoc.run_jpda(dets)
    metrics = assoc.evaluate_frames(est, truth)
    assert len(est[-1]) == 2
    assert metrics.id_switches == 0


def test_gmphd_cardinality_on_two_target_scene():
    rng = np.random.default_rng(7)
    dets, truth = [], []
    for t in range(40):
        a = np.array([60.0 + 1.0 * t, 100.0 + 0.4 * t])
        b = np.array([200.0 - 0.8 * t, 300.0 + 0.3 * t])
        truth.append([(float(a[0]), float(a[1]), 0), (float(b[0]), float(b[1]), 1)])
        frame = []
        for target in (a, b):
            z = target + rng.normal(0.0, 0.5, 2)
            frame.append([z[0], z[1], 1.0])
        dets.append(np.array(frame))
    est = assoc.run_gmphd(dets)
    counts = np.array([len(f) for f in est], dtype=float)
    assert counts[-10:].mean() == pytest.approx(2.0, abs=0.5)
    final = est[-1]
    assert len(final) == 2
    for x, y, _ in final:
        assert min(np.hypot(x - tx, y - ty) for tx, ty, _ in truth[-1]) < 4.0


def test_quick_benchmark_json_and_figures(tmp_path):
    returned = run_assoc.main(["--quick", "--outdir", str(tmp_path)])
    path = tmp_path / "assoc_results_quick.json"
    assert path.exists()
    data = json.loads(path.read_text(encoding="utf-8"))
    assert set(data) >= {"meta", "methods", "results", "per_scene", "selection"}
    assert data["meta"]["n_scenes"] == 3
    assert data["meta"]["n_frames"] == 30
    assert data["meta"]["n_targets"] == 8
    assert data["meta"]["p_detect"] == pytest.approx(0.9)
    assert data["meta"]["clutter_per_frame"] == pytest.approx(8.0)
    assert data["meta"]["noise_sigma"] == pytest.approx(1.5)

    keys = {m["key"] for m in data["methods"]}
    assert keys == set(data["results"]) == set(data["per_scene"])
    assert keys == set(run_assoc.METHOD_KEYS)
    required = {
        "gospa",
        "gospa_std",
        "cardinality_error",
        "id_switches",
        "purity",
        "false_tracks",
        "runtime_sec",
    }
    for key in keys:
        assert set(data["results"][key]) == required
        assert 0.0 <= data["results"][key]["purity"] <= 1.0
        assert len(data["per_scene"][key]) == 3
    best = min(keys, key=lambda k: data["results"][k]["gospa"])
    assert data["selection"]["main"] == best
    assert data["selection"]["backup"] in keys
    assert returned["selection"] == data["selection"]

    for name in ("assoc_gospa.png", "assoc_idsw.png", "assoc_runtime.png"):
        fig = tmp_path / name
        assert fig.exists() and fig.stat().st_size > 0
