"""Export bit-exact expected AE statistics and gain sequences for xsim."""

from pathlib import Path

import numpy as np

from .ae_ref import ae_ctrl_simple, ae_ctrl_v2_sequence, ae_hist_rtl
from .awb_ref import read_mem

ROOT = Path(__file__).resolve().parent.parent
BENCH = ROOT / "data" / "a3bench" / "rtl"
OUT = ROOT / "data" / "stage1" / "ae"


def _frames():
    rows = []
    with open(BENCH / "ae" / "frames.mem", "r", encoding="ascii") as f:
        for line in f:
            p = line.split()
            if len(p) == 5:
                rows.append(tuple(int(x, 16) for x in p))
    return rows


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    img = np.array(read_mem(BENCH / "ae" / "img.mem"), dtype=np.uint16).reshape(128, 128)
    h = ae_hist_rtl(img)
    with open(OUT / "exp_hist.mem", "w", encoding="ascii") as f:
        f.write(f"{h['sum']:010x} {h['count']:06x} {h['clip']:06x} "
                f"{h['under']:06x} {h['p50']:04x} {h['p99']:04x}\n")

    gain = 0x1000
    simple = []
    for k in range(20):
        level = 0xA000 if k < 10 else 0x2000
        gain = ae_ctrl_simple(level * 4096, 4096, gain)
        simple.append(gain)
    with open(OUT / "exp_simple.mem", "w", encoding="ascii") as f:
        for g in simple:
            f.write(f"{g:04x}\n")

    frames = _frames()
    log_lut = read_mem(BENCH / "math" / "log2_lut.mem")
    exp_lut = read_mem(BENCH / "math" / "exp2_lut.mem")
    for mode, name in ((1, "exp_v2_mode1.mem"), (2, "exp_v2_mode2.mem")):
        seq = ae_ctrl_v2_sequence(frames, mode, log_lut, exp_lut)
        with open(OUT / name, "w", encoding="ascii") as f:
            for g in seq:
                f.write(f"{g:04x}\n")
    print("wrote", OUT, "hist", h)


if __name__ == "__main__":
    main()
