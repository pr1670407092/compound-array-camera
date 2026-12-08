"""Tests for the trackbench synthetic data, calibration, detector and metrics."""

from __future__ import annotations

import numpy as np
import pytest

from trackbench import methods, run, synth


def test_load_backgrounds_shape_and_range():
    bgs = synth.load_backgrounds(n=4)
    assert len(bgs) == 4
    for bg in bgs:
        assert bg.image.shape == (512, 512)
        assert bg.image.dtype == np.float32
        assert float(bg.image.min()) >= 0.0
        assert float(bg.image.max()) <= 4095.0
        assert bg.scale > 0


def test_target_injection_peak_and_integral():
    img = np.zeros((64, 64), dtype=np.float32)
    synth.render_gaussian_patch(img, 32.3, 30.7, sigma=1.0, amplitude=100.0)
    iy, ix = np.unravel_index(int(np.argmax(img)), img.shape)
    # the subpixel centre is not a sample point, so the sampled peak is lower
    assert 80.0 < float(img.max()) <= 100.0
    assert abs(ix - 32.3) <= 1
    assert abs(iy - 30.7) <= 1
    # discrete Gaussian integral ~ 2*pi*sigma^2*amplitude
    assert abs(float(img.sum()) - 2.0 * np.pi * 100.0) < 5.0


def test_sequence_is_deterministic_and_bounded():
    rng = np.random.default_rng(0)
    bg = synth.Background(
        name="tiny",
        image=np.full((64, 64), 10.0, dtype=np.float32),
        source_mode="test",
        path="",
        scale=1.0,
    )
    a = synth.make_sequence(bg, snr=4.0, seed=3, n_frames=12, n_targets=10, noise_sigma=20.0)
    b = synth.make_sequence(bg, snr=4.0, seed=3, n_frames=12, n_targets=10, noise_sigma=20.0)
    c = synth.make_sequence(bg, snr=4.0, seed=4, n_frames=12, n_targets=10, noise_sigma=20.0)
    assert np.array_equal(a.frames, b.frames)
    assert not np.array_equal(a.frames, c.frames)
    assert a.frames.dtype == np.uint16
    assert a.frames.min() >= 0 and a.frames.max() <= 4095
    assert len(a.truth) == 12
    assert all(isinstance(fr, list) for fr in a.truth)


def test_threshold_calibration_tail_probability():
    rng = np.random.default_rng(123)
    x = rng.standard_normal(2_000_000)
    for pfa in (1e-3, 1e-4):
        thr = methods.quantile_threshold(x, pfa)
        empirical = float(np.mean(x > thr))
        assert empirical <= pfa * 1.5 + 1e-6
        assert empirical >= pfa * 0.5 - 1e-6
        assert thr == methods.quantile_threshold(x, pfa)


def test_tophat_detects_injected_target_on_small_frame():
    frame = np.full((64, 64), 100.0, dtype=np.float32)
    synth.render_gaussian_patch(frame, 31.7, 33.2, sigma=1.0, amplitude=400.0)
    score = methods.tophat_score(frame.astype(np.uint16))
    thr = methods.quantile_threshold(score, pfa=0.01)
    dets = methods.detect_components(score, thr)
    assert dets
    assert any(np.hypot(d.x - 31.7, d.y - 33.2) <= 1.5 for d in dets)


def test_coarse_roi_stage_counts_are_consistent():
    tophat = np.zeros((64, 64), dtype=np.float32)
    matched = np.zeros((64, 64), dtype=np.float32)
    synth.render_gaussian_patch(tophat, 32.0, 32.0, 1.0, 100.0)
    synth.render_gaussian_patch(matched, 32.0, 32.0, 1.0, 100.0)
    dets, counts, cx, cy, scores = methods.coarse_roi_frame(tophat, matched, 10.0, 5.0, roi=32)
    assert len(dets) >= 1
    assert counts["stage1_pixels"] > 0
    assert counts["stage2_components"] >= 1
    assert counts["stage3_rois"] == counts["stage2_components"]
    assert counts["stage4_detections"] == len(dets)
    assert cx.shape == cy.shape == scores.shape


def test_match_and_metric_shapes():
    dets = [methods.Detection(10.0, 10.0, 5.0), methods.Detection(50.0, 50.0, 3.0)]
    truth = [(10.4, 10.2, 0), (20.0, 20.0, 1)]
    matches, fa, miss = run._match_frame(dets, truth)
    assert len(matches) == 1
    assert fa == 1
    assert miss == 1
    acc = run.Accum()
    acc.add(dets, truth)
    s = acc.summary()
    assert set(s) >= {"pd", "fa_per_frame", "rmse", "n_truth", "n_frames"}
    assert s["pd"] == pytest.approx(0.5)
    assert s["fa_per_frame"] == pytest.approx(1.0)
    assert 0.0 <= s["rmse"] < 2.0


def test_dp_tbd_prefers_moving_target():
    # a target moving +1 px/frame should accumulate more DP score than noise
    maps = np.zeros((5, 32, 32), dtype=np.float32)
    for t in range(5):
        maps[t, 4 + t, 4 + t] = 100.0
    score = methods.dp_tbd_score(maps, t=4, window=5)
    iy, ix = np.unravel_index(int(np.argmax(score)), score.shape)
    assert (iy, ix) == (8, 8)
