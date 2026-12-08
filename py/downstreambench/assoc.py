"""Stage-8 multi-target association benchmark on controlled synthetic scenes.

Scenes are detection-level: constant-velocity targets in a 512x512 field,
Bernoulli target detection with Gaussian measurement noise, and uniform
Poisson clutter.  Four trackers share the same constant-velocity Kalman
motion model and are scored with the shared GOSPA / identity metrics.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy.optimize import linear_sum_assignment
from scipy.special import logsumexp

from . import common

# scene / measurement model
WIDTH = 512
HEIGHT = 512
P_DETECT = 0.9
NOISE_SIGMA = 1.5
CLUTTER_PER_FRAME = 8.0
TARGET_SCORE = 1.0
CLUTTER_SCORE = 0.4
MIN_SPEED = 0.3
MAX_SPEED = 1.5
MARGIN = 40.0

# tracking
GATE = 12.0
CONFIRM_HITS = 3
MAX_MISSES = 3
ACCEL_VAR = 0.05
BIRTH_VEL_VAR = 1.0

# metrics
GOSPA_CUTOFF = 20.0
GOSPA_P = 2.0
GOSPA_ALPHA = 2.0
ID_MATCH_RADIUS = 5.0

F = np.array(
    [[1.0, 0.0, 1.0, 0.0],
     [0.0, 1.0, 0.0, 1.0],
     [0.0, 0.0, 1.0, 0.0],
     [0.0, 0.0, 0.0, 1.0]]
)
H = np.array([[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0]])


def _q_matrix(accel_var: float = ACCEL_VAR) -> np.ndarray:
    return accel_var * np.array(
        [[0.25, 0.0, 0.5, 0.0],
         [0.0, 0.25, 0.0, 0.5],
         [0.5, 0.0, 1.0, 0.0],
         [0.0, 0.5, 0.0, 1.0]]
    )


def _r_matrix(sigma: float = NOISE_SIGMA) -> np.ndarray:
    return np.eye(2) * float(sigma) ** 2


def _birth_cov(sigma: float = NOISE_SIGMA) -> np.ndarray:
    return np.diag([float(sigma) ** 2, float(sigma) ** 2, BIRTH_VEL_VAR, BIRTH_VEL_VAR])


def _predict(m: np.ndarray, P: np.ndarray, Q: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    return F @ m, F @ P @ F.T + Q


def _update(
    m: np.ndarray, P: np.ndarray, z: np.ndarray, R: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    S = P[:2, :2] + R
    K = np.linalg.solve(S, P[:, :2].T).T
    m2 = m + K @ (np.asarray(z, dtype=np.float64) - m[:2])
    P2 = P - K @ S @ K.T
    return m2, 0.5 * (P2 + P2.T)


def _associate(
    means: np.ndarray, dets_xy: np.ndarray, gate: float
) -> tuple[list[tuple[int, int]], list[int], list[int]]:
    """Hungarian assignment on gated Euclidean distances."""
    n, m = len(means), len(dets_xy)
    if n == 0 or m == 0:
        return [], list(range(n)), list(range(m))
    dist = np.linalg.norm(means[:, None, :2] - dets_xy[None, :, :], axis=2)
    cost = np.where(dist <= gate, dist, 1.0e6)
    rows, cols = linear_sum_assignment(cost)
    pairs = [(int(i), int(j)) for i, j in zip(rows, cols) if dist[i, j] <= gate]
    used_t = {i for i, _ in pairs}
    used_d = {j for _, j in pairs}
    return (
        pairs,
        [i for i in range(n) if i not in used_t],
        [j for j in range(m) if j not in used_d],
    )


def _gaussian_likelihood(
    mean: np.ndarray, cov2: np.ndarray, z: np.ndarray
) -> float:
    inv = np.linalg.inv(cov2)
    d = np.asarray(z, dtype=np.float64) - mean[:2]
    quad = float(d @ inv @ d)
    det = max(float(np.linalg.det(cov2)), 1e-12)
    return math.exp(-0.5 * quad) / (2.0 * math.pi * math.sqrt(det))


# ---------------------------------------------------------------------------
# scene generator


@dataclass
class Scene:
    """One synthetic scene: per-frame detections, truth, and seed."""

    seed: int
    dets: list[np.ndarray]
    truth: list[list[tuple[float, float, int]]]
    n_frames: int
    n_targets: int
    width: int = WIDTH
    height: int = HEIGHT


@dataclass
class _Trajectory:
    tid: int
    p0: np.ndarray
    v: np.ndarray
    t_start: int = 0

    def at(self, t: int) -> tuple[float, float] | None:
        if t < self.t_start:
            return None
        p = self.p0 + self.v * float(t - self.t_start)
        return float(p[0]), float(p[1])


def _basic_trajectory(rng, tid: int, width: int, height: int, margin: float) -> _Trajectory:
    p0 = rng.uniform(margin, width - margin, 2)
    speed = rng.uniform(MIN_SPEED, MAX_SPEED)
    theta = rng.uniform(0.0, 2.0 * math.pi)
    v = speed * np.array([math.cos(theta), math.sin(theta)])
    return _Trajectory(tid, p0, v)


def _inside(p: np.ndarray, width: int, height: int, margin: float) -> bool:
    return bool(margin <= p[0] <= width - margin and margin <= p[1] <= height - margin)


def _random_trajectory(
    rng, tid: int, width: int, height: int, margin: float, others: list[_Trajectory]
) -> _Trajectory:
    """Random constant-velocity target, avoiding very close starts."""
    fallback = None
    for _ in range(60):
        tr = _basic_trajectory(rng, tid, width, height, margin)
        fallback = tr
        p = np.asarray(tr.at(0))
        ok = True
        for other in others:
            q = other.at(0)
            if q is not None and float(np.linalg.norm(p - np.asarray(q))) < 20.0:
                ok = False
                break
        if ok:
            return tr
    assert fallback is not None
    return fallback


def _crossing_pair(
    rng, tid_a: int, tid_b: int, n_frames: int, width: int, height: int, margin: float
) -> tuple[_Trajectory, _Trajectory]:
    """Two targets that pass within 4-8 px of each other near mid-sequence."""
    lo = max(3, n_frames // 3)
    hi = max(lo + 1, min(n_frames - 3, (2 * n_frames) // 3))
    t_cross = int(rng.integers(lo, hi))
    x_lo, x_hi = 0.2 * width, 0.8 * width
    y_lo, y_hi = 0.2 * height, 0.8 * height
    for _ in range(400):
        c = np.array([rng.uniform(x_lo, x_hi), rng.uniform(y_lo, y_hi)])
        speed_a = rng.uniform(MIN_SPEED, MAX_SPEED)
        theta_a = rng.uniform(0.0, 2.0 * math.pi)
        va = speed_a * np.array([math.cos(theta_a), math.sin(theta_a)])
        p0a = c - va * t_cross
        if not _inside(p0a, width, height, margin):
            continue
        speed_b = rng.uniform(MIN_SPEED, MAX_SPEED)
        sign = 1.0 if rng.random() < 0.5 else -1.0
        theta_b = theta_a + sign * rng.uniform(math.radians(55.0), math.radians(125.0))
        vb = speed_b * np.array([math.cos(theta_b), math.sin(theta_b)])
        perp = np.array([-va[1], va[0]]) / max(float(np.linalg.norm(va)), 1e-9)
        cb = c + perp * rng.uniform(4.0, 8.0) * (1.0 if rng.random() < 0.5 else -1.0)
        if not (0.0 <= cb[0] < width and 0.0 <= cb[1] < height):
            continue
        p0b = cb - vb * t_cross
        if not _inside(p0b, width, height, margin):
            continue
        if float(np.linalg.norm(p0a - p0b)) < 25.0:
            continue
        return (
            _Trajectory(tid_a, p0a, va),
            _Trajectory(tid_b, p0b, vb),
        )
    return (
        _random_trajectory(rng, tid_a, width, height, margin, []),
        _random_trajectory(rng, tid_b, width, height, margin, []),
    )


def _entry_trajectory(
    rng, tid: int, n_frames: int, width: int, height: int
) -> _Trajectory:
    """Target that enters from one image edge after the sequence has started."""
    t_start = int(rng.integers(max(3, n_frames // 8), max(5, n_frames // 3)))
    t_start = max(0, min(t_start, n_frames - 1))
    edge = int(rng.integers(0, 4))
    speed = rng.uniform(MIN_SPEED, MAX_SPEED)
    inward = rng.uniform(0.5, 1.0)
    lateral = math.sqrt(max(speed * speed - (inward * speed) ** 2, 0.0))
    lateral *= 1.0 if rng.random() < 0.5 else -1.0
    if edge == 0:
        p0 = np.array([1.0, rng.uniform(20.0, height - 20.0)])
        v = np.array([inward * speed, lateral])
    elif edge == 1:
        p0 = np.array([width - 1.0, rng.uniform(20.0, height - 20.0)])
        v = np.array([-inward * speed, lateral])
    elif edge == 2:
        p0 = np.array([rng.uniform(20.0, width - 20.0), 1.0])
        v = np.array([lateral, inward * speed])
    else:
        p0 = np.array([rng.uniform(20.0, width - 20.0), height - 1.0])
        v = np.array([lateral, -inward * speed])
    return _Trajectory(tid, p0, v, t_start=t_start)


def _exit_trajectory(
    rng, tid: int, n_frames: int, width: int, height: int
) -> _Trajectory:
    """Target that starts in view and leaves through an edge mid-sequence."""
    t_exit = int(rng.integers(max(8, n_frames // 2), max(10, int(0.9 * n_frames))))
    t_exit = max(1, min(t_exit, n_frames - 1))
    edge = int(rng.integers(0, 4))
    speed = rng.uniform(MIN_SPEED, MAX_SPEED)
    lateral = speed * rng.uniform(0.0, 0.5)
    normal = math.sqrt(max(speed * speed - lateral * lateral, 1e-9))
    lateral *= 1.0 if rng.random() < 0.5 else -1.0
    span = normal * t_exit
    if edge == 0:
        p0 = np.array([span, rng.uniform(0.3 * height, 0.7 * height)])
        v = np.array([-normal, lateral])
    elif edge == 1:
        p0 = np.array([width - span, rng.uniform(0.3 * height, 0.7 * height)])
        v = np.array([normal, lateral])
    elif edge == 2:
        p0 = np.array([rng.uniform(0.3 * width, 0.7 * width), span])
        v = np.array([lateral, -normal])
    else:
        p0 = np.array([rng.uniform(0.3 * width, 0.7 * width), height - span])
        v = np.array([lateral, normal])
    return _Trajectory(tid, p0, v)


def make_scene(
    seed: int,
    n_frames: int = 50,
    n_targets: int = 20,
    width: int = WIDTH,
    height: int = HEIGHT,
    p_detect: float = P_DETECT,
    noise_sigma: float = NOISE_SIGMA,
    clutter_per_frame: float = CLUTTER_PER_FRAME,
    n_crossings: int = 3,
    n_enter: int = 2,
    n_exit: int = 1,
    margin: float = MARGIN,
) -> Scene:
    """Generate a deterministic detection-level multi-target scene."""
    rng = np.random.default_rng(int(seed))
    n_enter = max(0, min(n_enter, n_targets // 8))
    n_exit = max(0, min(n_exit, n_targets // 8))
    n_pairs = max(0, min(n_crossings, (n_targets - n_enter - n_exit) // 2))

    trajs: list[_Trajectory] = []
    next_tid = 0
    for _ in range(n_pairs):
        a, b = _crossing_pair(rng, next_tid, next_tid + 1, n_frames, width, height, margin)
        trajs.extend([a, b])
        next_tid += 2
    for _ in range(n_enter):
        trajs.append(_entry_trajectory(rng, next_tid, n_frames, width, height))
        next_tid += 1
    for _ in range(n_exit):
        trajs.append(_exit_trajectory(rng, next_tid, n_frames, width, height))
        next_tid += 1
    while len(trajs) < n_targets:
        trajs.append(
            _random_trajectory(rng, next_tid, width, height, margin, trajs)
        )
        next_tid += 1

    truth: list[list[tuple[float, float, int]]] = []
    for t in range(n_frames):
        frame: list[tuple[float, float, int]] = []
        for tr in trajs:
            pos = tr.at(t)
            if pos is None:
                continue
            x, y = pos
            if 0.0 <= x < width and 0.0 <= y < height:
                frame.append((x, y, tr.tid))
        truth.append(frame)

    dets: list[np.ndarray] = []
    for t, frame in enumerate(truth):
        rows: list[tuple[float, float, float]] = []
        for x, y, _ in frame:
            if rng.random() < p_detect:
                rows.append(
                    (
                        x + float(rng.normal(0.0, noise_sigma)),
                        y + float(rng.normal(0.0, noise_sigma)),
                        TARGET_SCORE,
                    )
                )
        n_clutter = int(rng.poisson(clutter_per_frame)) if clutter_per_frame > 0 else 0
        for _ in range(n_clutter):
            rows.append(
                (
                    float(rng.uniform(0.0, width)),
                    float(rng.uniform(0.0, height)),
                    CLUTTER_SCORE,
                )
            )
        arr = np.asarray(rows, dtype=np.float64).reshape(-1, 3)
        if len(arr):
            rng.shuffle(arr)
        dets.append(arr)

    return Scene(
        seed=int(seed),
        dets=dets,
        truth=truth,
        n_frames=n_frames,
        n_targets=n_targets,
        width=width,
        height=height,
    )


# ---------------------------------------------------------------------------
# metrics


@dataclass
class SceneMetrics:
    """Per-scene association metrics."""

    gospa: float
    cardinality_error: float
    id_switches: int
    purity: float
    false_tracks: int


def evaluate_frames(
    est_frames: list[list[tuple[float, float, int]]],
    truth_frames: list[list[tuple[float, float, int]]],
    *,
    id_radius: float = ID_MATCH_RADIUS,
    cutoff: float = GOSPA_CUTOFF,
) -> SceneMetrics:
    """Score per-frame estimates against truth with the shared metrics."""
    gos: list[float] = []
    card: list[float] = []
    frame_assigns: list[dict[int, int]] = []
    track_truth: dict[int, list[int | None]] = {}
    reported: set[int] = set()
    matched: set[int] = set()

    for est, truth in zip(est_frames, truth_frames):
        gos.append(
            common.gospa(est, truth, cutoff=cutoff, p=GOSPA_P, alpha=GOSPA_ALPHA)
        )
        card.append(float(abs(len(est) - len(truth))))
        matches, _, _ = common.match_frame(est, truth, radius=id_radius)
        est_ids = [int(e[2]) for e in est]
        frame_map: dict[int, int | None] = {tid: None for tid in est_ids}
        for di, ti, _ in matches:
            tid = int(truth[ti][2])
            frame_map[est_ids[di]] = tid
            matched.add(est_ids[di])
        for tid in est_ids:
            reported.add(tid)
        for tid, val in frame_map.items():
            track_truth.setdefault(tid, []).append(val)
        frame_assigns.append(
            {int(truth[ti][2]): est_ids[di] for di, ti, _ in matches}
        )

    return SceneMetrics(
        gospa=float(np.mean(gos)) if gos else 0.0,
        cardinality_error=float(np.mean(card)) if card else 0.0,
        id_switches=int(common.id_switches(frame_assigns)),
        purity=common.track_purity(track_truth),
        false_tracks=int(len(reported - matched)),
    )


# ---------------------------------------------------------------------------
# GNN-Kalman


@dataclass
class _Track:
    tid: int
    m: np.ndarray
    P: np.ndarray
    hits: int = 1
    misses: int = 0
    confirmed: bool = False


def _new_track(tid: int, z: np.ndarray, P0: np.ndarray) -> _Track:
    return _Track(
        tid=tid,
        m=np.array([z[0], z[1], 0.0, 0.0], dtype=np.float64),
        P=P0.copy(),
    )


def run_gnn(
    dets_per_frame: list[np.ndarray],
    *,
    gate: float = GATE,
    confirm_hits: int = CONFIRM_HITS,
    max_misses: int = MAX_MISSES,
    sigma: float = NOISE_SIGMA,
    accel_var: float = ACCEL_VAR,
) -> list[list[tuple[float, float, int]]]:
    """Global-nearest-neighbour Kalman tracker with 3-hit / 3-miss logic."""
    R = _r_matrix(sigma)
    Q = _q_matrix(accel_var)
    P0 = _birth_cov(sigma)
    tracks: list[_Track] = []
    next_id = 0
    out: list[list[tuple[float, float, int]]] = []

    for dets in dets_per_frame:
        d = common.det_array(dets)
        for tr in tracks:
            tr.m, tr.P = _predict(tr.m, tr.P, Q)

        if tracks and len(d):
            means = np.stack([tr.m for tr in tracks])
            pairs, un_track, un_det = _associate(means, d[:, :2], gate)
        elif tracks:
            pairs, un_track, un_det = [], list(range(len(tracks))), []
        else:
            pairs, un_track, un_det = [], [], list(range(len(d)))

        for i, j in pairs:
            tr = tracks[i]
            tr.m, tr.P = _update(tr.m, tr.P, d[j, :2], R)
            tr.hits += 1
            tr.misses = 0
            if tr.hits >= confirm_hits:
                tr.confirmed = True
        for i in un_track:
            tracks[i].misses += 1
        for j in un_det:
            tracks.append(_new_track(next_id, d[j, :2], P0))
            next_id += 1

        tracks = [tr for tr in tracks if tr.misses < max_misses]
        out.append(
            [
                (float(tr.m[0]), float(tr.m[1]), int(tr.tid))
                for tr in tracks
                if tr.confirmed
            ]
        )
    return out


# ---------------------------------------------------------------------------
# JPDA-Kalman


def _enumerate_events(
    adj_lists: list[list[int]], n_dets: int
) -> list[tuple[int, ...]]:
    """All feasible joint events: one detection or none per track."""
    events: list[tuple[int, ...]] = []
    current: list[int] = []
    used = [False] * n_dets

    def rec(i: int) -> None:
        if i == len(adj_lists):
            events.append(tuple(current))
            return
        current.append(-1)
        rec(i + 1)
        current.pop()
        for j in adj_lists[i]:
            if not used[j]:
                used[j] = True
                current.append(j)
                rec(i + 1)
                current.pop()
                used[j] = False

    rec(0)
    return events


def _cluster_components(
    dist: np.ndarray, gate: float
) -> list[tuple[list[int], list[int]]]:
    """Connected components of the track-detection gating graph."""
    n_tracks, n_dets = dist.shape
    if n_tracks == 0:
        return []
    parent = list(range(n_tracks + n_dets))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    tracks_idx, dets_idx = np.nonzero(dist <= gate)
    for i, j in zip(tracks_idx, dets_idx):
        union(int(i), n_tracks + int(j))

    groups: dict[int, tuple[list[int], list[int]]] = {}
    for i in range(n_tracks):
        groups.setdefault(find(i), ([], []))[0].append(i)
    for j in range(n_dets):
        root = find(n_tracks + j)
        if root in groups:
            groups[root][1].append(j)
    return list(groups.values())


def _jpda_betas(
    track_list: list[_Track],
    dets_xy: np.ndarray,
    adj_lists: list[list[int]],
    R: np.ndarray,
    p_detect: float,
    clutter: float,
) -> tuple[np.ndarray, tuple[int, ...]]:
    """Marginal association probabilities and the MAP event for one cluster."""
    n_tracks, n_dets = len(track_list), len(dets_xy)
    events = _enumerate_events(adj_lists, n_dets)
    likes = np.zeros((n_tracks, n_dets), dtype=np.float64)
    for i, tr in enumerate(track_list):
        S = tr.P[:2, :2] + R
        for j in range(n_dets):
            likes[i, j] = _gaussian_likelihood(tr.m, S, dets_xy[j])

    log_w = np.empty(len(events), dtype=np.float64)
    log_pd = math.log(p_detect)
    log_not_pd = math.log1p(-p_detect)
    log_clutter = math.log(max(clutter, 1e-12))
    log_likes = np.log(np.maximum(likes, 1e-300))
    for k, event in enumerate(events):
        s = 0.0
        for i, j in enumerate(event):
            if j >= 0:
                s += log_pd + log_likes[i, j] - log_clutter
            else:
                s += log_not_pd
        log_w[k] = s
    log_w -= logsumexp(log_w)
    probs = np.exp(log_w)

    beta = np.zeros((n_tracks, n_dets + 1), dtype=np.float64)
    for k, event in enumerate(events):
        p = probs[k]
        for i, j in enumerate(event):
            beta[i, j if j >= 0 else n_dets] += p
    map_event = events[int(np.argmax(probs))]
    return beta, map_event


def _jpda_update(
    tr: _Track, dets_xy: np.ndarray, beta_row: np.ndarray, R: np.ndarray
) -> None:
    n_dets = len(dets_xy)
    beta0 = float(beta_row[n_dets])
    betas = beta_row[:n_dets]
    if float(betas.sum()) <= 1e-12:
        return
    S = tr.P[:2, :2] + R
    K = np.linalg.solve(S, tr.P[:, :2].T).T
    nus = dets_xy - tr.m[:2]
    nu_bar = betas @ nus
    m2 = tr.m + K @ nu_bar
    P2 = tr.P - (1.0 - beta0) * (K @ S @ K.T)
    scatter = (nus * betas[:, None]).T @ nus - np.outer(nu_bar, nu_bar)
    P2 = P2 + K @ scatter @ K.T
    tr.m = m2
    tr.P = 0.5 * (P2 + P2.T)


def run_jpda(
    dets_per_frame: list[np.ndarray],
    *,
    gate: float = GATE,
    confirm_hits: int = CONFIRM_HITS,
    max_misses: int = MAX_MISSES,
    max_cluster: int = 5,
    p_detect: float = P_DETECT,
    clutter: float = CLUTTER_PER_FRAME / (WIDTH * HEIGHT),
    sigma: float = NOISE_SIGMA,
    accel_var: float = ACCEL_VAR,
) -> list[list[tuple[float, float, int]]]:
    """JPDA tracker with exact joint events for clusters up to 5x5."""
    R = _r_matrix(sigma)
    Q = _q_matrix(accel_var)
    P0 = _birth_cov(sigma)
    clutter = max(float(clutter), 1e-12)
    tracks: list[_Track] = []
    next_id = 0
    out: list[list[tuple[float, float, int]]] = []

    for dets in dets_per_frame:
        d = common.det_array(dets)
        for tr in tracks:
            tr.m, tr.P = _predict(tr.m, tr.P, Q)

        births: set[int] = set()
        if tracks and len(d):
            means = np.stack([tr.m for tr in tracks])
            dist = np.linalg.norm(means[:, None, :2] - d[None, :, :2], axis=2)
            processed: set[int] = set()
            gated_dets: set[int] = set()
            for t_idx, d_idx in _cluster_components(dist, gate):
                processed.update(t_idx)
                gated_dets.update(d_idx)
                sub = dist[np.ix_(t_idx, d_idx)]
                if len(t_idx) <= max_cluster and len(d_idx) <= max_cluster:
                    adj_lists = [
                        [k for k in range(len(d_idx)) if sub[a, k] <= gate]
                        for a in range(len(t_idx))
                    ]
                    local_tracks = [tracks[i] for i in t_idx]
                    local_dets = d[d_idx, :2]
                    beta, map_event = _jpda_betas(
                        local_tracks, local_dets, adj_lists, R, p_detect, clutter
                    )
                    for a, tr in enumerate(local_tracks):
                        _jpda_update(tr, local_dets, beta[a], R)
                        if map_event[a] >= 0:
                            tr.hits += 1
                            tr.misses = 0
                            if tr.hits >= confirm_hits:
                                tr.confirmed = True
                        else:
                            tr.misses += 1
                    assigned = set(map_event)
                    for k in range(len(d_idx)):
                        if k not in assigned:
                            births.add(int(d_idx[k]))
                else:
                    pairs, un_t, un_d = _associate(
                        np.stack([tracks[i].m for i in t_idx]), d[d_idx, :2], gate
                    )
                    for a, b in pairs:
                        tr = tracks[t_idx[a]]
                        tr.m, tr.P = _update(tr.m, tr.P, d[d_idx[b], :2], R)
                        tr.hits += 1
                        tr.misses = 0
                        if tr.hits >= confirm_hits:
                            tr.confirmed = True
                    for a in un_t:
                        tracks[t_idx[a]].misses += 1
                    for b in un_d:
                        births.add(int(d_idx[b]))
            for i, tr in enumerate(tracks):
                if i not in processed:
                    tr.misses += 1
            for j in range(len(d)):
                if j not in gated_dets:
                    births.add(j)
        elif tracks:
            for tr in tracks:
                tr.misses += 1
        else:
            births.update(range(len(d)))

        for j in sorted(births):
            tracks.append(_new_track(next_id, d[j, :2], P0))
            next_id += 1
        tracks = [tr for tr in tracks if tr.misses < max_misses]
        out.append(
            [
                (float(tr.m[0]), float(tr.m[1]), int(tr.tid))
                for tr in tracks
                if tr.confirmed
            ]
        )
    return out


# ---------------------------------------------------------------------------
# GM-PHD


@dataclass
class _Gauss:
    w: float
    m: np.ndarray
    P: np.ndarray


def _prune(comps: list[_Gauss], w_min: float) -> list[_Gauss]:
    return [c for c in comps if c.w >= w_min]


def _cap(comps: list[_Gauss], limit: int) -> list[_Gauss]:
    if len(comps) <= limit:
        return comps
    return sorted(comps, key=lambda c: c.w, reverse=True)[:limit]


def _merge_once(comps: list[_Gauss], radius: float) -> list[_Gauss]:
    clusters: list[_Gauss] = []
    for c in sorted(comps, key=lambda z: z.w, reverse=True):
        for cl in clusters:
            if math.hypot(float(c.m[0] - cl.m[0]), float(c.m[1] - cl.m[1])) <= radius:
                w = cl.w + c.w
                if w <= 0.0:
                    break
                m_new = (cl.w * cl.m + c.w * c.m) / w
                d1 = cl.m - m_new
                d2 = c.m - m_new
                P_new = (
                    cl.w * (cl.P + np.outer(d1, d1))
                    + c.w * (c.P + np.outer(d2, d2))
                ) / w
                cl.w = w
                cl.m = m_new
                cl.P = 0.5 * (P_new + P_new.T)
                break
        else:
            clusters.append(_Gauss(c.w, c.m.copy(), c.P.copy()))
    return clusters


def _merge(comps: list[_Gauss], radius: float) -> list[_Gauss]:
    for _ in range(5):
        before = len(comps)
        comps = _merge_once(comps, radius)
        if len(comps) >= before:
            break
    return comps


def _phd_predict(
    comps: list[_Gauss], p_survive: float, Q: np.ndarray
) -> list[_Gauss]:
    if not comps:
        return []
    w = np.array([c.w for c in comps], dtype=np.float64) * p_survive
    m = np.stack([c.m for c in comps]) @ F.T
    P = np.einsum("ij,njk,lk->nil", F, np.stack([c.P for c in comps]), F) + Q[None]
    return [
        _Gauss(float(w[i]), m[i].copy(), 0.5 * (P[i] + P[i].T))
        for i in range(len(comps))
    ]


def _phd_update(
    comps: list[_Gauss],
    dets_xy: np.ndarray,
    p_detect: float,
    clutter: float,
    R: np.ndarray,
    w_min: float,
) -> list[_Gauss]:
    if not comps or not len(dets_xy):
        return [_Gauss(c.w * (1.0 - p_detect), c.m.copy(), c.P.copy()) for c in comps]
    w = np.array([c.w for c in comps], dtype=np.float64)
    m = np.stack([c.m for c in comps])
    P = np.stack([c.P for c in comps])
    S = P[:, :2, :2] + R
    S_inv = np.linalg.inv(S)
    diff = dets_xy[None, :, :] - m[:, None, :2]
    quad = np.einsum("njc,ncd,njd->nj", diff, S_inv, diff)
    log_det = np.log(np.maximum(np.linalg.det(S), 1e-12))
    lik = np.exp(-0.5 * quad - math.log(2.0 * math.pi) - 0.5 * log_det[:, None])
    denom = clutter + p_detect * (w[:, None] * lik).sum(axis=0)
    w_assoc = p_detect * w[:, None] * lik / denom[None, :]
    K = np.einsum("nij,njk->nik", P[:, :, :2], S_inv)
    m_assoc = m[:, None, :] + np.einsum("nic,njc->nji", K, diff)
    P_assoc = P - np.einsum("nij,njk,nlk->nil", K, S, K)
    P_assoc = 0.5 * (P_assoc + np.transpose(P_assoc, (0, 2, 1)))

    out: list[_Gauss] = []
    for i in range(len(comps)):
        w_no = (1.0 - p_detect) * w[i]
        if w_no >= w_min:
            out.append(_Gauss(float(w_no), m[i].copy(), P[i].copy()))
    keep_i, keep_j = np.nonzero(w_assoc >= w_min)
    for i, j in zip(keep_i, keep_j):
        out.append(
            _Gauss(float(w_assoc[i, j]), m_assoc[i, j].copy(), P_assoc[i].copy())
        )
    return out


_LABEL_RADIUS = 5.0


def _label_extractions(
    points: list[tuple[float, float]],
    prev: list[tuple[float, float, int]],
    next_label: int,
) -> tuple[list[tuple[float, float, int]], int]:
    """Attach extraction IDs by nearest previous extraction within 5 px."""
    used: set[int] = set()
    labeled: list[tuple[float, float, int]] = []
    for x, y in points:
        best_label: int | None = None
        best_dist = _LABEL_RADIUS
        for px, py, lab in prev:
            if lab in used:
                continue
            dist = math.hypot(x - px, y - py)
            if dist <= best_dist:
                best_dist = dist
                best_label = lab
        if best_label is None:
            best_label = next_label
            next_label += 1
        used.add(best_label)
        labeled.append((float(x), float(y), int(best_label)))
    return labeled, next_label


def run_gmphd(
    dets_per_frame: list[np.ndarray],
    *,
    p_detect: float = P_DETECT,
    p_survive: float = 0.99,
    clutter: float = CLUTTER_PER_FRAME / (WIDTH * HEIGHT),
    birth_weight: float = 0.1,
    prune_weight: float = 1e-4,
    merge_radius: float = 4.0,
    max_components: int = 200,
    extract_weight: float = 0.5,
    sigma: float = NOISE_SIGMA,
    accel_var: float = ACCEL_VAR,
) -> list[list[tuple[float, float, int]]]:
    """Linear-Gaussian GM-PHD with measurement-driven birth and pruning."""
    Q = _q_matrix(accel_var)
    R = _r_matrix(sigma)
    clutter = max(float(clutter), 1e-12)
    birth_P = np.diag([4.0, 4.0, 1.0, 1.0])
    comps: list[_Gauss] = []
    prev_ext: list[tuple[float, float, int]] = []
    next_label = 0
    out: list[list[tuple[float, float, int]]] = []

    for dets in dets_per_frame:
        d = common.det_array(dets)
        xy = d[:, :2]
        comps = _phd_predict(comps, p_survive, Q)
        comps = _phd_update(comps, xy, p_detect, clutter, R, prune_weight)
        comps = _prune(comps, prune_weight)
        comps = _merge(comps, merge_radius)
        comps = _cap(comps, max_components)

        # birth after the update: a pre-update birth would explain its own
        # measurement and every clutter detection would extract
        for j in range(len(xy)):
            comps.append(
                _Gauss(
                    birth_weight,
                    np.array([xy[j, 0], xy[j, 1], 0.0, 0.0], dtype=np.float64),
                    birth_P.copy(),
                )
            )
        comps = _prune(comps, prune_weight)
        comps = _merge(comps, merge_radius)
        comps = _cap(comps, max_components)

        points = [(float(c.m[0]), float(c.m[1])) for c in comps if c.w > extract_weight]
        labeled, next_label = _label_extractions(points, prev_ext, next_label)
        prev_ext = labeled
        out.append(labeled)
    return out


# ---------------------------------------------------------------------------
# LMB-GNN


@dataclass
class _Bernoulli:
    lab: int
    r: float
    m: np.ndarray
    P: np.ndarray


def run_lmb(
    dets_per_frame: list[np.ndarray],
    *,
    gate: float = GATE,
    p_detect: float = P_DETECT,
    p_survive: float = 0.99,
    clutter: float = CLUTTER_PER_FRAME / (WIDTH * HEIGHT),
    birth_r: float = 0.2,
    prune_r: float = 0.05,
    extract_r: float = 0.5,
    max_bernoulli: int = 100,
    sigma: float = NOISE_SIGMA,
    accel_var: float = ACCEL_VAR,
) -> list[list[tuple[float, float, int]]]:
    """Single-hypothesis LMB approximation with GNN association."""
    Q = _q_matrix(accel_var)
    R = _r_matrix(sigma)
    clutter = max(float(clutter), 1e-12)
    birth_P = np.diag([4.0, 4.0, 1.0, 1.0])
    berns: list[_Bernoulli] = []
    next_label = 0
    out: list[list[tuple[float, float, int]]] = []

    for dets in dets_per_frame:
        d = common.det_array(dets)
        xy = d[:, :2]
        for b in berns:
            b.m, b.P = _predict(b.m, b.P, Q)
            b.r *= p_survive

        if berns and len(xy):
            means = np.stack([b.m for b in berns])
            pairs, un_b, un_det = _associate(means, xy, gate)
        elif berns:
            pairs, un_b, un_det = [], list(range(len(berns))), []
        else:
            pairs, un_b, un_det = [], [], list(range(len(xy)))

        for i, j in pairs:
            b = berns[i]
            S = b.P[:2, :2] + R
            lik = _gaussian_likelihood(b.m, S, xy[j])
            eta = p_detect * lik
            num = b.r * eta
            den = (1.0 - b.r * p_detect) * clutter + num
            b.r = float(num / den) if den > 0.0 else 0.0
            b.m, b.P = _update(b.m, b.P, xy[j], R)
        for i in un_b:
            b = berns[i]
            num = b.r * (1.0 - p_detect)
            den = num + (1.0 - b.r)
            b.r = float(num / den) if den > 0.0 else 0.0

        berns = [b for b in berns if b.r >= prune_r]
        for j in un_det:
            berns.append(
                _Bernoulli(
                    lab=next_label,
                    r=birth_r,
                    m=np.array([xy[j, 0], xy[j, 1], 0.0, 0.0], dtype=np.float64),
                    P=birth_P.copy(),
                )
            )
            next_label += 1
        if len(berns) > max_bernoulli:
            berns = sorted(berns, key=lambda b: b.r, reverse=True)[:max_bernoulli]

        out.append(
            [
                (float(b.m[0]), float(b.m[1]), int(b.lab))
                for b in berns
                if b.r > extract_r
            ]
        )
    return out


__all__ = [
    "Scene",
    "SceneMetrics",
    "make_scene",
    "evaluate_frames",
    "run_gnn",
    "run_jpda",
    "run_gmphd",
    "run_lmb",
]
