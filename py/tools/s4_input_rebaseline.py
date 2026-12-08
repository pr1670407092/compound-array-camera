"""S4-INPUT rebaseline: research stage-4 detectors on the RTL-identical input.

The stage-4 research benchmark (``downstreambench.run_coarse``) selects
detectors on the *registered frame difference*.  The RTL chain instead feeds
the detectors with the causal IIR background-difference score
(2x2 floor average -> alpha=13/256 -> 8-frame warm-up).  This tool closes that
caliber gap: it runs all seven research detectors on exactly the RTL input,
at half resolution, with resolution-scaled spatial parameters.

Input transform (float equivalent of the RTL chain):
  2x2 floor average (two shifted averages, as ``ds_downsample2``)
  -> causal IIR with alpha = 13/256 = 0.05078125
  -> background write-through for the first 8 frames
  -> score output from t = EVAL_START (9) on.

Thresholds: per background, 20 noise-only frames processed through the same
transform, Pfa = 1e-5 (dual: 1e-2 / 1e-4); truth is never used.

Detection: 8-connected components with float weighted centroids
(score - threshold).  The top-4 column uses ``detect_components_np``
(sorted by peak, then area) for the reference candidate budget.

Usage (from py/):
  uv run python -m tools.s4_input_rebaseline --quick
  uv run python -m tools.s4_input_rebaseline
"""

from __future__ import annotations

import argparse
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from scipy import ndimage as ndi

from downstreambench import coarse, common, parity
from golden.downstream_ref import detect_components_np
from tools.downstream_parity import iir_warm8_float
from trackbench import methods, synth

ROOT = Path(__file__).resolve().parents[1]
PFA = 1e-5
EVAL_START = synth.EVAL_START
MATCH_RADIUS = 2.0  # half-resolution pixels (task caliber)
ALPHA = 13.0 / 256.0
WARMUP = 8
CAL_FRAMES = 20
ROI_REF = 16
ROI_DEPLOY = 32
K5 = parity.KERNELS["gauss5"]

SCALED_WINDOWS = {
    "global": "no spatial kernel (IIR score)",
    "dual": "no spatial kernel (IIR score, low/high thresholds)",
    "ca_cfar": "7x7 window / 3x3 guard (full-res 15x15 / 5x5 scaled by 1/2)",
    "os_cfar": "7x7, 75th percentile (full-res 15x15 scaled)",
    "tophat": "5x5 (full-res 9x9 scaled)",
    "matched": "5x5 zero-mean Gaussian sigma=0.5 (full-res 9x9 sigma=1 scaled)",
    "localmax": "no spatial kernel (3x3 local maxima)",
}

KEYS = coarse.METHOD_KEYS


def detector_score(key: str, score: np.ndarray) -> np.ndarray:
    """Resolution-scaled research detector score on an IIR score map."""
    if key in ("global", "dual", "localmax"):
        return np.asarray(score, dtype=np.float32)
    if key == "ca_cfar":
        return coarse.ca_cfar_score(score, size=7, guard=3)
    if key == "os_cfar":
        return coarse.os_cfar_score(score, size=7)
    if key == "tophat":
        return methods.tophat_score(score, size=5)
    if key == "matched":
        return methods.matched_score(score, kernel=K5)
    raise ValueError(f"unknown method {key!r}")


def _concat(maps: list[np.ndarray]) -> np.ndarray:
    return np.concatenate([np.asarray(m, dtype=np.float64).ravel() for m in maps])


