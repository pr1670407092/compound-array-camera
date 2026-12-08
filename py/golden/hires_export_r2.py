"""Export the second-resolution (1024x512) lane-level proof vectors.

Vectors land in py/data/stage3_r2 (never overwrite py/data/stage3):
  img1024x512.mem           deterministic uint16 lane image
  sx33_r2.mem / sy33_r2.mem 33x33 Q8.8 nodes at 32/16 spacing (jitter + clamps)
  sx_id_r2.mem / sy_id_r2.mem identity nodes at 32*i / 16*j
  ref_mesh_r2.mem           bilinear mesh expectation (1024x512)
  ref_mesh_bicubic_r2.mem   mesh -> 16-tap cubic expectation (1024x512)
  st_laneL_r2.mem / st_laneR_r2.mem / ref_stitch_r2.mem
                            32 rows x 1024 lanes -> 32x1984 stitch expectation

These are simulation-only: a 1024x512 16-bit frame is ~228 RAMB36 per lane,
so two lanes plus the rest do not fit the xc7a200t (365 blocks).
"""

from pathlib import Path

import numpy as np

from golden.hires_export import make_mesh_scaled, save_s24, save_u16
from golden.hires_ref import (
    hard_seam_weights,
    mesh_bicubic_lane_rtl,
    mesh_bilinear_lane_rtl,
    stitch_rowbuf_pp_rtl,
)
from golden.scaling import lane_scale

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "stage3_r2"

W, H = 1024, 512
SC = lane_scale(W, H)
OV = SC.overlap
STITCH_ROWS = 32


def main():
    OUT.mkdir(parents=True, exist_ok=True)

    rng = np.random.default_rng(20261209)
    img = rng.integers(0, 65536, size=(H, W), dtype=np.uint16)
    # Extremes at the corners so clamp/edge mistakes show up.
    img[0, 0] = 0
    img[0, W - 1] = 65535
    img[H - 1, 0] = 65535
    img[H - 1, W - 1] = 0
    save_u16(OUT / "img1024x512.mem", img)

    sx, sy = make_mesh_scaled(W, H, SC.sx, SC.sy)
    save_s24(OUT / "sx33_r2.mem", sx)
    save_s24(OUT / "sy33_r2.mem", sy)

    ix = np.arange(SC.nx)
    iy = np.arange(SC.ny)
    id_sx = np.broadcast_to(SC.sx * ix[None, :] * 256, (SC.ny, SC.nx)).astype(np.int64)
    id_sy = np.broadcast_to(SC.sy * iy[:, None] * 256, (SC.ny, SC.nx)).astype(np.int64)
    save_s24(OUT / "sx_id_r2.mem", id_sx)
    save_s24(OUT / "sy_id_r2.mem", id_sy)

    save_u16(OUT / "ref_mesh_r2.mem",
             mesh_bilinear_lane_rtl(img, sx, sy, sx=SC.sx, sy=SC.sy))
    save_u16(OUT / "ref_mesh_bicubic_r2.mem",
             mesh_bicubic_lane_rtl(img, sx, sy, sx=SC.sx, sy=SC.sy))

    # Stitch-only proof at the same width (short height keeps the vector small).
    st_l = img[0:STITCH_ROWS, :].copy()
    st_r = img[STITCH_ROWS:2 * STITCH_ROWS, :].copy()
    wgt = hard_seam_weights(OV)
    save_u16(OUT / "st_laneL_r2.mem", st_l)
    save_u16(OUT / "st_laneR_r2.mem", st_r)
    save_u16(OUT / "ref_stitch_r2.mem", stitch_rowbuf_pp_rtl(st_l, st_r, wgt))

    print("stage3_r2 export")
    print(f"  lane: {W}x{H} scale: sx={SC.sx} sy={SC.sy} nodes={SC.nx}x{SC.ny} "
          f"overlap={SC.overlap} vover={SC.vover}")
    print(f"  mesh refs: {mesh_bilinear_lane_rtl.__name__} / "
          f"{mesh_bicubic_lane_rtl.__name__} {H}x{W}")
    print(f"  stitch: {STITCH_ROWS}x{SC.wout}")


if __name__ == "__main__":
    main()
