"""Shared data and metrics for downstream-stage experiments.

The three P1 benchmarks (stage 3 background suppression, stage 4 coarse
detection/ROI, stage 8 association) use the same matching and GOSPA code so
their numbers are directly comparable.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from scipy.optimize import linear_sum_assignment

PROJECT = Path(__file__).resolve().parents[2]
DATA_ROOT = PROJECT / "py" / "data" / "downstreambench"
DESIGN_ROOT = PROJECT / "design"


def det_array(dets) -> np.ndarray:
    """Normalize detections to an ``(N, 3)`` float array ``(x, y, score)``.

    Accepts ``(x, y)`` / ``(x, y, score)`` tuples or objects with ``.x`` and
    ``.y`` (the trackbench ``Detection`` type).
    """
    if dets is None:
        return np.empty((0, 3), dtype=np.float64)
    rows: list[tuple[float, float, float]] = []
    for d in dets:
        if hasattr(d, "x"):
            rows.append((float(d.x), float(d.y), float(getattr(d, "score", 0.0))))
        else:
            a = tuple(float(v) for v in d)
            rows.append((a[0], a[1], a[2] if len(a) > 2 else 0.0))
    return np.asarray(rows, dtype=np.float64).reshape(-1, 3)


def truth_array(truth) -> np.ndarray:
    """Normalize truth to an ``(N, 2)`` float array."""
    return np.asarray(
        [(float(x), float(y)) for x, y, _ in truth], dtype=np.float64
    ).reshape(-1, 2)


def match_frame(
    dets,
    truth,
    radius: float = 2.0,
) -> tuple[list[tuple[int, int, float]], int, int]:
    """Greedy one-to-one matching within ``radius`` pixels.

    Returns ``(matches, false_alarms, missed)`` where each match is
    ``(det_index, truth_index, distance)``.  Greedy by distance is the same
    convention as ``py/trackbench``.
    """
    d = det_array(dets)
    t = truth_array(truth)
    if d.size == 0 or t.size == 0:
        return [], int(len(d)), int(len(t))
    pairs: list[tuple[float, int, int]] = []
    for i in range(len(d)):
        dx = d[i, 0] - t[:, 0]
        dy = d[i, 1] - t[:, 1]
        dist = np.hypot(dx, dy)
        for j in np.nonzero(dist <= radius)[0]:
            pairs.append((float(dist[j]), i, int(j)))
    pairs.sort(key=lambda z: z[0])
    used_d: set[int] = set()
    used_t: set[int] = set()
    matches: list[tuple[int, int, float]] = []
    for dist, i, j in pairs:
        if i in used_d or j in used_t:
            continue
        used_d.add(i)
        used_t.add(j)
        matches.append((i, j, dist))
    return matches, len(d) - len(used_d), len(t) - len(used_t)


@dataclass
class DetectionAccum:
    """Accumulate Pd / false alarms / position RMSE over frames."""

    tp: int = 0
    n_truth: int = 0
    fa: int = 0
    n_frames: int = 0
    n_dets: int = 0
    se: float = 0.0
    n_match: int = 0

    def add(self, dets, truth) -> None:
        matches, fa, _ = match_frame(dets, truth)
        self.tp += len(matches)
        self.n_truth += len(truth)
        self.fa += fa
        self.n_frames += 1
        self.n_dets += len(det_array(dets))
        for _, _, dist in matches:
            self.se += dist * dist
            self.n_match += 1

    def summary(self) -> dict:
        return {
            "pd": self.tp / self.n_truth if self.n_truth else 0.0,
            "fa_per_frame": self.fa / self.n_frames if self.n_frames else 0.0,
            "rmse": float(np.sqrt(self.se / self.n_match)) if self.n_match else None,
            "n_truth": self.n_truth,
            "n_matched": self.n_match,
            "n_frames": self.n_frames,
            "detections_per_frame": (
                self.n_dets / self.n_frames if self.n_frames else 0.0
            ),
        }


def gospa(
    est,
    truth,
    cutoff: float = 20.0,
    p: float = 2.0,
    alpha: float = 2.0,
) -> float:
    """GOSPA distance for unlabeled 2-D positions.

    ``cutoff`` is the maximum admissible localization error (px).  Missed
    targets cost ``cutoff**p / alpha``; false targets cost ``cutoff**p``.
    """
    x = det_array(est)[:, :2]
    y = truth_array(truth)
    m, n = len(x), len(y)
    c = float(cutoff)
    if m == 0 and n == 0:
        return 0.0
    if m == 0:
        return float(((c**p / alpha) * n) ** (1.0 / p))
    if n == 0:
        return float((c**p * m) ** (1.0 / p))
    d = np.linalg.norm(x[:, None, :] - y[None, :, :], axis=2)
    d = np.minimum(d, c)
    cost = d**p
    rows, cols = linear_sum_assignment(cost)
    matched = float(cost[rows, cols].sum())
    missed = max(n - m, 0)
    false = max(m - n, 0)
    total = matched + (c**p / alpha) * missed + c**p * false
    return float(total ** (1.0 / p))


@dataclass
class GospaAccum:
    total: float = 0.0
    n_frames: int = 0
    n_truth: int = 0
    n_est: int = 0

    def add(self, est, truth, cutoff: float = 20.0) -> None:
        self.total += gospa(est, truth, cutoff=cutoff)
        self.n_frames += 1
        self.n_truth += len(truth)
        self.n_est += len(det_array(est))

    def summary(self) -> dict:
        return {
            "gospa": self.total / self.n_frames if self.n_frames else 0.0,
            "n_frames": self.n_frames,
            "mean_truth": self.n_truth / self.n_frames if self.n_frames else 0.0,
            "mean_est": self.n_est / self.n_frames if self.n_frames else 0.0,
        }


def id_switches(assignments: list[dict[int, int]]) -> int:
    """Number of truth-to-track identity changes over a frame sequence.

    ``assignments[t]`` maps truth id -> track id at frame ``t``.  Only truth
    targets present in consecutive evaluated frames are counted.
    """
    last: dict[int, int] = {}
    switches = 0
    for frame in assignments:
        for tid, tr_id in frame.items():
            if tid in last and last[tid] != tr_id:
                switches += 1
            last[tid] = tr_id
    return switches


def track_purity(track_truth: dict[int, list[int | None]]) -> float:
    """Mean fraction of each track's matched frames that share one truth id."""
    vals: list[float] = []
    for ids in track_truth.values():
        clean = [int(i) for i in ids if i is not None]
        if not clean:
            continue
        counts = np.bincount(clean)
        vals.append(float(counts.max()) / len(clean))
    return float(np.mean(vals)) if vals else 0.0


def save_json(path: Path | str, obj) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


class Timer:
    """Wall-clock timer usable as a context manager."""

    def __init__(self) -> None:
        self.t0 = time.perf_counter()
        self.elapsed = 0.0

    def __enter__(self) -> "Timer":
        self.t0 = time.perf_counter()
        return self

    def __exit__(self, *exc) -> None:
        self.elapsed = time.perf_counter() - self.t0