def calibrate_background(noise: np.ndarray) -> dict[str, Any]:
    """Per-detector Pfa thresholds from noise frames through the RTL input."""
    maps = iir_warm8_float(noise, ALPHA, mode="floor", warmup=WARMUP, start=EVAL_START)
    vals = _concat(maps)
    thr: dict[str, dict[str, float]] = {
        "global": {"thr": methods.quantile_threshold(vals, PFA)},
        "dual": {
            "low": methods.quantile_threshold(vals, coarse.PFA_LOW),
            "high": methods.quantile_threshold(vals, coarse.PFA_HIGH),
        },
        "localmax": {"thr": methods.quantile_threshold(vals, PFA)},
    }
    samples = {"diff": int(vals.size)}
    for key in ("ca_cfar", "os_cfar", "tophat", "matched"):
        s = _concat([detector_score(key, m) for m in maps])
        thr[key] = {"thr": methods.quantile_threshold(s, PFA)}
        samples[key] = int(s.size)
    # OS-CFAR diagnostic: the 7x7 signed 75th percentile can approach zero, so
    # the normalised score's extreme Pfa quantile is set by near-zero denominators.
    local_p75 = [
        ndi.percentile_filter(np.asarray(m, dtype=np.float32), 75.0, size=7, mode="reflect")
        for m in maps
    ]
    os_diag = {
        "min_local_p75": float(min(float(p.min()) for p in local_p75)),
        "n_pixels_local_p75_lt_1": int(
            sum(int(np.count_nonzero(p < 1.0)) for p in local_p75)
        ),
        "n_pixels_total": int(sum(p.size for p in local_p75)),
    }
    return {
        "n_noise_frames": int(len(noise)),
        "n_score_maps": int(len(maps)),
        "samples": samples,
        "thresholds": thr,
        "os_cfar_diag": os_diag,
    }


def _localmax_topk(score: np.ndarray, thresh: float, k: int = 4) -> list[tuple]:
    """Top-k 3x3 local-maximum components, ranked by peak then area.

    Same statistics and weighted-centroid convention as
    ``detect_components_np``; only the candidate mask differs (local maxima
    instead of the full threshold mask), preserving the localmax detector.
    """
    s = np.asarray(score, dtype=np.float64)
    mf = ndi.maximum_filter(s, size=3, mode="nearest")
    mask = (s >= mf) & (s > float(thresh))
    if not mask.any():
        return []
    lab, n = ndi.label(mask, structure=np.ones((3, 3), dtype=np.int8))
    if n == 0:
        return []
    flat = lab.ravel()
    w = np.where(mask, s - float(thresh), 0.0)
    wf = w.ravel()
    area = np.bincount(flat, minlength=n + 1)[1:]
    sw = np.bincount(flat, weights=wf, minlength=n + 1)[1:]
    yy, xx = np.indices(s.shape)
    sx = np.bincount(flat, weights=wf * xx.ravel(), minlength=n + 1)[1:]
    sy = np.bincount(flat, weights=wf * yy.ravel(), minlength=n + 1)[1:]
    peak = ndi.maximum(s, lab, index=np.arange(1, n + 1))
    comps: list[tuple[float, float, float, int, int]] = []
    for i in range(n):
        if area[i] <= 0:
            continue
        if sw[i] > 0:
            cx, cy = float(sx[i] / sw[i]), float(sy[i] / sw[i])
        else:
            cy, cx = ndi.center_of_mass(mask, lab, i + 1)
            cx, cy = float(cx), float(cy)
        comps.append((cx, cy, float(peak[i]), int(area[i]), i + 1))
    comps.sort(key=lambda c: (-c[2], -c[3], c[4]))
    return comps[:k]


def top4_dets(key: str, score: np.ndarray, th: dict[str, float]):
    """Top-4 reference candidates (peak desc, then area desc)."""
    if key == "localmax":
        return _localmax_topk(score, th["thr"], k=4)
    if key == "dual":
        comps = detect_components_np(
            score, th["low"], top_k=None, integer_centroid=False
        )
        comps = [c for c in comps if c[2] >= float(th["high"])]
        return comps[:4]
    return detect_components_np(score, th["thr"], top_k=4, integer_centroid=False)


def uncapped_dets(key: str, score: np.ndarray, th: dict[str, float]):
    """All detections at the operating threshold (research convention)."""
    return coarse.detect(key, score, th)


