import numpy as np

from .sim_export import DATA, OVERLAP, W, dead_bits, save_mem_bits, save_mem_u16

H = 256
OUT = DATA / "board" / "C05"


def main():
    d = DATA / "cases" / "C05"
    OUT.mkdir(parents=True, exist_ok=True)
    lane_l = np.frombuffer((d / "laneL.bin").read_bytes(), dtype="<u2").reshape(H, W)
    lane_r = np.frombuffer((d / "laneR.bin").read_bytes(), dtype="<u2").reshape(H, W)

    save_mem_u16(OUT / "laneL.mem", lane_l)
    save_mem_u16(OUT / "laneR.mem", lane_r)

    # 2x2 demo: the bottom pair starts at the vertical overlap row (193) and
    # then mirrors back up, so the overlap matches and the synthetic panorama
    # stays continuous instead of wrapping abruptly.
    vstart = 193
    def bottom_view(img):
        return np.concatenate([img[vstart:], img[H - 2:vstart - 132:-1]], axis=0)
    save_mem_u16(OUT / "laneLb.mem", bottom_view(lane_l))
    save_mem_u16(OUT / "laneRb.mem", bottom_view(lane_r))
    save_mem_bits(OUT / "deadL.mem", dead_bits(None, H))
    save_mem_bits(OUT / "deadR.mem", dead_bits(None, H))

    with open(OUT / "nucbL.mem", "w", encoding="ascii") as f:
        f.write("0000\n" * W)
    with open(OUT / "nucbR.mem", "w", encoding="ascii") as f:
        f.write("0000\n" * W)
    with open(OUT / "nucgL.mem", "w", encoding="ascii") as f:
        f.write("10000\n" * W)
    with open(OUT / "nucgR.mem", "w", encoding="ascii") as f:
        f.write("10000\n" * W)

    # S2-D: hard seam at the midpoint of the 64-pixel overlap (t=480):
    # c<32 keeps the left lane, c>=32 takes the right lane. The linear
    # feather table is kept alongside as a legacy configuration.
    hard = [0x10000 if c < OVERLAP // 2 else 0 for c in range(OVERLAP)]
    soft = [int(round((1.0 - c / (OVERLAP - 1)) * 65536)) for c in range(OVERLAP)]
    with open(OUT / "feather_w.mem", "w", encoding="ascii") as f:
        for v in hard:
            f.write(f"{v:05x}\n")
    with open(OUT / "feather_w_soft.mem", "w", encoding="ascii") as f:
        for v in soft:
            f.write(f"{v:05x}\n")

    print("written", OUT)


if __name__ == "__main__":
    main()
