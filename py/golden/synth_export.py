import numpy as np

from .sim_export import DATA, OVERLAP, W, dead_bits, nuc_files, save_mem_bits, save_mem_u16

H = 256


def main():
    d = DATA / "cases" / "C03"
    outd = DATA / "synth" / "C03"
    outd.mkdir(parents=True, exist_ok=True)

    lane_l = np.frombuffer((d / "laneL.bin").read_bytes(), dtype="<u2").reshape(H, W)
    lane_r = np.frombuffer((d / "laneR.bin").read_bytes(), dtype="<u2").reshape(H, W)

    save_mem_u16(outd / "laneL.mem", lane_l)
    save_mem_u16(outd / "laneR.mem", lane_r)
    save_mem_bits(outd / "deadL.mem", dead_bits(None, H))
    save_mem_bits(outd / "deadR.mem", dead_bits(None, H))
    nuc_files(d, outd)

    wq = [int(round((1.0 - c / (OVERLAP - 1)) * 65536)) for c in range(OVERLAP)]
    with open(outd / "feather_w.mem", "w", encoding="ascii") as f:
        for v in wq:
            f.write(f"{v:05x}\n")

    print("written", outd)


if __name__ == "__main__":
    main()