@dataclass
class Accum:
    tp: int = 0
    n_truth: int = 0
    fa: int = 0
    n_frames: int = 0
    n_roi: int = 0
    frac16: float = 0.0
    frac32: float = 0.0
    radius: float = MATCH_RADIUS

    def add(self, dets, truth_half, shape: tuple[int, int]) -> None:
        matches, fa, _ = common.match_frame(dets, truth_half, radius=self.radius)
        n_roi = len(common.det_array(dets))
        self.tp += len(matches)
        self.n_truth += len(truth_half)
        self.fa += fa
        self.n_frames += 1
        self.n_roi += n_roi
        self.frac16 += coarse.roi_fraction(n_roi, shape, ROI_REF)
        self.frac32 += coarse.roi_fraction(n_roi, shape, ROI_DEPLOY)

    def merge(self, other: "Accum") -> None:
        self.tp += other.tp
        self.n_truth += other.n_truth
        self.fa += other.fa
        self.n_frames += other.n_frames
        self.n_roi += other.n_roi
        self.frac16 += other.frac16
        self.frac32 += other.frac32

    def summary(self) -> dict[str, Any]:
        nf = max(self.n_frames, 1)
        return {
            "pd": self.tp / self.n_truth if self.n_truth else 0.0,
            "fa_per_frame": self.fa / nf,
            "roi_per_frame": self.n_roi / nf,
            "roi_fraction_16": float(min(1.0, self.frac16 / nf)),
            "roi_fraction_32": float(min(1.0, self.frac32 / nf)),
            "data_reduction_16": (
                float(nf / self.frac16) if self.frac16 > 0 else None
            ),
            "data_reduction_32": (
                float(nf / self.frac32) if self.frac32 > 0 else None
            ),
            "n_truth": self.n_truth,
            "n_frames": self.n_frames,
        }


def _merge(accs: list[Accum]) -> Accum:
    out = Accum()
    for a in accs:
        out.merge(a)
    return out


def _rank(results: dict[str, Any], cap: str) -> list[str]:
    return sorted(
        KEYS,
        key=lambda k: (
            -results[k][cap]["pooled"]["pd"],
            results[k][cap]["pooled"]["fa_per_frame"],
        ),
    )


def _fmt(v, nd=4) -> str:
    if v is None:
        return "-"
    if isinstance(v, float):
        return f"{v:.{nd}f}"
    return str(v)


def _delta(v) -> str:
    return "—" if v is None else f"{v:+.4f}"


