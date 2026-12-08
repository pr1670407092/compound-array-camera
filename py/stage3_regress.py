"""Run the stage-3 (hires resampling chain) RTL-vs-golden regression.

Usage: uv run python stage3_regress.py [--no-export] [case ...]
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
HIRES = ROOT.parent / "fpga" / "hires_synth"
SIM = ROOT / "sim" / "regress3"

EXPORTS = ["golden.hires_export", "golden.hires_export_r2", "tools.export_registration"]

CASES = [
    ("bicubic_rtl", "tb_bicubic_rtl", [], r"BIC DONE checked=(\d+) errors=0", 45056),
    ("mesh_rtl", "tb_mesh_rtl", [], r"MESH DONE checked=(\d+) errors=0", 131072),
    ("mesh_identity", "tb_mesh_identity", [], r"MESH_ID DONE checked=(\d+) errors=0", 131072),
    ("mesh_bicubic_rtl", "tb_mesh_bicubic_rtl", [], r"MB DONE checked=(\d+) errors=0", 131072),
    ("mesh_bicubic_id", "tb_mesh_bicubic_identity", [], r"MB_ID DONE checked=(\d+) errors=0", 131072),
    ("stitch_pp_rtl", "tb_stitch_pp_rtl", [], r"STITCH DONE checked=(\d+) errors=0", 7680),
    ("stitch_er_rtl", "tb_stitch_er_rtl", [], r"STITCH_ER DONE checked=(\d+) errors=0", 7680),
    ("hires_rtl", "tb_hires_rtl", [], r"HIRES DONE checked=(\d+) errors=0", 245760),
    ("hires_totalmap_rtl", "tb_hires_totalmap_rtl", [], r"HIRES_TM DONE checked=(\d+) errors=0", 245760),
    ("quad_totalmap_rtl", "tb_quad_totalmap_rtl", [], r"QUAD_TM DONE checked=(\d+) errors=0", 860160),
    ("vstitch_hard", "tb_vstitch_hard", [], r"VSTITCH_PASS rows=32 checked=(\d+) errors=0", 512),
    # S2-REG-REPLAY: exported snapped/fractional params + total-map node path.
    ("hires_reg_int_rtl", "tb_hires_reg_rtl", [], r"HIRES_REG DONE checked=(\d+) errors=0", 245760),
    ("hires_reg_frac_rtl", "tb_hires_reg_rtl", ["-d", "REG_FRAC"], r"HIRES_REGF DONE checked=(\d+) errors=0", 245760),
    ("hires_totalmap_reg_rtl", "tb_hires_totalmap_reg_rtl", [], r"HIRES_TM_REG DONE checked=(\d+) errors=0", 245760),
    # S2-RES-SCALE: second-resolution lane-level proofs (simulation-only).
    ("mesh_r2", "tb_mesh_r2", [], r"MESH_R2 DONE checked=(\d+) errors=0", 524288),
    ("mesh_bicubic_r2", "tb_mesh_bicubic_r2", [], r"MB_R2 DONE checked=(\d+) errors=0", 524288),
    ("mesh_identity_r2", "tb_mesh_identity_r2", [], r"MESH_ID_R2 DONE checked=(\d+) errors=0", 524288),
    ("stitch_r2", "tb_stitch_r2", [], r"STITCH_R2 DONE checked=(\d+) errors=0", 63488),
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

    bin_dir = vivado_bin()
    if bin_dir is None and not shutil.which("xvlog.bat"):
        print("XVLOG_NOT_FOUND (set VIVADO_BIN)")
        return 2

    sources = sorted(str(p) for p in RTL.glob("*.v"))
    sources.append(str(HIRES / "hires_top.v"))
    sources.append(str(HIRES / "hires_totalmap_top.v"))
    sources.append(str(HIRES / "quad_totalmap_top.v"))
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
        if re.search(r"TIMEOUT|_FAIL|MISMATCH", out):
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
        print(f"STAGE3_REGRESS_FAIL {failed}/{len(results)}")
        return 1
    print(f"STAGE3_REGRESS_PASS {len(results)}/{len(results)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
