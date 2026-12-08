"""Score maps, detectors, calibration helpers and the eight benchmark methods.

Every method produces one scalar score map per frame.  A detection list is
obtained by thresholding that map; the threshold is calibrated on noise-only
frames with a target per-pixel false-alarm probability (Pfa), never from the
target truth.  Connected components are used for blob-like score maps, local
maxima for the DP-TBD path score (which can form streaks).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from io import BytesIO
from typing import Iterable

import numpy as np
from PIL import Image
from scipy import ndimage as ndi

TOPHAT_SIZE = 9
MATCHED_SIGMA = 1.0
ROI_SIZE = 32
DP_WINDOW = 5
DP_VELOCITIES: tuple[tuple[int, int], ...] = tuple(
    (vy, vx) for vy in (-1, 0, 1) for vx in (-1, 0, 1)
)

PFA_DETECT = 1e-5       # per-pixel false alarm for the main operating point
PFA_COARSE_STAGE1 = 1e-2
PFA_COARSE_STAGE2 = 1e-4
JP2_RATE_UINT16 = 5.333  # 3 bits/16-bit sample == 4:1 on a 12-bit payload


@dataclass
class Detection:
    x: float
    y: float
    score: float


@dataclass
class FrameResult:
    detections: list[Detection]
    stage_counts: dict[str, int] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# score maps


def tophat_score(frame: np.ndarray, size: int = TOPHAT_SIZE) -> np.ndarray:
    a = np.asarray(frame, dtype=np.float32)
    return a - ndi.grey_opening(a, size=size, mode="reflect")


def _matched_kernel(sigma: float = MATCHED_SIGMA) -> np.ndarray:
    rad = int(np.ceil(4.0 * sigma))
    yy, xx = np.mgrid[-rad:rad + 1, -rad:rad + 1].astype(np.float32)
    g = np.exp(-(xx * xx + yy * yy) / (2.0 * sigma * sigma))
    g -= g.mean()                 # zero-mean: no response to flat background
    g /= np.sqrt((g * g).sum())   # unit L2: unit-variance noise response
    return g.astype(np.float32)


_MATCHED = _matched_kernel()


def matched_score(frame: np.ndarray, kernel: np.ndarray | None = None) -> np.ndarray:
    a = np.asarray(frame, dtype=np.float32)
    k = _MATCHED if kernel is None else kernel
    return ndi.correlate(a, k, mode="reflect")


def temporal_median_score(frames: np.ndarray, t: int, causal: int = 9) -> np.ndarray:
    """Frame minus the median of the previous ``causal`` frames (causal)."""
    if t <= 0:
        return np.zeros(frames.shape[1:], dtype=np.float32)
    lo = max(0, t - causal)
    hist = np.asarray(frames[lo:t], dtype=np.float32)
    return np.asarray(frames[t], dtype=np.float32) - np.median(hist, axis=0)


def _parabolic(c0: float, c1: float, c2: float) -> float:
    den = c0 - 2.0 * c1 + c2
    if abs(den) < 1e-12:
        return 0.0
    return float(np.clip(0.5 * (c0 - c2) / den, -0.5, 0.5))


def estimate_shift(prev: np.ndarray, curr: np.ndarray) -> tuple[float, float]:
    """Phase-correlation shift ``(dy, dx)`` to apply to ``prev`` to match ``curr``.

    Kept as a coarse/fallback estimator; the benchmark uses the gradient
    estimator below because phase correlation is biased for sub-0.5 px shifts
    on these low-contrast backgrounds.
    """
    a = np.asarray(prev, dtype=np.float32)
    b = np.asarray(curr, dtype=np.float32)
    a = a - a.mean()
    b = b - b.mean()
    h, w = a.shape
    wy = np.hanning(h).astype(np.float32)
    wx = np.hanning(w).astype(np.float32)
    win = np.outer(wy, wx)
    A = np.fft.rfft2(a * win)
    B = np.fft.rfft2(b * win)
    R = B * np.conj(A)  # inverse transform peaks at the shift of a relative to b
    R /= np.abs(R) + 1e-6
    c = np.fft.irfft2(R, s=a.shape)
    c = np.fft.fftshift(c)
    py, px = np.unravel_index(int(np.argmax(c)), c.shape)
    dy = py - h // 2 + _parabolic(c[(py - 1) % h, px], c[py, px], c[(py + 1) % h, px])
    dx = px - w // 2 + _parabolic(c[py, (px - 1) % w], c[py, px], c[py, (px + 1) % w])
    return float(dy), float(dx)


def estimate_shift_gradient(
    prev: np.ndarray,
    curr: np.ndarray,
    sigma: float = 2.0,
    iters: int = 3,
) -> tuple[float, float]:
    """Lucas-Kanade-style global translation from image gradients.

    Solves ``curr(x) = prev(x - s)`` by iteratively reweighting the brightest
    20% of gradient pixels.  On the low-contrast Gehler-Shi crops this is much
    less biased for 0.2 px/frame motion than phase correlation.
    """
    p = ndi.gaussian_filter(np.asarray(prev, dtype=np.float32), sigma)
    c = ndi.gaussian_filter(np.asarray(curr, dtype=np.float32), sigma)
    sy = sx = 0.0
    for _ in range(iters):
        ps = ndi.shift(p, shift=(sy, sx), order=3, mode="reflect", prefilter=True)
        gy, gx = np.gradient(ps)
        dt = c - ps
        mag = np.hypot(gx, gy)
        mask = mag > np.percentile(mag, 80.0)
        gxm, gym = gx[mask], gy[mask]
        A = np.array(
            [[np.sum(gxm * gxm), np.sum(gxm * gym)],
             [np.sum(gxm * gym), np.sum(gym * gym)]],
            dtype=np.float64,
        )
        b = np.array([-np.sum(gxm * dt[mask]), -np.sum(gym * dt[mask])], dtype=np.float64)
        try:
            d = np.linalg.solve(A + 1e-6 * np.eye(2), b)
        except np.linalg.LinAlgError:
            break
        sx += float(d[0])
        sy += float(d[1])
        if np.hypot(d[0], d[1]) < 1e-4:
            break
    return sy, sx


def estimate_global_shift(
    frames: np.ndarray,
    pairs: int = 3,
) -> tuple[float, float]:
    """Average the gradient shift over the first few frame pairs.

    The synthetic sequence has one constant background translation, so one
    global estimate (not an oracle value) is used for every frame.
    """
    n = min(pairs, len(frames) - 1)
    if n <= 0:
        return 0.0, 0.0
    vals = [estimate_shift_gradient(frames[t - 1], frames[t]) for t in range(1, n + 1)]
    arr = np.asarray(vals, dtype=np.float64)
    return float(np.median(arr[:, 0])), float(np.median(arr[:, 1]))


def frame_diff_score(
    frames: np.ndarray,
    t: int,
    shifts: list[tuple[float, float]] | None = None,
) -> tuple[np.ndarray, tuple[float, float]]:
    """Registered frame difference: current minus shifted previous frame."""
    if t <= 0:
        return np.zeros(frames.shape[1:], dtype=np.float32), (0.0, 0.0)
    prev = np.asarray(frames[t - 1], dtype=np.float32)
    curr = np.asarray(frames[t], dtype=np.float32)
    if shifts is None or t >= len(shifts):
        sh = estimate_shift(prev, curr)
    else:
        sh = shifts[t]
    aligned = ndi.shift(prev, shift=sh, order=3, mode="reflect", prefilter=True)
    return curr - aligned, sh


def estimate_shifts(frames: np.ndarray) -> list[tuple[float, float]]:
    """Constant-background-motion registration for the whole sequence."""
    sh = estimate_global_shift(frames, pairs=3)
    return [(0.0, 0.0)] + [sh] * (len(frames) - 1)


def shift_by(a: np.ndarray, dy: int, dx: int) -> np.ndarray:
    """Return ``out`` with ``out[y, x] = a[y - dy, x - dx]`` (zero fill)."""
    out = np.zeros_like(a)
    h, w = a.shape
    ys = slice(max(0, -dy), h + min(0, -dy))
    xs = slice(max(0, -dx), w + min(0, -dx))
    yd = slice(max(0, dy), h + min(0, dy))
    xd = slice(max(0, dx), w + min(0, dx))
    out[yd, xd] = a[ys, xs]
    return out


def dp_tbd_score(
    tophat_maps: np.ndarray,
    t: int,
    window: int = DP_WINDOW,
    velocities: Iterable[tuple[int, int]] = DP_VELOCITIES,
) -> np.ndarray:
    """DP-TBD score for frame ``t`` over a causal ``window``-frame batch.

    State score I(x, v) accumulates the positive top-hat score along a path
    that ends at x with velocity v.  Nine integer constant-velocity hypotheses
    are used; the transition is all-to-all, so ``max_v I(x, v)`` is shifted for
    each candidate velocity.
    """
    start = max(0, t - window + 1)
    s0 = np.maximum(np.asarray(tophat_maps[start], dtype=np.float32), 0.0)
    states = np.repeat(s0[None, :, :], len(DP_VELOCITIES), axis=0)
    for u in range(start + 1, t + 1):
        prev_best = states.max(axis=0)
        su = np.maximum(np.asarray(tophat_maps[u], dtype=np.float32), 0.0)
        for k, (vy, vx) in enumerate(velocities):
            states[k] = shift_by(prev_best, vy, vx) + su
    return states.max(axis=0)


# ---------------------------------------------------------------------------
# JPEG 2000 round trip


def compress_roundtrip(frame: np.ndarray) -> tuple[np.ndarray, int]:
    """Scale 12-bit -> uint16, JPEG 2000 at 5.333:1 (3 bits/sample), decode."""
    x16 = np.clip(
        np.rint(np.asarray(frame, dtype=np.float32) * (65535.0 / 4095.0)),
        0.0,
        65535.0,
    ).astype(np.uint16)
    buf = BytesIO()
    Image.fromarray(x16).save(
        buf,
        format="JPEG2000",
        quality_mode="rates",
        quality_layers=[JP2_RATE_UINT16],
    )
    nbytes = len(buf.getvalue())
    buf.seek(0)
    with Image.open(buf) as im:
        dec = np.asarray(im, dtype=np.float32)
    dec = dec / (65535.0 / 4095.0)
    return np.clip(dec, 0.0, 4095.0).astype(np.float32), nbytes


def compressed_tophat_maps(
    frames: np.ndarray,
    indices: Iterable[int] | None = None,
) -> tuple[dict[int, np.ndarray], dict[int, int]]:
    maps: dict[int, np.ndarray] = {}
    sizes: dict[int, int] = {}
    idxs = range(len(frames)) if indices is None else indices
    for t in idxs:
        dec, nbytes = compress_roundtrip(frames[t])
        maps[int(t)] = tophat_score(dec)
        sizes[int(t)] = nbytes
    return maps, sizes


# ---------------------------------------------------------------------------
# detection extraction


def detect_components(score: np.ndarray, threshold: float) -> list[Detection]:
    mask = np.asarray(score) > float(threshold)
    if not mask.any():
        return []
    lab, n = ndi.label(mask, structure=np.ones((3, 3), dtype=np.int8))
    if n == 0:
        return []
    idx = np.arange(1, n + 1)
    area = ndi.sum(mask.astype(np.int32), lab, idx)
    w = np.where(mask, np.asarray(score, dtype=np.float32) - float(threshold), 0.0).astype(np.float32)
    sw = ndi.sum(w, lab, idx)
    ys, xs = np.indices(mask.shape, dtype=np.float32)
    sx = ndi.sum(w * xs, lab, idx)
    sy = ndi.sum(w * ys, lab, idx)
    maxs = ndi.maximum(np.asarray(score, dtype=np.float32), lab, idx)
    dets: list[Detection] = []
    fallback: list[int] = []
    for k in range(n):
        if area[k] <= 0:
            continue
        if sw[k] > 1e-6:
            dets.append(Detection(float(sx[k] / sw[k]), float(sy[k] / sw[k]), float(maxs[k])))
        else:
            fallback.append(k)
            dets.append(Detection(0.0, 0.0, float(maxs[k])))
    if fallback:
        coms = ndi.center_of_mass(mask, lab, [k + 1 for k in fallback])
        if len(fallback) == 1 and not isinstance(coms, list):
            coms = [coms]
        for j, k in enumerate(fallback):
            cy, cx = coms[j]
            dets[k] = Detection(float(cx), float(cy), dets[k].score)
    return dets


def detect_local_max(score: np.ndarray, threshold: float, size: int = 3) -> list[Detection]:
    s = np.asarray(score, dtype=np.float32)
    mf = ndi.maximum_filter(s, size=size, mode="nearest")
    mask = (s >= mf) & (s > float(threshold))
    if not mask.any():
        return []
    lab, n = ndi.label(mask, structure=np.ones((3, 3), dtype=np.int8))
    if n == 0:
        return []
    idx = np.arange(1, n + 1)
    w = np.where(mask, s - float(threshold), 0.0).astype(np.float32)
    sw = ndi.sum(w, lab, idx)
    ys, xs = np.indices(mask.shape, dtype=np.float32)
    sx = ndi.sum(w * xs, lab, idx)
    sy = ndi.sum(w * ys, lab, idx)
    maxs = ndi.maximum(s, lab, idx)
    dets: list[Detection] = []
    fallback: list[int] = []
    for k in range(n):
        if sw[k] > 1e-6:
            dets.append(Detection(float(sx[k] / sw[k]), float(sy[k] / sw[k]), float(maxs[k])))
        else:
            fallback.append(k)
            dets.append(Detection(0.0, 0.0, float(maxs[k])))
    if fallback:
        coms = ndi.center_of_mass(mask, lab, [k + 1 for k in fallback])
        if len(fallback) == 1 and not isinstance(coms, list):
            coms = [coms]
        for j, k in enumerate(fallback):
            cy, cx = coms[j]
            dets[k] = Detection(float(cx), float(cy), dets[k].score)
    return dets


def _roi_peaks(matched: np.ndarray, cx: np.ndarray, cy: np.ndarray, roi: int) -> tuple[np.ndarray, np.ndarray]:
    """Position of the matched-filter maximum inside each 32x32 ROI."""
    h, w = matched.shape
    r = roi // 2
    px_out = np.empty(cx.size, dtype=np.float32)
    py_out = np.empty(cy.size, dtype=np.float32)
    for i in range(cx.size):
        xi = int(np.clip(np.rint(cx[i]), 0, w - 1))
        yi = int(np.clip(np.rint(cy[i]), 0, h - 1))
        x0, x1 = max(0, xi - r), min(w, xi + r + 1)
        y0, y1 = max(0, yi - r), min(h, yi + r + 1)
        sub = matched[y0:y1, x0:x1]
        k = int(np.argmax(sub))
        py, px = np.unravel_index(k, sub.shape)
        px_out[i] = float(x0 + px)
        py_out[i] = float(y0 + py)
    return px_out, py_out


def _nms_indices(x: np.ndarray, y: np.ndarray, scores: np.ndarray, radius: float) -> list[int]:
    """Greedy NMS with a 2-D spatial hash (radius is small)."""
    order = np.argsort(-np.asarray(scores, dtype=np.float64))
    cell = max(float(radius), 1e-6)
    grid: dict[tuple[int, int], list[int]] = {}
    keep: list[int] = []
    r2 = radius * radius
    for i in order:
        cx = int(np.floor(x[i] / cell))
        cy = int(np.floor(y[i] / cell))
        ok = True
        for gx in (cx - 1, cx, cx + 1):
            for gy in (cy - 1, cy, cy + 1):
                for j in grid.get((gx, gy), ()):
                    if (x[i] - x[j]) ** 2 + (y[i] - y[j]) ** 2 <= r2:
                        ok = False
                        break
                if not ok:
                    break
            if not ok:
                break
        if ok:
            keep.append(int(i))
            grid.setdefault((cx, cy), []).append(int(i))
    return keep


def coarse_roi_frame(
    tophat: np.ndarray,
    matched: np.ndarray,
    thr_stage1: float,
    thr_stage2: float,
    roi: int = ROI_SIZE,
) -> tuple[list[Detection], dict[str, int], np.ndarray, np.ndarray, np.ndarray]:
    """Two-stage coarse-ROI detection.

    Stage 1: top-hat threshold at Pfa=1e-2, connected components.
    Stage 2: max matched-filter score in a 32x32 ROI around each component;
    the reported position is the matched-filter peak inside the ROI, and
    overlapping ROIs that converge on the same peak are collapsed by a 2 px
    non-maximum suppression.  This avoids counting the same target once per
    nearby stage-1 fragment.

    Returns detections, per-frame stage counts, ROI peak x/y and scores
    (all ROIs, for ROC/calibration).
    """
    mask = tophat > float(thr_stage1)
    n_pixels = int(mask.sum())
    lab, n = ndi.label(mask, structure=np.ones((3, 3), dtype=np.int8))
    empty = np.empty(0, dtype=np.float32)
    if n == 0:
        return (
            [],
            {
                "stage1_pixels": n_pixels,
                "stage2_components": 0,
                "stage3_rois": 0,
                "stage4_detections": 0,
            },
            empty,
            empty,
            empty,
        )
    idx = np.arange(1, n + 1)
    area = ndi.sum(mask.astype(np.int32), lab, idx)
    w = np.where(mask, tophat - float(thr_stage1), 0.0).astype(np.float32)
    sw = ndi.sum(w, lab, idx)
    ys, xs = np.indices(mask.shape, dtype=np.float32)
    sx = ndi.sum(w * xs, lab, idx)
    sy = ndi.sum(w * ys, lab, idx)
    cx = np.where(sw > 1e-6, sx / np.maximum(sw, 1e-9), 0.0).astype(np.float32)
    cy = np.where(sw > 1e-6, sy / np.maximum(sw, 1e-9), 0.0).astype(np.float32)
    bad = sw <= 1e-6
    if bad.any():
        coms = ndi.center_of_mass(mask, lab, [int(k) + 1 for k in np.where(bad)[0]])
        if len(np.where(bad)[0]) == 1 and not isinstance(coms, list):
            coms = [coms]
        for j, k in enumerate(np.where(bad)[0]):
            cy[k], cx[k] = coms[j]
    keep = area > 0
    cx, cy = cx[keep], cy[keep]
    # max matched score in a 32x32 window centred on each component centroid
    roi_max = ndi.maximum_filter(matched, size=roi, mode="nearest")
    iy = np.clip(np.rint(cy).astype(np.int32), 0, matched.shape[0] - 1)
    ix = np.clip(np.rint(cx).astype(np.int32), 0, matched.shape[1] - 1)
    scores = roi_max[iy, ix].astype(np.float32)
    # peak location inside each ROI (used both for detection and ROC)
    px, py = _roi_peaks(matched, cx, cy, roi)
    passed = np.where(scores >= float(thr_stage2))[0]
    keep_idx = _nms_indices(px[passed], py[passed], scores[passed], radius=2.0) if passed.size else []
    dets = [
        Detection(float(px[passed[i]]), float(py[passed[i]]), float(scores[passed[i]]))
        for i in keep_idx
    ]
    # ROC candidates: all ROI peaks, de-duplicated at the same peak
    all_keep = _nms_indices(px, py, scores, radius=2.0) if scores.size else []
    counts = {
        "stage1_pixels": n_pixels,
        "stage2_components": int(cx.size),
        "stage3_rois": int(cx.size),
        "stage4_detections": int(len(dets)),
    }
    return (
        dets,
        counts,
        px[all_keep].astype(np.float32),
        py[all_keep].astype(np.float32),
        scores[all_keep].astype(np.float32),
    )


# ---------------------------------------------------------------------------
# calibration


def quantile_threshold(values: np.ndarray, pfa: float) -> float:
    """Empirical threshold such that at most ``pfa`` of values exceed it."""
    v = np.asarray(values, dtype=np.float64).ravel()
    v = v[np.isfinite(v)]
    if v.size == 0:
        return 0.0
    p = float(np.clip(1.0 - pfa, 0.0, 1.0))
    return float(np.quantile(v, p, method="higher"))


def safe_quantile(values: np.ndarray, q: float) -> float:
    v = np.asarray(values, dtype=np.float64).ravel()
    v = v[np.isfinite(v)]
    if v.size == 0:
        return 0.0
    return float(np.quantile(v, float(np.clip(q, 0.0, 1.0)), method="higher"))


def ge_count(sorted_vals: np.ndarray, thresholds: np.ndarray) -> np.ndarray:
    """Number of values >= each threshold (``sorted_vals`` must be sorted)."""
    return sorted_vals.size - np.searchsorted(sorted_vals, thresholds, side="left")


def roc_observation_score(
    score: np.ndarray,
    truth: list[tuple[float, float, int]],
    floor: float,
    max_cand: int = 4000,
) -> tuple[np.ndarray, np.ndarray]:
    """Target scores and false-candidate scores from a dense score map.

    The target score is the best score in a 5x5 window around the true centre
    (so a target is never dropped just because it fell below the candidate
    floor).  False candidates are local maxima above ``floor`` that are more
    than 2 px from every true target.
    """
    s = np.asarray(score, dtype=np.float32)
    tgt = np.empty(len(truth), dtype=np.float32)
    for k, (x, y, _) in enumerate(truth):
        yi = int(round(y))
        xi = int(round(x))
        tgt[k] = float(s[max(0, yi - 2):yi + 3, max(0, xi - 2):xi + 3].max())
    mf = ndi.maximum_filter(s, size=3, mode="nearest")
    mask = (s >= mf) & (s > float(floor))
    ys, xs = np.nonzero(mask)
    vals = s[ys, xs]
    if vals.size > max_cand:
        sel = np.argpartition(vals, -max_cand)[-max_cand:]
        xs, ys, vals = xs[sel], ys[sel], vals[sel]
    if truth and vals.size:
        tx = np.array([t[0] for t in truth], dtype=np.float32)
        ty = np.array([t[1] for t in truth], dtype=np.float32)
        d2 = (xs[:, None] - tx[None, :]) ** 2 + (ys[:, None] - ty[None, :]) ** 2
        vals = vals[d2.min(axis=1) > 4.0]
    return tgt, np.asarray(vals, dtype=np.float32)


def roc_observation_candidates(
    cx: np.ndarray,
    cy: np.ndarray,
    scores: np.ndarray,
    truth: list[tuple[float, float, int]],
) -> tuple[np.ndarray, np.ndarray]:
    """Target/false scores from explicit candidate positions (coarse ROI)."""
    scores = np.asarray(scores, dtype=np.float32)
    if scores.size == 0:
        return np.zeros(len(truth), dtype=np.float32), np.empty(0, dtype=np.float32)
    fallback = float(scores.min())
    tgt = np.full(len(truth), fallback, dtype=np.float32)
    if len(truth) and scores.size:
        tx = np.array([t[0] for t in truth], dtype=np.float32)
        ty = np.array([t[1] for t in truth], dtype=np.float32)
        d2 = (cx[:, None] - tx[None, :]) ** 2 + (cy[:, None] - ty[None, :]) ** 2
        for k in range(len(truth)):
            hit = d2[:, k] <= 4.0
            if hit.any():
                tgt[k] = float(scores[hit].max())
        false = scores[d2.min(axis=1) > 4.0]
    else:
        false = scores
    return tgt, np.asarray(false, dtype=np.float32)
