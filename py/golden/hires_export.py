"""Export stage-3 (hires resampling) stimulus and bit-exact expectations.

Vectors land in py/data/stage3:
  img64.mem / bic_a..e,h,i.mem 64x64 bicubic cases (incl. non-exact Q16 phase)
  img512.mem / bic_f,g.mem     512x16 wide bicubic, fractional / 12-bit wrap
  laneL/laneR.mem              2x512x256 random lanes (full 16-bit range)
  sx33/sy33/ref_mesh.mem       33x33 Q8.8 mesh + 512x256 expectation
  feather_w.mem                64-entry Q16 hard-seam step (left for c<32)
  feather_w_soft.mem           64-entry Q16 linear feather (legacy config)
  st_laneL/st_laneR/ref_stitch.mem / ref_stitch_er.mem
                               8-row stitch-only case (both edge modes)
  ref_hires.mem                2-lane bicubic + stitch, 960x256
  exp_bicL/exp_bicR.mem        hires intermediates (diagnostics)
  mb_w0..w3.mem                256x32 Q16 Keys cubic phase tables (a=-0.75)
  mb_l_sx/sy, mb_r_sx/sy.mem   2-lane 33x33 Q8.8 total-map nodes (R = +3/+2 px)
  ref_mesh_bicubic.mem         512x256 mesh->bicubic total-map expectation
  ref_mesh_bicubic_id.mem      identity-node total-map expectation (== laneL)
  ref_hires_totalmap.mem       2-lane total-map + stitch, 960x256
  exp_tm_l/exp_tm_r.mem        total-map lane intermediates (diagnostics)
  laneBL/laneBR.mem            bottom-pair 512x256 random lanes
  mb_bl/br_sx/sy.mem           bottom-pair 33x33 Q8.8 total-map nodes
  ref_quad_totalmap.mem        4-lane frame-replay total-map, 960x448
"""

from pathlib import Path

import numpy as np

from golden.hires_ref import (
    bicubic_shift_rtl,
    bicubic_weight_table,
    feather_weights,
    hard_seam_weights,
    hires_top_rtl,
    mesh_bicubic_lane_rtl,
    mesh_bilinear_lane_rtl,
    quad_totalmap_rtl,
    stitch_rowbuf_pp_rtl,
    totalmap_top_rtl,
)

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "stage3"

W, H = 512, 256
N = 33
OV = 64
BIC_W = BIC_H = 64

BIC_CONFIGS = [
    ("bic_a", 1, 0, 32768, 16384),
    ("bic_b", -2, -3, 49152, 8192),
    ("bic_c", 0, 0, 0, 0),
    ("bic_d", 2, 1, 16384, 57344),
    ("bic_e", 0, 1, 65535, 32768),
    ("bic_h", 0, 0, 12345, 54321),
    ("bic_i", 1, 0, 46340, 32768),
]


def save_u16(path, arr):
    with open(path, "w", encoding="ascii") as f:
        for v in np.asarray(arr).reshape(-1):
            f.write(f"{int(v) & 0xFFFF:04x}\n")


def save_s24(path, arr):
    with open(path, "w", encoding="ascii") as f:
        for v in np.asarray(arr).reshape(-1):
            f.write(f"{int(v) & 0xFFFFFF:06x}\n")


def save_s32(path, arr):
    with open(path, "w", encoding="ascii") as f:
        for v in np.asarray(arr).reshape(-1):
            f.write(f"{int(v) & 0xFFFFFFFF:08x}\n")


def save_u17(path, arr):
    with open(path, "w", encoding="ascii") as f:
        for v in np.asarray(arr).reshape(-1):
            f.write(f"{int(v):05x}\n")


