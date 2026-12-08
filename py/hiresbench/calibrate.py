"""Non-oracle lens/geometry calibration from a checkerboard target."""

from __future__ import annotations

import cv2
import numpy as np

from .arraygen import ArrayConfig

# Production target for 512x256 hires lanes: 15x8 squares of 32 px.
# The 14x7 inner-corner grid covers the full frame; the legacy 8x6@38 target
# leaves large x margins and is kept only as a coarse comparison.
PRODUCTION_SQUARE = 32
PRODUCTION_SX = 15
PRODUCTION_SY = 8


def make_checkerboard(h: int, w: int, square: int = 24, sx: int = 8, sy: int = 6) -> np.ndarray:
    """White board with a black/white checker region; enough margin for detection."""
    img = np.full((h, w), 235, dtype=np.uint8)
    bw, bh = sx * square, sy * square
    x0 = (w - bw) // 2
    y0 = (h - bh) // 2
    for iy in range(sy):
        for ix in range(sx):
            if (ix + iy) % 2 == 0:
                img[y0 + iy * square : y0 + (iy + 1) * square,
                    x0 + ix * square : x0 + (ix + 1) * square] = 20
    return img


def distort_image(img: np.ndarray, k1: float, k2: float) -> np.ndarray:
    h, w = img.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
    cx, cy = (w - 1) / 2.0, (h - 1) / 2.0
    nx = (xx - cx) / max(cx, 1.0)
    ny = (yy - cy) / max(cy, 1.0)
    r2 = nx * nx + ny * ny
    radial = 1.0 + k1 * r2 + k2 * r2 * r2
    xd = cx + (xx - cx) * radial
    yd = cy + (yy - cy) * radial
    return cv2.remap(img, xd.astype(np.float32), yd.astype(np.float32),
                     interpolation=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def _detect(img, pattern):
    flags = cv2.CALIB_CB_ADAPTIVE_THRESH | cv2.CALIB_CB_NORMALIZE_IMAGE | cv2.CALIB_CB_FAST_CHECK
    ok, corners = cv2.findChessboardCorners(img, pattern, flags=flags)
    if not ok:
        ok, corners = cv2.findChessboardCornersSB(img, pattern, flags=cv2.CALIB_CB_EXHAUSTIVE)
    if not ok:
        return None
    if corners is not None and corners.dtype != np.float32:
        corners = corners.astype(np.float32)
    return corners.reshape(-1, 2).astype(np.float64)


def _features(x, y, degree):
    x = np.asarray(x, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    feats = []
    for i in range(degree + 1):
        for j in range(degree + 1 - i):
            feats.append((x**i) * (y**j))
    return np.stack(feats, axis=1)


def fit_mesh_poly(ideal_xy, obs_uv, shape, degree: int = 3):
    """Fit observed = P(ideal) with a 2D polynomial; returns calibration dict."""
    h, w = shape
    cx, cy = (w - 1) / 2.0, (h - 1) / 2.0
    xn = (np.asarray(ideal_xy)[:, 0] - cx) / max(cx, 1.0)
    yn = (np.asarray(ideal_xy)[:, 1] - cy) / max(cy, 1.0)
    A = _features(xn, yn, degree)
    coef = np.linalg.lstsq(A, np.asarray(obs_uv, dtype=np.float64), rcond=None)[0]
    pred = A @ coef
    rms = float(np.sqrt(np.mean(np.sum((pred - obs_uv) ** 2, axis=1))))
    return {"coef": coef, "degree": degree, "shape": shape, "cx": cx, "cy": cy, "rms": rms}


def eval_mesh_poly(calib, x, y):
    h, w = calib["shape"]
    xn = (np.asarray(x, dtype=np.float64) - calib["cx"]) / max(calib["cx"], 1.0)
    yn = (np.asarray(y, dtype=np.float64) - calib["cy"]) / max(calib["cy"], 1.0)
    A = _features(xn.ravel(), yn.ravel(), calib["degree"])
    uv = A @ calib["coef"]
    return uv[:, 0].reshape(np.shape(x)), uv[:, 1].reshape(np.shape(x))


def calibrate_lane(k1: float, k2: float, cfg: ArrayConfig, square: int = 24, degree: int = 3,
                   sx: int = 8, sy: int = 6):
    """Simulate a target capture and fit ideal-lane -> observed-lane mapping.

    Defaults are the generic benchmark target; the 512x256 production path
    passes PRODUCTION_SQUARE/PRODUCTION_SX/PRODUCTION_SY explicitly.
    """
    ideal = make_checkerboard(cfg.lane_h, cfg.lane_w, square=square, sx=sx, sy=sy)
    pattern = (sx - 1, sy - 1)  # inner corners
    corners_ideal = _detect(ideal, pattern)
    if corners_ideal is None:
        raise RuntimeError("checkerboard not detected on ideal board")
    observed = distort_image(ideal, k1, k2)
    corners_obs = _detect(observed, pattern)
    if corners_obs is None or len(corners_obs) != len(corners_ideal):
        raise RuntimeError("checkerboard not detected on distorted board")
    calib = fit_mesh_poly(corners_ideal, corners_obs, (cfg.lane_h, cfg.lane_w), degree=degree)
    calib.update({"k1": k1, "k2": k2, "n_corners": len(corners_obs)})
    return calib
