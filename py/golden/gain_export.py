"""Export stimulus and expected data for awb_gain and sim_exposure."""

from pathlib import Path

import numpy as np

from .rtl_ref import awb_gain_rtl, sim_exposure_rtl

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "stage1" / "gain"

W = H = 128
N = W * H
GR = 4452
GB = 5270
AWB_ENABLE = [True, True, False, False]
EXP_GAINS = [4096, 4452, 65535, 0]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(20261206)
    img = rng.integers(0, 65536, size=(H, W), dtype=np.uint16)

    with open(OUT / "stim.mem", "w", encoding="ascii") as f:
        for v in img.reshape(-1):
            f.write(f"{int(v):04x}\n")

    awb_on = awb_gain_rtl(img, GR, GB, True)
    awb_off = awb_gain_rtl(img, GR, GB, False)
    with open(OUT / "exp_awb.mem", "w", encoding="ascii") as f:
        for en in AWB_ENABLE:
            frame = awb_on if en else awb_off
            for v in frame.reshape(-1):
                f.write(f"{int(v):04x}\n")

    with open(OUT / "exp_exposure.mem", "w", encoding="ascii") as f:
        for g in EXP_GAINS:
            frame = sim_exposure_rtl(img, g)
            for v in frame.reshape(-1):
                f.write(f"{int(v):04x}\n")

    print("wrote", OUT, "frames", 4, "pixels/frame", N)


if __name__ == "__main__":
    main()