def make_mesh_scaled(w=W, h=H, sx=16, sy=8):
    """Deterministic Q8.8 node table at (sx, sy) spacing for a WxH lane.

    The jitter/fraction pattern is the same as the demo builder, so
    make_mesh_scaled(512, 256, 16, 8) is byte-identical to the historical
    make_mesh().  Corner nodes are forced out of range for clamp coverage.
    """
    nx, ny = w // sx + 1, h // sy + 1
    gx = np.arange(nx)[None, :]
    gy = np.arange(ny)[:, None]
    px = sx * gx + ((gx * 7 + gy * 5) % 13) - 6
    py = sy * gy + ((gx * 3 + gy * 11) % 9) - 4
    fx = (gx * 37 + gy * 53) & 0xFF
    fy = (gx * 29 + gy * 61) & 0xFF
    sxq = px * 256 + fx
    syq = py * 256 + fy
    # Force out-of-range nodes so all four clamp edges are exercised.
    sxq[0, 0] = -40 * 256 + 77
    syq[0, 0] = -30 * 256 + 123
    sxq[0, nx - 1] = (w + 28) * 256 + 200
    syq[ny - 1, 0] = (h + 44) * 256 + 55
    sxq[ny - 1, nx - 1] = (w + 8) * 256 + 255
    syq[ny - 1, nx - 1] = (h + 24) * 256 + 3
    return sxq.astype(np.int64), syq.astype(np.int64)


