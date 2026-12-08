# 下游阶段 3/4 半分辨率 parity 基线

日期：2026-12-07　｜　脚本：`py/downstreambench/parity.py`

## 口径

- 同一批 84 序列（4 背景 × 7 SNR × 3 seed，24 帧，EVAL_START=9）。
- 阈值只用每背景 20 帧噪声在 Pfa=1e-5 标定；真值不参与标定。
- 检测为 8 连通组件 + Python 加权质心（权重 score−threshold）；半分辨率检测坐标 ×2+0.5 后与全分辨率真值按 2 px 匹配。
- 阶段 3 的 AUC/Pd 直接作用在 IIR score；阶段 4 作用在匹配滤波后的 score。
- 阶段 4 调研 `run_coarse` 的参考输入是配准帧差（pooled Pd 0.9651、FA 7.50/帧、ROI 16.86/帧），RTL 链却接 IIR score；本表所有配置统一吃 IIR score，量化的是 S4-INPUT 之后的半分辨率损失，不是 `run_coarse` 原口径。
- AUC 按 `run._auc_raw` 的原始 ROC 积分；FA 上限给 1、10、20，另给 100 以对齐 `run_bg` 的 cap（其 `ROC_GRID` 最大 20，`_auc_raw` 在 20–100 段按末端 Pd 水平外推）。
- 每个 SNR 的合成目标集由 `(seed, snr, background)` 独立生成（`synth.py:479`），轨迹/速度/PSF 抽样不同；按 SNR 的曲线在 full_ref/half_ref 中都有起伏，只比较同一 SNR 下的配置差异，不把跨 SNR 绝对值当严格单调。

> **RTL 状态（2026-12-07 晚）**：RTL 已改为 α=13/256、5×5 零均值 Q6 核（σ≈0.5）、加权质心，见 `design/algorithm_parity.md` §7。下表中的 `half_alpha`/`half_binom` 是改造前消融，保留用于说明改核/改 α 的依据。RTL 定点链的 L2/L3 对拍已于同晚完成，结果见本文末节与 `design/downstream_parity_results.md`。

## 配置

| key | 降采样 | α | 核 | ROI | 说明 |
|---|---|---|---|---:|---|
| `full_ref` | none | 0.05 | gauss9 | 32 | full-res IIR input, alpha=0.05, 9x9 Gaussian, 32x32 ROI (research components) |
| `half_ref` | mean | 0.05 | gauss5 | 16 | hardware parity: 2x2 mean, alpha=0.05, 5x5 Gaussian sigma=0.5, 16x16 ROI |
| `half_9x9` | mean | 0.05 | gauss9 | 16 | ablation: 2x2 mean, alpha=0.05, 9x9 Gaussian at half res |
| `half_binom` | mean | 0.05 | binom5 | 16 | ablation: 2x2 mean, alpha=0.05, pre-change RTL 5x5 positive binomial |
| `half_alpha` | mean | 0.0625 | gauss5 | 16 | ablation: 2x2 mean, pre-change RTL alpha=1/16, 5x5 Gaussian |
| `half_floor` | floor | 0.05 | gauss5 | 16 | ablation: 2x2 floor, alpha=0.05, 5x5 Gaussian |

## 阶段 3：IIR score 的 AUC / Pd@FA≤1

| key | AUC@FA≤1 | AUC@FA≤10 | AUC@FA≤20 | AUC@FA≤100 | Pd@FA≤1 | ΔAUC@100 vs full |
|---|---:|---:|---:|---:|---:|---:|
| `full_ref` | 0.736 | 0.865 | 0.887 | 0.930 | 0.839 | 0.0000 |
| `half_ref` | 0.588 | 0.833 | 0.864 | 0.920 | 0.816 | -0.0098 |
| `half_9x9` | 0.588 | 0.833 | 0.864 | 0.920 | 0.816 | -0.0098 |
| `half_binom` | 0.588 | 0.833 | 0.864 | 0.920 | 0.816 | -0.0098 |
| `half_alpha` | 0.595 | 0.834 | 0.864 | 0.920 | 0.815 | -0.0097 |
| `half_floor` | 0.588 | 0.833 | 0.864 | 0.920 | 0.816 | -0.0098 |

**按 SNR 的 Pd@FA≤1（重点 SNR 4/6）**

| key | SNR2 | SNR3 | SNR4 | SNR5 | SNR6 | SNR8 | SNR10 |
|---|---:|---:|---:|---:|---:|---:|---:|
| `full_ref` | 0.526 | 0.804 | 0.828 | 0.883 | 0.935 | 0.943 | 0.934 |
| `half_ref` | 0.571 | 0.767 | 0.796 | 0.860 | 0.909 | 0.805 | 0.786 |
| `half_9x9` | 0.571 | 0.767 | 0.796 | 0.860 | 0.909 | 0.805 | 0.786 |
| `half_binom` | 0.571 | 0.767 | 0.796 | 0.860 | 0.909 | 0.805 | 0.786 |
| `half_alpha` | 0.554 | 0.765 | 0.795 | 0.861 | 0.908 | 0.836 | 0.797 |
| `half_floor` | 0.556 | 0.767 | 0.796 | 0.860 | 0.909 | 0.805 | 0.785 |

