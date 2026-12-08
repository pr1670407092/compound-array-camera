"""Run the full stage-1 RTL-vs-golden regression.

Usage: uv run python stage1_regress.py [--no-export] [case ...]
"""

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RTL = ROOT / "rtl"
TB = ROOT / "tb"
SIM = ROOT / "sim" / "regress"

EXPORTS = [
    "golden.sim_export",
    "golden.stage1_export",
    "golden.stage1_chain_export",
    "golden.awb_export",
    "golden.ae_export",
    "golden.af_export",
    "golden.gain_export",
    "tools.af_color_export",
]

# name, testbench, defines, pass pattern, required group 1 minimum (checked pixels)
CASES = [
    ("c02", "tb_c02", [], r"C02 DONE checked=(\d+) errors=0", 1),
    ("c03", "tb_c03", [], r"C03 DONE checked=(\d+) errors=0", 1),
    ("c05", "tb_c05", [], r"C05 DONE checked=(\d+) errors=0", 1),
    ("vig_rtl", "tb_vig_rtl", [], r"VIG DONE checked=(\d+) errors=0", 131072),
    ("photo_rtl", "tb_photo_rtl", [], r"PHOTO DONE checked=(\d+) errors=0", 131072),
    ("c04", "tb_c04_rtl", [], r"C04 DONE checked=(\d+) errors=0", 244800),
    ("c06", "tb_c06_rtl", [], r"C06 DONE checked=(\d+) errors=0", 244800),
    ("cal", "tb_cal_rtl", [], r"CAL DONE checked=(\d+) errors=0", 244000),
    ("cal_unified", "tb_cal_unified", [], r"CAL_U DONE checked=(\d+) errors=0", 244000),
    ("cal_dual_stats", "tb_cal_dual_stats", [], r"DUAL_STATS ae_sum=\d+ ae_count=[1-9]\d*", 0),
    ("unified_smoke", "tb_unified", [], r"FRAME 3 pixels=(\d+)", 700000),
    ("quad_smoke", "tb_quad", [], r"QPASS 2 frames 960x448", 0),
    ("awb", "tb_awb_rtl", [], r"AWB_PASS method=2 frames=24", 0),
    ("awb_sog6", "tb_awb_rtl", ["-d", "AWB_METHOD1"], r"AWB_PASS method=1 frames=24", 0),
    ("awb_gw", "tb_awb_rtl", ["-d", "AWB_METHOD0"], r"AWB_PASS method=0 frames=24", 0),
    ("awb_edge", "tb_awb_edge", [], r"AWB_EDGE_PASS frames=6", 0),
    ("gain_rtl", "tb_gain_rtl", [], r"GAIN DONE checked=(\d+) errors=0", 65536),
    ("ae_hist", "tb_ae_hist", [], r"AEH_PASS", 0),
    ("ae_simple", "tb_ae", [], r"AE_PASS frames=20", 0),
    ("ae_m1_wrap", "tb_ae_m1", [], r"AE_M1_PASS frames=20", 0),
    ("ae_v2_mode1", "tb_ae_v2", [], r"AEV_PASS mode=1 frames=60", 0),
    ("ae_v2_mode2", "tb_ae_v2", ["-d", "AE_MODE2"], r"AEV_PASS mode=2 frames=60", 0),
    ("af_mode1", "tb_af", [], r"AF_PASS mode=1", 0),
    ("af_mode0", "tb_af", ["-d", "AF_MODE0"], r"AF_PASS mode=0", 0),
    ("af_pre", "tb_af_pre", [], r"AF_PRE_PASS", 0),
    ("af_frame", "tb_af_frame", [], r"AF_FRAME_PASS frames=10", 0),
    ("af_color", "tb_af_color", [], r"AF_COLOR_PASS levels=9 peak=4", 0),
]


def vivado_bin():
    env = os.environ.get("VIVADO_BIN")
    candidates = [Path(env)] if env else []
    candidates.append(Path("G:/app/vivado2025.2/2025.2/Vivado/bin"))
    for c in candidates:
        if (c / "xvlog.bat").exists() or (c / "xvlog").exists():
            return c
    return None


def tool(bin_dir, name):
    if bin_dir is None:
        return name
    for suffix in (".bat", ""):
        p = bin_dir / (name + suffix)
        if p.exists():
            return str(p)
    return name


def run(cmd, cwd):
    return subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, errors="replace")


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
    if bin_dir is None and not shutil_which("xvlog.bat"):
        print("XVLOG_NOT_FOUND (set VIVADO_BIN)")
        return 2

    sources = sorted(str(p) for p in RTL.glob("*.v"))
    sources.append(str(ROOT.parent / "fpga" / "unified" / "unified_top.v"))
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
        print(f"STAGE1_REGRESS_FAIL {failed}/{len(results)}")
        return 1
    print(f"STAGE1_REGRESS_PASS {len(results)}/{len(results)}")
    return 0


def shutil_which(name):
    from shutil import which
    return which(name)


def prepare_dir(path):
    path.mkdir(parents=True, exist_ok=True)
    for child in path.iterdir():
        try:
            if child.is_dir():
                import shutil
                shutil.rmtree(child)
            else:
                child.unlink()
        except OSError:
            pass


if __name__ == "__main__":
    sys.exit(main())
