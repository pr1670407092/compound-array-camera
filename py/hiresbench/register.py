"""Offline registration estimators used by the array benchmark."""

from __future__ import annotations

import cv2
import numpy as np


def _prep(a):
    a = np.asarray(a, dtype=np.float32)
    a = a - float(a.mean())
    h, w = a.shape
    wy = np.hanning(h).astype(np.float32)[:, None]
    wx = np.hanning(w).astype(np.float32)[None, :]
    return a * wy * wx


def phase_shift(ref, mov):
    """Translation of ``mov`` relative to ``ref`` in pixels, plus response."""
    (dx, dy), resp = cv2.phaseCorrelate(_prep(ref), _prep(mov))
    return float(dy), float(dx), float(resp)


def affine_ecc(ref, mov, iters: int = 200, eps: float = 1e-6, init=None):
    """Affine warp mapping ``mov`` coordinates to ``ref`` coordinates (normal warp).

    OpenCV returns the inverse map (template -> input); invert it so it composes
    with ``cv2.warpAffine`` without WARP_INVERSE_MAP.
    """
    ref = np.asarray(ref, dtype=np.float32)
    mov = np.asarray(mov, dtype=np.float32)
    warp = np.eye(2, 3, dtype=np.float32) if init is None else np.asarray(init, dtype=np.float32).copy()
    criteria = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, iters, eps)
    cc, warp = cv2.findTransformECC(ref, mov, warp, cv2.MOTION_AFFINE, criteria, None, 5)
    H = np.vstack([warp, [0.0, 0.0, 1.0]])
    H = np.linalg.inv(H)
    return H[:2, :].astype(np.float64), float(cc)


def overlap_pair(lane_a, lane_b, overlap: int, axis: str = "x"):
    """Crop the overlapping strips of two adjacent lanes."""
    if axis == "x":
        return lane_a[:, -overlap:], lane_b[:, :overlap]
    return lane_a[-overlap:, :], lane_b[:overlap, :]


def estimate_translation_pair(lane_a, lane_b, overlap: int, axis: str = "x"):
    """Estimate the translation that maps lane_b's overlap onto lane_a's."""
    a, b = overlap_pair(lane_a, lane_b, overlap, axis)
    dy, dx, resp = phase_shift(a, b)
    # phase_shift returns mov(B) relative to ref(A); the inverse maps B -> A.
    M = np.array([[1.0, 0.0, -dx], [0.0, 1.0, -dy]], dtype=np.float64)
    return M, resp, (dx, dy)


def estimate_affine_pair(lane_a, lane_b, overlap: int, axis: str = "x"):
    a, b = overlap_pair(lane_a, lane_b, overlap, axis)
    dy, dx, _ = phase_shift(a, b)
    M, cc = affine_ecc(a, b, init=np.array([[1.0, 0.0, dx], [0.0, 1.0, dy]], dtype=np.float32))
    return M, cc


def estimate_affine_blocks(lane_a, lane_b, overlap: int, axis: str = "x", blocks: int = 4):
    """Estimate an affine from phase shifts on a grid of overlap sub-blocks."""
    a, b = overlap_pair(lane_a, lane_b, overlap, axis)
    h, w = a.shape
    by = max(h // blocks, 16)
    bx = max(w // blocks, 16)
    pts = []
    for y0 in range(0, h - by + 1, by):
        for x0 in range(0, w - bx + 1, bx):
            dy, dx, resp = phase_shift(a[y0:y0 + by, x0:x0 + bx], b[y0:y0 + by, x0:x0 + bx])
            if resp < 0.15:
                continue
            cx = x0 + (bx - 1) / 2.0
            cy = y0 + (by - 1) / 2.0
            # Normal equation fit: [dx,dy] = A*[x,y,1]
            pts.append((cx, cy, -dx, -dy))
    if len(pts) < 6:
        M, _ = estimate_affine_pair(lane_a, lane_b, overlap, axis)
        return M, 0.0
    P = np.asarray(pts, dtype=np.float64)
    X = np.stack([P[:, 0], P[:, 1], np.ones(len(P))], axis=1)
    cx = np.linalg.lstsq(X, P[:, 2], rcond=None)[0]
    cy = np.linalg.lstsq(X, P[:, 3], rcond=None)[0]
    M = np.array([[cx[0] + 1.0, cx[1], cx[2]], [cy[0], cy[1] + 1.0, cy[2]]], dtype=np.float64)
    # Drop blocks whose shift disagrees strongly with the fitted affine.
    pred = X @ np.stack([M[0, 0] - 1.0, M[0, 1], M[0, 2]], axis=0), X @ np.stack([M[1, 0], M[1, 1] - 1.0, M[1, 2]], axis=0)
    err = np.hypot(pred[0] - P[:, 2], pred[1] - P[:, 3])
    keep = err <= max(0.5, 2.5 * np.median(err))
    if keep.sum() >= 6:
        Xk = X[keep]
        cx = np.linalg.lstsq(Xk, P[keep, 2], rcond=None)[0]
        cy = np.linalg.lstsq(Xk, P[keep, 3], rcond=None)[0]
        M = np.array([[cx[0] + 1.0, cx[1], cx[2]], [cy[0], cy[1] + 1.0, cy[2]]], dtype=np.float64)
    return M, float(keep.mean())


def estimate_orb_pair(lane_a, lane_b, overlap: int, axis: str = "x"):
    """ORB + RANSAC partial affine; returns (M, inlier_ratio) or (None, 0)."""
    a, b = overlap_pair(lane_a, lane_b, overlap, axis)
    a8 = cv2.normalize(a, None, 0, 255, cv2.NORM_MINMAX).astype(np.uint8)
    b8 = cv2.normalize(b, None, 0, 255, cv2.NORM_MINMAX).astype(np.uint8)
    orb = cv2.ORB_create(nfeatures=2000)
    ka, da = orb.detectAndCompute(a8, None)
    kb, db = orb.detectAndCompute(b8, None)
    if da is None or db is None or len(ka) < 8 or len(kb) < 8:
        return None, 0.0
    matches = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True).match(db, da)
    if len(matches) < 8:
        return None, 0.0
    src = np.float32([kb[m.queryIdx].pt for m in matches]).reshape(-1, 1, 2)
    dst = np.float32([ka[m.trainIdx].pt for m in matches]).reshape(-1, 1, 2)
    M, inliers = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC, ransacReprojThreshold=2.0)
    if M is None:
        return None, 0.0
    ratio = float(inliers.mean()) if inliers is not None else 0.0
    return M.astype(np.float64), ratio
