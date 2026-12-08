"""Synthetic overlapping array frames with known geometry and sensor effects."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from a3bench.color import load_png_u16
from golden.inject import add_dead_pixels, add_noise, column_fpn, vignette_map
from golden.scenes import add_targets, smooth_noise


@dataclass
class ArrayConfig:
    grid_x: int = 2
    grid_y: int = 2
    lane_w: int = 768
    lane_h: int = 768
    overlap: int = 96
    seed: int = 20261204

    def __post_init__(self):
        if self.grid_x < 1 or self.grid_y < 1:
            raise ValueError("grid must be positive")
        if self.overlap >= min(self.lane_w, self.lane_h):
            raise ValueError("overlap must be smaller than a lane")
        if self.lane_w <= 0 or self.lane_h <= 0:
            raise ValueError("lane size must be positive")

    @property
    def canvas_w(self) -> int:
        return self.grid_x * self.lane_w - (self.grid_x - 1) * self.overlap

    @property
    def canvas_h(self) -> int:
        return self.grid_y * self.lane_h - (self.grid_y - 1) * self.overlap

    @property
    def n_lanes(self) -> int:
        return self.grid_x * self.grid_y

    def lane_origin(self, ix: int, iy: int) -> tuple[int, int]:
        return ix * (self.lane_w - self.overlap), iy * (self.lane_h - self.overlap)

    def seam_x(self) -> list[int]:
        return [ix * (self.lane_w - self.overlap) for ix in range(1, self.grid_x)]

    def seam_y(self) -> list[int]:
        return [iy * (self.lane_h - self.overlap) for iy in range(1, self.grid_y)]


def load_canvas(
    path: str | Path,
    cfg: ArrayConfig,
    black: float = 0.0,
    white: float | None = None,
    rgb: bool = False,
) -> np.ndarray:
    """Load a real image, normalize to U16, then center-crop/resize to the canvas."""
    arr, bits = load_png_u16(path)
    arr = arr.astype(np.float64)
    if white is None:
        white = float((1 << bits) - 1)
    if arr.ndim == 2:
        arr = arr[:, :, None]
    if rgb:
        if arr.shape[2] < 3:
            raise ValueError(f"{path} has no RGB channels")
        img = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
    else:
        img = arr[:, :, 0] if arr.shape[2] == 1 else arr.mean(axis=2)
    img = (img - black) / max(white - black, 1.0)
    img = np.clip(img, 0.0, 1.0) * 65535.0

    h, w = img.shape
    cw, ch = cfg.canvas_w, cfg.canvas_h
    if w < cw or h < ch:
        scale = max(cw / w, ch / h)
        img = cv2.resize(img, (int(round(w * scale)), int(round(h * scale))), interpolation=cv2.INTER_CUBIC)
        h, w = img.shape
    x0 = max((w - cw) // 2, 0)
    y0 = max((h - ch) // 2, 0)
    img = img[y0 : y0 + ch, x0 : x0 + cw]
    if img.shape != (ch, cw):
        img = cv2.resize(img, (cw, ch), interpolation=cv2.INTER_AREA)
    return np.clip(np.rint(img), 0, 65535).astype(np.uint16)


def add_point_targets(
    canvas: np.ndarray,
    rng: np.random.Generator,
    cfg: ArrayConfig,
    n: int = 10,
    peak: float = 500.0,
) -> tuple[np.ndarray, list[tuple[int, int, float]]]:
    """Place weak Gaussian targets, biased toward the seams."""
    h, w = canvas.shape
    positions: list[tuple[int, int, float]] = []
    xs = cfg.seam_x()
    ys = cfg.seam_y()
    for i in range(n):
        if xs and i % 3 != 2:
            x = int(np.clip(xs[i % len(xs)] + rng.integers(-48, 49), 8, w - 9))
        else:
            x = int(rng.integers(8, w - 8))
        if ys and i % 4 == 1:
            y = int(np.clip(ys[i % len(ys)] + rng.integers(-48, 49), 8, h - 9))
        else:
            y = int(rng.integers(8, h - 8))
        sigma = float(rng.uniform(0.7, 1.3))
        positions.append((x, y, sigma))
    out = add_targets(canvas, positions, peak=peak)
    return np.clip(np.rint(out), 0, 65535).astype(np.uint16), positions


def _lane_affine(cfg: ArrayConfig, ix: int, iy: int, rng, jitter: bool = True) -> np.ndarray:
    x0, y0 = cfg.lane_origin(ix, iy)
    angle = float(rng.uniform(-0.0025, 0.0025)) if jitter else 0.0  # about +/-0.14 deg
    scale = float(rng.uniform(0.999, 1.001)) if jitter else 1.0
    ca, sa = np.cos(angle), np.sin(angle)
    tx = x0 + float(rng.uniform(-0.6, 0.6))
    ty = y0 + float(rng.uniform(-0.6, 0.6))
    # lane (x,y) -> canvas
    return np.array(
        [[scale * ca, -scale * sa, tx], [scale * sa, scale * ca, ty]],
        dtype=np.float64,
    )


def _render_lane(
    canvas: np.ndarray,
    cfg: ArrayConfig,
    M: np.ndarray,
    k1: float,
    k2: float,
    interp: int = cv2.INTER_CUBIC,
) -> np.ndarray:
    h, w = cfg.lane_h, cfg.lane_w
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)
    cx, cy = (w - 1) / 2.0, (h - 1) / 2.0
    nx = (xx - cx) / max(cx, 1.0)
    ny = (yy - cy) / max(cy, 1.0)
    r2 = nx * nx + ny * ny
    radial = 1.0 + k1 * r2 + k2 * r2 * r2
    xd = cx + (xx - cx) * radial
    yd = cy + (yy - cy) * radial
    sx = M[0, 0] * xd + M[0, 1] * yd + M[0, 2]
    sy = M[1, 0] * xd + M[1, 1] * yd + M[1, 2]
    out = cv2.remap(
        canvas.astype(np.float32),
        sx.astype(np.float32),
        sy.astype(np.float32),
        interpolation=interp,
        borderMode=cv2.BORDER_REFLECT101,
    )
    return np.clip(np.rint(out), 0, 65535).astype(np.uint16)


def make_array(
    canvas: np.ndarray,
    cfg: ArrayConfig,
    rng: np.random.Generator | None = None,
    *,
    distort: bool = True,
    sensor: bool = True,
    photometric: bool = True,
    column: bool = True,
    shading: bool = True,
    jitter: bool = True,
) -> dict:
    """Render a grid of overlapping lanes from a clean canvas.

    Returns a dict with ``lanes`` (row-major), ``gt``, ``targets``, ``cfg``.
    Each lane stores image, GT affine, distortion coefficients, applied
    vignetting/photometric parameters and the dead-pixel table.
    """
    rng = np.random.default_rng(cfg.seed) if rng is None else rng
    lanes = []
    for iy in range(cfg.grid_y):
        for ix in range(cfg.grid_x):
            M = _lane_affine(cfg, ix, iy, rng, jitter=jitter)
            k1 = float(rng.uniform(0.015, 0.045)) if distort else 0.0
            k2 = float(rng.uniform(-0.008, 0.008)) if distort else 0.0
            img = _render_lane(canvas, cfg, M, k1, k2)
            bias = np.zeros(cfg.lane_w, dtype=np.float64)
            col_gain = np.ones(cfg.lane_w, dtype=np.float64)
            if column:
                img, col_gain, bias = column_fpn(img, rng)
            vmap = vignette_map(cfg.lane_h, cfg.lane_w, corner=float(rng.uniform(0.62, 0.78))) if sensor else np.ones_like(img, dtype=np.float64)
            gain = float(rng.uniform(0.90, 1.10)) if photometric else 1.0
            offset = float(rng.uniform(-80.0, 80.0)) if photometric else 0.0
            photo_map = np.ones((cfg.lane_h, cfg.lane_w), dtype=np.float64)
            if photometric and shading:
                photo_map = 1.0 + 0.04 * smooth_noise(cfg.lane_h, cfg.lane_w, rng, scale=32)
                img = np.clip(np.rint(img.astype(np.float64) * photo_map), 0, 65535).astype(np.uint16)
            if sensor:
                img = np.clip(np.rint(img.astype(np.float64) * vmap), 0, 65535).astype(np.uint16)
            if photometric:
                img = np.clip(np.rint(img.astype(np.float64) * gain + offset), 0, 65535).astype(np.uint16)
            dead = np.zeros((0, 2), dtype=np.int32)
            if sensor:
                img, dead = add_dead_pixels(img, 0.0008, rng)
                img = add_noise(img, float(rng.uniform(1.0, 3.0)), rng)
            lanes.append(
                {
                    "img": img,
                    "M": M,
                    "k1": k1,
                    "k2": k2,
                    "vmap": np.asarray(vmap, dtype=np.float64),
                    "gain": gain,
                    "offset": offset,
                    "photo_map": photo_map,
                    "col_gain": col_gain,
                    "col_bias": bias,
                    "dead": dead,
                    "ix": ix,
                    "iy": iy,
                }
            )
    return {"lanes": lanes, "gt": canvas, "cfg": cfg}