## 阶段 3：IIR 阈值 + CCL 检出（不加匹配滤波）

| key | Pd pooled | FA/帧 | ΔPd vs full |
|---|---:|---:|---:|
| `full_ref` | 0.862 | 2.74 | 0.0000 |
| `half_ref` | 0.808 | 0.89 | -0.0547 |
| `half_9x9` | 0.808 | 0.89 | -0.0547 |
| `half_binom` | 0.808 | 0.89 | -0.0547 |
| `half_alpha` | 0.808 | 0.88 | -0.0547 |
| `half_floor` | 0.808 | 0.89 | -0.0546 |

| key | SNR2 | SNR3 | SNR4 | SNR5 | SNR6 | SNR8 | SNR10 |
|---|---:|---:|---:|---:|---:|---:|---:|
| `full_ref` | 0.592 | 0.845 | 0.861 | 0.896 | 0.949 | 0.953 | 0.942 |
| `half_ref` | 0.561 | 0.765 | 0.791 | 0.852 | 0.903 | 0.902 | 0.881 |
| `half_9x9` | 0.561 | 0.765 | 0.791 | 0.852 | 0.903 | 0.902 | 0.881 |
| `half_binom` | 0.561 | 0.765 | 0.791 | 0.852 | 0.903 | 0.902 | 0.881 |
| `half_alpha` | 0.558 | 0.765 | 0.790 | 0.852 | 0.904 | 0.903 | 0.883 |
| `half_floor` | 0.562 | 0.765 | 0.792 | 0.852 | 0.903 | 0.902 | 0.881 |

## 阶段 4：匹配滤波 + CCL 的 Pd / FA / ROI

| key | Pd pooled | FA/帧 | ROI/帧 | ROI 像素占比 | ΔPd vs full |
|---|---:|---:|---:|---:|---:|
| `full_ref` | 0.907 | 3.00 | 11.80 | 4.61% | 0.0000 |
| `half_ref` | 0.828 | 1.82 | 9.85 | 3.85% | -0.0796 |
| `half_9x9` | 0.368 | 3.47 | 7.04 | 2.75% | -0.5392 |
| `half_binom` | 0.183 | 4.20 | 5.98 | 2.33% | -0.7242 |
| `half_alpha` | 0.828 | 1.83 | 9.86 | 3.85% | -0.0792 |
| `half_floor` | 0.828 | 1.80 | 9.83 | 3.84% | -0.0792 |

**按 SNR 的 Pd（重点 SNR 4/6）**

| key | SNR2 | SNR3 | SNR4 | SNR5 | SNR6 | SNR8 | SNR10 |
|---|---:|---:|---:|---:|---:|---:|---:|
| `full_ref` | 0.716 | 0.917 | 0.911 | 0.928 | 0.968 | 0.961 | 0.950 |
| `half_ref` | 0.592 | 0.794 | 0.811 | 0.867 | 0.920 | 0.916 | 0.895 |
| `half_9x9` | 0.225 | 0.339 | 0.378 | 0.405 | 0.469 | 0.393 | 0.368 |
| `half_binom` | 0.110 | 0.163 | 0.198 | 0.185 | 0.226 | 0.209 | 0.191 |
| `half_alpha` | 0.592 | 0.794 | 0.812 | 0.868 | 0.920 | 0.916 | 0.895 |
| `half_floor` | 0.593 | 0.795 | 0.811 | 0.869 | 0.920 | 0.916 | 0.895 |

## 2×2 平均的点目标峰值损失

| PSF σ (full-res px) | 峰值比均值 | p05 | p95 | 平均损失 dB | 最差 dB |
|---|---:|---:|---:|---:|---:|
| 0.8 | 0.717 | 0.577 | 0.887 | -2.88 | -5.47 |
| 1 | 0.798 | 0.686 | 0.926 | -1.96 | -3.79 |
| 1.2 | 0.851 | 0.762 | 0.949 | -1.40 | -2.75 |

## 结论（按本次数字自动生成）

