"""Run the stage-2 (downstream detection chain) RTL-vs-golden regression.

Usage: uv run python stage2_regress.py [--no-export] [case ...]
"""

import argparse
import os
import re
import shutil
import sys
from pathlib import Path

from stage1_regress import prepare_dir, run, tool, vivado_bin

ROOT = Path(__file__).resolve().parent
RTL = ROOT / "rtl"
TB = ROOT / "tb"
SIM = ROOT / "sim" / "regress2"

EXPORTS = ["golden.downstream_export"]
PREP = [("script", "tools/gen_ccl_rand.py")]

CASES = [
    # 16x16 ROI, top-8, FIRST_SCORE_FRAME=9 vectors: 12 raw frames for the
    # downsample (55,296), 3 score frames for bg/mf (13,824 each), 3 CCL
    # results, 2 ROI packs, 4,224 pack words -> 87,173 checks.
    ("ds_chain", "tb_ds_chain_rtl", [], r"DS DONE checks=(\d+) errors=0", 87173),
    ("ds_downstream", "tb_downstream", [], r"QPASS: 3 frames with an ROI near the target", 0),
    ("ds_ccl", "tb_ccl", [], r"QPASS: CCL 8-connectivity", 0),
    ("ds_ccl_rand", "tb_ccl_rand", [], r"QPASS: CCL random differential", 0),
    ("ds_roi_pack", "tb_roi_pack", [], r"QPASS: ROI pack headers", 0),
]


def main():
    os.chdir(ROOT)
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-export", action="store_true")
    ap.add_argument("cases", nargs="*")
    args = ap.parse_args()

    selected = [c for c in CASES if not args.cases or c[0] in args.cases]
    if not selected:
        print("no matching cases")
        return 2

    if not args.no_export:
        for mod in EXPORTS:
            print(f"export: {mod}")
            p = run([sys.executable, "-m", mod], ROOT)
            if p.returncode != 0:
                print(p.stdout[-2000:])
                print(p.stderr[-2000:])
                print(f"EXPORT_FAIL {mod}")
                return 1
        for kind, path in PREP:
            print(f"prep: {path}")
            p = run([sys.executable, path], ROOT)
            if p.returncode != 0:
                print(p.stdout[-2000:])
                print(p.stderr[-2000:])
                print(f"PREP_FAIL {path}")
                return 1

    bin_dir = vivado_bin()
    if bin_dir is None and not shutil.which("xvlog.bat"):
        print("XVLOG_NOT_FOUND (set VIVADO_BIN)")
        return 2

    sources = sorted(str(p) for p in RTL.glob("*.v"))
    results = []
    for name, tb, defines, pattern, min_checked in selected:
        print(f"run: {name}")
        work = SIM / name
        prepare_dir(work)
        xvlog = tool(bin_dir, "xvlog")
        xelab = tool(bin_dir, "xelab")
        xsim = tool(bin_dir, "xsim")
        compile_cmd = ["cmd", "/c", xvlog, *defines, *sources, str(TB / f"{tb}.v")]
        p = run(compile_cmd, work)
        (work / "xvlog.log").write_text(p.stdout + p.stderr, encoding="utf-8", errors="replace")
        if p.returncode != 0:
            results.append((name, False, "compile failed"))
            continue
        p = run(["cmd", "/c", xelab, tb, "-s", "tb"], work)
        (work / "xelab.log").write_text(p.stdout + p.stderr, encoding="utf-8", errors="replace")
        if p.returncode != 0:
            results.append((name, False, "elaborate failed"))
            continue
        p = run(["cmd", "/c", xsim, "tb", "-runall"], work)
        out = p.stdout + p.stderr
        (work / "xsim.log").write_text(out, encoding="utf-8", errors="replace")

        ok = False
        reason = "no pass marker"
        m = re.search(pattern, out)
        if m:
            if min_checked:
                checked = int(m.group(1))
                ok = checked >= min_checked
                reason = f"checked={checked}"
            else:
                ok = True
                reason = "pass marker"
        if re.search(r"TIMEOUT|_FAIL|MISMATCH|QFAIL", out):
            ok = False
            reason = "timeout/fail marker"
        results.append((name, ok, reason))

    print()
    width = max(len(n) for n, _, _ in results)
    failed = 0
    for name, ok, reason in results:
        print(f"{name.ljust(width)}  {'PASS' if ok else 'FAIL'}  {reason}")
        if not ok:
            failed += 1
    print()
    if failed:
        print(f"STAGE2_REGRESS_FAIL {failed}/{len(results)}")
        return 1
    print(f"STAGE2_REGRESS_PASS {len(results)}/{len(results)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
