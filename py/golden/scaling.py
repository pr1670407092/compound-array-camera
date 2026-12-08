"""Frozen lane scaling rule for the hires mesh/stitch chain (S2-RES-SCALE).

This module is the single source of truth for the resolution-dependent
parameters that the RTL modules (mesh_bilinear_lane, mesh_bicubic_lane,
stitch_rowbuf_pp, vertical_stitch_pp) expose as Verilog parameters.

Frozen formulas
---------------
SX = largest power of two <= W/32, clamped to [16, 64]
SY = largest power of two <= H/32, clamped to [8, 64]
NX = ceil(W / SX) + 1          (nodes; W/SX must be integral)
NY = ceil(H / SY) + 1
SHIFT_X = log2(SX), SHIFT_Y = log2(SY)
OVERLAP = even(clamp(W // 32, 64, 128))
VOVER   = OVERLAP - 2          (HTOP = H - 1; full-frame BPC would give VOVER=OVERLAP)
XW = clog2(W) + 1, YW = clog2(H) + 1, AW = clog2(W*H) + 1, NW = clog2(NX*NY)
WOUT = 2*W - OVERLAP, HOUT = 2*H - OVERLAP

Derived rows
------------
256x128   -> SX/SY 16/8, 17x17 nodes, OV 64, VOVER 62, XW/YW/AW 9/8/16, WOUT/HOUT 448/192
512x256   -> 16/8, 33x33, 64, 62, 10/9/18, 960/448   (demo)
1024x512  -> 32/16, 33x33, 64, 62, 11/10/20, 1984/960
4096x4096 -> 64/64, 65x65, 128, 126, 13/13/25, 8064/8064

The 4096 row is "rule frozen + parameterized": no 4096 bitstream/streaming
implementation is attempted (frame ROM alone is ~7,282 RAMB36 per lane).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np

SPACING_MIN_X = 16
SPACING_MIN_Y = 8
SPACING_MAX = 64
NODE_MAX = 65
OVERLAP_MIN = 64
OVERLAP_MAX = 128
LANE_MAX = 4096


def _ilog2(v: int) -> int:
    """log2 of an exact power of two."""
    v = int(v)
    if v <= 0 or (v & (v - 1)) != 0:
        raise ValueError(f"{v} is not a positive power of two")
    return v.bit_length() - 1


def _clog2(v: int) -> int:
    """Verilog $clog2: bits needed to represent 0..v-1 (0 -> 0)."""
    v = int(v)
    if v <= 1:
        return 0
    return (v - 1).bit_length()


def _pow2_leq(v: int, lo: int, hi: int) -> int:
    """Largest power of two <= v, clamped to [lo, hi]."""
    v = max(int(v), int(lo))
    p = 1 << (v.bit_length() - 1)
    return int(min(max(p, lo), hi))


@dataclass(frozen=True)
class LaneScale:
    w: int
    h: int
    sx: int
    sy: int
    shift_x: int
    shift_y: int
    nx: int
    ny: int
    overlap: int
    vover: int
    xw: int
    yw: int
    aw: int
    nw: int
    wout: int
    hout: int

    def as_dict(self) -> dict:
        return asdict(self)


def lane_scale(w: int = 512, h: int = 256) -> LaneScale:
    """Derive the frozen mesh/stitch parameter set for a WxH lane."""
    w, h = int(w), int(h)
    if w <= 0 or h <= 0 or w > LANE_MAX or h > LANE_MAX:
        raise ValueError(f"lane size {w}x{h} outside 1..{LANE_MAX}")

    sx = _pow2_leq(w // 32, SPACING_MIN_X, SPACING_MAX)
    sy = _pow2_leq(h // 32, SPACING_MIN_Y, SPACING_MAX)
    if w % sx != 0:
        raise ValueError(f"W={w} is not a multiple of SX={sx}")
    if h % sy != 0:
        raise ValueError(f"H={h} is not a multiple of SY={sy}")
    nx = -(-w // sx) + 1
    ny = -(-h // sy) + 1
    if nx > NODE_MAX or ny > NODE_MAX:
        raise ValueError(f"node table {nx}x{ny} exceeds {NODE_MAX}")

    overlap = int(min(max((w // 32) & ~1, OVERLAP_MIN), OVERLAP_MAX))
    if overlap % 2:
        overlap -= 1
    if overlap >= w:
        raise ValueError(f"OVERLAP={overlap} must be < W={w}")
    vover = overlap - 2
    if vover <= 0 or vover >= h - 1:
        raise ValueError(f"VOVER={vover} must fit in HTOP={h - 1}")

    return LaneScale(
        w=w,
        h=h,
        sx=sx,
        sy=sy,
        shift_x=_ilog2(sx),
        shift_y=_ilog2(sy),
        nx=nx,
        ny=ny,
        overlap=overlap,
        vover=vover,
        xw=_clog2(w) + 1,
        yw=_clog2(h) + 1,
        aw=_clog2(w * h) + 1,
        nw=_clog2(nx * ny),
        wout=2 * w - overlap,
        hout=2 * h - overlap,
    )


def hard_seam_weights(overlap: int = 64) -> np.ndarray:
    """Q16 midpoint step: left lane for c < overlap/2, right lane after."""
    half = int(overlap) // 2
    return np.array([65536 if c < half else 0 for c in range(int(overlap))],
                    dtype=np.int64)


def soft_feather_weights(overlap: int = 64) -> np.ndarray:
    """Q16 linear feather across the overlap (legacy soft configuration)."""
    overlap = int(overlap)
    return np.array(
        [int(round((1.0 - c / (overlap - 1)) * 65536)) for c in range(overlap)],
        dtype=np.int64,
    )


def canvas_size(scale: LaneScale, grid_x: int, grid_y: int) -> tuple[int, int]:
    """Stitched canvas size for a grid_x x grid_y array of lanes.

    Horizontal: grid*W - (grid-1)*OVERLAP.
    Vertical:   grid*(H-1) - (grid-1)*VOVER (the demo drops the last BPC row).
    """
    gx, gy = int(grid_x), int(grid_y)
    return (gx * scale.w - (gx - 1) * scale.overlap,
            gy * (scale.h - 1) - (gy - 1) * scale.vover)


def resource_bits(scale: LaneScale) -> dict:
    """Exact bit counts used by the 4096 'why no bitstream' argument."""
    frame_bits = scale.w * scale.h * 16
    topbuf_bits = scale.vover * scale.wout * 16
    node_bits = 2 * scale.nx * scale.ny * 24
    node_bits_4r = 4 * node_bits
    return {
        "frame_bits": frame_bits,
        "frame_ramb36": -(-frame_bits // (36 * 1024)),
        "topbuf_bits": topbuf_bits,
        "topbuf_ramb36": -(-topbuf_bits // (36 * 1024)),
        "node_bits_per_lane": node_bits,
        "node_bits_per_lane_4read": node_bits_4r,
    }
