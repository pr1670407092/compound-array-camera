"""S1-F: quantify single-lane TAP1 3A statistics.

The deployed chain samples AE/AWB on lane L at TAP1 (after BPC + column NUC,
before AWB gain / vignette / photometric / stitch) and applies the gains to
both lanes.  This tool measures the cost of that choice against (a) the raw
two-lane TAP1 tap and (b) the photometrically corrected composite, on the CAL
case and on synthetic 4-lane scenes with per-lane response spreads.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from a3bench import ae, af, awb
from golden.rtl_ref import photometric_rtl

ROOT = Path(__file__).resolve().parents[1]
CAL = ROOT / "data" / "stage1" / "chain" / "CAL"
OUT_JSON = ROOT / "data" / "stage1" / "s1f_single_lane.json"
OUT_MD = ROOT.parent / "design" / "s1f_single_lane_results.md"

W, H = 512, 256
PHOTO_GAIN_Q12 = 4452
PHOTO_OFFSET = -130
TARGET_DN = 0x7333
AWB_METHODS = ("WP-P99-rtl", "GW", "SoG6")


def _load_hex(path: Path, signed: bool = False, digits: int | None = None):
    vals = []
    for line in Path(path).read_text().splitlines():
        s = line.strip()
        if not s:
            continue
        v = int(s, 16)
        if signed and digits is not None and v >= (1 << (4 * digits - 1)):
            v -= 1 << (4 * digits)
        vals.append(v)
    return np.array(vals, dtype=np.int64)


def _nuc(img: np.ndarray, bias: np.ndarray, gain_q16: np.ndarray):
    prod = (img.astype(np.int64) - bias[None, :]) * gain_q16[None, :]
    return np.clip((prod + (1 << 15)) >> 16, 0, 65535).astype(np.uint16)


def _angle(a, b) -> float:
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    a = a / np.linalg.norm(a)
    b = b / np.linalg.norm(b)
    return float(np.degrees(np.arccos(np.clip(np.dot(a, b), -1.0, 1.0))))


def _ae(m: np.ndarray) -> dict:
    st = ae.meter_stats(m)
    return {
        "mean": st["mean"],
        "ideal_gain": TARGET_DN * st["count"] / max(st["sum"], 1.0),
        "clip": st["clip"],
    }


def _awb(m: np.ndarray, method: str):
    return awb.estimate_bayer(method, m.astype(np.float64) / 65535.0)


def _fv(m: np.ndarray, normalize: bool = True) -> float:
    luma = (
        m[0::2, 0::2].astype(np.float64)
        + m[0::2, 1::2]
        + m[1::2, 0::2]
        + m[1::2, 1::2]
    ) / 4.0
    return af.fv_window(
        luma.astype(np.uint16), roi=(64, 0, 126, 126), normalize=normalize
    )


def cal_case() -> dict:
    raw_l = _load_hex(CAL / "laneL.mem").reshape(H, W)
    raw_r = _load_hex(CAL / "laneR.mem").reshape(H, W)
    b_l = _load_hex(CAL / "nucbL.mem", signed=True, digits=4)
    b_r = _load_hex(CAL / "nucbR.mem", signed=True, digits=4)
    g_l = _load_hex(CAL / "nucgL.mem")
    g_r = _load_hex(CAL / "nucgR.mem")

    lane_l = _nuc(raw_l, b_l, g_l)
    lane_r = _nuc(raw_r, b_r, g_r)
    lane_r_corr = photometric_rtl(lane_r, PHOTO_GAIN_Q12, PHOTO_OFFSET)

    uncorrected = np.concatenate([lane_l, lane_r], axis=1)
    corrected = np.concatenate([lane_l, lane_r_corr], axis=1)
    ae_l = _ae(lane_l)
    ae_unc = _ae(uncorrected)
    ae_corr = _ae(corrected)
    awb_l = {m: _awb(lane_l, m) for m in AWB_METHODS}
    awb_unc = {m: _awb(uncorrected, m) for m in AWB_METHODS}
    awb_corr = {m: _awb(corrected, m) for m in AWB_METHODS}
    return {
        "tap1_mean_l": float(lane_l.mean()),
        "tap1_mean_r": float(lane_r.mean()),
        "tap1_mean_r_corrected": float(lane_r_corr.mean()),
        "ae_mean_l": ae_l["mean"],
        "ae_mean_uncorrected": ae_unc["mean"],
        "ae_mean_corrected": ae_corr["mean"],
        "ae_gain_delta_uncorrected_pct": 100.0 * (ae_unc["ideal_gain"] / ae_l["ideal_gain"] - 1.0),
        "ae_gain_delta_corrected_pct": 100.0 * (ae_corr["ideal_gain"] / ae_l["ideal_gain"] - 1.0),
        "awb_angle_uncorrected_deg": {m: _angle(awb_l[m], awb_unc[m]) for m in AWB_METHODS},
        "awb_angle_corrected_deg": {m: _angle(awb_l[m], awb_corr[m]) for m in AWB_METHODS},
        "af_fv_l": _fv(lane_l, normalize=False),
        "af_fv_r": _fv(lane_r, normalize=False),
        "af_fv_r_corrected": _fv(lane_r_corr, normalize=False),
    }


def _crop_lanes():
    bayer, _ = af.color_focus_stack(
        kind="macbeth", temp=4000.0, levels=1, focus=0, size=(512, 2048)
    )
    m = bayer[0].astype(np.int64)
    m = np.rint(m * 0.5).astype(np.int64)
    return [m[:, i * 512:(i + 1) * 512] for i in range(4)]


def _phase(shape):
    yy, xx = np.mgrid[0:shape[0], 0:shape[1]]
    return ((yy & 1) << 1) | (xx & 1)


def _apply(m, gain, cast, phase):
    out = m.astype(np.float64) * gain
    out = np.where(phase == 0, out * (1.0 + cast), out)
    out = np.where(phase == 3, out * (1.0 - cast), out)
    return np.clip(np.rint(out), 0, 65535).astype(np.uint16)


def _unapply(m, gain, cast, phase):
    out = m.astype(np.float64) / gain
    out = np.where(phase == 0, out / (1.0 + cast), out)
    out = np.where(phase == 3, out / (1.0 - cast), out)
    return np.clip(np.rint(out), 0, 65535).astype(np.uint16)


def synthetic_case(base, spread: float, color_spread: float, same_scene: bool) -> dict:
    scenes = [base[0]] * 4 if same_scene else base
    gains = [1.0, 1.0 + spread, 1.0 - spread, 1.0 + 0.5 * spread]
    casts = [0.0, color_spread, -color_spread, 0.5 * color_spread]
    raw, corr = [], []
    for m, gain, cast in zip(scenes, gains, casts):
        phase = _phase(m.shape)
        raw.append(_apply(m, gain, cast, phase))
        corr.append(_unapply(raw[-1], gain, cast, phase))
    lane_l = raw[0]
    uncorrected = np.concatenate(raw, axis=1)
    corrected = np.concatenate(corr, axis=1)

    ae_l = _ae(lane_l)
    ae_unc = _ae(uncorrected)
    ae_corr = _ae(corrected)
    awb_l = {m: _awb(lane_l, m) for m in AWB_METHODS}
    awb_unc = {m: _awb(uncorrected, m) for m in AWB_METHODS}
    awb_corr = {m: _awb(corrected, m) for m in AWB_METHODS}
    fv = [_fv(m) for m in raw]
    return {
        "same_scene": same_scene,
        "spread": spread,
        "color_spread": color_spread,
        "ae_gain_delta_uncorrected_pct": 100.0 * (ae_unc["ideal_gain"] / ae_l["ideal_gain"] - 1.0),
        "ae_gain_delta_corrected_pct": 100.0 * (ae_corr["ideal_gain"] / ae_l["ideal_gain"] - 1.0),
        "awb_angle_uncorrected_deg": {m: _angle(awb_l[m], awb_unc[m]) for m in AWB_METHODS},
        "awb_angle_corrected_deg": {m: _angle(awb_l[m], awb_corr[m]) for m in AWB_METHODS},
        "af_fv_lane0": fv[0],
        "af_fv_lane_mean": float(np.mean(fv)),
        "af_fv_lane_spread_pct": 100.0 * (float(np.max(fv)) - float(np.min(fv))) / max(float(np.mean(fv)), 1e-12),
    }


def _fmt_table(rows) -> str:
    out = [
        "| spread | color | AE d uncorr | AE d corr | AWB99 d uncorr | AWB99 d corr | AF FV spread |",
        "|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in rows:
        out.append(
            "| {:.2f} | {:.2f} | {:+.2f}% | {:+.2f}% | {:.3f}° | {:.3f}° | {:.1f}% |".format(
                r["spread"],
                r["color_spread"],
                r["ae_gain_delta_uncorrected_pct"],
                r["ae_gain_delta_corrected_pct"],
                r["awb_angle_uncorrected_deg"]["WP-P99-rtl"],
                r["awb_angle_corrected_deg"]["WP-P99-rtl"],
                r["af_fv_lane_spread_pct"],
            )
        )
    return "\n".join(out)


def run(quick: bool = False) -> dict:
    cal = cal_case()
    base = _crop_lanes()
    if quick:
        grid = [(0.0, 0.0), (0.10, 0.0), (0.0, 0.10)]
    else:
        grid = [
            (0.0, 0.0),
            (0.05, 0.0),
            (0.10, 0.0),
            (0.20, 0.0),
            (0.0, 0.05),
            (0.0, 0.10),
            (0.10, 0.10),
        ]
    gain = [synthetic_case(base, s, c, same_scene=True) for s, c in grid]
    if quick:
        fov_grid = [(0.0, 0.0), (0.10, 0.10)]
    else:
        fov_grid = [(0.0, 0.0), (0.05, 0.05), (0.10, 0.10)]
    fov = [synthetic_case(base, s, c, same_scene=False) for s, c in fov_grid]
    return {"cal": cal, "gain": gain, "fov": fov}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    args = ap.parse_args()
    res = run(args.quick)

    cal = res["cal"]
    print("CAL: TAP1 mean L={:.2f} R={:.2f} R_corr={:.2f}".format(
        cal["tap1_mean_l"], cal["tap1_mean_r"], cal["tap1_mean_r_corrected"]))
    print("CAL: AE gain delta vs lane L: uncorrected {:+.2f}%  corrected {:+.2f}%".format(
        cal["ae_gain_delta_uncorrected_pct"], cal["ae_gain_delta_corrected_pct"]))
    for m in AWB_METHODS:
        print("CAL: AWB {:<10s} angle uncorrected {:.3f} deg  corrected {:.3f} deg".format(
            m, cal["awb_angle_uncorrected_deg"][m], cal["awb_angle_corrected_deg"][m]))
    print("CAL: AF FV L={:.1f} R={:.1f} R_corr={:.1f}".format(
        cal["af_fv_l"], cal["af_fv_r"], cal["af_fv_r_corrected"]))
    print()
    print("same scene, per-lane gain/color spread:")
    print(_fmt_table(res["gain"]))
    print()
    print("different FOV, no gain/color spread:")
    print(_fmt_table(res["fov"]))

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(res, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    md = [
        "# S1-F 单路统计口径量化",
        "",
        "日期：2026-12-07　｜　脚本：`py/tools/s1f_single_lane.py`",
        "",
        "## 口径",
        "",
        "- 部署链：AE/AWB 统计只在 TAP1 取 lane L（BPC + 列 NUC 后、AWB/渐晕/光度/拼接前），增益再作用双路。",
        "- `uncorrected` = 两路 TAP1 直接合并（右路尚未做逐路光度校正）；`corrected` = 右路先做部署的 Q4.12 光度校正再合并。",
        "- CAL 是 2 路真实标定算例（C02/C03/C04/C06，右路 0.92×+120 的光度失配由 `PHOTO_GAIN_Q12=4452`、`OFFSET=-130` 反校正）。",
        "- 合成 4 路分两组：同一 Macbeth 场景加逐路增益/色偏（隔离校准差）；同一 Macbeth 大场景切 4 个不同 FOV（隔离场景内容差）。两组都按已知增益/色偏反校正到 lane 0。",
        "",
        "## CAL（2 路）",
        "",
        f"- TAP1 均值：L {cal['tap1_mean_l']:.2f}，R {cal['tap1_mean_r']:.2f}，R 校正后 {cal['tap1_mean_r_corrected']:.2f}。",
        f"- AE 目标增益差（相对 lane L）：未校正合并 {cal['ae_gain_delta_uncorrected_pct']:+.2f}%，光度校正后合并 {cal['ae_gain_delta_corrected_pct']:+.2f}%。",
        "",
        "| AWB 方法 | 未校正合并角差 | 光度校正后合并角差 |",
        "|---|---:|---:|",
    ]
    for m in AWB_METHODS:
        md.append(
            f"| {m} | {cal['awb_angle_uncorrected_deg'][m]:.3f}° | {cal['awb_angle_corrected_deg'][m]:.3f}° |"
        )
    md += [
        "",
        f"- AF FV：L {cal['af_fv_l']:.1f}，R {cal['af_fv_r']:.1f}，R 校正后 {cal['af_fv_r_corrected']:.1f}。CAL 左右是不同随机场景，FV 差主要是内容差，不是对焦差。",
        "",
        "## 合成 4 路：同场景、逐路增益/色偏",
        "",
        _fmt_table(res["gain"]),
        "",
        "`spread` 是逐路亮度增益（lane 0=1，lane 1=1+spread，lane 2=1−spread，lane 3=1+0.5·spread）；`color` 是 R/B 色偏幅度。反校正后应回到 0（验证以 lane 0 为参考的逐路光度校正）。",
        "",
        "## 合成 4 路：不同 FOV、无增益/色偏",
        "",
        _fmt_table(res["fov"]),
        "",
        "这组是单路统计的不可消除项：四路看到不同场景内容，lane 0 只是其中一个采样。",
        "",
        "## 结论",
        "",
        "- 未校正的两路 TAP1 合并会被右路尚未做的光度失配直接污染；这正是 TAP1 统计取参考路（lane L / tile-0）的原因，也是不能简单“把两路加起来”的原因。",
        "- 逐路光度校正后，同场景的增益/色偏差被消掉（校正列回到 0）；残余只来自不同 FOV 的场景内容。CAL 上这个残余是 AE 目标增益差 " + f"{cal['ae_gain_delta_corrected_pct']:+.2f}%" + "；灰度源无法判 AWB，彩色合成场景看表。",
        "- 因此 single-lane 是“参考路口径”，不等于全画布统计；是否可接受取决于场景非均匀度与 AE/AWB 预算。2 路链上要消除残余，可做“双路 TAP1 + 统计前逐路光度预校正”（等价全画布，CAL 的 " + f"{cal['ae_gain_delta_corrected_pct']:+.2f}%" + " 会消掉），但需要第二套统计通路/交错采样（RTL 改动）；4 路链上这只覆盖上对两路，仍是 1/2 画布。TAP2 拼接后全画布能覆盖 4 路，但统计域被渐晕/几何/拼接整形，设计上 TAP2 只做接缝监测。两条都超出本周“不加 RTL 功能”的停止线。",
        "",
        "## 复现",
        "",
        "```powershell",
        "cd G:\\python-G\\phd\\photo\\py",
        "uv run python -m tools.s1f_single_lane --quick",
        "uv run python -m tools.s1f_single_lane",
        "```",
        "",
    ]
    OUT_MD.write_text("\n".join(md), encoding="utf-8")
    print(f"\nwrote {OUT_JSON} and {OUT_MD}")


if __name__ == "__main__":
    main()
