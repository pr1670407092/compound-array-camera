"""Stage-3 background-suppression score families.

Every score map follows the trackbench convention: larger = more target-like,
so one threshold rule works for all families.  Thresholds are calibrated only
on noise-only frames, never on target truth.
"""

from __future__ import annotations

from typing import Any

import numpy as np
from scipy import ndimage as ndi

from trackbench import methods, synth

PFA = 1e-5
IIR_ALPHAS = (0.05, 0.10, 0.20)
IIR_KEYS: dict[str, float] = {
    f"iir_a{int(round(a * 100)):03d}": a for a in IIR_ALPHAS
}
VIBE_N = 20
VIBE_R = 20.0
VIBE_MIN_MATCH = 2
VIBE_UPDATE_P = 1.0 / 16.0
VIBE_SEED = 20240517

_NEIGHBOR_OFFSETS = np.array(
    [[-1, -1], [-1, 0], [-1, 1], [0, -1], [0, 1], [1, -1], [1, 0], [1, 1]],
    dtype=np.int64,
)

METHOD_INFO: list[dict[str, str]] = [
    {
        "key": "frame_diff",
        "label": "frame_diff",
        "family": "registered temporal",
        "description": "current frame minus globally shift-registered previous frame",
    },
    *[
        {
            "key": key,
            "label": f"IIR alpha={alpha:g}",
            "family": "causal IIR",
            "description": (
                f"bg_t = {alpha:g}*bg_(t-1) + {1.0 - alpha:g}*frame_t; "
                "score = frame_t - bg_(t-1)"
            ),
        }
        for key, alpha in IIR_KEYS.items()
    ],
    {
        "key": "temporal_median",
        "label": "temporal_median",
        "family": "causal temporal",
        "description": "frame minus the median of the previous 9 frames",
    },
    {
        "key": "tophat",
        "label": "tophat",
        "family": "morphology",
        "description": "9x9 grey-opening top-hat",
    },
    {
        "key": "vibe",
        "label": "ViBe",
        "family": "sample model",
        "description": (
            "20 samples/pixel, R=20 LSB, min_match=2, update p=1/16 gated to "
            "matched (background) pixels plus one random-neighbor update; "
            "samples are shifted by the estimated global background motion; "
            "score = d_min - n_match*(R+1)"
        ),
    },
]
METHOD_KEYS: list[str] = [m["key"] for m in METHOD_INFO]


def iir_score_maps(
    frames: np.ndarray,
    alpha: float,
    start: int = synth.EVAL_START,
) -> list[np.ndarray]:
    """Causal IIR background subtraction for frames ``start..T-1``."""
    f = np.asarray(frames, dtype=np.float32)
    bg = f[0].copy()
    out: list[np.ndarray] = []
    for t in range(1, len(f)):
        score = f[t] - bg
        if t >= start:
            out.append(score)
        bg *= alpha
        bg += (1.0 - alpha) * f[t]
    return out


