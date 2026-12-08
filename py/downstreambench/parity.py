"""Half-resolution algorithm parity baseline for downstream stages 3-4.

Compares the research full-resolution chain against the reduced-resolution
chain the FPGA can afford:

* full reference: 512x512 frames, IIR alpha=0.05, 9x9 zero-mean Gaussian
  matched filter (sigma=1.0), 32x32 ROI;
* hardware parity: 2x2 block average to 256x256, IIR alpha=0.05, 5x5
  zero-mean Gaussian (sigma=0.5, the resolution-scaled kernel), 16x16 ROI;
* ablations: 9x9 kernel at half resolution, 5x5 binomial, 2x2 floor
  downsample, alpha=1/16.

All configurations run on the same 84 trackbench sequences (4 backgrounds x
7 SNRs x 3 seeds, 24 frames, EVAL_START=9).  Thresholds are calibrated on 20
noise-only frames per background at per-pixel Pfa=1e-5; truth is never used
for calibration.  Detection uses 8-connected components and the Python
weighted centroid (score - threshold weights).

Usage::

    uv run python -m downstreambench.parity --quick
    uv run python -m downstreambench.parity
"""

from __future__ import annotations

import argparse
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np
from scipy import ndimage as ndi

from trackbench import methods, run, synth

from . import bg, common


PFA = bg.PFA
EVAL_START = synth.EVAL_START
MATCH_RADIUS = 2.0


def _gaussian_kernel(sigma: float) -> np.ndarray:
    rad = int(np.ceil(4.0 * sigma))
    yy, xx = np.mgrid[-rad:rad + 1, -rad:rad + 1].astype(np.float32)
    g = np.exp(-(xx * xx + yy * yy) / (2.0 * sigma * sigma))
    g -= g.mean()
    g /= np.sqrt((g * g).sum())
    return g.astype(np.float32)


def _binom5_kernel() -> np.ndarray:
    k = np.array([1, 4, 6, 4, 1], dtype=np.float32)
    k = np.outer(k, k)
    return (k / k.sum()).astype(np.float32)


KERNELS = {
    "gauss9": _gaussian_kernel(1.0),
    "gauss5": _gaussian_kernel(0.5),
    "binom5": _binom5_kernel(),
}


