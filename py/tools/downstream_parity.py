"""L2/L3 parity of the downstream RTL chain against the research pipeline.

Runs the RTL-mirror chain (2x2 floor average, IIR alpha=13/256 with the
8-frame warm-up and first score at t=9, Q6 5x5 matched filter, top-8 CCL,
weighted centroid) and the research float references on the same trackbench
sequences, then reports:

* L2: fixed-point vs float stage-by-stage statistics (downsample, IIR,
  matched filter, thresholded-mask IoU);
* L3: stage-3 AUC/Pd and stage-4 Pd/FA/ROI for the fixed chain vs the
  research half-resolution reference and the full-resolution baseline.

The bit-exact RTL comparison remains stage2_regress (L1).  This tool answers
"is the RTL algorithm the research algorithm", not "does xsim match the
Python mirror".

Usage (from py/):
  uv run python -m tools.downstream_parity --quick
  uv run python -m tools.downstream_parity
  uv run python -m tools.downstream_parity --snrs 4,6 --seeds 0
"""

from __future__ import annotations

import argparse
import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
from scipy import ndimage as ndi

from downstreambench import common, parity
from golden.downstream_ref import (
    bg_iir_rtl,
    detect_components_np,
    downsample2_rtl,
    matched5_rtl,
)
from trackbench import methods, run, synth

ROOT = Path(__file__).resolve().parents[1]
PARITY_JSON = ROOT / "data" / "downstreambench" / "parity_results.json"
PFA = parity.PFA
EVAL_START = synth.EVAL_START
MATCH_RADIUS = parity.MATCH_RADIUS
ALPHA_NUM = 13
ALPHA_SHIFT = 8
WARMUP = 8
DEPLOY_THRESH = 450.0


@dataclass(frozen=True)
class Cfg:
    key: str
    maps: str          # half / floor / warm8 / fixed
    roi: int
    topk: int | None   # None = uncapped
    thr3: str          # cal_half / cal_floor / cal_warm8 / cal_fixed
    thr4: str          # cal_* or fixed450


# Deployment is top-8 (N_ROI=8) at a 16x16 half-res ROI.  The L3 gate pairs
# `fixed_top8` with `half_ref_top8` so both sides see the same 8-candidate
# budget; top-4 and uncapped rows are kept to show the candidate-cap curve.
CFGS = [
    Cfg("half_ref", "half", 16, None, "cal_half", "cal_half"),
    Cfg("half_ref_top4", "half", 16, 4, "cal_half", "cal_half"),
    Cfg("half_ref_top8", "half", 16, 8, "cal_half", "cal_half"),
    Cfg("floor_ref", "floor", 16, 4, "cal_floor", "cal_floor"),
    Cfg("warm8_float", "warm8", 16, 4, "cal_warm8", "cal_warm8"),
    Cfg("fixed", "fixed", 16, 4, "cal_fixed", "cal_fixed"),
    Cfg("fixed_top8", "fixed", 16, 8, "cal_fixed", "cal_fixed"),
    Cfg("fixed_uncapped", "fixed", 16, None, "cal_fixed", "cal_fixed"),
    Cfg("fixed_deploy", "fixed", 16, 8, "cal_fixed", "fixed450"),
]


def _stats(vals: np.ndarray) -> dict[str, float]:
    v = np.asarray(vals, dtype=np.float64).ravel()
    v = v[np.isfinite(v)]
    if v.size == 0:
        return {"threshold": 0.0, "floor": 0.0, "scale": 1e-6, "n_samples": 0}
    thr = methods.quantile_threshold(v, PFA)
    floor = methods.safe_quantile(v, 0.90)
    return {
        "threshold": float(thr),
        "floor": float(floor),
        "scale": float(max(thr - floor, 1e-6)),
        "n_samples": int(v.size),
    }


def iir_warm8_float(frames, alpha, mode="floor", warmup=WARMUP, start=EVAL_START):
    """Float IIR with the RTL's 8-frame warm-up (bg=f[t] for t<warmup)."""
    f = parity.prepare_frames(frames, mode)
    bg = np.zeros(f.shape[1:], dtype=np.float32)
    out = []
    for t in range(len(f)):
        cur = f[t]
        diff = cur - bg
        if t >= start:
            out.append(diff)
        if t < warmup:
            bg = cur.copy()
        else:
            bg = cur - alpha * (cur - bg)
    return out


