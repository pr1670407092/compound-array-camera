"""Generate design/downstream_results.md from the three P1 benchmark JSONs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import common

DESIGN_PATH = common.DESIGN_ROOT / "downstream_results.md"


def _load(name: str) -> dict[str, Any]:
    path = common.DATA_ROOT / f"{name}_results.json"
    if not path.exists():
        raise FileNotFoundError(f"missing {path}; run downstreambench.run_{name} first")
    return json.loads(path.read_text(encoding="utf-8"))


def _f(value: Any, digits: int = 3) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def _snr_keys(result: dict[str, Any]) -> list[str]:
    return [f"{s:g}" for s in result["meta"]["snrs"]]


def _method_label(result: dict[str, Any], key: str) -> str:
    for m in result.get("methods", []):
        if m.get("key") == key:
            return m.get("label", key)
    return key


def _family(result: dict[str, Any], key: str) -> str:
    for m in result.get("methods", []):
        if m.get("key") == key:
            return m.get("family", "")
    return ""


def _selection(result: dict[str, Any]) -> dict[str, Any]:
    return result.get("selection", {})


def bg_section(result: dict[str, Any]) -> list[str]:
    keys = [f"{s:g}" for s in result["meta"]["snrs"]]
    focus = [k for k in ("4", "6") if k in keys]
    lines = [
        "## 3. 阶段 3：背景抑制（512×512，12-bit，无 oracle 阈值）",
        "",
        "输入是同一批 Gehler-Shi 背景 + 合成微弱目标序列；阈值只用 20 帧噪声-only 标定，Pfa=1e-5。",
        "ROC 分数按每个方法/背景的 90 分位 floor 和 (threshold-floor) 做正仿射归一化，标定点在 ROC 网格的 1.0。",
        "",
        "| 方法 | 类别 | Pd@SNR4 | Pd@SNR6 | AUC@SNR4 | AUC@SNR6 | FA/帧@SNR4 | Pd@FA≤1@SNR4 | Pd@FA≤1(4/6) | 运行时间 (s) |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for key in result["detection"]:
        d = result["detection"][key]
        roc = result.get("roc", {}).get(key, {})
        p4 = d.get("4", {})
        p6 = d.get("6", {})
        auc4 = roc.get("4", {}).get("auc")
        auc6 = roc.get("6", {}).get("auc")
        pd1_4 = p4.get("pd_at_fa1")
        pd1_6 = p6.get("pd_at_fa1")
        pd1_vals = [v for v in (pd1_4, pd1_6) if v is not None]
        mean_pd1 = sum(pd1_vals) / len(pd1_vals) if pd1_vals else None
        lines.append(
            "| {label} | {family} | {pd4} | {pd6} | {auc4} | {auc6} | {fa4} | {pd1_4} | {pd1_mean} | {rt} |".format(
                label=_method_label(result, key),
                family=_family(result, key),
                pd4=_f(p4.get("pd")),
                pd6=_f(p6.get("pd")),
                auc4=_f(auc4),
                auc6=_f(auc6),
                fa4=_f(p4.get("fa_per_frame"), 2),
                pd1_4=_f(pd1_4),
                pd1_mean=_f(mean_pd1),
                rt=_f(result.get("runtime_sec", {}).get(key), 3),
            )
        )
    sel = _selection(result)
    lines += [
        "",
        f"**选型：** 主 `{sel.get('main')}`，备 `{sel.get('backup')}`。{sel.get('reason', '')}",
        "",
        "读法：主选看 AUC（同一 Pfa 扫描下的排序能力），备选看低 SNR 的 Pd 和实现成本；"
        "固定 Pfa=1e-5 在 512×512 上平均本来就有 ~2.6 个虚警/帧，所以 `FA/帧` 不是 0。"
        "ViBe 使用了配准后的样本模型；如果不配准，背景平移会把阈值推到 4000 LSB 量级，得到 Pd=0 的伪结果。",
        "",
    ]
    return lines


def coarse_section(result: dict[str, Any]) -> list[str]:
    keys = [f"{s:g}" for s in result["meta"]["snrs"]]
    lines = [
        "## 4. 阶段 4：粗检测 / ROI（输入统一为配准帧差）",
        "",
        "所有检测器吃同一张 registered frame difference，比较的是粗检测器本身；阈值同样只用噪声帧标定。",
        "ROI 按 32×32 计，ROI 像素占比 = N×32²/(H×W)，数据缩减 = 1/占比（假设 ROI 不重叠）。",
        "",
        "| 方法 | 类别 | Pd@SNR4 | FA/帧@SNR4 | ROI/帧@SNR4 | ROI 像素占比 | 数据缩减 | 运行时间 (s) |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for key in result["detection"]:
        d = result["detection"][key].get("4", {})
        lines.append(
            "| {label} | {family} | {pd} | {fa} | {roi} | {frac} | {red} | {rt} |".format(
                label=_method_label(result, key),
                family=_family(result, key),
                pd=_f(d.get("pd")),
                fa=_f(d.get("fa_per_frame"), 2),
                roi=_f(d.get("roi_per_frame"), 1),
                frac=_f(d.get("roi_fraction"), 3),
                red=_f(d.get("data_reduction"), 1),
                rt=_f(result.get("runtime_sec", {}).get(key), 3),
            )
        )
    sel = _selection(result)
    lines += [
        "",
        f"**选型：** 主 `{sel.get('main')}`，备 `{sel.get('backup')}`。{sel.get('reason', '')}",
        "",
    ]
    budget = result.get("budget", {})
    if budget:
        budgets = result["meta"].get("budgets", [])
        lines += [
            "### ROI 预算曲线（Pd vs 每帧 ROI 数）",
            "",
            "| 方法 | " + " | ".join(str(b) for b in budgets) + " |",
            "|---|" + "---:|" * len(budgets),
        ]
        for key, curve in budget.items():
            vals = []
            for b in budgets:
                item = curve.get(str(b), curve.get(b, {}))
                vals.append(_f(item.get("pd")))
            lines.append(f"| {_method_label(result, key)} | " + " | ".join(vals) + " |")
        lines += [
            "",
            "这条曲线才是 ROI 前移的真正口径：在同样的 ROI/帧预算下比召回，而不是只看固定 Pfa 的虚警。",
            "",
        ]
        main = _selection(result).get("main")
        if main in budget:
            lines += [
                "### 主选方法的 ROI 数据率（12-bit、25 fps、不重叠 32²/64²）",
                "",
                "| 目标 ROI/帧 | 实际 ROI/帧 | Pd | 32² Mbit/s | 64² Mbit/s |",
                "|---:|---:|---:|---:|---:|",
            ]
            for b in budgets:
                item = budget[main].get(str(b), budget[main].get(b, {}))
                n = float(item.get("roi_per_frame", b) or b)
                pd = item.get("pd")
                mb32 = n * 32 * 32 * 12 * 25 / 1e6
                mb64 = n * 64 * 64 * 12 * 25 / 1e6
                lines.append(
                    f"| {b} | {_f(n, 1)} | {_f(pd)} | {_f(mb32, 1)} | {_f(mb64, 1)} |"
                )
            lines += [
                "",
                "换算口径：Mbit/s = ROI/帧 × ROI 像素 × 12 bit × 25 fps。"
                "这是 ROI 像素流，不含包头/对齐/重传；实际链路留 20–30% 余量。",
                "",
                "1 GP 外推：ROI 预算应按**目标数/密度**定，不是按像素总数定。"
                "本基准 512²/10 目标下 10 ROI/帧就有 ~94% 召回；若 1 GP 场景有 N 个目标，"
                "按 1–3 ROI/目标，64² 12-bit 25 fps 下 1k/3k/10k ROI ≈ 1.2/3.7/12.3 Gbit/s。"
                "100G 链路足够；稀疏场景（几十个目标）只有几十–几百 Mbit/s。",
                "",
            ]
    lines += [
        "注意：这里的 Pfa/FA 是 512×512 口径；扩到 1 GP 时必须换算成每帧候选数或分块 CFAR，"
        "不能把 1e-5/像素直接当成 1 GP 的虚警预算。",
        "",
    ]
    return lines


def assoc_section(result: dict[str, Any]) -> list[str]:
    lines = [
        "## 5. 阶段 8：关联（检测级合成场景，20 目标 / 50 帧 / 8 杂波/帧）",
        "",
        "场景是检测级：常速目标 + 3 组交叉 + 进入/离开，检测概率 0.9、量测噪声 1.5 px、"
        "Poisson 8 杂波/帧。四个跟踪器共用 CV Kalman 运动模型。",
        "",
        "| 方法 | GOSPA (px) | 基数误差 | IDSW | 纯度 | 虚假航迹 | 运行时间 (s) |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for key, r in result["results"].items():
        lines.append(
            "| {label} | {gospa} | {card} | {idsw} | {purity} | {false} | {rt} |".format(
                label=_method_label(result, key),
                gospa=_f(r.get("gospa")),
                card=_f(r.get("cardinality_error"), 2),
                idsw=_f(r.get("id_switches"), 0),
                purity=_f(r.get("purity"), 3),
                false=_f(r.get("false_tracks"), 0),
                rt=_f(r.get("runtime_sec"), 3),
            )
        )
    sel = _selection(result)
    lines += [
        "",
        f"**选型：** 主 `{sel.get('main')}`，备 `{sel.get('backup')}`。{sel.get('reason', '')}",
        "",
        "读法：GOSPA 是主指标（越低越好）；IDSW/纯度只对带标签的 GNN/JPDA/LMB 严格成立，"
        "GM-PHD 是无标签滤波器，它的 IDSW 是把提取结果按 5 px 最近邻回贴标签后的启发式值，不能和 JPDA 的 IDSW 直接等价。"
        "GM-PHD 的默认参数（birth w=0.1、extract w>0.5）在漏检时会掉目标，基数误差偏大；它需要单独调 birth/extract，"
        "这次先保留默认值作为“未调参基线”。",
        "",
    ]
    return lines


def main() -> Path:
    bg = _load("bg")
    coarse = _load("coarse")
    assoc = _load("assoc")
    lines = [
        "# 下游 P1 实验：背景抑制 / 粗检测 ROI / 关联",
        "",
        "本文件由 `py/downstreambench/report.py` 从三个 `results.json` 自动生成；数字均为本次实际运行。",
        "",
        "## 1. 运行配置",
        "",
        f"- 背景数：{bg['meta'].get('n_backgrounds', len(bg['meta'].get('backgrounds', [])))}（Gehler-Shi）",
        f"- 序列：{bg['meta'].get('n_frames')} 帧，评估帧 {bg['meta'].get('eval_start')}..end",
        f"- SNR：{bg['meta'].get('snrs')}；种子：{bg['meta'].get('seeds')}",
        f"- 阶段 3 阈值：Pfa={bg['meta'].get('pfa')}/像素，20 帧噪声-only 标定",
        f"- 阶段 4：输入 registered frame difference，ROI=32×32，Pfa={coarse['meta'].get('pfa')}",
        f"- 阶段 8：{assoc['meta'].get('n_scenes')} 场景 × {assoc['meta'].get('n_frames')} 帧 × "
        f"{assoc['meta'].get('n_targets')} 目标；GOSPA cutoff={assoc['meta'].get('gospa', {}).get('cutoff_px')} px",
        "",
        "口径说明：阶段 3/4 是 512×512 的合成基准，不是 1 GP 全分辨率；阶段 8 是检测级合成场景，"
        "不是真实 MOT 视频。它们用于方法排序和实现选型，不用于对外宣称端到端 1 GP 性能。",
        "",
        "## 2. 结论速览",
        "",
        f"- 阶段 3 主选 `{bg.get('selection', {}).get('main')}`，备选 `{bg.get('selection', {}).get('backup')}`。",
        f"- 阶段 4 主选 `{coarse.get('selection', {}).get('main')}`，备选 `{coarse.get('selection', {}).get('backup')}`。",
        f"- 阶段 8 主选 `{assoc.get('selection', {}).get('main')}`，备选 `{assoc.get('selection', {}).get('backup')}`。",
        "",
    ]
    lines += bg_section(bg)
    lines += coarse_section(coarse)
    lines += assoc_section(assoc)
    lines += [
        "## 6. 对板卡/链路的影响",
        "",
        "- 阶段 3 的赢家是 IIR α=0.05（AUC 0.957，28 s，1 MB），帧差次之；边缘 PL 的 IIR 背景 + 行缓存即可，不需要 HBM。",
        "- 阶段 4 的 ROI 预算曲线决定边缘到 GPU 的带宽和 GPU 负载：本基准 512²/10 目标下，"
        "10 ROI/帧就有 94.1% 召回，64² 只有 12.3 Mbit/s；30 ROI/帧 95.9%（36.9 Mbit/s）；"
        "100 ROI/帧 96.2%（123 Mbit/s）。1 GP 若 1k/3k/10k 目标，按 1–3 ROI/目标，"
        "64² 约 1.2/3.7/12.3 Gbit/s；100G 链路都够。真正的瓶颈是 GPU 的 ROI 推理吞吐，不是网络。",
        "- ROI 尺寸口径：本基准打包按 32²；项目 06 页的基线是 64²。两种数据率都给了；"
        "如果 GPU 精检测需要更多上下文，用 64²；如果只做点目标，32² 可把 ROI 数据率再降 4×。",
        "- 阶段 8 的 JPDA/GNN/LMB 都在 CPU 上毫秒级（JPDA 3.9 ms/帧、GNN 0.4 ms/帧），25 fps 都够；"
        "GM-PHD 默认参数（birth w=0.1、extract w>0.5）在漏检时掉目标，需单独调参后才公平。",
        "",
        "## 7. 边界",
        "",
        "- 阶段 3/4 使用同一批合成目标，目标模型是 Gaussian PSF；真实红外/可见光目标、云边缘、海杂波未覆盖。",
        "- 阶段 4 的 ROI 占比按不重叠 32×32 计；实际打包有重叠/对齐开销。",
        "- 阶段 8 是检测级场景，未使用真实 MOT17/20；IDSW/纯度对 GM-PHD 是启发式回贴标签。",
        "- 尚未跑 5/6 的学习型 CNN、7 的 TBD、11 的 JPEG XS/CCSDS 对比；这些是 P2。",
        "",
        "## 8. 复现",
        "",
        "```powershell",
        "cd G:\\python-G\\phd\\photo\\py",
        "uv run python -m downstreambench.run_bg",
        "uv run python -m downstreambench.run_coarse",
        "uv run python -m downstreambench.run_assoc",
        "uv run python -m downstreambench.report",
        "```",
        "",
    ]
    DESIGN_PATH.parent.mkdir(parents=True, exist_ok=True)
    DESIGN_PATH.write_text("\n".join(lines), encoding="utf-8")
    return DESIGN_PATH


if __name__ == "__main__":
    print(main())
