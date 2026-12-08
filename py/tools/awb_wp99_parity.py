"""S1-B parity: RTL-bin Bayer WP-P99 vs research interpolated WP-P99.

Both columns use the same valid-pixel mask (x>0.002 / x<0.98).  The RTL column
quantizes to 16-bit DN and bins with in_data[15:8]; the research column uses
np.percentile on the valid phase pixels.  Gate: mean |angle-error difference|
<= 0.5 deg on each of Gehler-Shi, Cube+ and NUS-8.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

PROJECT = Path(__file__).resolve().parents[1]
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))

from a3bench import awb, color, datasets  # noqa: E402
from a3bench.metrics import angular_error_deg, summary_stats  # noqa: E402

OUT = PROJECT / "data" / "a3bench" / "awb_wp99"
GATE_DEG = 0.5


def _rows(items, name):
    rows = []
    for item in items:
        rgb, gt, valid = item["rgb"], item["gt"], item["valid"]
        mosaic, _ = color.mosaic_rggb(rgb)
        e_rtl = awb.bayer_wp99_rtl(mosaic, valid)
        e_pct = awb.bayer_wp99_percentile(mosaic, valid)
        e_rgb = awb.METHODS["WP-P99"](rgb, valid)
        err_rtl = float(angular_error_deg(e_rtl, gt))
        err_pct = float(angular_error_deg(e_pct, gt))
        err_rgb = float(angular_error_deg(e_rgb, gt))
        rows.append({
            "dataset": name,
            "image": item["name"],
            "camera": item.get("camera", ""),
            "err_rtl": err_rtl,
            "err_pct": err_pct,
            "err_rgb": err_rgb,
            "d_bayer": abs(err_rtl - err_pct),
            "d_rgb": abs(err_rtl - err_rgb),
            "ang_rtl_pct": float(angular_error_deg(e_rtl, e_pct)),
        })
    return rows


def _summary(rows):
    d = [r["d_bayer"] for r in rows]
    d_rgb = [r["d_rgb"] for r in rows]
    ab = [r["ang_rtl_pct"] for r in rows]
    return {
        "n": len(rows),
        "err_rtl": summary_stats([r["err_rtl"] for r in rows]),
        "err_pct": summary_stats([r["err_pct"] for r in rows]),
        "err_rgb": summary_stats([r["err_rgb"] for r in rows]),
        "d_bayer": summary_stats(d),
        "d_rgb": summary_stats(d_rgb),
        "ang_rtl_pct": summary_stats(ab),
        "gate_deg": GATE_DEG,
        "gate_pass": bool(np.mean(d) <= GATE_DEG) if d else False,
    }


def main():
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--skip-nus", action="store_true")
    args = ap.parse_args()

    sets = [
        ("Gehler-Shi", datasets.load_gehler(limit=args.limit, downsample=4)),
        ("Cube+", datasets.load_cube_plus(limit=args.limit, downsample=4)),
    ]
    if not args.skip_nus:
        sets.append(("NUS-8", datasets.load_nus8(downsample=4)))

    OUT.mkdir(parents=True, exist_ok=True)
    all_rows = []
    summary = {}
    for name, items in sets:
        rows = _rows(items, name)
        all_rows.extend(rows)
        summary[name] = _summary(rows)
        print(f"{name}: n={len(rows)} "
              f"err_rtl={summary[name]['err_rtl']['mean']:.3f} "
              f"err_pct={summary[name]['err_pct']['mean']:.3f} "
              f"d_bayer mean={summary[name]['d_bayer']['mean']:.3f} "
              f"p95={summary[name]['d_bayer']['p95']:.3f} "
              f"gate={'PASS' if summary[name]['gate_pass'] else 'FAIL'}")

    import csv

    with open(OUT / "rows.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(all_rows[0]))
        w.writeheader()
        w.writerows(all_rows)
    passed = all(s["gate_pass"] for s in summary.values())
    summary["gate_pass"] = passed
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("WP99_PARITY_PASS" if passed else "WP99_PARITY_FAIL")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
