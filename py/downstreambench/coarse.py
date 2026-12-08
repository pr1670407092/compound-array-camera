"""Stage-4 coarse detection / ROI methods on the registered frame difference.

All detectors receive the same registered frame difference (stage-3 output),
so the comparison isolates the coarse detector from the background method.
Thresholds are calibrated on noise-only frames from the same detector score at
a target per-pixel Pfa; truth is never used for calibration.
"""

from __future__ import annotations

from typing import Any

import numpy as np
from scipy import ndimage as ndi

from trackbench.methods import (
    Detection,
    detect_components,
    detect_local_max,
    matched_score,
    quantile_threshold,
    tophat_score,
)

ROI_SIZE = 32
PFA = 1e-5
PFA_LOW = 1e-2
PFA_HIGH = 1e-4
CFAR_SIZE = 15
CFAR_GUARD = 5
OS_PERCENTILE = 75.0
CFAR_EPS = 1e-3  # LSB floor; the frame difference is zero-mean clutter noise
BUDGETS = (10, 30, 100, 300, 1000)
MAX_CANDIDATES = max(BUDGETS)

METHOD_INFO = [
    (
        "global",
        "Global Pfa=1e-5",
        "threshold",
        "Frame-diff threshold at per-pixel Pfa=1e-5, 3x3 CCL, weighted centroid",
    ),
    (
        "dual",
        "Dual Pfa 1e-2/1e-4",
        "threshold",
        "Pfa=1e-2 CCL, keep components whose max exceeds the Pfa=1e-4 threshold",
    ),
    (
        "ca_cfar",
        "CA-CFAR 15x15/5x5",
        "cfar",
        "Cell-averaging CFAR (15x15 window, 5x5 guard) on |frame diff|",
    ),
    (
        "os_cfar",
        "OS-CFAR p75",
        "cfar",
        "Order-statistic CFAR: 75th percentile over 15x15 as noise estimate",
    ),
    (
        "tophat",
        "9x9 top-hat",
        "morphology",
        "9x9 grey-opening top-hat of the frame difference",
    ),
    (
        "matched",
        "Gaussian matched filter",
        "filter",
        "Zero-mean Gaussian matched filter (sigma=1.0) of the frame difference",
    ),
    (
        "localmax",
        "3x3 local maxima",
        "peak",
        "3x3 local maxima of the frame difference above a Pfa=1e-5 threshold",
    ),
]
METHOD_KEYS = tuple(m[0] for m in METHOD_INFO)


def ca_cfar_score(
    score: np.ndarray,
    size: int = CFAR_SIZE,
    guard: int = CFAR_GUARD,
    eps: float = CFAR_EPS,
) -> np.ndarray:
    """CA-CFAR normalised score ``(x - mean_train) / max(mean_train, eps)``.

    The training statistic averages ``|x|``: the registered frame difference
    is zero-mean, so a signed local mean would not estimate the noise level.
    """
    x = np.asarray(score, dtype=np.float32)
    ax = np.abs(x)
    n_all = float(size * size)
    n_g = float(guard * guard)
    mean_all = ndi.uniform_filter(ax, size=size, mode="reflect")
    mean_guard = ndi.uniform_filter(ax, size=guard, mode="reflect")
    mean_train = (n_all * mean_all - n_g * mean_guard) / (n_all - n_g)
    mean_train = np.maximum(mean_train, eps)
    return ((x - mean_train) / mean_train).astype(np.float32)


def os_cfar_score(
    score: np.ndarray,
    size: int = CFAR_SIZE,
    percentile: float = OS_PERCENTILE,
    eps: float = CFAR_EPS,
) -> np.ndarray:
    """OS-CFAR normalised score using the 75th percentile as noise estimate."""
    x = np.asarray(score, dtype=np.float32)
    noise = ndi.percentile_filter(x, percentile, size=size, mode="reflect")
    noise = np.maximum(np.asarray(noise, dtype=np.float32), eps)
    return ((x - noise) / noise).astype(np.float32)


def method_score(key: str, diff: np.ndarray) -> np.ndarray:
    """Map the registered frame difference to the method's score map."""
    if key in ("global", "dual", "localmax"):
        return np.asarray(diff, dtype=np.float32)
    if key == "ca_cfar":
        return ca_cfar_score(diff)
    if key == "os_cfar":
        return os_cfar_score(diff)
    if key == "tophat":
        return tophat_score(diff)
    if key == "matched":
        return matched_score(diff)
    raise ValueError(f"unknown method {key}")