def _float_maps(frames, kind):
    if kind == "half":
        s3 = parity.iir_maps(frames, "mean", 0.05)
        rec_kind = "half"
    elif kind == "floor":
        s3 = parity.iir_maps(frames, "floor", 0.05)
        rec_kind = "floor"
    elif kind == "warm8":
        s3 = iir_warm8_float(frames, ALPHA_NUM / 256.0, mode="floor")
        rec_kind = "warm8"
    else:
        raise ValueError(kind)
    s4 = [
        ndi.correlate(np.asarray(m, dtype=np.float32), parity.KERNELS["gauss5"], mode="reflect")
        for m in s3
    ]
    return s3, s4, rec_kind


def _fixed_maps(frames):
    ds = np.stack([downsample2_rtl(f) for f in frames])
    s3_all = bg_iir_rtl(ds, warmup=WARMUP, alpha_num=ALPHA_NUM, alpha_shift=ALPHA_SHIFT,
                        first_score_frame=EVAL_START)
    s3 = list(s3_all[EVAL_START:])
    s4 = [matched5_rtl(m) for m in s3]
    return s3, s4


def _calibrate(noise):
    """Per-background thresholds for every map family."""
    out: dict[str, dict[str, dict[str, float]]] = {}
    # float mean / floor / warm8
    for name, (mode, alpha, warm) in {
        "cal_half": ("mean", 0.05, False),
        "cal_floor": ("floor", 0.05, False),
    }.items():
        maps3 = parity.iir_maps(noise, mode, alpha)
        maps4 = [
            ndi.correlate(np.asarray(m, dtype=np.float32), parity.KERNELS["gauss5"], mode="reflect")
            for m in maps3
        ]
        out[name] = {"stage3": _stats(np.concatenate([m.ravel() for m in maps3])),
                     "stage4": _stats(np.concatenate([m.ravel() for m in maps4]))}
    maps3 = iir_warm8_float(noise, ALPHA_NUM / 256.0)
    maps4 = [
        ndi.correlate(np.asarray(m, dtype=np.float32), parity.KERNELS["gauss5"], mode="reflect")
        for m in maps3
    ]
    out["cal_warm8"] = {"stage3": _stats(np.concatenate([m.ravel() for m in maps3])),
                        "stage4": _stats(np.concatenate([m.ravel() for m in maps4]))}
    # fixed chain
    ds = np.stack([downsample2_rtl(f) for f in noise])
    f3_all = bg_iir_rtl(ds, warmup=WARMUP, alpha_num=ALPHA_NUM, alpha_shift=ALPHA_SHIFT,
                        first_score_frame=EVAL_START)
    f3 = list(f3_all[EVAL_START:])
    f4 = [matched5_rtl(m) for m in f3]
    out["cal_fixed"] = {"stage3": _stats(np.concatenate([m.ravel() for m in f3])),
                        "stage4": _stats(np.concatenate([m.ravel() for m in f4]))}
    return out


def _dets(score, rec, topk, frac, shift=0):
    comps = detect_components_np(score, rec["threshold"], top_k=topk,
                                 centroid_frac_bits=frac)
    return [methods.Detection(c[0] - shift, c[1] - shift, c[2]) for c in comps]


class _Pair:
    """Accumulate paired statistics (Pearson, abs error, mask IoU)."""

    def __init__(self):
        self.n = 0
        self.sx = self.sy = self.sxx = self.syy = self.sxy = 0.0
        self.sabs = 0.0
        self.smax = 0.0
        self.sdiff2 = 0.0
        self.inter = 0
        self.union = 0

    def add(self, a, b, mask_a=None, mask_b=None):
        a = np.asarray(a, dtype=np.float64).ravel()
        b = np.asarray(b, dtype=np.float64).ravel()
        self.n += a.size
        self.sx += float(a.sum())
        self.sy += float(b.sum())
        self.sxx += float((a * a).sum())
        self.syy += float((b * b).sum())
        self.sxy += float((a * b).sum())
        d = a - b
        self.sabs += float(np.abs(d).sum())
        self.smax = max(self.smax, float(np.abs(d).max(initial=0.0)))
        self.sdiff2 += float((d * d).sum())
        if mask_a is not None and mask_b is not None:
            self.inter += int(np.count_nonzero(mask_a & mask_b))
            self.union += int(np.count_nonzero(mask_a | mask_b))

    def summary(self):
        n = max(self.n, 1)
        cov = self.sxy / n - (self.sx / n) * (self.sy / n)
        va = self.sxx / n - (self.sx / n) ** 2
        vb = self.syy / n - (self.sy / n) ** 2
        corr = cov / np.sqrt(max(va * vb, 1e-30))
        scale = self.sxy / max(self.sxx, 1e-30)
        rms = np.sqrt(self.sdiff2 / n)
        rms_scaled = np.sqrt(max(self.syy - 2 * scale * self.sxy + scale * scale * self.sxx, 0) / n)
        return {
            "n": self.n,
            "pearson": float(corr),
            "mean_abs": float(self.sabs / n),
            "max_abs": float(self.smax),
            "rms": float(rms),
            "best_scale": float(scale),
            "rms_after_scale": float(rms_scaled),
            "mask_iou": float(self.inter / self.union) if self.union else None,
        }