def write_report(results: dict[str, Any], path: Path) -> None:
    meta = results["meta"]
    cal = results["calibration"]
    res = results["results"]
    rank4 = results["ranking"]["top4"]
    ranku = results["ranking"]["uncapped"]
    deco = results["decomposition"]
    matched = res["matched"]

    lines: list[str] = []
    lines.append("# S4-INPUT：研究检测器在 RTL 同口径 IIR 输入上的复查")
    lines.append("")
    lines.append("日期：2026-12-07　｜　脚本：`py/tools/s4_input_rebaseline.py`")
    lines.append("")
    lines.append("## 口径")
    lines.append("")
    lines.append(
        f"- 同一批 **{meta['n_sequences']} 序列**（{len(meta['backgrounds'])} 背景 × "
        f"{len(meta['snrs'])} SNR × {len(meta['seeds'])} seed，{meta['n_frames']} 帧，"
        f"EVAL_START={meta['eval_start']}），评价帧 t=9..{meta['n_frames']-1}。"
    )
    lines.append(
        "- 输入与 RTL 同口径：**2×2 floor 平均 → IIR α=13/256（浮点等价）→ 前 8 帧写通 → "
        "t≥9 出分**；这是 `downstream_parity.iir_warm8_float(mode=\"floor\")` 的配置。"
    )
    lines.append(
        "- 阈值只用每背景 20 帧噪声、经同一输入变换后在 Pfa=1e-5 标定；"
        "dual 沿用研究口径的 1e-2/1e-4 双阈值；真值不参与标定。"
    )
    lines.append(
        f"- 半分辨率（256×256）检测：8 连通组件 + float 加权质心（权重 score−threshold）；"
        f"匹配半径 {meta['match_radius_px']:g} 个半分辨率 px，真值按 (x−0.5)/2 映射。"
    )
    lines.append(
        "- top-4 列用 `detect_components_np(top_k=4)`，按 peak、再按 area 排序；"
        "localmax 的 top-4 在局部极大掩膜上按同一 peak/area 规则取前 4（保留其检测语义）。"
    )
    lines.append("- “不设限”列不做候选数截断。")
    lines.append("")
    lines.append("### 空间参数缩放")
    lines.append("")
    lines.append("| 检测器 | 本次半分辨率参数 |")
    lines.append("|---|---|")
    for key in KEYS:
        lines.append(f"| `{key}` | {SCALED_WINDOWS[key]} |")
    lines.append("")
    lines.append("## 分解表：从研究主基准到 RTL 定点")
    lines.append("")
    lines.append("| 步骤 | Pd | 相对上一步 | 来源 |")
    lines.append("|---|---:|---:|---|")
    for row in deco:
        lines.append(
            f"| {row['step']} | {row['pd']:.4f} | {_delta(row['delta'])} | {row['source']} |"
        )
    lines.append("")
    lines.append(
        "注：表中前四段（五个台阶）是同一研究口径下的逐步损失（输入 → 分辨率 → 4 候选上限）；"
        "最后一步的 0.4107 是 **interior 视场**（半分辨率坐标 2..W−3）的 RTL 定点结果，"
        f"与同视场的 half_ref_top4（{deco[-1]['interior_ref']:.4f}）差 "
        f"{deco[-1]['delta_interior']:+.4f}；与全视场 0.4002 相比的差值含视场口径差，"
        "不是纯算术差。"
    )
    lines.append("")
    lines.append("## 本次运行：7 个检测器在 RTL 输入上的指标")
    lines.append("")
    lines.append(
        "| 检测器 | Pd 不设限 | Pd top-4 | FA/帧 不设限 | FA/帧 top-4 | "
        "ROI/帧 不设限 | ROI/帧 top-4 | ROI 占比 16×16 (top-4) | ROI 占比 32×32 (top-4) |"
    )
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
    for key in KEYS:
        u = res[key]["uncapped"]["pooled"]
        t = res[key]["top4"]["pooled"]
        lines.append(
            f"| `{key}` | {u['pd']:.4f} | {t['pd']:.4f} | {u['fa_per_frame']:.2f} | "
            f"{t['fa_per_frame']:.2f} | {u['roi_per_frame']:.2f} | "
            f"{t['roi_per_frame']:.2f} | {100.0*t['roi_fraction_16']:.2f}% | "
            f"{100.0*t['roi_fraction_32']:.2f}% |"
        )
    lines.append("")
    lines.append("**排名（pooled Pd）**")
    lines.append("")
    lines.append("- top-4：" + " > ".join(f"`{k}`" for k in rank4))
    lines.append("- 不设限：" + " > ".join(f"`{k}`" for k in ranku))
    lines.append("")
    lines.append("**按 SNR 的 top-4 Pd**")
    lines.append("")
    snr_tags = [f"{s:g}" for s in meta["snrs"]]
    lines.append("| 检测器 | " + " | ".join(f"SNR{t}" for t in snr_tags) + " |")
    lines.append("|---|" + "---:|" * len(snr_tags))
    for key in KEYS:
        vals = [res[key]["top4"]["per_snr"].get(t, {}).get("pd") for t in snr_tags]
        lines.append("| `" + key + "` | " + " | ".join(_fmt(v) for v in vals) + " |")
    lines.append("")
    if res["os_cfar"]["top4"]["pooled"]["pd"] < 0.05:
        diag = cal[meta["backgrounds"][0]]["os_cfar_diag"]
        ths = [cal[b]["thresholds"]["os_cfar"]["thr"] for b in cal]
        lines.append(
            f"> **OS-CFAR 口径警告**：7×7 有符号 p75 在噪声尾部可接近 0，Pfa=1e-5 极值分位"
            f"由近零分母决定（本次各背景阈值 {min(ths):.0f}–{max(ths):.0f}；首个背景"
            f"局部 p75<1 的像素 {diag['n_pixels_local_p75_lt_1']}/{diag['n_pixels_total']}），"
            "导致该检测器几乎无检出。其排名是窗口缩放到 7×7 后的标定病态，"
            "不应解读为检测器本身优劣；其余 6 个检测器不受影响。"
        )
        lines.append("")
    lines.append("## 结论")
    lines.append("")
    mt = matched["top4"]["pooled"]
    mu = matched["uncapped"]["pooled"]
    lines.append(
        f"- **matched 在 RTL 输入上**：top-4 Pd **{mt['pd']:.4f}**、不设限 Pd "
        f"**{mu['pd']:.4f}**；top-4 排名第 **{rank4.index('matched')+1}**，"
        f"不设限排名第 **{ranku.index('matched')+1}**。"
    )
    if rank4[0] == "matched":
        lines.append(
            "- **选型结论：matched 仍是首选**。RTL 链每帧只取 top-4 候选，"
            "在该预算下 matched 的 Pd 居首，且 top-4 FA/帧处于最低档；"
            "空间参数按分辨率缩放没有翻转研究主基准的结论。"
        )
        if ranku[0] != "matched":
            other = res[ranku[0]]["uncapped"]["pooled"]
            lines.append(
                f"- 不设限口径下 `{ranku[0]}` 的 Pd 比 matched 高 "
                f"{other['pd'] - mu['pd']:+.4f}，但 FA/帧 {other['fa_per_frame']:.2f} vs "
                f"{mu['fa_per_frame']:.2f}、ROI/帧 {other['roi_per_frame']:.2f} vs "
                f"{mu['roi_per_frame']:.2f}；RTL 只取 top-4，故不改变选型。"
            )
        gap4 = mt["pd"] - res[rank4[1]]["top4"]["pooled"]["pd"]
        lines.append(
            f"- top-4 上 matched 对第二名的领先为 {gap4:+.4f}；"
            "较研究主基准（匹配帧差上 0.9651 对 dual 0.9205）明显收窄，"
            "后续若再改窗口或阈值，应重新复核该选型。"
        )
    else:
        lines.append(
            f"- **选型结论：matched 不再领先**，top-4 被 `{rank4[0]}` 超过；"
            "需要重新评估阶段 4 的检测器选型。"
        )
    lines.append(
        f"- 分解表的关键差值：配准帧差→IIR 全分辨率 {_delta(deco[1]['delta'])}"
        f"（输入分布），IIR 全→半分辨率 {_delta(deco[2]['delta'])}（分辨率），"
        f"半分辨率→top-4 {_delta(deco[3]['delta'])}（4 候选上限，最大掉点源），"
        f"→RTL 定点 {_delta(deco[4]['delta'])}（同视场，算术一致性）。"
    )
    lines.append(
        f"- ROI 成本：matched top-4 的 16×16 ROI 像素占比 "
        f"{100.0*mt['roi_fraction_16']:.2f}%；若部署用 32×32 半分辨率 ROI，"
        f"占比 {100.0*mt['roi_fraction_32']:.2f}%。"
    )
    lines.append("")
    lines.append("## 与既有 half_ref 口径的差异")
    lines.append("")
    if meta["match_radius_px"] == 1.0:
        lines.append(
            "- 本次使用 `--match-radius 1`：1 个半分辨率 px = parity.py `half_ref` 的 "
            "**2 个全分辨率 px** 匹配口径，绝对 Pd 与 0.8277/0.4002/0.4018 直接可比。"
        )
    else:
        lines.append(
            "- `parity.py` 的 `half_ref` 把半分辨率检测坐标 ×2+0.5 后与全分辨率真值按 "
            "**2 个全分辨率 px**（=1 个半分辨率 px）匹配；本报告按任务口径用 "
            f"**{meta['match_radius_px']:g} 个半分辨率 px**"
            f"（={2*meta['match_radius_px']:g} 个全分辨率 px），匹配更宽松。"
            "因此本次绝对 Pd 不能与 0.8277/0.4002 直接等号对比；分解表沿用既有 JSON 的原口径数字，"
            "两者只在同一张表内作口径说明，不混算差值。"
        )
    lines.append(
        "- 本次 84 序列的 matched 不设限/top-4 是“研究检测器 + RTL 输入”的组合，"
        "不属于 RTL 定点链；RTL 定点数字仍取 `downstream_parity.json`。"
    )
    lines.append("")
    lines.append("## 阈值（每背景，20 帧噪声，Pfa=1e-5）")
    lines.append("")
    lines.append("| 背景 | global | dual low | dual high | localmax | ca_cfar | os_cfar | tophat | matched |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
    for bg_name, rec in cal.items():
        th = rec["thresholds"]
        lines.append(
            f"| {bg_name} | {th['global']['thr']:.3f} | {th['dual']['low']:.3f} | "
            f"{th['dual']['high']:.3f} | {th['localmax']['thr']:.3f} | "
            f"{th['ca_cfar']['thr']:.3f} | {th['os_cfar']['thr']:.3f} | "
            f"{th['tophat']['thr']:.3f} | {th['matched']['thr']:.3f} |"
        )
    lines.append("")
    lines.append("## 复现")
    lines.append("")
    lines.append("```powershell")
    lines.append("cd G:\\python-G\\phd\\photo\\py")
    lines.append("uv run python -m tools.s4_input_rebaseline --quick")
    lines.append("uv run python -m tools.s4_input_rebaseline")
    lines.append("```")
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def _load_decomposition() -> list[dict[str, Any]]:
    """Decomposition rows from existing benchmark JSON (no invented numbers)."""
    data = common.DATA_ROOT
    coarse_res = json.loads((data / "coarse_results.json").read_text(encoding="utf-8"))
    parity_res = json.loads((data / "parity_results.json").read_text(encoding="utf-8"))
    down = json.loads((data / "downstream_parity.json").read_text(encoding="utf-8"))

    pd_frame = float(coarse_res["meta"]["operating_point_pooled"]["matched"]["pd"])
    pd_full = float(parity_res["stage4"]["full_ref"]["pooled"]["pd"])
    pd_half = float(parity_res["stage4"]["half_ref"]["pooled"]["pd"])
    pd_top4 = float(down["stage4"]["half_ref_top4"]["pooled"]["pd"])
    pd_fixed = float(down["stage4_interior"]["fixed"]["pooled"]["pd"])
    pd_top4_int = float(down["stage4_interior"]["half_ref_top4"]["pooled"]["pd"])

    rows = [
        {
            "step": "配准帧差（研究主基准，matched，不设限）",
            "pd": pd_frame,
            "delta": float("nan"),
            "source": "`coarse_results.json` operating_point_pooled.matched",
        },
        {
            "step": "IIR 全分辨率（full_ref，9×9，不设限）",
            "pd": pd_full,
            "delta": pd_full - pd_frame,
            "source": "`parity_results.json` stage4.full_ref.pooled",
        },
        {
            "step": "IIR 半分辨率（half_ref，5×5，不设限）",
            "pd": pd_half,
            "delta": pd_half - pd_full,
            "source": "`parity_results.json` stage4.half_ref.pooled",
        },
        {
            "step": "top-4（half_ref_top4，同一 IIR 输入）",
            "pd": pd_top4,
            "delta": pd_top4 - pd_half,
            "source": "`downstream_parity.json` stage4.half_ref_top4.pooled",
        },
        {
            "step": "RTL 定点（fixed，interior 视场）",
            "pd": pd_fixed,
            "delta": pd_fixed - pd_top4,
            "delta_interior": pd_fixed - pd_top4_int,
            "interior_ref": pd_top4_int,
            "source": "`downstream_parity.json` stage4_interior.fixed.pooled",
        },
    ]
    rows[0]["delta"] = None
    return rows


def main(argv: list[str] | None = None) -> dict[str, Any]:
    ap = argparse.ArgumentParser(prog="tools.s4_input_rebaseline", description=__doc__)
    ap.add_argument("--quick", action="store_true", help="1 background, seed 0, SNR 4, 16 frames")
    ap.add_argument("--snrs", default=None)
    ap.add_argument("--seeds", default=None)
    ap.add_argument("--frames", type=int, default=None)
    ap.add_argument(
        "--match-radius",
        type=float,
        default=MATCH_RADIUS,
        help="match radius in half-resolution px (default 2; parity half_ref uses 1)",
    )
    ap.add_argument("--outdir", default=str(common.DATA_ROOT))
    args = ap.parse_args(argv)
    radius = float(args.match_radius)

    if args.quick:
        snrs = (4.0,)
        seeds = (0,)
        frames = 16
        n_bg = 1
    else:
        snrs = tuple(
            float(x)
            for x in (args.snrs or ",".join(f"{s:g}" for s in synth.SNRS)).split(",")
            if x
        )
        seeds = tuple(
            int(x)
            for x in (args.seeds or ",".join(str(s) for s in synth.SEEDS)).split(",")
            if x
        )
        frames = int(args.frames or 24)
        n_bg = 4
    if frames <= EVAL_START + 1:
        raise SystemExit(f"--frames must exceed EVAL_START={EVAL_START}")

    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    t_start = time.perf_counter()

    print("[s4-input] loading backgrounds ...", flush=True)
    backgrounds = synth.load_backgrounds(n=n_bg)
    params = synth.SensorParams()
    noise_sigma = {b.name: synth.estimate_noise_sigma(b, params) for b in backgrounds}

    print("[s4-input] calibrating on 20 noise-only frames (RTL input) ...", flush=True)
    calibration: dict[str, Any] = {}
    for b in backgrounds:
        noise, _ = synth.make_noise_frames(
            b, n_frames=CAL_FRAMES, seed=synth.CAL_SEED, params=params
        )
        calibration[b.name] = calibrate_background(noise)
        th = calibration[b.name]["thresholds"]
        print(
            f"  {b.name}: thr global={th['global']['thr']:.2f} "
            f"matched={th['matched']['thr']:.2f} tophat={th['tophat']['thr']:.2f}",
            flush=True,
        )

    acc: dict[str, dict[str, dict[float, Accum]]] = {
        key: {
            "uncapped": {s: Accum(radius=radius) for s in snrs},
            "top4": {s: Accum(radius=radius) for s in snrs},
        }
        for key in KEYS
    }
    n_seq = 0
    n_eval_frames = 0
    print("[s4-input] running sequences ...", flush=True)
    t0 = time.perf_counter()
    for snr in snrs:
        for seed in seeds:
            for b in backgrounds:
                seq = synth.make_sequence(
                    b, snr, seed, n_frames=frames, params=params,
                    noise_sigma=noise_sigma[b.name],
                )
                maps = iir_warm8_float(
                    seq.frames, ALPHA, mode="floor", warmup=WARMUP, start=EVAL_START
                )
                shape_half = (seq.frames.shape[1] // 2, seq.frames.shape[2] // 2)
                th = calibration[b.name]["thresholds"]
                for u, score_in in enumerate(maps):
                    t = EVAL_START + u
                    truth_half = parity._truth_to_half(seq.truth[t])
                    for key in KEYS:
                        score = detector_score(key, score_in)
                        acc[key]["uncapped"][snr].add(
                            uncapped_dets(key, score, th[key]), truth_half, shape_half
                        )
                        acc[key]["top4"][snr].add(
                            top4_dets(key, score, th[key]), truth_half, shape_half
                        )
                    n_eval_frames += 1
                n_seq += 1
                if n_seq % 4 == 0:
                    print(
                        f"  {n_seq} sequences ({time.perf_counter() - t0:.1f}s)",
                        flush=True,
                    )
    print(f"[s4-input] {n_seq} sequences in {time.perf_counter() - t0:.1f}s", flush=True)

    results: dict[str, Any] = {}
    for key in KEYS:
        results[key] = {}
        for cap in ("uncapped", "top4"):
            results[key][cap] = {
                "per_snr": {
                    f"{s:g}": acc[key][cap][s].summary() for s in snrs
                },
                "pooled": _merge(list(acc[key][cap].values())).summary(),
            }

    decomposition = _load_decomposition()
    ranking = {"top4": _rank(results, "top4"), "uncapped": _rank(results, "uncapped")}
    out: dict[str, Any] = {
        "meta": {
            "quick": bool(args.quick),
            "backgrounds": [b.name for b in backgrounds],
            "noise_sigma_lsb": noise_sigma,
            "snrs": list(snrs),
            "seeds": list(seeds),
            "n_frames": frames,
            "eval_start": EVAL_START,
            "eval_frames_per_sequence": frames - EVAL_START,
            "n_sequences": n_seq,
            "n_eval_frames": n_eval_frames,
            "pfa": PFA,
            "pfa_dual": [coarse.PFA_LOW, coarse.PFA_HIGH],
            "cal_frames": CAL_FRAMES,
            "input_transform": (
                "2x2 floor average (two shifted averages) -> causal IIR "
                "alpha=13/256 float -> 8-frame write-through warm-up -> score from t=9"
            ),
            "alpha": ALPHA,
            "warmup": WARMUP,
            "resolution": "half (256x256)",
            "window_scaling": SCALED_WINDOWS,
            "match_radius_px": radius,
            "match_radius_note": (
                "Task caliber: 2 half-resolution px = 4 full-resolution px. parity.py's "
                "half_ref converts detections to full-res coordinates and matches at 2 "
                "full-res px (= 1 half-res px); rerun with --match-radius 1 for that basis."
                if radius == MATCH_RADIUS
                else (
                    f"{radius:g} half-resolution px = parity.py's 2 full-res px basis "
                    "(--match-radius 1); absolute Pd is directly comparable to "
                    "parity_results/downstream_parity half_ref numbers."
                )
            ),
            "roi_reference": ROI_REF,
            "roi_deployment": ROI_DEPLOY,
            "centroid": "float weighted centroid, weight = score - threshold",
            "threshold_policy": (
                "per background, 20 noise-only frames through the same RTL input, "
                "Pfa=1e-5 (dual 1e-2/1e-4); truth never used"
            ),
            "thresholds_by_background": {
                name: rec["thresholds"] for name, rec in calibration.items()
            },
            "detectors": list(KEYS),
        },
        "methods": [
            {"key": k, "label": lab, "family": fam, "description": desc}
            for k, lab, fam, desc in coarse.METHOD_INFO
        ],
        "calibration": calibration,
        "results": results,
        "ranking": ranking,
        "decomposition": decomposition,
    }

    suffix = "" if radius == MATCH_RADIUS else f"_r{radius:g}"
    name = (
        f"s4_input_rebaseline_quick{suffix}.json"
        if args.quick
        else f"s4_input_rebaseline{suffix}.json"
    )
    common.save_json(outdir / name, out)
    if not args.quick:
        report = common.DESIGN_ROOT / f"s4_input_rebaseline{suffix}.md"
        write_report(out, report)
    out["meta"]["wall_time_sec"] = time.perf_counter() - t_start
    common.save_json(outdir / name, out)

    print("[s4-input] pooled operating point (Pd uncapped / top-4)")
    for key in KEYS:
        u = results[key]["uncapped"]["pooled"]
        t = results[key]["top4"]["pooled"]
        print(
            f"  {key:10s} Pd={u['pd']:.4f}/{t['pd']:.4f} "
            f"FA/frame={u['fa_per_frame']:.2f}/{t['fa_per_frame']:.2f} "
            f"ROI/frame={u['roi_per_frame']:.2f}/{t['roi_per_frame']:.2f}"
        )
    print(f"  ranking top-4: {ranking['top4']}")
    print(f"  ranking uncapped: {ranking['uncapped']}")
    print(
        f"[s4-input] wrote {outdir / name}"
        + ("" if args.quick else f" and {common.DESIGN_ROOT / f's4_input_rebaseline{suffix}.md'}")
        + f" in {out['meta']['wall_time_sec']:.1f}s",
        flush=True,
    )
    return out


if __name__ == "__main__":
    main()