def dual_detect(score: np.ndarray, thr_low: float, thr_high: float) -> list[Detection]:
    """Low-threshold CCL, kept only when a component's maximum is high-confidence."""
    return [d for d in detect_components(score, thr_low) if d.score >= float(thr_high)]


def detect(key: str, score: np.ndarray, thresholds: dict[str, float]) -> list[Detection]:
    """Extract ROIs from the method score map at its operating threshold."""
    if key == "dual":
        return dual_detect(score, thresholds["low"], thresholds["high"])
    if key == "localmax":
        return detect_local_max(score, thresholds["thr"], size=3)
    return detect_components(score, thresholds["thr"])


def _concat(maps: list[np.ndarray]) -> np.ndarray:
    return np.concatenate([np.asarray(m, dtype=np.float64).ravel() for m in maps])


def calibrate(noise_diffs: list[np.ndarray]) -> dict[str, Any]:
    """Per-background thresholds from noise-only registered frame differences."""
    diff_vals = _concat(noise_diffs)
    thresholds: dict[str, dict[str, float]] = {
        "global": {"thr": quantile_threshold(diff_vals, PFA)},
        "dual": {
            "low": quantile_threshold(diff_vals, PFA_LOW),
            "high": quantile_threshold(diff_vals, PFA_HIGH),
        },
        "localmax": {"thr": quantile_threshold(diff_vals, PFA)},
    }
    samples = {"diff": int(diff_vals.size)}
    for key in ("ca_cfar", "os_cfar", "tophat", "matched"):
        vals = _concat([method_score(key, d) for d in noise_diffs])
        thresholds[key] = {"thr": quantile_threshold(vals, PFA)}
        samples[key] = int(vals.size)
    return {
        "n_diff_maps": int(len(noise_diffs)),
        "samples": samples,
        "thresholds": thresholds,
    }


def local_max_candidates(
    score: np.ndarray,
    max_candidates: int = MAX_CANDIDATES,
    size: int = 3,
) -> np.ndarray:
    """Top local-maximum ROIs of ``score`` as ``(x, y, score)``, best first.

    Restricting to the ``max_candidates`` highest local maxima before the
    connected-component step keeps the plateau labelling cheap.
    """
    s = np.asarray(score, dtype=np.float32)
    mf = ndi.maximum_filter(s, size=size, mode="nearest")
    mask = s >= mf
    n = int(mask.sum())
    if n == 0:
        return np.empty((0, 3), dtype=np.float64)
    if n > max_candidates:
        vals = s[mask]
        kth = np.partition(vals, n - max_candidates)[n - max_candidates]
        mask &= s >= kth
    lab, n_lab = ndi.label(mask, structure=np.ones((3, 3), dtype=np.int8))
    if n_lab == 0:
        return np.empty((0, 3), dtype=np.float64)
    idx = np.arange(1, n_lab + 1)
    maxs = np.asarray(ndi.maximum(s, lab, idx), dtype=np.float64)
    coms = np.asarray(ndi.center_of_mass(mask, lab, idx), dtype=np.float64).reshape(-1, 2)
    arr = np.column_stack([coms[:, 1], coms[:, 0], maxs])
    order = np.argsort(-arr[:, 2], kind="stable")[:max_candidates]
    return arr[order]


def budget_candidates(
    key: str,
    score: np.ndarray,
    thresholds: dict[str, float],
    max_candidates: int = MAX_CANDIDATES,
) -> np.ndarray:
    """Candidate ROIs for the budget sweep, sorted by score (best first)."""
    if key == "dual":
        dets = detect_components(score, thresholds["low"])
        if not dets:
            return np.empty((0, 3), dtype=np.float64)
        arr = np.asarray([[d.x, d.y, d.score] for d in dets], dtype=np.float64)
        order = np.argsort(-arr[:, 2], kind="stable")[:max_candidates]
        return arr[order]
    return local_max_candidates(score, max_candidates=max_candidates)


def roi_fraction(n_roi: int, shape: tuple[int, int], roi: int = ROI_SIZE) -> float:
    """Fraction of the frame covered by ``n_roi`` disjoint ``roi``x``roi`` windows."""
    return float(min(1.0, n_roi * roi * roi / float(shape[0] * shape[1])))
