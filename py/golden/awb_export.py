"""Export expected AWB statistics and per-frame gains for the xsim check."""

import json
from pathlib import Path

import numpy as np

from a3bench.awb import sequence_metrics

from .awb_ref import awb_sequence, read_mem

ROOT = Path(__file__).resolve().parent.parent
BENCH = ROOT / "data" / "a3bench" / "rtl"
OUT = ROOT / "data" / "stage1" / "awb"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    img = np.array(read_mem(BENCH / "awb" / "bayer.mem"), dtype=np.uint16).reshape(128, 128)
    pow_lut = read_mem(BENCH / "math" / "pow6_lut.mem")
    log_lut = read_mem(BENCH / "math" / "log2_lut.mem")
    exp_lut = read_mem(BENCH / "math" / "exp2_lut.mem")
    rows_by_method = {}
    for method, name in ((2, "exp_gain.mem"), (1, "exp_gain_sog6.mem"), (0, "exp_gain_gw.mem")):
        rows = awb_sequence(img, pow_lut, log_lut, exp_lut, frames=24, method=method)
        rows_by_method[method] = rows
        with open(OUT / name, "w", encoding="ascii") as f:
            for r in rows:
                f.write(f"{r['gain_r']:04x} {r['gain_b']:04x}\n")

    rows = rows_by_method[2]

    metrics = {str(m): sequence_metrics(rows_by_method[m]) for m in rows_by_method}
    (OUT / "sequence_metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")

    s = rows[0]
    fields = [
        (s["sum_r"], 10), (s["sum_gr"], 10), (s["sum_gb"], 10), (s["sum_b"], 10),
        (s["cnt_r"], 6), (s["cnt_gr"], 6), (s["cnt_gb"], 6), (s["cnt_b"], 6),
        (s["clip_r"], 6), (s["clip_gr"], 6), (s["clip_gb"], 6), (s["clip_b"], 6),
        (s["sog_sum_r"], 16), (s["sog_sum_gr"], 16), (s["sog_sum_gb"], 16), (s["sog_sum_b"], 16),
        (s["sog_cnt_r"], 6), (s["sog_cnt_gr"], 6), (s["sog_cnt_gb"], 6), (s["sog_cnt_b"], 6),
        (s["wp_r"], 4), (s["wp_gr"], 4), (s["wp_gb"], 4), (s["wp_b"], 4),
    ]
    with open(OUT / "exp_stats.mem", "w", encoding="ascii") as f:
        f.write(" ".join(f"{int(v):0{w}x}" for v, w in fields) + "\n")

    manifest = {
        "frames": len(rows),
        "stats": {k: int(v) for k, v in s.items() if k not in ("frame",)},
        "gains": [{"frame": r["frame"], "gain_r": r["gain_r"], "gain_b": r["gain_b"]} for r in rows],
        "sequence_metrics": metrics,
    }
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print("wrote", OUT)
    print("p50/wp gains frame0", f"{rows[0]['gain_r']:04x}", f"{rows[0]['gain_b']:04x}")


if __name__ == "__main__":
    main()
