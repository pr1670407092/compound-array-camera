"""Export bit-exact AF focus values, normalization and search results for xsim."""

from pathlib import Path

import numpy as np

from .af_ref import af_fv_rtl, af_norm_rtl, af_search_rtl
from .awb_ref import read_mem

ROOT = Path(__file__).resolve().parent.parent
BENCH = ROOT / "data" / "a3bench" / "rtl"
OUT = ROOT / "data" / "stage1" / "af"

W = H = 128
ROI = (1, 1, 126, 126)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    log_lut = read_mem(BENCH / "math" / "log2_lut.mem")

    sums = []
    fvs = []
    for k in range(9):
        img = np.array(read_mem(BENCH / "af" / f"level{k}.mem"), dtype=np.uint16).reshape(H, W)
        s = af_fv_rtl(img, metric=0, roi=ROI)
        fv = af_norm_rtl(s["sum_fv"], s["sum_y"], s["count"], log_lut)
        sums.append((s, fv))
        fvs.append(fv)

    with open(OUT / "exp_af_levels.mem", "w", encoding="ascii") as f:
        for s, fv in sums:
            f.write(f"{s['sum_fv']:014x} {s['sum_y']:010x} {s['sum_lap'] & ((1 << 40) - 1):010x} "
                    f"{s['count']:06x} {fv & 0xFFFFF:05x}\n")

    for mode in (0, 1):
        best, steps, fail = af_search_rtl(fvs, mode)
        with open(OUT / f"exp_af_mode{mode}.mem", "w", encoding="ascii") as f:
            f.write(f"{best} {steps} {fail}\n")
        print(f"mode{mode}: best={best} steps={steps} fail={fail}")

    for k, (s, fv) in enumerate(sums):
        print(k, s["sum_fv"], s["sum_y"], s["sum_lap"], s["count"], "fv", fv)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
