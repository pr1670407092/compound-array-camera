"""S1-D: export a colour Bayer focus stack and its AF sums for xsim.

128x128 hue scene at 4000 K, 9 levels (sharp at level 4).  The mosaic is what
the RTL AF tap sees after the 2x2 luma prefilter: 128x128 -> 64x64, and
af_fv's win3x3 gives 63x63.  The expected sums come from
golden.af_ref.af_fv_bayer_rtl (bit-exact 2x2 prefilter + af_fv) on the same
63x63 window, so tb_af_color is a bit-exact check of the prefiltered Bayer
path and reports the RTL FV peak position.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

PROJECT = Path(__file__).resolve().parents[1]
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))

from a3bench import af  # noqa: E402
from golden.af_ref import af_fv_bayer_rtl, af_luma2x2_rtl  # noqa: E402

W = H = 128
# win3x3 output of the 64x64 prefiltered frame is 63x63.
PRE_ROI = (0, 0, 63, 63)
OUT = PROJECT / "data" / "stage1" / "af_color"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    bayer, luma = af.color_focus_stack("hue", 4000.0, size=(H, W))
    rows = []
    for k, m in enumerate(bayer):
        with open(OUT / f"level{k}.mem", "w", encoding="ascii") as f:
            for v in m.reshape(-1):
                f.write(f"{int(v):04x}\n")
        s = af_fv_bayer_rtl(m, metric=0, roi=PRE_ROI)
        pre_b = af_luma2x2_rtl(m)
        pre_l = af_luma2x2_rtl(luma[k])
        fb = af.fv_window(pre_b, roi=PRE_ROI)
        fl = af.fv_window(pre_l, roi=PRE_ROI)
        rows.append({"level": k, **s, "fv_bayer": fb, "fv_luma": fl})

    with open(OUT / "exp_af_color.mem", "w", encoding="ascii") as f:
        for r in rows:
            f.write(f"{r['sum_fv']:014x} {r['sum_y']:010x} "
                    f"{r['sum_lap'] & ((1 << 40) - 1):010x} {r['count']:06x}\n")

    pb = int(np.argmax([r["fv_bayer"] for r in rows]))
    pl = int(np.argmax([r["fv_luma"] for r in rows]))
    ratio = float(max(r["fv_bayer"] for r in rows) / max(max(r["fv_luma"] for r in rows), 1e-12))
    summary = {"scene": "hue", "temp_K": 4000.0, "peak_bayer": pb, "peak_luma": pl,
               "peak_ratio": ratio, "prefilter": "2x2", "roi": list(PRE_ROI),
               "rows": rows}
    (OUT / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print(f"peak bayer={pb} luma={pl} ratio={ratio:.4f} -> {OUT}")


if __name__ == "__main__":
    main()