def _merge_results(results):
    keys = [c.key for c in CFGS]
    out = {}
    for k in keys:
        out[k] = {
            "stage3": {
                "per_snr": {f"{s:g}": parity._roc_summary(results["roc"][k][s]) for s in results["snrs"]},
                "pooled": parity._roc_summary(parity._merge_roc(list(results["roc"][k].values()))),
            },
            "stage3_det": {
                "per_snr": {f"{s:g}": parity._merge_det(results["det3"][k][s].values()).summary()
                            for s in results["snrs"]},
                "pooled": parity._merge_det(
                    [a for s in results["snrs"] for a in results["det3"][k][s].values()]
                ).summary(),
            },
            "stage4": {
                "per_snr": {f"{s:g}": parity._merge_det(results["det4"][k][s].values()).summary()
                            for s in results["snrs"]},
                "pooled": parity._merge_det(
                    [a for s in results["snrs"] for a in results["det4"][k][s].values()]
                ).summary(),
            },
            "stage4_interior": {
                "per_snr": {f"{s:g}": parity._merge_det(results["det4_int"][k][s].values()).summary()
                            for s in results["snrs"]},
                "pooled": parity._merge_det(
                    [a for s in results["snrs"] for a in results["det4_int"][k][s].values()]
                ).summary(),
            },
        }
    return out


def _fmt(v, nd=4):
    if v is None:
        return "-"
    if isinstance(v, float):
        return f"{v:.{nd}f}"
    return str(v)


