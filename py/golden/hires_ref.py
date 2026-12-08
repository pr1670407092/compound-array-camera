"""Bit-exact reference models for the hires resampling chain.

Mirrors the fixed-point arithmetic of:
  py/rtl/bicubic_shift.v        (Q16 Catmull-Rom weights, 16-tap accumulate)
  py/rtl/mesh_bilinear_lane.v   (Q8.8 mesh nodes, Q4/Q3 bilinear, 8-bit fraction)
  py/rtl/mesh_bicubic_lane.v    (mesh Q8.8 coordinate -> 8-bit-phase Q16 cubic)
  py/rtl/stitch_rowbuf_pp.v     (left/right/feather blend)
  fpga/hires_synth/hires_top.v  (2-lane bicubic + stitch)
  fpga/hires_synth/hires_totalmap_top.v (2-lane mesh+bicubic + stitch)
  fpga/hires_synth/quad_totalmap_top.v (2x2 frame-replay + vertical stitch)
"""

import numpy as np


def _signed(x, bits):
    m = 1 << bits
    x = int(x) & (m - 1)
    return x - m if x >= (m >> 1) else x


def _signed_arr(a, bits):
    if bits >= 64:
        return np.asarray(a, dtype=np.int64)
    m = 1 << bits
    v = np.asarray(a, dtype=np.int64) & (m - 1)
    return np.where(v >= (m >> 1), v - m, v).astype(np.int64)


def cubic_w_rtl(f, k):
    """cub_w() from bicubic_shift.v: Keys cubic a=-0.75, f Q16 in [0,65536)."""
    F = int(f) & 0xFFFF
    F2 = F * F
    F3 = F2 * F
    if k == 0:
        num = -3 * F3 + 6 * F2 * 65536 - 3 * F * (1 << 32)
    elif k == 1:
        num = 5 * F3 - 9 * F2 * 65536 + 4 * (1 << 48)
    elif k == 2:
        num = -5 * F3 + 6 * F2 * 65536 + 3 * F * (1 << 32)
    else:
        num = 3 * F3 - 3 * F2 * 65536
    return (num + (1 << 33)) >> 34


def bicubic_shift_rtl(img, ix=0, iy=0, fx=0, fy=0):
    """Frame-replay bicubic resampler. Returns uint16 image (H,W).

    Source coordinate convention (matches bicubic_shift.v):
        sx = out_x + IX + FX/2^16,  sy = out_y + IY + FY/2^16
    so (IX, IY) is the integer registration offset of the source lane and
    (FX, FY) is the unsigned Q16 subpixel phase in [0, 65535].
    """
    img = np.asarray(img, dtype=np.int64)
    h, w = img.shape
    wx = [cubic_w_rtl(fx, k) for k in range(4)]
    wy = [cubic_w_rtl(fy, k) for k in range(4)]
    ys, xs = np.mgrid[0:h, 0:w]
    xs = xs.astype(np.int64)
    ys = ys.astype(np.int64)
    bx = _signed_arr(xs + ix - 1, 12)
    by = _signed_arr(ys + iy - 1, 12)
    acc = np.zeros((h, w), dtype=np.int64)
    for row in range(4):
        for col in range(4):
            wmul = wx[col] * wy[row]
            wsel = _signed(_signed(wmul, 64) >> 16, 40)
            # First tap uses the full-precision expression; later taps use
            # the 12-bit bx/by registers, as in the RTL state machine.
            if row == 0 and col == 0:
                sx = xs + ix - 1
                sy = ys + iy - 1
            else:
                # RTL truncates bx/by at the registers, but clampx/clampy
                # take 32-bit integer arguments, so the sum is not re-wrapped.
                sx = bx + col
                sy = by + row
            cx = np.clip(sx, 0, w - 1)
            cy = np.clip(sy, 0, h - 1)
            acc = _signed_arr(acc + wsel * img[cy, cx], 64)
    q = (acc + 32768) >> 16
    return np.clip(q, 0, 65535).astype(np.uint16)