def vibe_score_maps(
    frames: np.ndarray,
    start: int = synth.EVAL_START,
    n_samples: int = VIBE_N,
    r: float = VIBE_R,
    min_match: int = VIBE_MIN_MATCH,
    update_prob: float = VIBE_UPDATE_P,
    seed: int = VIBE_SEED,
    shifts: list[tuple[float, float]] | None = None,
) -> list[np.ndarray]:
    """Registered ViBe-style sample background.

    The sample model is shifted by the estimated global background motion
    before each comparison.  The score combines the sample-hit count with the
    continuous nearest-sample distance, so a Pfa threshold is meaningful even
    though the hit count itself is integer-valued.
    """
    f = np.asarray(frames, dtype=np.float32)
    T, H, W = f.shape
    rng = np.random.default_rng(seed)
    if shifts is None:
        shifts = methods.estimate_shifts(f)
    samples = np.repeat(f[0][None, :, :], n_samples, axis=0).copy()
    out: list[np.ndarray] = []
    for t in range(1, T):
        sh = shifts[t] if t < len(shifts) else shifts[-1]
        samples = ndi.shift(
            samples, shift=(0.0, float(sh[0]), float(sh[1])),
            order=1, mode="reflect", prefilter=False,
        )
        d = samples - f[t]
        np.abs(d, out=d)
        d_min = d.min(axis=0)
        n_match = (d < r).sum(axis=0)
        if t >= start:
            score = d_min - n_match * (r + 1.0)
            out.append(score.astype(np.float32))
        background = n_match >= min_match
        upd = background & (rng.random((H, W)) < update_prob)
        ys, xs = np.nonzero(upd)
        if ys.size:
            vals = f[t][ys, xs]
            k = rng.integers(0, n_samples, ys.size)
            samples[k, ys, xs] = vals
            nb = _NEIGHBOR_OFFSETS[rng.integers(0, len(_NEIGHBOR_OFFSETS), ys.size)]
            ny = np.clip(ys + nb[:, 0], 0, H - 1)
            nx = np.clip(xs + nb[:, 1], 0, W - 1)
            k2 = rng.integers(0, n_samples, ys.size)
            samples[k2, ny, nx] = vals
    return out


def score_maps(
    key: str,
    frames: np.ndarray,
    start: int = synth.EVAL_START,
    shifts: list[tuple[float, float]] | None = None,
) -> list[np.ndarray]:
    """Score maps for frames ``start..T-1``; list index 0 is frame ``start``."""
    f = np.asarray(frames, dtype=np.float32)
    T = len(f)
    start = int(np.clip(start, 1, T))
    if key in IIR_KEYS:
        return iir_score_maps(f, IIR_KEYS[key], start)
    if key == "frame_diff":
        sh = shifts if shifts is not None else methods.estimate_shifts(f)
        return [methods.frame_diff_score(f, t, sh)[0] for t in range(start, T)]
    if key == "temporal_median":
        return [methods.temporal_median_score(f, t) for t in range(start, T)]
    if key == "tophat":
        return [methods.tophat_score(f[t]) for t in range(start, T)]
    if key == "vibe":
        return vibe_score_maps(f, start, shifts=shifts)
    raise KeyError(f"unknown method {key!r}")


def calibrate_background(
    name: str,
    noise_frames: np.ndarray,
    pfa: float = PFA,
) -> dict[str, Any]:
    """Per-method threshold/floor from noise-only score maps, frames >= 9."""
    f = np.asarray(noise_frames, dtype=np.float32)
    out: dict[str, Any] = {
        "background": name,
        "n_noise_frames": int(len(f)),
        "eval_start": synth.EVAL_START,
        "pfa": float(pfa),
        "methods": {},
    }
    for key in METHOD_KEYS:
        maps = score_maps(key, f)
        if not maps:
            out["methods"][key] = {
                "threshold": 0.0,
                "roc_floor": 0.0,
                "roc_scale": 1.0,
                "n_samples": 0,
            }
            continue
        vals = np.concatenate([m.ravel() for m in maps])
        thr = methods.quantile_threshold(vals, pfa)
        floor = methods.safe_quantile(vals, 0.90)
        scale = thr - floor
        if not np.isfinite(scale) or scale <= 0.0:
            scale = 1.0
        out["methods"][key] = {
            "threshold": float(thr),
            "roc_floor": float(floor),
            "roc_scale": float(scale),
            "n_samples": int(vals.size),
            "score_min": float(vals.min()),
            "score_max": float(vals.max()),
        }
    return out


def memory_bytes(height: int, width: int, dtype_bytes: int = 4) -> dict[str, int]:
    """Approximate persistent model state per method, in bytes."""
    frame = height * width * dtype_bytes
    mem = {"frame_diff": 2 * frame, "tophat": 2 * frame}
    for key in IIR_KEYS:
        mem[key] = frame
    mem["temporal_median"] = 9 * height * width * 2
    mem["vibe"] = VIBE_N * height * width * dtype_bytes
    return mem
