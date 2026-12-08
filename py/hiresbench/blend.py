"""Blending backends for stitching experiments."""

from __future__ import annotations

import cv2
import numpy as np

from .stitch import feather_weight, stitch_hard, stitch_weighted, warp_lane


def cosine_weight(h: int, w: int, feather: int = 64) -> np.ndarray:
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
    d = np.minimum.reduce([xx, yy, w - 1 - xx, h - 1 - yy])
    t = np.clip(d / max(feather, 1), 0.0, 1.0)
    return 0.5 - 0.5 * np.cos(np.pi * t)


def _down(img):
    h, w = img.shape[:2]
    return cv2.resize(img, (max(1, (w + 1) // 2), max(1, (h + 1) // 2)), interpolation=cv2.INTER_AREA)


def _up(img, shape):
    return cv2.resize(img, (shape[1], shape[0]), interpolation=cv2.INTER_LINEAR)


def _pyramid(img, levels):
    g = [img]
    for _ in range(levels - 1):
        g.append(_down(g[-1]))
    return g


def stitch_multiband(lanes, Ms, cfg, *, levels: int = 4, feather: int = 64):
    """Weighted Laplacian-pyramid blend, one warp per lane."""
    shape = (cfg.canvas_h, cfg.canvas_w)
    laps = []
    wps = []
    for lane, M in zip(lanes, Ms):
        warped = warp_lane(lane, M, shape).astype(np.float32)
        w = feather_weight(cfg.lane_h, cfg.lane_w, feather)
        ww = cv2.warpAffine(
            w.astype(np.float32), np.asarray(M, dtype=np.float64), (shape[1], shape[0]),
            flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0,
        )
        gp = _pyramid(warped, levels)
        wp = _pyramid(ww, levels)
        lap = []
        for i in range(levels - 1):
            lap.append(gp[i] - _up(gp[i + 1], gp[i].shape))
        lap.append(gp[-1])
        laps.append(lap)
        wps.append(wp)

    acc = [np.zeros_like(laps[0][i]) for i in range(levels)]
    wsum = [np.zeros_like(wps[0][i]) for i in range(levels)]
    for lap, wp in zip(laps, wps):
        for i in range(levels):
            acc[i] += lap[i] * wp[i]
            wsum[i] += wp[i]
    out = None
    for i in range(levels - 1, -1, -1):
        layer = acc[i] / np.maximum(wsum[i], 1e-6)
        out = layer if out is None else _up(out, layer.shape) + layer
    valid = wsum[0] > 1e-6
    out16 = np.zeros(shape, dtype=np.uint16)
    out16[valid] = np.clip(np.rint(out[valid]), 0, 65535).astype(np.uint16)
    return out16, valid


def stitch_cosine(lanes, Ms, cfg, *, feather: int = 64):
    shape = (cfg.canvas_h, cfg.canvas_w)
    acc = np.zeros(shape, dtype=np.float64)
    wsum = np.zeros(shape, dtype=np.float64)
    for lane, M in zip(lanes, Ms):
        warped = warp_lane(lane, M, shape).astype(np.float64)
        ww = cv2.warpAffine(
            cosine_weight(cfg.lane_h, cfg.lane_w, feather).astype(np.float32),
            np.asarray(M, dtype=np.float64), (shape[1], shape[0]),
            flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0,
        ).astype(np.float64)
        acc += warped * ww
        wsum += ww
    valid = wsum > 1e-6
    out = np.zeros(shape, dtype=np.uint16)
    out[valid] = np.clip(np.rint(acc[valid] / wsum[valid]), 0, 65535).astype(np.uint16)
    return out, valid
