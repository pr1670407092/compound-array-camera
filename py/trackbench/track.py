"""Global-nearest-neighbour association with a constant-velocity Kalman filter."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import linear_sum_assignment

from .methods import Detection

F = np.array(
    [[1.0, 0.0, 1.0, 0.0],
     [0.0, 1.0, 0.0, 1.0],
     [0.0, 0.0, 1.0, 0.0],
     [0.0, 0.0, 0.0, 1.0]]
)
H = np.array([[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0]])


def _q_matrix(accel_var: float = 0.05) -> np.ndarray:
    return accel_var * np.array(
        [[0.25, 0.0, 0.5, 0.0],
         [0.0, 0.25, 0.0, 0.5],
         [0.5, 0.0, 1.0, 0.0],
         [0.0, 0.5, 0.0, 1.0]]
    )


@dataclass
class KalmanTrack:
    tid: int
    x: np.ndarray
    P: np.ndarray
    hits: int = 1
    misses: int = 0
    confirmed: bool = False
    true_matches: int = 0
    matched_truth_ids: set[int] = field(default_factory=set)
    history: list[tuple[float, float]] = field(default_factory=list)

    def predict(self) -> tuple[float, float]:
        self.x = F @ self.x
        self.P = F @ self.P @ F.T + _Q
        return float(self.x[0]), float(self.x[1])

    def update(self, z: tuple[float, float]) -> None:
        zz = np.array(z, dtype=np.float64)
        S = H @ self.P @ H.T + R
        K = self.P @ H.T @ np.linalg.inv(S)
        self.x = self.x + K @ (zz - H @ self.x)
        self.P = (np.eye(4) - K @ H) @ self.P
        self.hits += 1
        self.misses = 0
        if self.hits >= CONFIRM_HITS:
            self.confirmed = True
        self.history.append((float(self.x[0]), float(self.x[1])))


_Q = _q_matrix()
R = np.diag([1.5 ** 2, 1.5 ** 2])
CONFIRM_HITS = 3
MAX_MISSES = 3
GATE = 12.0
MATCH_RADIUS = 2.0


def _det_xy(d: Detection | tuple[float, float]) -> tuple[float, float]:
    if isinstance(d, Detection):
        return float(d.x), float(d.y)
    return float(d[0]), float(d[1])


def run_tracker(
    detections_per_frame: list[list[Detection | tuple[float, float]]],
    truth_per_frame: list[list[tuple[float, float, int]]],
    eval_start: int = 0,
    gate: float = GATE,
    match_radius: float = MATCH_RADIUS,
) -> dict:
    """Track all frames, evaluating coverage / false tracks / ID switches.

    Tracks are confirmed after three hits and deleted after three consecutive
    misses.  Evaluation uses the final filtered position and a 2 px radius.
    """
    tracks: list[KalmanTrack] = []
    next_id = 0
    assignments: dict[int, dict[int, int]] = {}
    n_truth = 0
    covered = 0

    for t, (dets, truth) in enumerate(zip(detections_per_frame, truth_per_frame)):
        active = [tr for tr in tracks if tr.misses <= MAX_MISSES]
        for tr in active:
            tr.predict()

        if active and dets:
            cost = np.empty((len(active), len(dets)), dtype=np.float64)
            for i, tr in enumerate(active):
                for j, d in enumerate(dets):
                    dx = tr.x[0] - _det_xy(d)[0]
                    dy = tr.x[1] - _det_xy(d)[1]
                    cost[i, j] = np.hypot(dx, dy)
            rows, cols = linear_sum_assignment(cost)
            matched_rows: set[int] = set()
            matched_cols: set[int] = set()
            for r, c in zip(rows, cols):
                if cost[r, c] <= gate:
                    active[r].update(_det_xy(dets[c]))
                    matched_rows.add(int(r))
                    matched_cols.add(int(c))
            unmatched_dets = [d for j, d in enumerate(dets) if j not in matched_cols]
            unmatched_tracks = [tr for i, tr in enumerate(active) if i not in matched_rows]
        else:
            unmatched_dets = list(dets)
            unmatched_tracks = list(active)

        for tr in unmatched_tracks:
            tr.misses += 1
            if tr.misses > MAX_MISSES:
                tr.P[:] = np.eye(4) * 1e6  # mark terminated

        for d in unmatched_dets:
            x, y = _det_xy(d)
            tr = KalmanTrack(
                tid=next_id,
                x=np.array([x, y, 0.0, 0.0], dtype=np.float64),
                P=np.diag([9.0, 9.0, 9.0, 9.0]),
            )
            tr.history.append((x, y))
            tracks.append(tr)
            next_id += 1

        if t >= eval_start:
            frame_assign: dict[int, int] = {}
            for tr in tracks:
                if tr.misses > MAX_MISSES:
                    continue
                # record whether this track is within 2 px of a truth target
                for (tx, ty, tid) in truth:
                    if np.hypot(tr.x[0] - tx, tr.x[1] - ty) <= match_radius:
                        tr.true_matches += 1
                        tr.matched_truth_ids.add(tid)
                        if tr.confirmed and tid not in frame_assign:
                            frame_assign[tid] = tr.tid
            assignments[t] = frame_assign
            n_truth += len(truth)
            covered += len(frame_assign)

    # ID switches: change of the confirmed track assigned to a truth target
    last: dict[int, int] = {}
    switches = 0
    for t in sorted(assignments):
        for tid, tr_id in assignments[t].items():
            if tid in last and last[tid] != tr_id:
                switches += 1
            last[tid] = tr_id

    confirmed = [tr for tr in tracks if tr.confirmed]
    false_tracks = sum(1 for tr in confirmed if tr.true_matches == 0)
    lengths = [len(tr.history) for tr in confirmed]
    return {
        "coverage": float(covered / n_truth) if n_truth else 0.0,
        "false_tracks": int(false_tracks),
        "id_switches": int(switches),
        "n_tracks": int(len(tracks)),
        "n_confirmed": int(len(confirmed)),
        "mean_confirmed_length": float(np.mean(lengths)) if lengths else 0.0,
        "n_truth": int(n_truth),
        "tracks": tracks,
        "assignments": assignments,
    }