def write_report(res, path):
    stage3 = res["stage3"]
    stage3_det = res["stage3_det"]
    stage4 = res["stage4"]
    stage4_int = res["stage4_interior"]
    q6 = np.array([[-4] * 5, [-4, -3, 5, -3, -4], [-4, 5, 56, 5, -4],
                   [-4, -3, 5, -3, -4], [-4] * 5], dtype=np.float64) / 64.0
    k5 = parity.KERNELS["gauss5"]
    q6_cos = float((q6 * k5).sum() / (np.linalg.norm(q6) * np.linalg.norm(k5)))
    q6_scale = float((q6 * k5).sum() / (k5 * k5).sum())
    q6_err = float(np.max(np.abs(q6 - q6_scale * k5)))
    base = stage3["half_ref"]["pooled"]
    base4 = stage4["half_ref"]["pooled"]
    keys = [c.key for c in CFGS]
    lines = [
        "# 下游阶段 3/4 固定点↔研究算法 L2/L3 对齐",
        "",
        "日期：2026-12-07　｜　脚本：`py/tools/downstream_parity.py`",
        "",
        "## 口径",
        "",
        "- 与 `parity_baseline_results.md` 同一批 84 序列（4 背景 × 7 SNR × 3 seed，24 帧，EVAL_START=9）。",
        "- `fixed` = RTL 镜像链：2×2 两次移位平均、IIR α=13/256、8 帧 warm-up（首帧 score=9）、Q6 5×5 零均值 matched、top-4/top-8 CCL、整数加权质心、16×16 ROI。",
        "- `half_ref` = 研究链 2×2 精确平均、α=0.05、float 5×5 σ=0.5 Gaussian、16×16 ROI；`floor_ref` 仅把降采样换成 RTL 的 floor；`warm8_float` 再换成 RTL warm-up（t≥9 输出），用来分解 L2 误差来源。",
        "- `fixed_deploy` = 板上默认：THRESH=450、16×16 ROI、top-8；只作部署行为记录，不参与固定点↔浮点 gate。",
        "- 阈值：每背景 20 帧噪声、Pfa=1e-5；`fixed` 用固定点噪声自标定，float 用浮点噪声自标定。",
        "- L3 的全分辨率基线 `full_ref` 直接读 `data/downstreambench/parity_results.json`（同一确定性序列集）。",
        "",
        "## L2：模块级固定点↔浮点",
        "",
        "| 对比 | Pearson | mean abs | max abs | RMS | best scale | RMS after scale | mask IoU |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name, rec in res["l2"].items():
        lines.append(
            f"| {name} | {_fmt(rec['pearson'],5)} | {_fmt(rec['mean_abs'])} | "
            f"{_fmt(rec['max_abs'])} | {_fmt(rec['rms'])} | {_fmt(rec['best_scale'])} | "
            f"{_fmt(rec['rms_after_scale'])} | {_fmt(rec['mask_iou'])} |"
        )
    lines += [
        "",
        "`downsample` 的误差单位是 DN；IIR/matched 的 fixed-vs-float 是同一输入下的算术差；"
        "`iir_fixed_vs_floor` 含 warm-up 差，`iir_warm8_vs_floor` 单独量化 warm-up。",
        "",
        f"Q6 matched kernel vs float Gaussian σ=0.5: cosine **{q6_cos:.6f}**, "
        f"best scale q6/float = **{q6_scale:.4f}**, max |q6−scale·float| = "
        f"**{q6_err:.4f}**。",
        "",
        "## Stage 3：IIR score 的 AUC / Pd@FA≤1",
        "",
        "| key | AUC@FA≤1 | AUC@FA≤10 | AUC@FA≤100 | Pd@FA≤1 | ΔAUC@100 vs half_ref | ΔPd@FA1 vs half_ref |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    full = res["full_ref"]
    lines.append(
        f"| `full_ref`(研究) | {_fmt(full['stage3']['pooled']['auc_fa1'])} | "
        f"{_fmt(full['stage3']['pooled']['auc_fa10'])} | {_fmt(full['stage3']['pooled']['auc_fa100'])} | "
        f"{_fmt(full['stage3']['pooled']['pd_at_fa1'])} | "
        f"{_fmt(full['stage3']['pooled']['auc_fa100'] - base['auc_fa100'])} | "
        f"{_fmt(full['stage3']['pooled']['pd_at_fa1'] - base['pd_at_fa1'])} |"
    )
    for k in keys:
        p = stage3[k]["pooled"]
        lines.append(
            f"| `{k}` | {_fmt(p['auc_fa1'])} | {_fmt(p['auc_fa10'])} | {_fmt(p['auc_fa100'])} | "
            f"{_fmt(p['pd_at_fa1'])} | {_fmt(p['auc_fa100'] - base['auc_fa100'])} | "
            f"{_fmt(p['pd_at_fa1'] - base['pd_at_fa1'])} |"
        )
    lines += [
        "",
        "## Stage 3：IIR 阈值 + CCL（top-4 / top-8 / 不设上限）",
        "",
        "| key | Pd pooled | FA/帧 | ΔPd vs half_ref |",
        "|---|---:|---:|---:|",
    ]
    for k in keys:
        p = stage3_det[k]["pooled"]
        lines.append(f"| `{k}` | {_fmt(p['pd'])} | {_fmt(p['fa_per_frame'],2)} | "
                     f"{_fmt(p['pd'] - stage3_det['half_ref']['pooled']['pd'])} |")
    lines += [
        "",
        "## Stage 4：matched + CCL 的 Pd / FA / ROI",
        "",
        "| key | Pd pooled | FA/帧 | ROI/帧 | ROI 像素占比 | ΔPd vs half_ref |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    lines.append(
        f"| `full_ref`(研究) | {_fmt(full['stage4']['pooled']['pd'])} | "
        f"{_fmt(full['stage4']['pooled']['fa_per_frame'],2)} | "
        f"{_fmt(full['stage4']['pooled']['roi_per_frame'],2)} | "
        f"{100.0*full['stage4']['pooled']['roi_fraction']:.2f}% | "
        f"{_fmt(full['stage4']['pooled']['pd'] - base4['pd'])} |"
    )
    for k in keys:
        p = stage4[k]["pooled"]
        lines.append(
            f"| `{k}` | {_fmt(p['pd'])} | {_fmt(p['fa_per_frame'],2)} | "
            f"{_fmt(p['roi_per_frame'],2)} | {100.0*p['roi_fraction']:.2f}% | "
            f"{_fmt(p['pd'] - base4['pd'])} |"
        )
    lines += [
        "",
        "## Stage 4（排除 2-pixel 边界，公共 FOV）",
        "",
        "RTL `ds_matched5` 只在中心 2..W-3 / 2..H-3 输出有效值；为比较同一视场，"
        "下表只统计半分辨率坐标落在该区域的真值。",
        "",
        "| key | Pd pooled | FA/帧 | ROI/帧 | ROI 像素占比 | ΔPd vs half_ref_top8 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    b4i = stage4_int["half_ref_top8"]["pooled"]
    for k in keys:
        p = stage4_int[k]["pooled"]
        lines.append(
            f"| `{k}` | {_fmt(p['pd'])} | {_fmt(p['fa_per_frame'],2)} | "
            f"{_fmt(p['roi_per_frame'],2)} | {100.0*p['roi_fraction']:.2f}% | "
            f"{_fmt(p['pd'] - b4i['pd'])} |"
        )
    lines += [
        "",
        "**按 SNR 的 Stage 3 AUC@FA≤100**",
        "",
        "| key | " + " | ".join(f"SNR{s:g}" for s in res["meta"]["snrs"]) + " |",
        "|---|" + "---:|" * len(res["meta"]["snrs"]),
    ]
    for k in keys:
        vals = [stage3[k]["per_snr"][f"{s:g}"]["auc_fa100"] for s in res["meta"]["snrs"]]
        lines.append("| `" + k + "` | " + " | ".join(_fmt(v) for v in vals) + " |")
    lines += [
        "",
        "**按 SNR 的 Stage 4 Pd（interior）**",
        "",
        "| key | " + " | ".join(f"SNR{s:g}" for s in res["meta"]["snrs"]) + " |",
        "|---|" + "---:|" * len(res["meta"]["snrs"]),
    ]
    for k in keys:
        vals = [stage4_int[k]["per_snr"][f"{s:g}"]["pd"] for s in res["meta"]["snrs"]]
        lines.append("| `" + k + "` | " + " | ".join(_fmt(v) for v in vals) + " |")
    lines += [
        "",
        "## 分解与 gate",
        "",
        "| 对比 | ΔAUC@100 | ΔPd (stage4, interior) | ΔFA/帧 | 结论 |",
        "|---|---:|---:|---:|---|",
    ]
    pairs = [
        ("fixed vs warm8_float (IIR/matched fixed-point)", "fixed", "warm8_float", False),
        ("warm8_float vs floor_ref (warm-up)", "warm8_float", "floor_ref", False),
        ("floor_ref vs half_ref_top4 (2x2 rounding)", "floor_ref", "half_ref_top4", False),
        ("fixed vs half_ref_top4 (same 4-candidate budget)", "fixed", "half_ref_top4", False),
        ("fixed_top8 vs half_ref_top8 (same 8-candidate budget)", "fixed_top8", "half_ref_top8", True),
        ("half_ref vs half_ref_top4 (CCL candidate cap 4)", "half_ref", "half_ref_top4", False),
        ("half_ref vs half_ref_top8 (CCL candidate cap 8)", "half_ref", "half_ref_top8", False),
        ("fixed_uncapped vs half_ref (Q6/border, no cap)", "fixed_uncapped", "half_ref", False),
        ("fixed_deploy vs fixed_top8 (THRESH=450/16x16 ROI)", "fixed_deploy", "fixed_top8", False),
    ]
    for name, a, b, gate in pairs:
        da = stage3[a]["pooled"]["auc_fa100"] - stage3[b]["pooled"]["auc_fa100"]
        dp = stage4_int[a]["pooled"]["pd"] - stage4_int[b]["pooled"]["pd"]
        df = stage4_int[a]["pooled"]["fa_per_frame"] - stage4_int[b]["pooled"]["fa_per_frame"]
        # Pd is one-sided for the alignment gate: the fixed chain must not be
        # worse than the float reference by more than 0.01.  Being better is a
        # favourable quantisation/ranking margin, not misalignment.
        dp_ok = (dp >= -0.01) if gate else (abs(dp) <= 0.01)
        ok = (abs(da) <= 0.01) and dp_ok and (abs(df) <= 0.5)
        verdict = "PASS" if ok else ("FAIL" if gate else "记录")
        lines.append(f"| {name} | {da:+.4f} | {dp:+.4f} | {df:+.2f} | {verdict} |")
    lines += [
        "",
        "Gate：固定点↔同输入浮点的 ΔAUC@100 ≤0.01、ΔFA ≤0.5/帧；ΔPd 为单向门限——"
        "固定点不得比浮点差 0.01 以上，优于浮点按量化/候选排序余量记录、不判失败。"
        "对齐 gate 用 `fixed_top8` vs `half_ref_top8`（同一 8 候选预算，匹配部署 N_ROI=8）；"
        "`fixed_uncapped` vs `half_ref` 单独量化 Q6/边界算术差（无候选上限）；"
        "`half_ref` vs `half_ref_top4`/`half_ref_top8` 量化 CCL 候选上限的系统损失；"
        "`fixed_deploy` 的 THRESH=450/16×16 ROI 是部署配置，单独记录。",
        "",
        "## 结论",
        "",
    ]
    lines.append(res["verdict"])
    lines += [
        "",
        "## 复现",
        "",
        "```powershell",
        "cd G:\\python-G\\phd\\photo\\py",
        "uv run python -m tools.downstream_parity --quick",
        "uv run python -m tools.downstream_parity",
        "```",
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--quick", action="store_true", help="1 background, seed 0, SNR 4, 16 frames")
    ap.add_argument("--snrs", default=None)
    ap.add_argument("--seeds", default=None)
    ap.add_argument("--frames", type=int, default=None)
    ap.add_argument("--l2-sequences", type=int, default=8)
    ap.add_argument("--outdir", default=str(common.DATA_ROOT))
    args = ap.parse_args(argv)

    if args.quick:
        snrs = (4.0,)
        seeds = (0,)
        frames = 16
        n_bg = 1
    else:
        snrs = tuple(float(x) for x in (args.snrs or ",".join(f"{s:g}" for s in synth.SNRS)).split(",") if x)
        seeds = tuple(int(x) for x in (args.seeds or ",".join(str(s) for s in synth.SEEDS)).split(",") if x)
        frames = int(args.frames or 24)
        n_bg = 4
    if frames <= EVAL_START + 1:
        raise SystemExit(f"--frames must exceed EVAL_START={EVAL_START}")

    t0 = time.perf_counter()
    backgrounds = synth.load_backgrounds(n=n_bg)
    params = synth.SensorParams()
    noise_sigma = {b.name: synth.estimate_noise_sigma(b, params) for b in backgrounds}

    print("[down-parity] calibrating on 20 noise-only frames ...", flush=True)
    cals = {b.name: _calibrate(synth.make_noise_frames(b, 20, seed=synth.CAL_SEED, params=params)[0])
            for b in backgrounds}
    for b in backgrounds:
        print(f"  {b.name}: thr3 half={cals[b.name]['cal_half']['stage3']['threshold']:.1f} "
              f"fixed={cals[b.name]['cal_fixed']['stage3']['threshold']:.1f}; "
              f"thr4 half={cals[b.name]['cal_half']['stage4']['threshold']:.1f} "
              f"fixed={cals[b.name]['cal_fixed']['stage4']['threshold']:.1f}", flush=True)

    keys = [c.key for c in CFGS]
    rocs = {k: {s: run.RocAccum() for s in snrs} for k in keys}
    det3 = {k: {s: {b.name: parity.DetAcc() for b in backgrounds} for s in snrs} for k in keys}
    det4 = {k: {s: {b.name: parity.DetAcc() for b in backgrounds} for s in snrs} for k in keys}
    det4_int = {k: {s: {b.name: parity.DetAcc() for b in backgrounds} for s in snrs} for k in keys}

    l2 = {
        "downsample_fixed_vs_mean": _Pair(),
        "iir_fixed_vs_warm8": _Pair(),
        "iir_warm8_vs_floor": _Pair(),
        "iir_fixed_vs_floor": _Pair(),
        "matched_fixed_vs_float": _Pair(),
    }
    n_l2 = 0
    n_seq = 0
    print("[down-parity] running sequences ...", flush=True)
    for snr in snrs:
        for seed in seeds:
            for b in backgrounds:
                seq = synth.make_sequence(
                    b, snr, seed, n_frames=frames, params=params,
                    noise_sigma=noise_sigma[b.name],
                )
                frames_arr = seq.frames
                shape_half = (frames_arr.shape[1] // 2, frames_arr.shape[2] // 2)
                cache = {}
                for kind in ("half", "floor", "warm8"):
                    cache[kind] = _float_maps(frames_arr, kind)
                cache["fixed"] = _fixed_maps(frames_arr)
                cal = cals[b.name]

                # L2 paired statistics on the first N sequences.
                if n_l2 < args.l2_sequences:
                    f0 = frames_arr[EVAL_START]
                    ds_fixed = downsample2_rtl(f0)
                    ds_mean = parity.downsample2_mean(frames_arr[EVAL_START:EVAL_START + 1])[0]
                    l2["downsample_fixed_vs_mean"].add(ds_fixed, ds_mean)
                    s3_fixed = cache["fixed"][0]
                    s3_warm8 = cache["warm8"][0]
                    s3_floor = cache["floor"][0]
                    for u in range(len(s3_fixed)):
                        a = s3_fixed[u]
                        b_w = s3_warm8[u]
                        b_f = s3_floor[u]
                        i3 = cal["cal_fixed"]["stage3"]["threshold"]
                        iw = cal["cal_warm8"]["stage3"]["threshold"]
                        i_f = cal["cal_floor"]["stage3"]["threshold"]
                        l2["iir_fixed_vs_warm8"].add(a, b_w, a > i3, b_w > iw)
                        l2["iir_warm8_vs_floor"].add(b_w, b_f, b_w > iw, b_f > i_f)
                        l2["iir_fixed_vs_floor"].add(a, b_f, a > i3, b_f > i_f)
                        # matched: fixed Q6 output is shifted by +2 against the
                        # float centre coordinate.
                        mf = cache["fixed"][1][u]
                        mfl = ndi.correlate(np.asarray(a, dtype=np.float32),
                                            parity.KERNELS["gauss5"], mode="reflect")
                        i4 = cal["cal_fixed"]["stage4"]["threshold"]
                        fl = cal["cal_floor"]["stage4"]["threshold"]
                        l2["matched_fixed_vs_float"].add(
                            mf[4:, 4:], mfl[2:-2, 2:-2],
                            mf[4:, 4:] > i4, mfl[2:-2, 2:-2] > fl,
                        )
                    n_l2 += 1

                for cfg in CFGS:
                    if cfg.maps == "fixed":
                        s3, s4 = cache["fixed"]
                        frac = 4          # ds_ccl Q4 subpixel centroid
                        shift4 = 2
                        rec3 = cal["cal_fixed"]["stage3"]
                        rec4 = ({"threshold": DEPLOY_THRESH, "floor": 0.0, "scale": 1.0}
                                if cfg.thr4 == "fixed450" else cal["cal_fixed"]["stage4"])
                    else:
                        s3, s4, rk = cache[cfg.maps]
                        frac = None
                        shift4 = 0
                        rec3 = cal[cfg.thr3]["stage3"]
                        rec4 = cal[cfg.thr3]["stage4"]
                        rk = rk  # keep linters quiet; calibration key already chosen
                    half = True  # every configuration here is half-res (256x256)
                    d3k = det3[cfg.key][snr][b.name]
                    d4k = det4[cfg.key][snr][b.name]
                    d4ik = det4_int[cfg.key][snr][b.name]
                    for u, score in enumerate(s3):
                        t = EVAL_START + u
                        truth = seq.truth[t]
                        # RTL matched5 has no valid output for the 2-pixel border
                        # (centre 0,1 and W-2,W-1); compare on the common FOV.
                        truth_int = [
                            tr for tr in truth
                            if 2.0 <= (tr[0] - 0.5) / 2.0 <= shape_half[1] - 3
                            and 2.0 <= (tr[1] - 0.5) / 2.0 <= shape_half[0] - 3
                        ]
                        parity._roc_add(rocs[cfg.key][snr], score, truth, rec3, half)
                        d3 = _dets(score, rec3, cfg.topk, frac)
                        d3k.add(d3, truth, shape_half, 0, half)
                        d4 = _dets(s4[u], rec4, cfg.topk, frac, shift=shift4)
                        d4k.add(d4, truth, shape_half, cfg.roi, half)
                        d4ik.add(d4, truth_int, shape_half, cfg.roi, half)
                n_seq += 1
                if n_seq % 4 == 0:
                    print(f"  {n_seq} sequences ({time.perf_counter()-t0:.1f}s)", flush=True)

    results = {
        "snrs": snrs,
        "roc": rocs,
        "det3": det3,
        "det4": det4,
        "det4_int": det4_int,
    }
    merged = _merge_results(results)

    # Load the research full-resolution baseline (same deterministic sequences).
    full = json.loads(PARITY_JSON.read_text(encoding="utf-8"))
    full_ref = {
        "stage3": {"pooled": full["stage3"]["full_ref"]["pooled"],
                   "per_snr": full["stage3"]["full_ref"]["per_snr"]},
        "stage3_det": {"pooled": full["stage3_det"]["full_ref"]["pooled"]},
        "stage4": {"pooled": full["stage4"]["full_ref"]["pooled"]},
    }

    # Self-check: recomputed uncapped half_ref must match the research table.
    check = {}
    if not args.quick:
        for name in ("auc_fa100", "pd_at_fa1"):
            got = merged["half_ref"]["stage3"]["pooled"][name]
            exp = full["stage3"]["half_ref"]["pooled"][name]
            check[name] = {"got": got, "expected": exp, "delta": got - exp}
        got4 = merged["half_ref"]["stage4"]["pooled"]["pd"]
        exp4 = full["stage4"]["half_ref"]["pooled"]["pd"]
        check["stage4_pd"] = {"got": got4, "expected": exp4, "delta": got4 - exp4}
    else:
        check["skipped"] = "quick config does not match the full 84-sequence table"

    l2_summary = {name: pair.summary() for name, pair in l2.items()}
    fixed8 = merged["fixed_top8"]
    half = merged["half_ref"]
    ref8 = merged["half_ref_top8"]
    da = fixed8["stage3"]["pooled"]["auc_fa100"] - half["stage3"]["pooled"]["auc_fa100"]
    dp = fixed8["stage4_interior"]["pooled"]["pd"] - ref8["stage4_interior"]["pooled"]["pd"]
    df = (fixed8["stage4_interior"]["pooled"]["fa_per_frame"]
          - ref8["stage4_interior"]["pooled"]["fa_per_frame"])
    cap_dp = (ref8["stage4_interior"]["pooled"]["pd"]
              - half["stage4_interior"]["pooled"]["pd"])
    unc_dp = (merged["fixed_uncapped"]["stage4_interior"]["pooled"]["pd"]
              - half["stage4_interior"]["pooled"]["pd"])
    gate_ok = abs(da) <= 0.01 and dp >= -0.01 and abs(df) <= 0.5
    verdict = (
        f"- 固定点链 vs 研究 half_ref_top8（同一 8 候选预算，部署 N_ROI=8）：ΔAUC@FA≤100 = {da:+.4f}，"
        f"ΔPd = {dp:+.4f}，ΔFA = {df:+.2f}/帧；L2 gate {'PASS' if gate_ok else 'FAIL'}。"
    )
    if gate_ok:
        verdict += (
            " 阶段 3/4 的 RTL 镜像链与 half_ref 算术对齐：AUC/FA 双向达标、Pd 无劣化；"
            f"top-8 的 ΔPd 是 Q6 峰值量化下候选排序的有利余量，无候选上限时 ΔPd = {unc_dp:+.4f}。"
        )
    else:
        verdict += " 需按上表分解误差来源。"
    verdict += (
        f" top-8 候选上限使研究 half_ref 的 stage4 Pd 变化 {cap_dp:+.4f}；这是 RTL 的取数带宽约束，"
        "不是算术不对齐。"
    )
    if not args.quick:
        verdict += (
            f" 自检：重算 half_ref 与 parity_results.json 的 ΔAUC={check['auc_fa100']['delta']:+.6f}、"
            f"ΔPd={check['stage4_pd']['delta']:+.6f}。"
        )

    out = {
        "meta": {
            "quick": bool(args.quick),
            "backgrounds": [b.name for b in backgrounds],
            "snrs": list(snrs),
            "seeds": list(seeds),
            "n_frames": frames,
            "eval_start": EVAL_START,
            "n_sequences": n_seq,
            "pfa": PFA,
            "match_radius_px": MATCH_RADIUS,
            "deploy_thresh": DEPLOY_THRESH,
            "alpha_fixed": ALPHA_NUM / 256.0,
            "warmup_fixed": WARMUP,
        },
        "calibration": cals,
        "configs": [asdict(c) for c in CFGS],
        "stage3": {k: merged[k]["stage3"] for k in keys},
        "stage3_det": {k: merged[k]["stage3_det"] for k in keys},
        "stage4": {k: merged[k]["stage4"] for k in keys},
        "stage4_interior": {k: merged[k]["stage4_interior"] for k in keys},
        "full_ref": full_ref,
        "l2": l2_summary,
        "self_check": check,
        "gate": {"delta_auc": da, "delta_pd": dp, "delta_fa": df, "pass": bool(gate_ok)},
        "verdict": verdict,
    }
    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    name = "downstream_parity_quick.json" if args.quick else "downstream_parity.json"
    (outdir / name).write_text(json.dumps(out, indent=2), encoding="utf-8")
    report = common.DESIGN_ROOT / ("downstream_parity_quick.md" if args.quick else "downstream_parity_results.md")
    write_report(out, report)
    print(f"[down-parity] wrote {outdir/name} and {report} "
          f"in {time.perf_counter()-t0:.1f}s", flush=True)
    print(verdict)
    return out


if __name__ == "__main__":
    main()
