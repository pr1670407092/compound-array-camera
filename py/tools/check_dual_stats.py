"""Check the dual-lane TAP1 stats printed by tb_cal_dual_stats.

Compares the RTL AE/AWB means against the ideal "lane L + photometrically
corrected lane R" full-canvas means, and against lane-L-only.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import numpy as np

from a3bench import ae, color
from golden.rtl_ref import photometric_rtl
from tools.s1f_single_lane import CAL, H, W, _load_hex, _nuc

LOG = Path(__file__).resolve().parents[1] / "sim" / "regress" / "cal_dual_stats" / "xsim.log"
TOL = 0.005

LINE = re.compile(
    r"DUAL_STATS ae_sum=(\d+) ae_count=(\d+) "
    r"sum_r=(\d+) cnt_r=(\d+) sum_gr=(\d+) cnt_gr=(\d+) "
    r"sum_gb=(\d+) cnt_gb=(\d+) sum_b=(\d+) cnt_b=(\d+)"
)


def _means(m):
    st = ae.meter_stats(m)
    r, gr, gb, b = color.bayer_planes(m)
    return {
        "ae": st["mean"] * 65535.0,
        "r": float(r.mean()),
        "gr": float(gr.mean()),
        "gb": float(gb.mean()),
        "b": float(b.mean()),
    }


def main() -> int:
    if not LOG.exists():
        print(f"DUAL_STATS_CHECK FAIL missing {LOG}")
        return 2
    m = LINE.search(LOG.read_text(encoding="utf-8", errors="replace"))
    if not m:
        print("DUAL_STATS_CHECK FAIL no DUAL_STATS line")
        return 2
    vals = [int(x) for x in m.groups()]
    rtl = {
        "ae": vals[0] / vals[1],
        "r": vals[2] / vals[3],
        "gr": vals[4] / vals[5],
        "gb": vals[6] / vals[7],
        "b": vals[8] / vals[9],
    }

    raw_l = _load_hex(CAL / "laneL.mem").reshape(H, W)
    raw_r = _load_hex(CAL / "laneR.mem").reshape(H, W)
    l = _nuc(raw_l, _load_hex(CAL / "nucbL.mem", True, 4), _load_hex(CAL / "nucgL.mem"))
    r = _nuc(raw_r, _load_hex(CAL / "nucbR.mem", True, 4), _load_hex(CAL / "nucgR.mem"))
    r_corr = photometric_rtl(r, 4452, -130)
    dual = np.concatenate([l, r_corr], axis=1)

    ideal = _means(dual)
    lonly = _means(l)

    ok = True
    print("key   RTL        dual-ideal  L-only     RTL-dual%  RTL-L%")
    for k in ("ae", "r", "gr", "gb", "b"):
        err = rtl[k] / ideal[k] - 1.0
        closer = abs(rtl[k] - ideal[k]) < abs(rtl[k] - lonly[k])
        good = abs(err) <= TOL and closer
        ok = ok and good
        print(
            "%-4s %10.3f %11.3f %10.3f  %+8.3f%% %+8.3f%%  %s"
            % (k, rtl[k], ideal[k], lonly[k], 100 * err,
               100 * (rtl[k] / lonly[k] - 1.0), "OK" if good else "BAD")
        )
    print("DUAL_STATS_CHECK", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