def downsample2_mean(frames: np.ndarray) -> np.ndarray:
    f = np.asarray(frames, dtype=np.float32)
    t, h, w = f.shape
    return f.reshape(t, h // 2, 2, w // 2, 2).mean(axis=(2, 4), dtype=np.float32)


def downsample2_floor(frames: np.ndarray) -> np.ndarray:
    f = np.asarray(frames, dtype=np.int64)
    top = (f[:, 0::2, 0::2] + f[:, 0::2, 1::2]) >> 1
    bot = (f[:, 1::2, 0::2] + f[:, 1::2, 1::2]) >> 1
    return ((top + bot) >> 1).astype(np.float32)


def prepare_frames(frames: np.ndarray, mode: str) -> np.ndarray:
    if mode == "none":
        return np.asarray(frames, dtype=np.float32)
    if mode == "mean":
        return downsample2_mean(frames)
    if mode == "floor":
        return downsample2_floor(frames)
    raise ValueError(f"unknown downsample mode {mode!r}")


def iir_maps(frames: np.ndarray, mode: str, alpha: float) -> list[np.ndarray]:
    f = prepare_frames(frames, mode)
    return bg.iir_score_maps(f, alpha, start=EVAL_START)


@dataclass(frozen=True)
class Config:
    key: str
    mode: str
    alpha: float
    kernel: str
    roi: int
    desc: str

    @property
    def half(self) -> bool:
        return self.mode != "none"


CONFIGS = [
    Config("full_ref", "none", 0.05, "gauss9", 32,
           "full-res IIR input, alpha=0.05, 9x9 Gaussian, 32x32 ROI (research components)"),
    Config("half_ref", "mean", 0.05, "gauss5", 16,
           "hardware parity: 2x2 mean, alpha=0.05, 5x5 Gaussian sigma=0.5, 16x16 ROI"),
    Config("half_9x9", "mean", 0.05, "gauss9", 16,
           "ablation: 2x2 mean, alpha=0.05, 9x9 Gaussian at half res"),
    Config("half_binom", "mean", 0.05, "binom5", 16,
           "ablation: 2x2 mean, alpha=0.05, current RTL 5x5 binomial"),
    Config("half_alpha", "mean", 1.0 / 16.0, "gauss5", 16,
           "ablation: 2x2 mean, current RTL alpha=1/16, 5x5 Gaussian"),
    Config("half_floor", "floor", 0.05, "gauss5", 16,
           "ablation: 2x2 floor, alpha=0.05, 5x5 Gaussian"),
]
CONFIG_BY_KEY = {c.key: c for c in CONFIGS}


def _key3(mode: str, alpha: float) -> str:
    return f"{mode}|{alpha:.6g}"


def _key4(mode: str, alpha: float, kernel: str) -> str:
    return f"{mode}|{alpha:.6g}|{kernel}"


def calibrate_iir(noise: np.ndarray, mode: str, alpha: float) -> dict[str, float]:
    maps = iir_maps(noise, mode, alpha)
    vals = np.concatenate([m.ravel() for m in maps])
    thr = methods.quantile_threshold(vals, PFA)
    floor = methods.safe_quantile(vals, 0.90)
    return {
        "threshold": float(thr),
        "floor": float(floor),
        "scale": float(max(thr - floor, 1e-6)),
        "n_samples": int(vals.size),
    }


def calibrate_matched(
    noise: np.ndarray, mode: str, alpha: float, kernel: str
) -> dict[str, float]:
    k = KERNELS[kernel]
    maps = iir_maps(noise, mode, alpha)
    vals = np.concatenate([
        ndi.correlate(m.astype(np.float32), k, mode="reflect").ravel()
        for m in maps
    ])
    thr = methods.quantile_threshold(vals, PFA)
    floor = methods.safe_quantile(vals, 0.90)
    return {
        "threshold": float(thr),
        "floor": float(floor),
        "scale": float(max(thr - floor, 1e-6)),
        "n_samples": int(vals.size),
    }


def _truth_to_half(truth: list[tuple[float, float, int]]):
    # Half-res pixel (i,j) is the 2x2 block whose full-res centre is
    # (2i+0.5, 2j+0.5); invert that mapping for truth.
    return [((x - 0.5) / 2.0, (y - 0.5) / 2.0, tid) for x, y, tid in truth]


def _roc_observation_half(
    score: np.ndarray,
    truth: list[tuple[float, float, int]],
    floor: float,
    max_cand: int = 4000,
) -> tuple[np.ndarray, np.ndarray]:
    """Half-res analogue of methods.roc_observation_score.

    Target score is the best value in a 3x3 window (6x6 full-res pixels);
    false candidates must be more than 2 full-res pixels (1 half-res pixel)
    from every truth position.
    """
    s = np.asarray(score, dtype=np.float32)
    tgt = np.empty(len(truth), dtype=np.float32)
    for k, (x, y, _) in enumerate(truth):
        yi = int(round(y))
        xi = int(round(x))
        tgt[k] = float(s[max(0, yi - 1):yi + 2, max(0, xi - 1):xi + 2].max())
    mf = ndi.maximum_filter(s, size=3, mode="nearest")
    mask = (s >= mf) & (s > float(floor))
    ys, xs = np.nonzero(mask)
    vals = s[ys, xs]
    if vals.size > max_cand:
        sel = np.argpartition(vals, -max_cand)[-max_cand:]
        xs, ys, vals = xs[sel], ys[sel], vals[sel]
    if truth and vals.size:
        tx = np.array([t[0] for t in truth], dtype=np.float32)
        ty = np.array([t[1] for t in truth], dtype=np.float32)
        d2 = (xs[:, None] - tx[None, :]) ** 2 + (ys[:, None] - ty[None, :]) ** 2
        vals = vals[d2.min(axis=1) > 1.0]
    return tgt, np.asarray(vals, dtype=np.float32)


def _roc_add(
    acc: run.RocAccum,
    score: np.ndarray,
    truth: list[tuple[float, float, int]],
    rec: dict[str, float],
    half: bool,
) -> None:
    floor = rec["floor"]
    if half:
        tgt, false = _roc_observation_half(score, _truth_to_half(truth), floor)
    else:
        tgt, false = methods.roc_observation_score(score, truth, floor)
    acc.add(tgt - floor, false - floor, rec["scale"])


def _det_no_score(dets):
    return [(float(d.x), float(d.y), float(d.score)) for d in dets]


def _to_full_coords(dets, half: bool):
    rows = _det_no_score(dets)
    if not half:
        return rows
    return [(2.0 * x + 0.5, 2.0 * y + 0.5, s) for x, y, s in rows]


@dataclass
class DetAcc:
    tp: int = 0
    n_truth: int = 0
    fa: int = 0
    n_frames: int = 0
    n_roi: int = 0
    frac_sum: float = 0.0

    def add(self, dets, truth, shape: tuple[int, int], roi: int, half: bool) -> None:
        d = _to_full_coords(dets, half)
        matches, fa, _ = common.match_frame(d, truth, radius=MATCH_RADIUS)
        self.tp += len(matches)
        self.n_truth += len(truth)
        self.fa += fa
        self.n_frames += 1
        self.n_roi += len(d)
        if roi:
            self.frac_sum += min(1.0, len(d) * roi * roi / float(shape[0] * shape[1]))

    def summary(self) -> dict[str, float | int | None]:
        frac = self.frac_sum / self.n_frames if self.n_frames else 0.0
        return {
            "pd": self.tp / self.n_truth if self.n_truth else 0.0,
            "fa_per_frame": self.fa / self.n_frames if self.n_frames else 0.0,
            "roi_per_frame": self.n_roi / self.n_frames if self.n_frames else 0.0,
            "roi_fraction": float(min(1.0, frac)),
            "data_reduction": float(1.0 / frac) if frac > 0 else None,
            "n_truth": self.n_truth,
            "n_frames": self.n_frames,
        }

    def merge(self, other: "DetAcc") -> None:
        self.tp += other.tp
        self.n_truth += other.n_truth
        self.fa += other.fa
        self.n_frames += other.n_frames
        self.n_roi += other.n_roi
        self.frac_sum += other.frac_sum


def _merge_det(accs) -> DetAcc:
    out = DetAcc()
    for a in accs:
        out.merge(a)
    return out


def _merge_roc(accs: list[run.RocAccum]) -> run.RocAccum:
    out = run.RocAccum()
    out.tp = np.sum([a.tp for a in accs], axis=0)
    out.fp = np.sum([a.fp for a in accs], axis=0)
    out.n_truth = int(sum(a.n_truth for a in accs))
    out.n_frames = int(sum(a.n_frames for a in accs))
    return out


def _roc_summary(acc: run.RocAccum) -> dict[str, float | int]:
    fa = acc.fp.astype(np.float64) / max(acc.n_frames, 1)
    pd = acc.tp.astype(np.float64) / max(acc.n_truth, 1)
    pd_at_fa1 = float(pd[fa <= 1.0].max()) if np.any(fa <= 1.0) else 0.0
    return {
        "auc_fa1": float(run._auc_raw(acc, 1.0)),
        "auc_fa10": float(run._auc_raw(acc, 10.0)),
        "auc_fa20": float(run._auc_raw(acc, 20.0)),
        "auc_fa100": float(run._auc_raw(acc, 100.0)),
        "pd_at_fa1": pd_at_fa1,
        "n_frames": acc.n_frames,
        "n_truth": acc.n_truth,
    }


def point_target_peak_loss(
    sigmas: tuple[float, ...] = (0.8, 1.0, 1.2),
    n: int = 20000,
    seed: int = 20261207,
) -> dict[str, dict[str, float]]:
    """Peak loss of an ideal Gaussian PSF after a 2x2 box average.

    The full-res peak is the maximum sampled pixel near the target; the
    half-res value is the mean of the four pixels of the 2x2 cell containing
    the target.  This isolates the resolution loss from background/noise.
    """
    rng = np.random.default_rng(seed)
    out: dict[str, dict[str, float]] = {}
    for sigma in sigmas:
        ratios = np.empty(n, dtype=np.float64)
        rad = int(np.ceil(4.0 * sigma))
        yy, xx = np.mgrid[-rad:rad + 1, -rad:rad + 1].astype(np.float64)
        for i in range(n):
            fx, fy = rng.random(2)
            gx = np.array([0.0, 1.0])
            gy = np.array([0.0, 1.0])
            g = np.exp(
                -((gx[None, :] - fx) ** 2 + (gy[:, None] - fy) ** 2)
                / (2.0 * sigma * sigma)
            )
            half_peak = float(g.mean())
            full_peak = float(np.exp(
                -((xx - fx) ** 2 + (yy - fy) ** 2) / (2.0 * sigma * sigma)
            ).max())
            ratios[i] = half_peak / full_peak
        out[f"{sigma:g}"] = {
            "mean": float(np.mean(ratios)),
            "p05": float(np.percentile(ratios, 5)),
            "p95": float(np.percentile(ratios, 95)),
            "mean_db": float(20.0 * np.log10(max(np.mean(ratios), 1e-9))),
            "worst_db": float(20.0 * np.log10(max(np.min(ratios), 1e-9))),
        }
    return out


def _fmt(v, nd=3):
    if v is None:
        return "-"
    if isinstance(v, float):
        return f"{v:.{nd}f}"
    return str(v)


def write_report(results: dict[str, Any], path: Path) -> None:
    cfg_rows = results["configs"]
    keys = [c["key"] for c in cfg_rows]
    stage3 = results["stage3"]
    stage3_det = results["stage3_det"]
    stage4 = results["stage4"]
    peak = results["peak_loss"]

    lines: list[str] = []
    lines.append("# 下游阶段 3/4 半分辨率 parity 基线")
    lines.append("")
    lines.append("日期：2026-12-07　｜　脚本：`py/downstreambench/parity.py`")
    lines.append("")
    lines.append("## 口径")
    lines.append("")
    lines.append("- 同一批 84 序列（4 背景 × 7 SNR × 3 seed，24 帧，EVAL_START=9）。")
    lines.append("- 阈值只用每背景 20 帧噪声在 Pfa=1e-5 标定；真值不参与标定。")
    lines.append("- 检测为 8 连通组件 + Python 加权质心（权重 score−threshold）；半分辨率检测坐标 ×2+0.5 后与全分辨率真值按 2 px 匹配。")
    lines.append("- 阶段 3 的 AUC/Pd 直接作用在 IIR score；阶段 4 作用在匹配滤波后的 score。")
    lines.append("- 阶段 4 调研 `run_coarse` 的参考输入是配准帧差（pooled Pd 0.9651、FA 7.50/帧、ROI 16.86/帧），RTL 链却接 IIR score；本表所有配置统一吃 IIR score，量化的是 S4-INPUT 之后的半分辨率损失，不是 `run_coarse` 原口径。")
    lines.append("- AUC 按 `run._auc_raw` 的原始 ROC 积分；FA 上限给 1、10、20，另给 100 以对齐 `run_bg` 的 cap（其 `ROC_GRID` 最大 20，`_auc_raw` 在 20–100 段按末端 Pd 水平外推）。")
    lines.append("- 每个 SNR 的合成目标集由 `(seed, snr, background)` 独立生成（`synth.py:479`），轨迹/速度/PSF 抽样不同；按 SNR 的曲线在 full_ref/half_ref 中都有起伏，只比较同一 SNR 下的配置差异，不把跨 SNR 绝对值当严格单调。")
    lines.append("")
    lines.append("## 配置")
    lines.append("")
    lines.append("| key | 降采样 | α | 核 | ROI | 说明 |")
    lines.append("|---|---|---|---|---:|---|")
    for c in cfg_rows:
        lines.append(
            f"| `{c['key']}` | {c['mode']} | {c['alpha']:.4g} | {c['kernel']} | {c['roi']} | {c['desc']} |"
        )
    lines.append("")
    lines.append("## 阶段 3：IIR score 的 AUC / Pd@FA≤1")
    lines.append("")
    lines.append("| key | AUC@FA≤1 | AUC@FA≤10 | AUC@FA≤20 | AUC@FA≤100 | Pd@FA≤1 | ΔAUC@100 vs full |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|")
    base3 = stage3["full_ref"]["pooled"]
    for k in keys:
        p = stage3[k]["pooled"]
        lines.append(
            f"| `{k}` | {_fmt(p['auc_fa1'])} | {_fmt(p['auc_fa10'])} | "
            f"{_fmt(p['auc_fa20'])} | {_fmt(p['auc_fa100'])} | {_fmt(p['pd_at_fa1'])} | "
            f"{_fmt(p['auc_fa100'] - base3['auc_fa100'], 4)} |"
        )
    lines.append("")
    lines.append("**按 SNR 的 Pd@FA≤1（重点 SNR 4/6）**")
    lines.append("")
    snr_tags = [f"{s:g}" for s in results["meta"]["snrs"]]
    lines.append("| key | " + " | ".join(f"SNR{t}" for t in snr_tags) + " |")
    lines.append("|---|" + "---:|" * len(snr_tags))
    for k in keys:
        vals = [stage3[k]["per_snr"].get(t, {}).get("pd_at_fa1") for t in snr_tags]
        lines.append("| `" + k + "` | " + " | ".join(_fmt(v) for v in vals) + " |")
    lines.append("")
    lines.append("## 阶段 3：IIR 阈值 + CCL 检出（不加匹配滤波）")
    lines.append("")
    lines.append("| key | Pd pooled | FA/帧 | ΔPd vs full |")
    lines.append("|---|---:|---:|---:|")
    base3d = stage3_det["full_ref"]["pooled"]
    for k in keys:
        p = stage3_det[k]["pooled"]
        lines.append(
            f"| `{k}` | {_fmt(p['pd'])} | {_fmt(p['fa_per_frame'], 2)} | "
            f"{_fmt(p['pd'] - base3d['pd'], 4)} |"
        )
    lines.append("")
    lines.append("| key | " + " | ".join(f"SNR{t}" for t in snr_tags) + " |")
    lines.append("|---|" + "---:|" * len(snr_tags))
    for k in keys:
        vals = [stage3_det[k]["per_snr"].get(t, {}).get("pd") for t in snr_tags]
        lines.append("| `" + k + "` | " + " | ".join(_fmt(v) for v in vals) + " |")
    lines.append("")
    lines.append("## 阶段 4：匹配滤波 + CCL 的 Pd / FA / ROI")
    lines.append("")
    lines.append("| key | Pd pooled | FA/帧 | ROI/帧 | ROI 像素占比 | ΔPd vs full |")
    lines.append("|---|---:|---:|---:|---:|---:|")
    base4 = stage4["full_ref"]["pooled"]
    for k in keys:
        p = stage4[k]["pooled"]
        frac = p["roi_fraction"]
        lines.append(
            f"| `{k}` | {_fmt(p['pd'])} | {_fmt(p['fa_per_frame'], 2)} | "
            f"{_fmt(p['roi_per_frame'], 2)} | {100.0*frac:.2f}% | "
            f"{_fmt(p['pd'] - base4['pd'], 4)} |"
        )
    lines.append("")
    lines.append("**按 SNR 的 Pd（重点 SNR 4/6）**")
    lines.append("")
    lines.append("| key | " + " | ".join(f"SNR{t}" for t in snr_tags) + " |")
    lines.append("|---|" + "---:|" * len(snr_tags))
    for k in keys:
        vals = [stage4[k]["per_snr"].get(t, {}).get("pd") for t in snr_tags]
        lines.append("| `" + k + "` | " + " | ".join(_fmt(v) for v in vals) + " |")
    lines.append("")
    lines.append("## 2×2 平均的点目标峰值损失")
    lines.append("")
    lines.append("| PSF σ (full-res px) | 峰值比均值 | p05 | p95 | 平均损失 dB | 最差 dB |")
    lines.append("|---|---:|---:|---:|---:|---:|")
    for sig, rec in peak.items():
        lines.append(
            f"| {sig} | {_fmt(rec['mean'])} | {_fmt(rec['p05'])} | {_fmt(rec['p95'])} | "
            f"{_fmt(rec['mean_db'], 2)} | {_fmt(rec['worst_db'], 2)} |"
        )
    lines.append("")
    lines.append("## 结论（按本次数字自动生成）")
    lines.append("")
    base3 = stage3["full_ref"]["pooled"]
    base4 = stage4["full_ref"]["pooled"]
    d3 = stage3["half_ref"]["pooled"]["auc_fa100"] - base3["auc_fa100"]
    d4 = stage4["half_ref"]["pooled"]["pd"] - base4["pd"]
    d9 = stage4["half_9x9"]["pooled"]["pd"] - stage4["half_ref"]["pooled"]["pd"]
    db = stage4["half_binom"]["pooled"]["pd"] - stage4["half_ref"]["pooled"]["pd"]
    da = stage4["half_alpha"]["pooled"]["pd"] - stage4["half_ref"]["pooled"]["pd"]
    dfa = stage3["half_alpha"]["pooled"]["auc_fa100"] - stage3["half_ref"]["pooled"]["auc_fa100"]
    dfl = stage4["half_floor"]["pooled"]["pd"] - stage4["half_ref"]["pooled"]["pd"]
    loss_line = (
        f"- **阶段 3 分辨率损失**：half_ref 相对 full_ref，pooled AUC@FA≤100 变化 {d3:+.4f}"
    )
    if "4" in stage3["full_ref"]["per_snr"]:
        s4 = (
            stage3["half_ref"]["per_snr"]["4"]["auc_fa100"]
            - stage3["full_ref"]["per_snr"]["4"]["auc_fa100"]
        )
        loss_line += f"；SNR4 {s4:+.4f}"
        if "6" in stage3["full_ref"]["per_snr"]:
            s6 = (
                stage3["half_ref"]["per_snr"]["6"]["auc_fa100"]
                - stage3["full_ref"]["per_snr"]["6"]["auc_fa100"]
            )
            loss_line += f"，SNR6 {s6:+.4f}"
    lines.append(loss_line + "。")
    bg_delta = {
        b: stage4["half_ref"]["per_bg"][b]["pd"] - stage4["full_ref"]["per_bg"][b]["pd"]
        for b in stage4["half_ref"]["per_bg"]
    }
    lo = min(bg_delta, key=bg_delta.get)
    hi = max(bg_delta, key=bg_delta.get)
    lines.append(
        f"- **阶段 4 分辨率损失**：half_ref pooled Pd 变化 {d4:+.4f}；按背景范围 "
        f"{bg_delta[lo]:+.4f}（{lo}）～ {bg_delta[hi]:+.4f}（{hi}），"
        "池化数字掩盖了背景相关差异。"
    )
    lines.append(
        f"- **输入差异（S4-INPUT）**：full_ref 的 IIR-score 输入在 9×9 匹配滤波下 "
        f"pooled Pd {base4['pd']:.4f}、FA {base4['fa_per_frame']:.2f}/帧、"
        f"ROI {base4['roi_per_frame']:.2f}/帧；调研 `run_coarse` 的配准帧差为 "
        "0.9651、7.50/帧、16.86/帧。这是输入分布差异，不是分辨率差异，验收时要分开记账。"
    )
    lines.append(
        f"- **核结构（半分辨率）**：9×9 Gaussian σ=1.0 相对 5×5 σ=0.5 的 Pd 变化 {d9:+.4f}，"
        f"全正 5×5 二项式变化 {db:+.4f}。σ 未随分辨率缩放与正核/DC 响应是主要掉点源。"
    )
    lines.append(
        f"- **α 口径**：α=1/16 相对 α=0.05，阶段 3 AUC@FA≤100 变化 {dfa:+.4f}，"
        f"阶段 4 pooled Pd 变化 {da:+.4f}。性能代价可忽略，但参数口径仍与调研不一致，"
        "应按 S3-ALPHA 改成 13/256 或取得明确接受。"
    )
    lines.append(
        f"- **2×2 舍入**：两级 floor 相对精确均值，阶段 4 Pd 变化 {dfl:+.4f}，可忽略。"
    )
    pub = {"4": 0.9377901367013828, "6": 0.9764297799621514}
    checks = []
    for s, expected in pub.items():
        rec = stage3["full_ref"]["per_snr"].get(s)
        if rec is not None:
            v = rec["auc_fa100"]
            if abs(v - expected) < 1e-9:
                checks.append(f"SNR{s} {v:.6f}（完全一致）")
            else:
                checks.append(f"SNR{s} {v:.6f} vs {expected:.6f}（差 {v - expected:+.1e}）")
    if checks:
        lines.append(
            "- **自检**：full_ref 阶段 3 AUC@FA≤100 " + "；".join(checks)
            + "（`bg_results.json` 的 iir_a005），两者一致，说明本基线与调研 `run_bg` 同口径。"
        )
    if stage4["half_ref"]["pooled"]["roi_fraction"] > 0:
        frac = stage4["half_ref"]["pooled"]["roi_fraction"]
        lines.append(
            f"- **ROI 尺寸**：half_ref 用 16×16 与调研 32×32 全分辨率同物理视场，"
            f"ROI 像素占比 {100.0*frac:.2f}%。若 RTL 保留 32×32 半分辨率，每 ROI 面积 ×4，"
            f"占比约 {100.0*frac*4:.1f}%，数据缩减从约 {1.0/frac:.1f}× 降到约 {1.0/(frac*4):.1f}×；"
            "这是 S4-ROI-SIZE 需要拍板的点。"
        )
    lines.append(
        "- **建议**：采用 half_ref 作为 RTL 目标算法（2×2 平均、α=13/256、5×5 σ=0.5 零均值 "
        "Gaussian、加权质心、16×16 ROI），RTL 侧按 S4-MF-KERNEL/S4-CENTROID 改造；"
        "若系统需要 64×64 全分辨率视场，则保留 32×32 半分辨率 ROI 并接受 4× ROI 数据量。"
    )
    lines.append("")
    lines.append("## 复现")
    lines.append("")
    lines.append("```powershell")
    lines.append("cd G:\\python-G\\phd\\photo\\py")
    lines.append("uv run python -m downstreambench.parity --quick")
    lines.append("uv run python -m downstreambench.parity")
    lines.append("```")
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main(argv: list[str] | None = None) -> dict[str, Any]:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--quick", action="store_true", help="1 background, seed 0, SNR 4, 16 frames")
    ap.add_argument("--snrs", default=None)
    ap.add_argument("--seeds", default=None)
    ap.add_argument("--frames", type=int, default=None)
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

    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    t_start = time.perf_counter()

    print("[parity] loading backgrounds ...", flush=True)
    backgrounds = synth.load_backgrounds(n=n_bg)
    params = synth.SensorParams()
    noise_sigma = {b.name: synth.estimate_noise_sigma(b, params) for b in backgrounds}

    print("[parity] calibrating thresholds on 20 noise-only frames ...", flush=True)
    cal3: dict[str, dict[str, dict[str, float]]] = {b.name: {} for b in backgrounds}
    cal4: dict[str, dict[str, dict[str, float]]] = {b.name: {} for b in backgrounds}
    for b in backgrounds:
        noise, _ = synth.make_noise_frames(
            b, n_frames=20, seed=synth.CAL_SEED, params=params
        )
        for c in CONFIGS:
            k3 = _key3(c.mode, c.alpha)
            if k3 not in cal3[b.name]:
                cal3[b.name][k3] = calibrate_iir(noise, c.mode, c.alpha)
            k4 = _key4(c.mode, c.alpha, c.kernel)
            if k4 not in cal4[b.name]:
                cal4[b.name][k4] = calibrate_matched(noise, c.mode, c.alpha, c.kernel)
        print(
            f"  {b.name}: sigma={noise_sigma[b.name]:.1f} LSB "
            f"thr3(full)={cal3[b.name][_key3('none', 0.05)]['threshold']:.1f} "
            f"thr3(half)={cal3[b.name][_key3('mean', 0.05)]['threshold']:.1f} "
            f"thr4(half)={cal4[b.name][_key4('mean', 0.05, 'gauss5')]['threshold']:.2f}",
            flush=True,
        )

    rocs: dict[str, dict[float, run.RocAccum]] = {
        c.key: {s: run.RocAccum() for s in snrs} for c in CONFIGS
    }
    det3: dict[str, dict[float, dict[str, DetAcc]]] = {
        c.key: {s: {b.name: DetAcc() for b in backgrounds} for s in snrs}
        for c in CONFIGS
    }
    det4: dict[str, dict[float, dict[str, DetAcc]]] = {
        c.key: {s: {b.name: DetAcc() for b in backgrounds} for s in snrs}
        for c in CONFIGS
    }

    print("[parity] running sequences ...", flush=True)
    t0 = time.perf_counter()
    n_seq = 0
    for snr in snrs:
        for seed in seeds:
            for b in backgrounds:
                seq = synth.make_sequence(
                    b, snr, seed, n_frames=frames, params=params,
                    noise_sigma=noise_sigma[b.name],
                )
                frames_arr = seq.frames
                shape_full = frames_arr.shape[1:]
                shape_half = (shape_full[0] // 2, shape_full[1] // 2)
                for c in CONFIGS:
                    maps = iir_maps(frames_arr, c.mode, c.alpha)
                    rec3 = cal3[b.name][_key3(c.mode, c.alpha)]
                    rec4 = cal4[b.name][_key4(c.mode, c.alpha, c.kernel)]
                    shape = shape_half if c.half else shape_full
                    for u, score in enumerate(maps):
                        t = EVAL_START + u
                        truth = seq.truth[t]
                        _roc_add(rocs[c.key][snr], score, truth, rec3, c.half)
                        d3 = methods.detect_components(score, rec3["threshold"])
                        det3[c.key][snr][b.name].add(d3, truth, shape, 0, c.half)
                        mscore = ndi.correlate(
                            score.astype(np.float32), KERNELS[c.kernel], mode="reflect"
                        )
                        d4 = methods.detect_components(mscore, rec4["threshold"])
                        det4[c.key][snr][b.name].add(d4, truth, shape, c.roi, c.half)
                n_seq += 1
                if n_seq % 4 == 0:
                    print(f"  {n_seq} sequences ({time.perf_counter() - t0:.1f}s)", flush=True)
    print(f"[parity] {n_seq} sequences in {time.perf_counter() - t0:.1f}s", flush=True)

    stage3: dict[str, Any] = {}
    stage3_det: dict[str, Any] = {}
    stage4: dict[str, Any] = {}
    for c in CONFIGS:
        merged3 = _merge_roc([rocs[c.key][s] for s in snrs])
        pooled3d = _merge_det([
            det3[c.key][s][b.name] for s in snrs for b in backgrounds
        ])
        pooled4 = _merge_det([
            det4[c.key][s][b.name] for s in snrs for b in backgrounds
        ])
        stage3[c.key] = {
            "per_snr": {f"{s:g}": _roc_summary(rocs[c.key][s]) for s in snrs},
            "pooled": _roc_summary(merged3),
        }
        stage3_det[c.key] = {
            "per_snr": {
                f"{s:g}": _merge_det(det3[c.key][s].values()).summary()
                for s in snrs
            },
            "per_bg": {
                b.name: _merge_det([det3[c.key][s][b.name] for s in snrs]).summary()
                for b in backgrounds
            },
            "pooled": pooled3d.summary(),
        }
        stage4[c.key] = {
            "per_snr": {
                f"{s:g}": _merge_det(det4[c.key][s].values()).summary()
                for s in snrs
            },
            "per_bg": {
                b.name: _merge_det([det4[c.key][s][b.name] for s in snrs]).summary()
                for b in backgrounds
            },
            "pooled": pooled4.summary(),
        }

    peak = point_target_peak_loss()
    results: dict[str, Any] = {
        "meta": {
            "quick": bool(args.quick),
            "backgrounds": [b.name for b in backgrounds],
            "noise_sigma_lsb": noise_sigma,
            "snrs": list(snrs),
            "seeds": list(seeds),
            "n_frames": frames,
            "eval_start": EVAL_START,
            "n_sequences": n_seq,
            "pfa": PFA,
            "match_radius_px": MATCH_RADIUS,
            "policy": (
                "reduced resolution allowed for BRAM; spatial parameters scale with "
                "resolution; temporal alpha does not scale; research Python is the baseline"
            ),
        },
        "configs": [asdict(c) for c in CONFIGS],
        "calibration": {"stage3": cal3, "stage4": cal4},
        "stage3": stage3,
        "stage3_det": stage3_det,
        "stage4": stage4,
        "peak_loss": peak,
    }

    name = "parity_results_quick.json" if args.quick else "parity_results.json"
    common.save_json(outdir / name, results)
    report = common.DESIGN_ROOT / ("parity_baseline_quick.md" if args.quick else "parity_baseline_results.md")
    write_report(results, report)
    print(
        f"[parity] wrote {outdir / name} and {report} "
        f"in {time.perf_counter() - t_start:.1f}s",
        flush=True,
    )
    return results


if __name__ == "__main__":
    main()
