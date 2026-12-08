import json
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
OUT = DATA / "sim"
W = 512
WOUT = 960
H_SIM = 64
OVERLAP = 64


def save_mem_u16(path, arr):
    with open(path, "w", encoding="ascii") as f:
        for v in arr.reshape(-1):
            f.write(f"{int(v):04x}\n")


def save_mem_rows(path, rows, width_bits):
    digits = (width_bits + 3) // 4
    with open(path, "w", encoding="ascii") as f:
        for v in rows:
            f.write(f"{int(v):0{digits}x}\n")


def dead_bits(table, h):
    m = np.zeros((h, W), dtype=np.uint8)
    if table is not None:
        for x, y in table:
            if 0 <= y < h and 0 <= x < W:
                m[y, x] = 1
    return [int(m[y, x]) for y in range(h) for x in range(W)]


def save_mem_bits(path, bits):
    with open(path, "w", encoding="ascii") as f:
        for b in bits:
            f.write(f"{b}\n")


def nuc_files(d, outd):
    b_l = np.zeros(W)
    g_l = np.ones(W)
    b_r = np.zeros(W)
    g_r = np.ones(W)
    if (d / "laneL_bias.npy").exists():
        b_l = np.load(d / "laneL_bias.npy")
    if (d / "laneL_gain.npy").exists():
        g_l = np.load(d / "laneL_gain.npy")
    if (d / "laneR_bias.npy").exists():
        b_r = np.load(d / "laneR_bias.npy")
    if (d / "laneR_gain.npy").exists():
        g_r = np.load(d / "laneR_gain.npy")

    with open(outd / "nucbL.mem", "w", encoding="ascii") as f:
        for v in np.rint(b_l).astype(np.int16).view(np.uint16):
            f.write(f"{int(v):04x}\n")
    with open(outd / "nucbR.mem", "w", encoding="ascii") as f:
        for v in np.rint(b_r).astype(np.int16).view(np.uint16):
            f.write(f"{int(v):04x}\n")
    with open(outd / "nucgL.mem", "w", encoding="ascii") as f:
        for v in np.rint((1.0 / g_l) * 65536).astype(np.uint32):
            f.write(f"{int(v):05x}\n")
    with open(outd / "nucgR.mem", "w", encoding="ascii") as f:
        for v in np.rint((1.0 / g_r) * 65536).astype(np.uint32):
            f.write(f"{int(v):05x}\n")


def export_case(name, h_r_extra=0):
    d = DATA / "cases" / name
    cfg = json.loads((d / "manifest.json").read_text(encoding="utf-8"))["config"]
    h = cfg["height"]
    lane_l = np.frombuffer((d / "laneL.bin").read_bytes(), dtype="<u2").reshape(h, W)
    lane_r = np.frombuffer((d / "laneR.bin").read_bytes(), dtype="<u2").reshape(h, W)
    out = np.frombuffer((d / "out.bin").read_bytes(), dtype="<u2").reshape(h, WOUT)

    outd = OUT / name
    outd.mkdir(parents=True, exist_ok=True)

    save_mem_u16(outd / "laneL.mem", lane_l[:H_SIM])
    save_mem_u16(outd / "laneR.mem", lane_r[: H_SIM + h_r_extra])
    save_mem_u16(outd / "ref.mem", out[:H_SIM])

    dl = np.load(d / "laneL_dead.npy") if (d / "laneL_dead.npy").exists() else None
    dr = np.load(d / "laneR_dead.npy") if (d / "laneR_dead.npy").exists() else None
    save_mem_bits(outd / "deadL.mem", dead_bits(dl, H_SIM))
    save_mem_bits(outd / "deadR.mem", dead_bits(dr, H_SIM))

    nuc_files(d, outd)

    wq = [int(round((1.0 - c / (OVERLAP - 1)) * 65536)) for c in range(OVERLAP)]
    with open(outd / "feather_w.mem", "w", encoding="ascii") as f:
        for v in wq:
            f.write(f"{v:05x}\n")

    print(name, "->", outd)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    export_case("C02")
    export_case("C03")
    export_case("C05", h_r_extra=2)
    print("done")


if __name__ == "__main__":
    main()