def make_mesh():
    return make_mesh_scaled(W, H, 16, 8)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(20261207)
    lane_l = rng.integers(0, 65536, size=(H, W), dtype=np.uint16)
    lane_r = rng.integers(0, 65536, size=(H, W), dtype=np.uint16)
    lane_l[0, 0] = 0
    lane_l[0, W - 1] = 65535
    lane_l[H - 1, 0] = 65535
    lane_l[H - 1, W - 1] = 0
    lane_r[0, 0] = 65535
    lane_r[H - 1, W - 1] = 0

    # Bottom pair: distinct sources so a swapped lane or reused ROM shows up.
    rng_b = np.random.default_rng(20261208)
    lane_bl = rng_b.integers(0, 65536, size=(H, W), dtype=np.uint16)
    lane_br = rng_b.integers(0, 65536, size=(H, W), dtype=np.uint16)
    lane_bl[0, W - 1] = 0
    lane_bl[H - 1, 0] = 0
    lane_br[0, 0] = 0
    lane_br[H - 1, W - 1] = 65535

    img64 = lane_l[:BIC_H, :BIC_W].copy()
    save_u16(OUT / "img64.mem", img64)
    for name, ix, iy, fx, fy in BIC_CONFIGS:
        ref = bicubic_shift_rtl(img64, ix, iy, fx, fy)
        save_u16(OUT / f"{name}.mem", ref)

    img512 = lane_l[:16, :].copy()
    save_u16(OUT / "img512.mem", img512)
    save_u16(OUT / "bic_f.mem", bicubic_shift_rtl(img512, 1, 1, 24576, 40960))
    # bx wraps to 2047 at x=0; the RTL tap sum is 32-bit, not 12-bit.
    save_u16(OUT / "bic_g.mem", bicubic_shift_rtl(img512, -2048, 0, 32768, 0))

    save_u16(OUT / "laneL.mem", lane_l)
    save_u16(OUT / "laneR.mem", lane_r)
    save_u16(OUT / "laneBL.mem", lane_bl)
    save_u16(OUT / "laneBR.mem", lane_br)

    sx, sy = make_mesh()
    save_s24(OUT / "sx33.mem", sx)
    save_s24(OUT / "sy33.mem", sy)
    save_u16(OUT / "ref_mesh.mem", mesh_bilinear_lane_rtl(lane_l, sx, sy))

    # Identity mesh: nodes at 16*gx / 8*gy; output must equal the input.
    idx = np.arange(N)
    id_sx = np.broadcast_to(16 * idx[None, :] * 256, (N, N)).astype(np.int64)
    id_sy = np.broadcast_to(8 * idx[:, None] * 256, (N, N)).astype(np.int64)
    save_s24(OUT / "sx_id.mem", id_sx)
    save_s24(OUT / "sy_id.mem", id_sy)

    # S2-TOTALMAP: 8-bit-phase Q16 weight tables and mesh+bicubic references.
    wt = bicubic_weight_table()
    for k in range(4):
        save_s32(OUT / f"mb_w{k}.mem", wt[:, k])
    save_u16(OUT / "ref_mesh_bicubic.mem", mesh_bicubic_lane_rtl(lane_l, sx, sy))
    save_u16(OUT / "ref_mesh_bicubic_id.mem", mesh_bicubic_lane_rtl(lane_l, id_sx, id_sy))

    # Right lane uses the same synthetic surface shifted by +3/+2 px so the
    # 2-lane top exercises independent node ROMs and the stitch row buffers.
    sx_l, sy_l = sx, sy
    sx_r, sy_r = sx + 3 * 256, sy + 2 * 256
    save_s24(OUT / "mb_l_sx.mem", sx_l)
    save_s24(OUT / "mb_l_sy.mem", sy_l)
    save_s24(OUT / "mb_r_sx.mem", sx_r)
    save_s24(OUT / "mb_r_sy.mem", sy_r)

    # Bottom pair uses the same synthetic surface with independent shifts.
    sx_bl, sy_bl = sx - 4 * 256, sy + 5 * 256
    sx_br, sy_br = sx + 6 * 256, sy - 3 * 256
    save_s24(OUT / "mb_bl_sx.mem", sx_bl)
    save_s24(OUT / "mb_bl_sy.mem", sy_bl)
    save_s24(OUT / "mb_br_sx.mem", sx_br)
    save_s24(OUT / "mb_br_sy.mem", sy_br)

    wgt = hard_seam_weights(OV)
    save_u17(OUT / "feather_w.mem", wgt)
    save_u17(OUT / "feather_w_soft.mem", feather_weights(OV))

    st_l = lane_l[32:40].copy()
    st_r = lane_r[32:40].copy()
    save_u16(OUT / "st_laneL.mem", st_l)
    save_u16(OUT / "st_laneR.mem", st_r)
    save_u16(OUT / "ref_stitch.mem", stitch_rowbuf_pp_rtl(st_l, st_r, wgt))
    save_u16(OUT / "ref_stitch_er.mem", stitch_rowbuf_pp_rtl(st_l, st_r, wgt, edge_replicate=1))

    ref_hires, bic_l, bic_r = hires_top_rtl(lane_l, lane_r, wgt)
    save_u16(OUT / "ref_hires.mem", ref_hires)
    save_u16(OUT / "exp_bicL.mem", bic_l)
    save_u16(OUT / "exp_bicR.mem", bic_r)

    ref_tm, tm_l, tm_r = totalmap_top_rtl(lane_l, lane_r, wgt, sx_l, sy_l, sx_r, sy_r)
    save_u16(OUT / "ref_hires_totalmap.mem", ref_tm)
    save_u16(OUT / "exp_tm_l.mem", tm_l)
    save_u16(OUT / "exp_tm_r.mem", tm_r)

    ref_quad, quad_top, quad_bot = quad_totalmap_rtl(
        lane_l, lane_r, lane_bl, lane_br, wgt,
        sx_l, sy_l, sx_r, sy_r, sx_bl, sy_bl, sx_br, sy_br,
    )
    save_u16(OUT / "ref_quad_totalmap.mem", ref_quad)
    save_u16(OUT / "exp_quad_top.mem", quad_top)
    save_u16(OUT / "exp_quad_bot.mem", quad_bot)

    print("stage3 export")
    print("  bicubic configs:", len(BIC_CONFIGS), "x", BIC_W * BIC_H)
    print("  mesh:", H * W, "pixels; mesh nodes:", N * N)
    print("  mesh+bicubic:", H * W, "pixels; weight table:", 4 * 256)
    print("  stitch:", 8 * (2 * W - OV), "pixels")
    print("  hires:", ref_hires.shape, "; totalmap:", ref_tm.shape,
          "; quad totalmap:", ref_quad.shape)


if __name__ == "__main__":
    main()