def mesh_coords_rtl(sxq, syq, w=512, h=256, sx=16, sy=8):
    """Q8.8 source coordinates for every output pixel, mirrored from the mesh FSM.

    ``sx``/``sy`` are the node spacings in pixels (powers of two).  The demo
    default (16, 8) reproduces the original hardcoded >>4 / >>3 formulas
    bit-exactly; 1024x512 uses (32, 16) and the 4096 rule uses (64, 64).
    """
    sxq = np.asarray(sxq, dtype=np.int64)
    syq = np.asarray(syq, dtype=np.int64)
    sx, sy = int(sx), int(sy)
    if sx <= 0 or (sx & (sx - 1)) or sy <= 0 or (sy & (sy - 1)):
        raise ValueError(f"node spacing must be powers of two, got {sx},{sy}")
    if sxq.shape != (h // sy + 1, w // sx + 1) or syq.shape != sxq.shape:
        raise ValueError(
            f"node table {sxq.shape}/{syq.shape} != "
            f"{(h // sy + 1, w // sx + 1)} for {w}x{h} at {sx}/{sy}")
    shift_x = sx.bit_length() - 1
    shift_y = sy.bit_length() - 1

    ys, xs = np.mgrid[0:h, 0:w]
    xs = xs.astype(np.int64)
    ys = ys.astype(np.int64)
    gx = xs >> shift_x
    gy = ys >> shift_y
    fxv = xs & (sx - 1)
    fyv = ys & (sy - 1)

    sx00 = sxq[gy, gx]
    sx01 = sxq[gy, gx + 1]
    sx10 = sxq[gy + 1, gx]
    sx11 = sxq[gy + 1, gx + 1]
    sy00 = syq[gy, gx]
    sy01 = syq[gy, gx + 1]
    sy10 = syq[gy + 1, gx]
    sy11 = syq[gy + 1, gx + 1]

    wxs = sx - fxv
    wys = sy - fyv
    shift = shift_x + shift_y
    sx_top = _signed_arr(sx00 * wxs + sx01 * fxv, 40)
    sx_bot = _signed_arr(sx10 * wxs + sx11 * fxv, 40)
    sx_q = _signed_arr(sx_top * wys + sx_bot * fyv, 40) >> shift
    sy_top = _signed_arr(sy00 * wxs + sy01 * fxv, 40)
    sy_bot = _signed_arr(sy10 * wxs + sy11 * fxv, 40)
    sy_q = _signed_arr(sy_top * wys + sy_bot * fyv, 40) >> shift
    return sx_q, sy_q


def mesh_bilinear_lane_rtl(img, sxq, syq, sx=16, sy=8):
    """33x33 Q8.8 mesh + bilinear, mirrored from mesh_bilinear_lane.v.

    Nodes sit at 0,sx,...,W (x) and 0,sy,...,H (y); the demo (16, 8) closes
    the last interval exactly at the frame edge (x=511 -> gx=31, fx=15).
    """
    img = np.asarray(img, dtype=np.int64)
    h, w = img.shape
    sx_q, sy_q = mesh_coords_rtl(sxq, syq, w, h, sx, sy)

    sx = np.clip(_signed_arr(sx_q >> 8, 32), 0, w - 1)
    sy = np.clip(_signed_arr(sy_q >> 8, 32), 0, h - 1)
    ffx = sx_q & 0xFF
    ffy = sy_q & 0xFF

    p00 = img[sy, sx]
    p01 = img[sy, np.minimum(sx + 1, w - 1)]
    p10 = img[np.minimum(sy + 1, h - 1), sx]
    p11 = img[np.minimum(sy + 1, h - 1), np.minimum(sx + 1, w - 1)]

    top = p00 * (256 - ffx) + p01 * ffx
    bot = p10 * (256 - ffx) + p11 * ffx
    acc = (top * (256 - ffy) + bot * ffy + 32768) >> 16
    out = np.where(acc > 65535, 65535, acc)
    return out.astype(np.uint16)


_WEIGHT_TABLE = None


def bicubic_weight_table():
    """4 Q16 weights for every 8-bit phase: table[f, k] = cubic_w_rtl(f<<8, k)."""
    global _WEIGHT_TABLE
    if _WEIGHT_TABLE is None:
        _WEIGHT_TABLE = np.array(
            [[cubic_w_rtl(f << 8, k) for k in range(4)] for f in range(256)],
            dtype=np.int64,
        )
    return _WEIGHT_TABLE


def mesh_bicubic_lane_rtl(img, sxq, syq, wtab=None, sx=16, sy=8):
    """Mesh node bilinear coordinate -> 16-tap Keys cubic, mirrored from RTL.

    The coordinate phase is the low 8 bits of the Q8.8 mesh output; the weight
    table holds the exact Q16 Keys weights at each 1/256-px phase.
    """
    img = np.asarray(img, dtype=np.int64)
    h, w = img.shape
    sx_q, sy_q = mesh_coords_rtl(sxq, syq, w, h, sx, sy)
    if wtab is None:
        wtab = bicubic_weight_table()

    bx = _signed_arr(sx_q >> 8, 32) - 1
    by = _signed_arr(sy_q >> 8, 32) - 1
    wx = wtab[sx_q & 0xFF]
    wy = wtab[sy_q & 0xFF]
    acc = np.zeros((h, w), dtype=np.int64)
    for row in range(4):
        for col in range(4):
            wmul = wx[:, :, col] * wy[:, :, row]
            wsel = _signed_arr(wmul, 64) >> 16
            cy = np.clip(by + row, 0, h - 1)
            cx = np.clip(bx + col, 0, w - 1)
            acc = _signed_arr(acc + wsel * img[cy, cx], 64)
    q = (acc + 32768) >> 16
    return np.clip(q, 0, 65535).astype(np.uint16)


def feather_weights(overlap=64):
    return np.array(
        [int(round((1.0 - c / (overlap - 1)) * 65536)) for c in range(overlap)],
        dtype=np.int64,
    )


def hard_seam_weights(overlap=64):
    """Midpoint step used by the hard-seam configuration: left for c<half."""
    half = overlap // 2
    return np.array([65536 if c < half else 0 for c in range(overlap)], dtype=np.int64)


def vertical_stitch_hard_rtl(top, bot, vstart=None, vover=62):
    """Hard vertical seam: top above the midpoint, bottom from it on.

    ``vstart`` defaults to ``top.shape[0] - vover`` (demo: 255-62=193).
    """
    top = np.asarray(top)
    bot = np.asarray(bot)
    vover = int(vover)
    if vstart is None:
        vstart = int(top.shape[0]) - vover
    out = top.copy()
    cut = int(vstart) + vover // 2
    out[cut:] = bot[cut:]
    return out


def stitch_rowbuf_pp_rtl(lane_l, lane_r, wgt, edge_replicate=0):
    """2-lane feather/hard stitch. Returns uint16 (H, 2W-OVERLAP)."""
    lane_l = np.asarray(lane_l, dtype=np.int64)
    lane_r = np.asarray(lane_r, dtype=np.int64)
    wgt = np.asarray(wgt, dtype=np.int64)
    h, w = lane_l.shape
    ov = len(wgt)
    wout = 2 * w - ov
    out = np.zeros((h, wout), dtype=np.int64)
    left = lane_l
    right = lane_r
    if edge_replicate:
        left = lane_l.copy()
        right = lane_r.copy()
        left[:, -1] = lane_l[:, -2]
        right[:, -1] = lane_r[:, -2]
    out[:, : w - ov] = left[:, : w - ov]
    diff = left[:, w - ov : w] - right[:, :ov]
    blend = ((diff * wgt + 32768) >> 16) + right[:, :ov]
    out[:, w - ov : w] = np.clip(blend, 0, 65535)
    out[:, w:] = right[:, ov:]
    return out.astype(np.uint16)


def hires_top_rtl(lane_l, lane_r, wgt, cfg_l=(0, 0, 0, 0), cfg_r=(3, 2, 0, 0)):
    """2-lane bicubic + ping-pong stitch, mirrored from hires_top.v."""
    l = bicubic_shift_rtl(lane_l, *cfg_l)
    r = bicubic_shift_rtl(lane_r, *cfg_r)
    return stitch_rowbuf_pp_rtl(l, r, wgt), l, r


def totalmap_top_rtl(lane_l, lane_r, wgt, sx_l, sy_l, sx_r, sy_r):
    """2-lane mesh->bicubic total map + hard stitch."""
    l = mesh_bicubic_lane_rtl(lane_l, sx_l, sy_l)
    r = mesh_bicubic_lane_rtl(lane_r, sx_r, sy_r)
    return stitch_rowbuf_pp_rtl(l, r, wgt), l, r


def quad_totalmap_rtl(l0, l1, l2, l3, wgt,
                      sx0, sy0, sx1, sy1, sx2, sy2, sx3, sy3,
                      h=256, vover=62, sx=16, sy=8):
    """4-lane frame-replay total map: two 2-lane tops + vertical hard seam.

    quad_totalmap_top gates each lane's last row (H-1) before the horizontal
    stitch, so each lane is sliced to H-1 rows here as well.  The vertical
    overlap (VSTART=(H-1)-VOVER, VOVER=62 for the demo) selects top rows
    0..cut-1 and bottom rows bot_start.. onward.
    """
    htop = int(h) - 1
    vover = int(vover)
    vstart = htop - vover
    cut = vstart + vover // 2
    bot_start = htop - cut
    t0 = mesh_bicubic_lane_rtl(l0, sx0, sy0, sx=sx, sy=sy)[:htop]
    t1 = mesh_bicubic_lane_rtl(l1, sx1, sy1, sx=sx, sy=sy)[:htop]
    b0 = mesh_bicubic_lane_rtl(l2, sx2, sy2, sx=sx, sy=sy)[:htop]
    b1 = mesh_bicubic_lane_rtl(l3, sx3, sy3, sx=sx, sy=sy)[:htop]
    top = stitch_rowbuf_pp_rtl(t0, t1, wgt)
    bot = stitch_rowbuf_pp_rtl(b0, b1, wgt)
    out = np.concatenate([top[:cut], bot[bot_start:]], axis=0)
    return out.astype(np.uint16), top, bot
