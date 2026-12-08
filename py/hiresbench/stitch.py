"""Per-lane correction and one-resample stitching."""

from __future__ import annotations

import cv2
import numpy as np

from golden.correct import bad_pixel_correct, column_nuc, photometric_correct, vignette_correct

from .calibrate import eval_mesh_poly


def correct_lane(img, p, *, bpc=True, nuc=True, vig=True, photo=True):
    out = np.asarray(img, dtype=np.uint16)
    if bpc:
        out = bad_pixel_correct(out, p.get("dead"))
    if nuc:
        out = column_nuc(out, p["col_bias"], p["col_gain"])
    if vig:
        out = vignette_correct(out, p["vmap"])
    if photo:
        out = photometric_correct(out, 1.0 / max(p["gain"], 1e-9), p["offset"])
    return out


def feather_weight(h: int, w: int, feather: int = 64) -> np.ndarray:
    """Linear border ramp; the weight is 1 outside the border band."""
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
    d = np.minimum.reduce([xx, yy, w - 1 - xx, h - 1 - yy])
    return np.clip(d / max(feather, 1), 0.0, 1.0)


def warp_lane(lane, M, shape, interp=cv2.INTER_LINEAR):
    return cv2.warpAffine(
        np.asarray(lane, dtype=np.uint16),
        np.asarray(M, dtype=np.float64),
        (shape[1], shape[0]),
        flags=interp,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=0,
    )


def inverse_radial(u, v, cx, cy, k1, k2, iters: int = 8):
    """Invert x_obs = c + (x-c)*(1+k1*r^2+k2*r^4) by fixed-point iteration."""
    x = np.asarray(u, dtype=np.float64).copy()
    y = np.asarray(v, dtype=np.float64).copy()
    for _ in range(iters):
        nx = (x - cx) / max(cx, 1.0)
        ny = (y - cy) / max(cy, 1.0)
        r2 = nx * nx + ny * ny
        f = 1.0 + k1 * r2 + k2 * r2 * r2
        x = cx + (np.asarray(u) - cx) / f
        y = cy + (np.asarray(v) - cy) / f
    return x, y


def mesh_warp_lane(lane, M, cfg, k1, k2, interp=cv2.INTER_LINEAR):
    """One-resample mesh warp: canvas -> inverse affine -> inverse lens distortion."""
    yy, xx = np.mgrid[0 : cfg.canvas_h, 0 : cfg.canvas_w].astype(np.float64)
    invM = np.linalg.inv(np.vstack([np.asarray(M, dtype=np.float64), [0.0, 0.0, 1.0]]))
    u = invM[0, 0] * xx + invM[0, 1] * yy + invM[0, 2]
    v = invM[1, 0] * xx + invM[1, 1] * yy + invM[1, 2]
    cx, cy = (cfg.lane_w - 1) / 2.0, (cfg.lane_h - 1) / 2.0
    sx, sy = inverse_radial(u, v, cx, cy, k1, k2)
    return cv2.remap(
        np.asarray(lane, dtype=np.uint16),
        sx.astype(np.float32),
        sy.astype(np.float32),
        interpolation=interp,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=0,
    )


def mesh_warp_lane_poly(lane, M, cfg, calib, interp=cv2.INTER_LINEAR):
    """One-resample mesh warp using a calibrated ideal-lane -> observed-lane surface."""
    yy, xx = np.mgrid[0 : cfg.canvas_h, 0 : cfg.canvas_w].astype(np.float64)
    invM = np.linalg.inv(np.vstack([np.asarray(M, dtype=np.float64), [0.0, 0.0, 1.0]]))
    u = invM[0, 0] * xx + invM[0, 1] * yy + invM[0, 2]
    v = invM[1, 0] * xx + invM[1, 1] * yy + invM[1, 2]
    sx, sy = eval_mesh_poly(calib, u, v)
    return cv2.remap(
        np.asarray(lane, dtype=np.uint16),
        sx.astype(np.float32),
        sy.astype(np.float32),
        interpolation=interp,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=0,
    )


def rectify_lane(lane, calib, interp=cv2.INTER_LINEAR):
    """Calibration-only rectification to ideal lane coordinates (offline helper)."""
    h, w = calib["shape"]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
    sx, sy = eval_mesh_poly(calib, xx, yy)
    return cv2.remap(
        np.asarray(lane, dtype=np.uint16),
        sx.astype(np.float32),
        sy.astype(np.float32),
        interpolation=interp,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=0,
    )


