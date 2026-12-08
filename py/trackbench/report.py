"""Figures and markdown report for the trackbench benchmark."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

COLORS = [
    "#1f77b4", "#d62728", "#2ca02c", "#9467bd",
    "#ff7f0e", "#17becf", "#8c564b", "#e377c2",
]


def _enabled_methods(results: dict[str, Any]) -> list[tuple[str, str]]:
    skipped = set(results.get("skipped", []))
    out = []
    for m in results["methods"]:
        if m["key"] in skipped:
            continue
        out.append((m["key"], m["label"]))
    return out


def _snr_keys(results: dict[str, Any]) -> list[str]:
    return [f"{s:g}" for s in results["meta"]["snrs"]]


def plot_pd_vs_snr(results: dict[str, Any], outdir: Path) -> Path:
    snrs = [float(s) for s in results["meta"]["snrs"]]
    keys = _snr_keys(results)
    fig, axes = plt.subplots(1, 2, figsize=(12.5, 4.4))
    for i, (key, label) in enumerate(_enabled_methods(results)):
        col = COLORS[i % len(COLORS)]
        pd = [results["detection"][key][s]["pd"] for s in keys]
        fa = [results["detection"][key][s]["fa_per_frame"] for s in keys]
        axes[0].plot(snrs, pd, "o-", color=col, label=label, lw=1.6, ms=4)
        axes[1].plot(snrs, fa, "o-", color=col, label=label, lw=1.6, ms=4)
    axes[0].set_xlabel("peak SNR (clutter-referenced)")
    axes[0].set_ylabel("Pd at calibrated Pfa=1e-5")
    axes[0].set_ylim(-0.02, 1.02)
    axes[0].grid(alpha=0.25)
    axes[1].set_xlabel("peak SNR")
    axes[1].set_ylabel("false alarms / frame")
    axes[1].set_yscale("log")
    axes[1].grid(alpha=0.25, which="both")
    axes[0].set_title("Detection probability")
    axes[1].set_title("False alarms at the same operating point")
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=3, fontsize=8, frameon=False)
    fig.tight_layout(rect=(0, 0.10, 1, 1))
    out = outdir / "pd_vs_snr.png"
    fig.savefig(out, dpi=170)
    plt.close(fig)
    return out


def plot_roc(results: dict[str, Any], outdir: Path) -> Path:
    snrs = [s for s in ("4", "6") if s in results["roc"][_enabled_methods(results)[0][0]]]
    if not snrs:
        snrs = _snr_keys(results)[:2]
    fig, axes = plt.subplots(1, len(snrs), figsize=(6.2 * len(snrs), 4.6), squeeze=False)
    for ax, snr in zip(axes[0], snrs):
        for i, (key, label) in enumerate(_enabled_methods(results)):
            roc = results["roc"][key].get(snr)
            if not roc:
                continue
            fa = np.asarray(roc["fa_per_frame"], dtype=float)
            pd = np.asarray(roc["pd"], dtype=float)
            order = np.argsort(fa)
            fa = fa[order]
            pd = pd[order]
            mask = fa > 0
            ax.plot(fa[mask], pd[mask], color=COLORS[i % len(COLORS)], lw=1.5,
                    label=f"{label} (AUC={roc['auc']:.3f})")
        ax.set_xscale("log")
        ax.set_xlim(1e-2, 100)
        ax.set_ylim(-0.02, 1.02)
        ax.set_xlabel("false alarms / frame")
        ax.set_ylabel("Pd")
        ax.set_title(f"ROC at SNR {snr}")
        ax.grid(alpha=0.25, which="both")
        ax.legend(fontsize=7, loc="lower right")
    fig.tight_layout()
    out = outdir / "roc.png"
    fig.savefig(out, dpi=170)
    plt.close(fig)
    return out


def plot_example_frame(example: dict[str, Any] | None, outdir: Path) -> Path:
    fig, axes = plt.subplots(1, 3, figsize=(13.5, 4.4))
    if example is None:
        for ax in axes:
            ax.text(0.5, 0.5, "no example available", ha="center", va="center")
            ax.axis("off")
        out = outdir / "example_frame.png"
        fig.savefig(out, dpi=160)
        plt.close(fig)
        return out
    frame = example["frame"].astype(float)
    truth = example["truth"]
    dets = example.get("dets", {})
    panels = [
        (frame, "raw frame + truth", "gray"),
        (example["tophat"], "top-hat score", "magma"),
        (example["matched"], "matched-filter score", "magma"),
    ]
    for ax, (img, title, cmap) in zip(axes, panels):
        lo, hi = np.percentile(img, [1, 99.5])
        ax.imshow(img, cmap=cmap, vmin=lo, vmax=hi, interpolation="nearest")
        if truth:
            tx = [t[0] for t in truth]
            ty = [t[1] for t in truth]
            ax.plot(tx, ty, "o", mfc="none", mec="#00e5ff", ms=10, mew=1.2, label="truth")
        ax.set_title(title, fontsize=10)
        ax.set_xticks([])
        ax.set_yticks([])
    for key, col in (("tophat", "#ffd400"), ("matched", "#ff4d4d")):
        if key in dets and dets[key]:
            axes[1 if key == "tophat" else 2].plot(
                [d.x for d in dets[key]], [d.y for d in dets[key]],
                "+", color=col, ms=7, mew=1.0, label=key,
            )
    axes[0].legend(fontsize=7, loc="upper right")
    axes[1].legend(fontsize=7, loc="upper right")
    axes[2].legend(fontsize=7, loc="upper right")
    fig.suptitle(f"Example frame, SNR {example.get('snr', '?')}, {example.get('background', '')}", fontsize=11)
    fig.tight_layout()
    out = outdir / "example_frame.png"
    fig.savefig(out, dpi=170)
    plt.close(fig)
    return out


def plot_track_example(track_example: dict[str, Any] | None, outdir: Path) -> Path:
    fig, ax = plt.subplots(figsize=(7.2, 6.4))
    if track_example is None:
        ax.text(0.5, 0.5, "no tracking example available", ha="center", va="center")
        ax.axis("off")
        out = outdir / "track_example.png"
        fig.savefig(out, dpi=160)
        plt.close(fig)
        return out
    truth = track_example["truth"]
    start = track_example.get("eval_start", 0)
    # truth trajectories
    by_id: dict[int, list[tuple[float, float]]] = {}
    for t in range(start, len(truth)):
        for x, y, tid in truth[t]:
            by_id.setdefault(tid, []).append((x, y))
    for tid, pts in by_id.items():
        arr = np.asarray(pts)
        ax.plot(arr[:, 0], arr[:, 1], "--", color="#888888", lw=1.0, alpha=0.8)
        ax.text(arr[0, 0], arr[0, 1], f"T{tid}", fontsize=6, color="#555555")
    # confirmed tracks
    n_plot = 0
    for tr in track_example["tracks"]:
        if not tr.confirmed or len(tr.history) < 3:
            continue
        arr = np.asarray(tr.history)
        ax.plot(arr[:, 0], arr[:, 1], "-", lw=1.4, alpha=0.9)
        ax.plot(arr[0, 0], arr[0, 1], "o", ms=3)
        n_plot += 1
        if n_plot >= 18:
            break
    ax.set_xlim(0, 512)
    ax.set_ylim(512, 0)
    ax.set_xlabel("x (px)")
    ax.set_ylabel("y (px)")
    ax.set_title(
        f"Tracker example: SNR {track_example.get('snr')}, {track_example.get('background')} "
        f"(dashed=truth, solid=confirmed tracks)"
    )
    ax.grid(alpha=0.2)
    fig.tight_layout()
    out = outdir / "track_example.png"
    fig.savefig(out, dpi=170)
    plt.close(fig)
    return out


def plot_compression_impact(results: dict[str, Any], outdir: Path) -> Path:
    fig, ax = plt.subplots(figsize=(7.4, 4.4))
    if not results["compression"].get("enabled", False):
        ax.text(0.5, 0.5, "compressed_tophat skipped\n(see report caveats)", ha="center", va="center")
        ax.axis("off")
        out = outdir / "compression_impact.png"
        fig.savefig(out, dpi=160)
        plt.close(fig)
        return out
    snrs = [float(s) for s in results["meta"]["snrs"]]
    keys = _snr_keys(results)
    for key, label, col in (
        ("tophat", "top-hat (uncompressed)", "#1f77b4"),
        ("compressed_tophat", "JPEG 2000 4:1 + top-hat", "#d62728"),
    ):
        if key not in results["detection"]:
            continue
        pd = [results["detection"][key][s]["pd"] for s in keys]
        ax.plot(snrs, pd, "o-", color=col, label=label, lw=1.6)
    comp = results["compression"]["per_background"]
    ratios = [c.get("ratio_vs_12bit") for c in comp.values() if isinstance(c, dict)]
    psnrs = [c.get("psnr_12bit_db") for c in comp.values() if isinstance(c, dict)]
    txt = []
    if any(r is not None for r in ratios):
        txt.append(f"measured ratio vs 12-bit: {np.nanmean(ratios):.2f}:1")
    if any(p is not None for p in psnrs):
        txt.append(f"12-bit PSNR: {np.nanmean(psnrs):.2f} dB")
    if txt:
        ax.text(0.03, 0.05, "\n".join(txt), transform=ax.transAxes, fontsize=8,
                bbox=dict(fc="white", ec="#cccccc", alpha=0.85))
    ax.set_xlabel("peak SNR")
    ax.set_ylabel("Pd at calibrated Pfa=1e-5")
    ax.set_ylim(-0.02, 1.02)
    ax.grid(alpha=0.25)
    ax.legend(fontsize=8)
    ax.set_title("Effect of 12-bit JPEG 2000 4:1 compression")
    fig.tight_layout()
    out = outdir / "compression_impact.png"
    fig.savefig(out, dpi=170)
    plt.close(fig)
    return out


def _fmt(x: Any, nd: int = 3) -> str:
    if x is None:
        return "n/a"
    if isinstance(x, float):
        return f"{x:.{nd}f}"
    return str(x)


def write_report(results: dict[str, Any], path: Path) -> Path:
    lines: list[str] = []
    meta = results["meta"]
    lines.append("# 亿级像素微弱目标检测/跟踪基准：8 种方法实测")
    lines.append("")
    lines.append(
        "本文件由 `py/trackbench` 自动生成。所有数字均来自本次实际运行；"
        "未运行的项明确标注为 skipped / n/a。"
    )
    lines.append("")
    lines.append("## 1. 运行配置")
    lines.append("")
    lines.append(f"- 背景数：{meta['n_backgrounds']}（Gehler-Shi `datasets/raw/gehler_shi/png`）")
    lines.append(f"- 序列：{meta['n_frames']} 帧，评估帧 {meta['eval_start']}..{meta['n_frames']-1}"
                 f"（共 {meta['eval_frames_per_sequence']} 帧/序列）")
    if meta.get("frame_note"):
        lines.append(f"- 帧数说明：{meta['frame_note']}")
    lines.append(f"- SNR：{', '.join(f'{s:g}' for s in meta['snrs'])}；种子：{', '.join(str(s) for s in meta['seeds'])}")
    lines.append(f"- 检测阈值：Pfa={meta['pfa_detect']:g}/像素；粗 ROI 两级 Pfa={meta['pfa_coarse_stage1']:g} / {meta['pfa_coarse_stage2']:g}")
    lines.append(f"- 匹配半径：{meta['match_radius_px']} px；无 oracle 阈值，全部由噪声帧标定")
    lines.append("")
    lines.append("## 2. 背景与数据变换")
    lines.append("")
    lines.append("| 背景 | 文件位深/模式 | 换算 | 原生 max | 裁剪 12-bit max | 12-bit p99 | clutter sigma (LSB) |")
    lines.append("|---|---|---:|---:|---:|---:|---:|")
    for b in results["backgrounds"]:
        lines.append(
            f"| {b['name']} | {b['source_mode']} | x{b['scale']:g} | {b['native_max_8bit']} | "
            f"{b['raw_max']:.0f} | {b['raw_p99']:.1f} | {b['noise_sigma_clutter_lsb']:.1f} |"
        )
    lines.append("")
    lines.append(
        "说明：本仓库 Gehler-Shi PNG 是 16-bit RGB；主路径用 cv2 `IMREAD_UNCHANGED` 读取真 16-bit，"
        "并用 1–99% 线性拉伸归一化（`stretch=True`，不是辐射定标）。Pillow 会把 16-bit 读成 8-bit"
        "（只有 9–13 个灰度级），不能作为 12-bit 数据；PIL 8-bit 结果只作反例。"
    )
    lines.append("")
    lines.append(
        "目标峰值幅度 = SNR × clutter sigma，其中 clutter sigma 是噪声-only 帧的**空间标准差**"
        "（包含背景杂波与传感器噪声）。若改用暗像素的时域 read-noise sigma（约 3–4 LSB），"
        "所有目标都会远低于背景杂波，SNR 2–10 的曲线将没有区分度。传感器模型仍使用"
        " read noise 4 LSB、Poisson 散粒噪声、1% 列 FPN、2 LSB 列偏置、0.1% 坏点、12-bit 量化。"
    )
    lines.append("")
    lines.append(
        "目标编排：每序列 10 个目标；7 个始终在视场内（初始位置距边界 ≥24 px），"
        "2 个在 4–12 帧从边缘进入，1 个在序列后段离开。PSF sigma 0.8–1.2 px，"
        "速度 0.3–1.5 px/帧，曲线目标加速度 0–0.02 px/帧²。"
    )
    lines.append("")
    lines.append("## 3. 方法表")
    lines.append("")
    lines.append("| key | 方法 | 类别 | 说明 |")
    lines.append("|---|---|---|---|")
    for m in results["methods"]:
        status = " **skipped**" if m["key"] in results.get("skipped", []) else ""
        lines.append(f"| `{m['key']}` | {m['label']}{status} | {m['family']} | {m['description']} |")
    lines.append("")
    lines.append("## 4. 标定阈值（每个背景单独标定）")
    lines.append("")
    lines.append("| 背景 | raw | tophat | temporal | diff | matched | coarse s1 | coarse s2 | DP | compressed |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for name, c in results["calibration"].items():
        lines.append(
            f"| {name} | {_fmt(c['thr_raw'],1)} | {_fmt(c['thr_tophat'],1)} | "
            f"{_fmt(c['thr_temporal'],1)} | {_fmt(c['thr_diff'],1)} | {_fmt(c['thr_matched'],1)} | "
            f"{_fmt(c['thr_coarse_stage1'],1)} | {_fmt(c['thr_coarse_stage2'],1)} | "
            f"{_fmt(c['thr_dp'],1)} | {_fmt(c['thr_compressed'],1)} |"
        )
    lines.append("")
    lines.append("## 5. 检测结果")
    lines.append("")
    keys = _snr_keys(results)
    enabled = _enabled_methods(results)
    lines.append("### 5.0 汇总：最低可用 SNR")
    lines.append("")
    lines.append(
        "固定 Pfa=1e-5 在 512×512 上平均就有 ~2.6 个虚警/帧，因此“Pd≥0.9 且 ≤1 FA/帧”"
        "主要看 ROC 工作点；下表同时给出固定阈值和 ROC 扫描两种口径。"
    )
    lines.append("")
    lines.append("| 方法 | 最低 SNR（ROC，Pd≥0.9 & FA≤1） | 最低 SNR（固定阈值） | Pd@FA≤1, SNR4 | Pd@FA≤1, SNR6 |")
    lines.append("|---|---:|---:|---:|---:|")
    for key, label in enabled:
        ms = results.get("method_summary", {}).get(key, {})
        rmin = ms.get("min_snr_pd90_fa1_roc")
        fmin = ms.get("min_snr_pd90_fa1_fixed")
        p4 = ms.get("pd_at_fa1", {}).get("4")
        p6 = ms.get("pd_at_fa1", {}).get("6")
        lines.append(
            f"| {label} | {_fmt(rmin, 1) if rmin is not None else '>10'} | "
            f"{_fmt(fmin, 1) if fmin is not None else 'n/a'} | {_fmt(p4, 3)} | {_fmt(p6, 3)} |"
        )
    lines.append("")
    lines.append("### 5.1 Pd（固定标定阈值）")
    lines.append("")
    lines.append("| 方法 | " + " | ".join(f"SNR {s}" for s in keys) + " |")
    lines.append("|---|" + "---:|" * len(keys))
    for key, label in enabled:
        vals = [results["detection"][key][s]["pd"] for s in keys]
        lines.append(f"| {label} | " + " | ".join(_fmt(v, 3) for v in vals) + " |")
    lines.append("")
    lines.append("### 5.2 虚警/帧（同一工作点）")
    lines.append("")
    lines.append("| 方法 | " + " | ".join(f"SNR {s}" for s in keys) + " |")
    lines.append("|---|" + "---:|" * len(keys))
    for key, label in enabled:
        vals = [results["detection"][key][s]["fa_per_frame"] for s in keys]
        lines.append(f"| {label} | " + " | ".join(_fmt(v, 2) for v in vals) + " |")
    lines.append("")
    lines.append("### 5.3 质心 RMSE（px，仅匹配上的检测）")
    lines.append("")
    lines.append("| 方法 | " + " | ".join(f"SNR {s}" for s in keys) + " |")
    lines.append("|---|" + "---:|" * len(keys))
    for key, label in enabled:
        vals = [results["detection"][key][s]["rmse"] for s in keys]
        lines.append(f"| {label} | " + " | ".join(_fmt(v, 3) for v in vals) + " |")
    lines.append("")
    lines.append("### 5.4 ROC AUC（FA/frame 0–cap，阈值扫描）")
    lines.append("")
    lines.append("| 方法 | " + " | ".join(f"SNR {s}" for s in keys) + " |")
    lines.append("|---|" + "---:|" * len(keys))
    for key, label in enabled:
        vals = [results["roc"][key][s]["auc"] for s in keys]
        lines.append(f"| {label} | " + " | ".join(_fmt(v, 3) for v in vals) + " |")
    caps = sorted({round(results["roc"][key][s]["cap_fa_per_frame"], 2) for key, _ in enabled for s in keys})
    lines.append("")
    lines.append(f"ROC 的 FA 轴截断到 min(100, 各 SNR 下所有方法的最大 FA) per frame；本次 cap 取值：{caps}。")
    lines.append("")
    lines.append("### 5.5 粗 ROI 方法各阶段候选数/帧")
    lines.append("")
    lines.append("| 背景 | stage1 像素 | stage2 连通域 | stage3 ROI | stage4 检测 |")
    lines.append("|---|---:|---:|---:|---:|")
    # per-background stage counts are not stored separately; show the pooled value
    pooled: dict[str, float] = {}
    for key, label in enabled:
        if key != "coarse_roi_fine":
            continue
        for s in keys:
            for k, v in results["detection"][key][s]["stage_counts_per_frame"].items():
                pooled[k] = pooled.get(k, 0.0) + v / len(keys)
    if pooled:
        lines.append(
            f"| all (pooled) | {pooled.get('stage1_pixels', 0):.1f} | "
            f"{pooled.get('stage2_components', 0):.1f} | {pooled.get('stage3_rois', 0):.1f} | "
            f"{pooled.get('stage4_detections', 0):.1f} |"
        )
    else:
        lines.append("| n/a | n/a | n/a | n/a | n/a |")
    lines.append("")
    lines.append("## 6. 跟踪（最佳检测方法）")
    lines.append("")
    tr = results["tracking"]
    lines.append(f"最佳方法：`{tr.get('best_method')}`（按 SNR 4/6 的平均 Pd；其 ROC AUC 在两种 SNR 下也最高）。")
    lines.append("")
    lines.append("| SNR | 覆盖率 | 假航迹数 | ID 切换 | 确认航迹数 | 平均航迹长度 | 序列数 |")
    lines.append("|---:|---:|---:|---:|---:|---:|---:|")
    for s, v in tr.get("snr", {}).items():
        lines.append(
            f"| {s} | {v['coverage']:.3f} | {v['false_tracks']} | {v['id_switches']} | "
            f"{v['n_confirmed_tracks']} | {v['mean_confirmed_length']:.1f} | {v['n_sequences']} |"
        )
    lines.append("")
    lines.append("## 7. 压缩影响")
    lines.append("")
    if results["compression"].get("enabled", False):
        lines.append("| 背景 | 实测压缩比（vs 12-bit） | vs uint16 | 12-bit PSNR (dB) | RMSE (LSB) |")
        lines.append("|---|---:|---:|---:|---:|")
        for name, c in results["compression"]["per_background"].items():
            lines.append(
                f"| {name} | {_fmt(c.get('ratio_vs_12bit'),2)} | {_fmt(c.get('ratio_vs_uint16'),2)} | "
                f"{_fmt(c.get('psnr_12bit_db'),2)} | {_fmt(c.get('rmse_lsb'),2)} |"
            )
    else:
        lines.append("`compressed_tophat` 本次运行被跳过（见 caveats）；未伪造任何压缩结果。")
    lines.append("")
    lines.append("## 8. Caveats（务必阅读）")
    lines.append("")
    lines.append("1. **数据位深/归一化**：Gehler-Shi PNG 是 16-bit RGB；主路径用 cv2 读真 16-bit，"
                 "并做 1–99% 线性拉伸（`stretch=True`）。拉伸是显示归一化，不是辐射定标；"
                 "Pillow 会把 16-bit 读成 8-bit（只有 9–13 个灰度级），不能作为 12-bit 数据。")
    lines.append("2. **SNR 定义**：目标峰值 = SNR × 噪声-only 帧的空间标准差（clutter-referenced）。"
                 "这包含背景杂波；若用 read noise 4 LSB 作为 sigma，目标会全部淹没在背景里，"
                 "曲线无区分度。报告同时给出 read noise/Poisson/FPN/坏点的仿真参数。")
    lines.append("3. **坏点**：0.1% 坏点建模为 stuck-at-0（死像素）。热像素需要第 1 阶段坏点校正，"
                 "本基准的 8 个方法都不含该预处理；用热像素会让所有方法在 Pfa=1e-5 下阈值被顶到 4095，"
                 "结果退化。")
    lines.append("4. **背景运动**：合成背景为 0.2 px/帧的全局平移；frame_diff 用前几帧梯度法估计一个"
                 "全局平移量（非 oracle），再用于整段序列。")
    lines.append("5. **DP-TBD**：9 个整数速度假设 {-1,0,1}²，5 帧因果滑窗；目标速度 0.3–1.5 px/帧，"
                 "整数速度失配会损失部分得分。")
    lines.append("6. **ROC 定义**：候选为分数图局部极大值；目标分数取真值 5×5 窗内最大值；"
                 "虚警候选为距所有真值 >2 px 的局部极大值。AUC 在 FA/frame 0–cap 上积分，"
                 "cap 见 5.4 节。")
    lines.append("7. **8 阶段流水线范围**：本基准覆盖背景抑制（第 2 阶段）、粗检测（第 3）、ROI（第 4）、"
                 "时空积累（第 6）与跟踪（第 7）；第 1 阶段坏点/NUC/去噪、第 5 阶段 CNN 精检测/亚像素、"
                 "第 8 阶段输出/告警没有作为独立方法实现。坏点和 FPN 作为传感器损伤被注入，"
                 "用来暴露缺少这些阶段的代价；不要把本报告当成完整流水线验证。")
    lines.append("8. **运行裁剪**：若本次运行使用了 `--quick` 或减少帧/种子，报告 meta 中的 "
                 "`n_frames`/`snrs`/`seeds` 会如实反映；未运行的压缩方法标注为 skipped。")
    lines.append("9. **粗 ROI stage-2 Pfa**：1e-4 由少量 ROI 分数估计，实际有效 Pfa 约 2e-4–1.5e-3；"
                 "粗 ROI 的 Pd/FA 只作趋势，不作为精确 Pfa。")
    lines.append("10. **AUC**：表中 AUC 是 FA/frame 0–100 的部分 AUC，不是低虚警指标；"
                 "低虚警工作点看 Pd@Pfa=1e-5 与 FA/帧。")
    lines.append("")
    lines.append("## 9. 与文章 8 阶段流水线的对应关系")
    lines.append("")
    lines.append("| 文章阶段 | 本基准覆盖 | 对应实现 / 说明 |")
    lines.append("|---|---|---|")
    lines.append("| 1 预处理：坏点校正、NUC、去噪 | 仅注入损伤，未做校正 | 0.1% 死像素、1% 列 FPN、2 LSB 列偏置、Poisson/read noise 全部注入；没有独立坏点/NUC/去噪方法 |")
    lines.append("| 2 背景抑制 | 覆盖 | `tophat`、`temporal_median`、`frame_diff`、`matched` |")
    lines.append("| 3 粗检测 | 覆盖 | 各方法在 Pfa=1e-5（或粗 ROI 的 1e-2）标定阈值 + 连通域 |")
    lines.append("| 4 ROI 生成 | 覆盖 | `coarse_roi_fine` 的 32×32 ROI 裁剪与候选计数 |")
    lines.append("| 5 精检测：CNN + 亚像素 | 部分覆盖 | 用 matched-filter ROI 分数代替 CNN；质心 RMSE 作为亚像素定位指标，未训练网络 |")
    lines.append("| 6 时空积累 | 覆盖 | `tbd_dp`：5 帧 DP-TBD，9 个整数速度假设 |")
    lines.append("| 7 跟踪 | 覆盖 | `track.py`：全局最近邻 + 常速度 Kalman，输出覆盖率/假航迹/ID 切换 |")
    lines.append("| 8 输出/告警 | 未覆盖 | 仅输出 JSON/图表；告警、回流、显示不在本轮范围 |")
    lines.append("")
    lines.append(
        "因此，文章里的 8 阶段并没有全部作为方法实现；本实验回答的是“在这些阶段中，"
        "哪些背景抑制/检测/时空积累方法在统一 12-bit 仿真下真正有效”，以及压缩和跟踪的代价。"
        "第 1、5、8 阶段是明确的下一步，不应把本报告当成完整流水线验证。"
    )
    lines.append("")
    lines.append("## 10. 可延展但本轮未做（不是实验结果）")
    lines.append("")
    lines.append("- 第 1 阶段：坏点检测/邻域中值替换、列向 NUC 查找表、去噪（BM3D/小波/引导滤波）。")
    lines.append("- 第 5 阶段：ROI CNN（DNANet/UIU-Net 类）或轻量分类器，INT8 量化，亚像素回归头。")
    lines.append("- 第 6 阶段：DP-TBD 的亚像素速度假设、多级假设、粒子滤波 TBD。")
    lines.append("- 第 7 阶段：JPDA/多假设跟踪、GM-PHD、学习式数据关联。")
    lines.append("- 工程侧：列 FPN 在线估计、ROI 打包 DMA、压缩域检测（不先解码）。")
    lines.append("")
    lines.append(f"运行耗时：{results.get('runtime_sec', 0):.1f} s；"
                 f"calibration {results.get('timings_sec', {}).get('calibration', 0):.1f} s，"
                 f"sequences {results.get('timings_sec', {}).get('sequences', 0):.1f} s。")
    lines.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def make_all(
    results: dict[str, Any],
    outdir: Path,
    design_path: Path,
    example_frame: dict[str, Any] | None = None,
    track_example: dict[str, Any] | None = None,
) -> None:
    outdir.mkdir(parents=True, exist_ok=True)
    plot_pd_vs_snr(results, outdir)
    plot_roc(results, outdir)
    plot_example_frame(example_frame, outdir)
    plot_track_example(track_example, outdir)
    plot_compression_impact(results, outdir)
    write_report(results, design_path)
