"""Export stimulus and expected vectors for the downstream RTL alignment.

Deployment-aligned geometry (2026-12-07):
  * FIRST_SCORE_FRAME=9: the background model zero-initialises, writes through
    frames 0..7, still performs the t=8 IIR update but emits nothing, and the
    first score/CCL result is frame 9 (matches iir_warm8_float's t>=9 output).
  * ROI_W=ROI_H=16 (half resolution, i.e. a 32x32 full-res field).
  * N_ROI=8 (top-8 CCL candidates / ROI pack channels).
"""

from pathlib import Path

import numpy as np

from .downstream_ref import (
    bg_iir_rtl,
    ccl_rtl,
    downsample2_rtl,
    matched5_rtl,
    roi_pack_rtl,
)

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "stage2"
W, H = 192, 96
F = 12
WARMUP = 8
FIRST_SCORE_FRAME = 9
ALPHA_NUM = 13
ALPHA_SHIFT = 8
THRESH = 200  # test-vector threshold; board default is 450 (see rtl/downstream_top.v)
ROI_W = ROI_H = 16
N_ROI = 8
DW, DH = W // 2, H // 2
AMPS = [8000, 6000, 5000, 4000]


def scene(f):
    yy, xx = np.mgrid[0:H, 0:W]
    img = (30000 + ((3 * xx + 5 * yy) & 63)).astype(np.int64)
    targets = [
        (40 + 2 * f, 20, AMPS[0]),
        (80 + 2 * f, 30, AMPS[1]),
        (120 + 2 * f, 60, AMPS[2]),
        (170 - 2 * f, 40, AMPS[3]),
    ]
    for cx, cy, amp in targets:
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dx == 0 and dy == 0:
                    v = amp
                elif dx == 0 or dy == 0:
                    v = amp // 2
                else:
                    v = amp // 4
                img[cy + dy, cx + dx] += v
    # Static saturated block: exercises the 17-bit downsample sums.
    img[70:91, 150:171] = 60000
    return img.astype(np.uint16)


def write_hex(path, values, width):
    with path.open("w", encoding="ascii") as f:
        for v in values:
            f.write(f"{int(v) & ((1 << (4 * width)) - 1):0{width}x}\n")


def unpack_rec(rec):
    peak = rec & ((1 << 27) - 1)
    xmin = (rec >> 27) & 0x1FF
    xmax = (rec >> 36) & 0x1FF
    ymin = (rec >> 45) & 0xFF
    ymax = (rec >> 53) & 0xFF
    cx_q4 = (rec >> 79) & 0x1FFF
    cy_q4 = (rec >> 92) & 0xFFF
    return peak, xmin, xmax, ymin, ymax, cx_q4, cy_q4


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    frames = np.stack([scene(f) for f in range(F)])
    ds = np.stack([downsample2_rtl(f) for f in frames])
    bg = bg_iir_rtl(
        ds, warmup=WARMUP, alpha_num=ALPHA_NUM, alpha_shift=ALPHA_SHIFT,
        first_score_frame=FIRST_SCORE_FRAME,
    )
    # Only frames >= FIRST_SCORE_FRAME leave ds_bg_iir (out_valid is suppressed
    # during warm-up); export exactly the beats the RTL emits.
    bg_emit = bg[FIRST_SCORE_FRAME:]
    mf = np.stack([matched5_rtl(s) for s in bg_emit])

    write_hex(OUT / "stim.mem", frames.reshape(-1), 4)
    write_hex(OUT / "exp_down.mem", ds.reshape(-1), 4)
    write_hex(OUT / "exp_bg.mem", bg_emit.reshape(-1), 5)
    write_hex(OUT / "exp_mf.mem", mf.reshape(-1), 7)

    counts, recs, ovs = [], [], []
    for u in range(F - FIRST_SCORE_FRAME):
        count, packed, ov = ccl_rtl(mf[u], thresh=THRESH, n_roi=N_ROI)
        counts.append(count)
        recs.append(packed)
        ovs.append(ov)
    write_hex(OUT / "exp_ccl_count.mem", counts, 4)
    write_hex(OUT / "exp_ccl_ov.mem", ovs, 1)
    for i in range(N_ROI):
        write_hex(OUT / f"exp_ccl_c{i}.mem", (r[i] for r in recs), 26)

    # ROI outputs of downstream_top: integer part of the Q4 centroid minus the
    # 2-px matched delay (RTL uses cx_q4[12:4]).
    rx = [[0] * N_ROI for _ in range(len(recs))]
    ry = [[0] * N_ROI for _ in range(len(recs))]
    for u in range(len(recs)):
        for i in range(N_ROI):
            if recs[u][i]:
                peak, xmin, xmax, ymin, ymax, cx_q4, cy_q4 = unpack_rec(recs[u][i])
                rx[u][i] = (cx_q4 >> 4) - 2
                ry[u][i] = (cy_q4 >> 4) - 2
    for i in range(N_ROI):
        write_hex(OUT / f"exp_roi_x{i}.mem", (r[i] for r in rx), 3)
        write_hex(OUT / f"exp_roi_y{i}.mem", (r[i] for r in ry), 2)

    # ROI pack: candidates from score frame u capture the next raw frame.
    # Emitted packs start one frame after the first CCL result.
    words = []
    n_list, count_list, chk_list, crc_list = [], [], [], []
    for f in range(FIRST_SCORE_FRAME + 1, F):
        u = f - 1 - FIRST_SCORE_FRAME
        slots = []
        for i in range(N_ROI):
            rec = recs[u][i]
            if rec:
                peak, xmin, xmax, ymin, ymax, cx_q4, cy_q4 = unpack_rec(rec)
                slots.append(((cx_q4 >> 4) - 2, (cy_q4 >> 4) - 2, peak))
            else:
                slots.append((0, 0, 0))
        n, chk, crc, _meta, frame_words = roi_pack_rtl(
            slots, counts[u], ds[f], f, roi_w=ROI_W, roi_h=ROI_H, dw=DW, dh=DH,
            n_roi=N_ROI,
        )
        words.extend(frame_words)
        n_list.append(n)
        count_list.append(counts[u])
        chk_list.append(chk)
        crc_list.append(crc)

    write_hex(OUT / "exp_pack_words.mem", words, 4)
    write_hex(OUT / "exp_pack_n.mem", n_list, 1)
    write_hex(OUT / "exp_pack_count.mem", count_list, 4)
    write_hex(OUT / "exp_pack_crc.mem", crc_list, 8)
    for i in range(N_ROI):
        write_hex(OUT / f"exp_pack_chk{i}.mem", (c[i] for c in chk_list), 8)

    print(
        "wrote", OUT,
        "frames", F, "pixels/frame", W * H,
        "score frames", F - FIRST_SCORE_FRAME,
        "pack words", len(words),
        "packs", len(n_list),
        "roi", ROI_W, "x", ROI_H, "n_roi", N_ROI,
    )


if __name__ == "__main__":
    main()