def stitch_weighted(lanes, Ms, cfg, *, interp=cv2.INTER_LINEAR, feather=64, weights=None):
    """Warp every lane once and combine with per-lane feather weights."""
    shape = (cfg.canvas_h, cfg.canvas_w)
    acc = np.zeros(shape, dtype=np.float64)
    wsum = np.zeros(shape, dtype=np.float64)
    for i, (lane, M) in enumerate(zip(lanes, Ms)):
        warped = warp_lane(lane, M, shape, interp=interp).astype(np.float64)
        if weights is None:
            w = feather_weight(cfg.lane_h, cfg.lane_w, feather)
        else:
            w = weights[i]
        ww = cv2.warpAffine(
            w.astype(np.float32),
            np.asarray(M, dtype=np.float64),
            (shape[1], shape[0]),
            flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=0,
        ).astype(np.float64)
        acc += warped * ww
        wsum += ww
    valid = wsum > 1e-6
    out = np.zeros(shape, dtype=np.uint16)
    out[valid] = np.clip(np.rint(acc[valid] / wsum[valid]), 0, 65535).astype(np.uint16)
    return out, valid


def stitch_hard(lanes, Ms, cfg, *, interp=cv2.INTER_LINEAR):
    """Nearest lane wins (no feather); useful as a seam-visible baseline."""
    shape = (cfg.canvas_h, cfg.canvas_w)
    best = np.full(shape, -1e30, dtype=np.float64)
    out = np.zeros(shape, dtype=np.uint16)
    for lane, M in zip(lanes, Ms):
        warped = warp_lane(lane, M, shape, interp=interp).astype(np.float64)
        w = feather_weight(cfg.lane_h, cfg.lane_w, 1)
        ww = cv2.warpAffine(
            w.astype(np.float32), np.asarray(M, dtype=np.float64), (shape[1], shape[0]),
            flags=cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=0,
        )
        take = ww > best
        best[take] = ww[take]
        out[take] = warped[take].astype(np.uint16)
    return out, best > 0


def stitch_voronoi(lanes, Ms, cfg, *, interp=cv2.INTER_LINEAR):
    """Choose the lane whose center is nearest; seam lies at overlap midpoint."""
    shape = (cfg.canvas_h, cfg.canvas_w)
    yy, xx = np.mgrid[0:cfg.lane_h, 0:cfg.lane_w].astype(np.float64)
    cx, cy = (cfg.lane_w - 1) / 2.0, (cfg.lane_h - 1) / 2.0
    score = -((xx - cx) ** 2 + (yy - cy) ** 2)
    best = np.full(shape, -1e30, dtype=np.float64)
    out = np.zeros(shape, dtype=np.uint16)
    for lane, M in zip(lanes, Ms):
        warped = warp_lane(lane, M, shape, interp=interp).astype(np.float64)
        ww = cv2.warpAffine(
            score.astype(np.float32), np.asarray(M, dtype=np.float64), (shape[1], shape[0]),
            flags=cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=-1e30,
        )
        take = ww > best
        best[take] = ww[take]
        out[take] = warped[take].astype(np.uint16)
    return out, best > -1e29


def stitch_mesh_hard(lanes, lanes_params, cfg, *, interp=cv2.INTER_LINEAR):
    """One remap per lane (inverse affine + inverse lens distortion), Voronoi seam."""
    shape = (cfg.canvas_h, cfg.canvas_w)
    yy, xx = np.mgrid[0:cfg.lane_h, 0:cfg.lane_w].astype(np.float64)
    cx, cy = (cfg.lane_w - 1) / 2.0, (cfg.lane_h - 1) / 2.0
    score = -((xx - cx) ** 2 + (yy - cy) ** 2)
    best = np.full(shape, -1e30, dtype=np.float64)
    out = np.zeros(shape, dtype=np.uint16)
    for lane, p in zip(lanes, lanes_params):
        warped = mesh_warp_lane(lane, p["M"], cfg, p["k1"], p["k2"], interp=interp).astype(np.float64)
        ww = cv2.warpAffine(
            score.astype(np.float32), np.asarray(p["M"], dtype=np.float64), (shape[1], shape[0]),
            flags=cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=-1e30,
        )
        take = ww > best
        best[take] = ww[take]
        out[take] = warped[take].astype(np.uint16)
    return out, best > -1e29


def stitch_mesh_poly_hard(lanes, Ms, calibs, cfg, *, interp=cv2.INTER_LINEAR):
    """Calibrated mesh (ideal lane -> observed) with Voronoi seam."""
    shape = (cfg.canvas_h, cfg.canvas_w)
    yy, xx = np.mgrid[0:cfg.lane_h, 0:cfg.lane_w].astype(np.float64)
    cx, cy = (cfg.lane_w - 1) / 2.0, (cfg.lane_h - 1) / 2.0
    score = -((xx - cx) ** 2 + (yy - cy) ** 2)
    best = np.full(shape, -1e30, dtype=np.float64)
    out = np.zeros(shape, dtype=np.uint16)
    for lane, M, calib in zip(lanes, Ms, calibs):
        warped = mesh_warp_lane_poly(lane, M, cfg, calib, interp=interp).astype(np.float64)
        ww = cv2.warpAffine(
            score.astype(np.float32), np.asarray(M, dtype=np.float64), (shape[1], shape[0]),
            flags=cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=-1e30,
        )
        take = ww > best
        best[take] = ww[take]
        out[take] = warped[take].astype(np.uint16)
    return out, best > -1e29