- **阶段 3 分辨率损失**：half_ref 相对 full_ref，pooled AUC@FA≤100 变化 -0.0098；SNR4 -0.0181，SNR6 -0.0076。
- **阶段 4 分辨率损失**：half_ref pooled Pd 变化 -0.0796；按背景范围 -0.1358（IMG_0408）～ -0.0160（IMG_0903），池化数字掩盖了背景相关差异。
- **输入差异（S4-INPUT）**：full_ref 的 IIR-score 输入在 9×9 匹配滤波下 pooled Pd 0.9073、FA 3.00/帧、ROI 11.80/帧；调研 `run_coarse` 的配准帧差为 0.9651、7.50/帧、16.86/帧。这是输入分布差异，不是分辨率差异，验收时要分开记账。
- **核结构（半分辨率）**：9×9 Gaussian σ=1.0 相对 5×5 σ=0.5 的 Pd 变化 -0.4596，全正 5×5 二项式变化 -0.6446。σ 未随分辨率缩放与正核/DC 响应是主要掉点源。
- **α 口径**：α=1/16 相对 α=0.05，阶段 3 AUC@FA≤100 变化 +0.0001，阶段 4 pooled Pd 变化 +0.0004。性能代价可忽略，但参数口径仍与调研不一致，应按 S3-ALPHA 改成 13/256 或取得明确接受。
- **2×2 舍入**：两级 floor 相对精确均值，阶段 4 Pd 变化 +0.0004，可忽略。
- **自检**：full_ref 阶段 3 AUC@FA≤100 SNR4 0.937790（完全一致）；SNR6 0.976430（完全一致）（`bg_results.json` 的 iir_a005），两者一致，说明本基线与调研 `run_bg` 同口径。
- **ROI 尺寸**：half_ref 用 16×16 与调研 32×32 全分辨率同物理视场，ROI 像素占比 3.85%。若 RTL 保留 32×32 半分辨率，每 ROI 面积 ×4，占比约 15.4%，数据缩减从约 26.0× 降到约 6.5×；这是 S4-ROI-SIZE 需要拍板的点。
- **建议**：采用 half_ref 作为 RTL 目标算法（2×2 平均、α=13/256、5×5 σ=0.5 零均值 Gaussian、加权质心、16×16 ROI），RTL 侧按 S4-MF-KERNEL/S4-CENTROID 改造；若系统需要 64×64 全分辨率视场，则保留 32×32 半分辨率 ROI 并接受 4× ROI 数据量。

## RTL 定点链 L2/L3（2026-12-07 晚）

`py/tools/downstream_parity.py` 在同一 84 序列协议上，把 RTL 镜像定点链（2×2 floor → IIR α=13/256 → Q6 匹配 → CCL → 整数质心 → top-4 ROI）与研究 float 链对齐。门配置为 `fixed` vs `half_ref_top4`（同为 4 候选预算、排除 2-px 匹配滤波边界的公共 FOV）；`fixed_deploy` 为 THRESH=450、32×32 部署参数。**本节是 Q4/top-8 之前的口径**；收口后的 Q4 质心 + top-8 结果见 `design/downstream_parity_results.md`（top-8 ΔPd +0.0341 单向 PASS、无候选上限 +0.0026、ΔAUC −0.0001）。

| 层 | 指标 | 结果 |
|---|---|---|
| L2 | 2×2 平均 vs 精确均值 | max \|Δ\| 1 DN |
| L2 | IIR 同输入 fixed vs float | Pearson 0.99998、RMS 0.59 DN、mask IoU 0.9928 |
| L2 | Q6 核 vs float 5×5 σ=0.5 | cosine 0.999618、max 系数差 0.0115 |
| L2 | matched 输出 vs float | Pearson 0.99967、best scale 1.0750、RMS after scale 1.4539 DN、mask IoU 0.9576 |
| L2 | 整数质心 vs float | ≤0.5 px |
| L3 | Stage 3 AUC@FA≤100 | **0.9198 vs 0.9199**，Δ −0.0001（逐 SNR 最大差 0.0004） |
| L3 | Stage 4 Pd（公共 FOV、top-4） | **0.4107 vs 0.4018**，Δ **+0.0089**；FA 0.31 vs 0.40/帧 |
| L3 | Stage 4 部署 450/32×32 | Pd **0.4063**，Δ **+0.0045**；FA 0.26/帧；ROI 占比 6.01% |
| 消融 | 2×2 floor vs mean | ΔPd +0.0001 |
| 消融 | warm-up 8 帧 | ΔPd −0.0001 |
| 消融 | 不设限 vs top-4 | 研究 `half_ref` Pd 0.8277 → top-4 0.4018 |

自检：重算 `half_ref` 与 `parity_results.json` 完全一致（ΔAUC=0、ΔPd=0）。门判定 **PASS**。

**边界**：① top-4 是 RTL 每帧取数预算，研究不设限指标需要扩 N_ROI（功能变更，不在本周停止线内）；② 匹配滤波四边 2-px 死区已从比较 FOV 排除；③ 部署 32×32 ROI 为研究 16×16 的 4× 面积，Pd 差 0.0045；④ 84 序列为合成/已知参数，无真实相机数据。前述 `half_ref` 相对 `full_ref` 的 −0.0098 AUC / −0.0796 Pd 仍是**分辨率折中**的代价，与本节的定点 vs float 差分开记账。

## 复现

```powershell
cd G:\python-G\phd\photo\py
uv run python -m downstreambench.parity --quick
uv run python -m downstreambench.parity
```
