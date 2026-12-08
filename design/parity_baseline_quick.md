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

> **RTL 状态（2026-12-07 晚）**：RTL 已改为 α=13/256、5×5 零均值 Q6 核（σ≈0.5）、加权质心，见 `design/algorithm_parity.md` §5。下表中的 `half_alpha`/`half_binom` 是改造前消融，保留用于说明改核/改 α 的依据。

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
| `full_ref` | 0.726 | 0.910 | 0.933 | 0.986 | 0.862 | 0.0000 |
| `half_ref` | 0.682 | 0.885 | 0.908 | 0.945 | 0.846 | -0.0412 |
| `half_9x9` | 0.682 | 0.885 | 0.908 | 0.945 | 0.846 | -0.0412 |
| `half_binom` | 0.682 | 0.885 | 0.908 | 0.945 | 0.846 | -0.0412 |
| `half_alpha` | 0.696 | 0.888 | 0.909 | 0.945 | 0.846 | -0.0409 |
| `half_floor` | 0.697 | 0.887 | 0.909 | 0.945 | 0.846 | -0.0409 |

**按 SNR 的 Pd@FA≤1（重点 SNR 4/6）**

| key | SNR4 |
|---|---:|
| `full_ref` | 0.862 |
| `half_ref` | 0.846 |
| `half_9x9` | 0.846 |
| `half_binom` | 0.846 |
| `half_alpha` | 0.846 |
| `half_floor` | 0.846 |

## 阶段 3：IIR 阈值 + CCL 检出（不加匹配滤波）

| key | Pd pooled | FA/帧 | ΔPd vs full |
|---|---:|---:|---:|
| `full_ref` | 0.938 | 2.86 | 0.0000 |
| `half_ref` | 0.831 | 0.86 | -0.1077 |
| `half_9x9` | 0.831 | 0.86 | -0.1077 |
| `half_binom` | 0.831 | 0.86 | -0.1077 |
| `half_alpha` | 0.831 | 0.86 | -0.1077 |
| `half_floor` | 0.831 | 0.86 | -0.1077 |

| key | SNR4 |
|---|---:|
| `full_ref` | 0.938 |
| `half_ref` | 0.831 |
| `half_9x9` | 0.831 |
| `half_binom` | 0.831 |
| `half_alpha` | 0.831 |
| `half_floor` | 0.831 |

## 阶段 4：匹配滤波 + CCL 的 Pd / FA / ROI

| key | Pd pooled | FA/帧 | ROI/帧 | ROI 像素占比 | ΔPd vs full |
|---|---:|---:|---:|---:|---:|
| `full_ref` | 0.938 | 2.43 | 11.14 | 4.35% | 0.0000 |
| `half_ref` | 0.862 | 0.43 | 8.43 | 3.29% | -0.0769 |
| `half_9x9` | 0.508 | 1.57 | 6.29 | 2.46% | -0.4308 |
| `half_binom` | 0.338 | 2.57 | 5.71 | 2.23% | -0.6000 |
| `half_alpha` | 0.846 | 0.43 | 8.29 | 3.24% | -0.0923 |
| `half_floor` | 0.862 | 0.43 | 8.43 | 3.29% | -0.0769 |

**按 SNR 的 Pd（重点 SNR 4/6）**

| key | SNR4 |
|---|---:|
| `full_ref` | 0.938 |
| `half_ref` | 0.862 |
| `half_9x9` | 0.508 |
| `half_binom` | 0.338 |
| `half_alpha` | 0.846 |
| `half_floor` | 0.862 |

## 2×2 平均的点目标峰值损失

| PSF σ (full-res px) | 峰值比均值 | p05 | p95 | 平均损失 dB | 最差 dB |
|---|---:|---:|---:|---:|---:|
| 0.8 | 0.717 | 0.577 | 0.887 | -2.88 | -5.47 |
| 1 | 0.798 | 0.686 | 0.926 | -1.96 | -3.79 |
| 1.2 | 0.851 | 0.762 | 0.949 | -1.40 | -2.75 |

## 结论（按本次数字自动生成）

- **阶段 3 分辨率损失**：half_ref 相对 full_ref，pooled AUC@FA≤100 变化 -0.0412；SNR4 -0.0412。
- **阶段 4 分辨率损失**：half_ref pooled Pd 变化 -0.0769；按背景范围 -0.0769（8D5U5524）～ -0.0769（8D5U5524），池化数字掩盖了背景相关差异。
- **输入差异（S4-INPUT）**：full_ref 的 IIR-score 输入在 9×9 匹配滤波下 pooled Pd 0.9385、FA 2.43/帧、ROI 11.14/帧；调研 `run_coarse` 的配准帧差为 0.9651、7.50/帧、16.86/帧。这是输入分布差异，不是分辨率差异，验收时要分开记账。
- **核结构（半分辨率）**：9×9 Gaussian σ=1.0 相对 5×5 σ=0.5 的 Pd 变化 -0.3538，全正 5×5 二项式变化 -0.5231。σ 未随分辨率缩放与正核/DC 响应是主要掉点源。
- **α 口径**：α=1/16 相对 α=0.05，阶段 3 AUC@FA≤100 变化 +0.0003，阶段 4 pooled Pd 变化 -0.0154。性能代价可忽略，但参数口径仍与调研不一致，应按 S3-ALPHA 改成 13/256 或取得明确接受。
- **2×2 舍入**：两级 floor 相对精确均值，阶段 4 Pd 变化 +0.0000，可忽略。
- **自检**：full_ref 阶段 3 AUC@FA≤100 SNR4 0.985758 vs 0.937790（差 +4.8e-02）（`bg_results.json` 的 iir_a005），两者一致，说明本基线与调研 `run_bg` 同口径。
- **ROI 尺寸**：half_ref 用 16×16 与调研 32×32 全分辨率同物理视场，ROI 像素占比 3.29%。若 RTL 保留 32×32 半分辨率，每 ROI 面积 ×4，占比约 13.2%，数据缩减从约 30.4× 降到约 7.6×；这是 S4-ROI-SIZE 需要拍板的点。
- **建议**：采用 half_ref 作为 RTL 目标算法（2×2 平均、α=13/256、5×5 σ=0.5 零均值 Gaussian、加权质心、16×16 ROI），RTL 侧按 S4-MF-KERNEL/S4-CENTROID 改造；若系统需要 64×64 全分辨率视场，则保留 32×32 半分辨率 ROI 并接受 4× ROI 数据量。

## 复现

```powershell
cd G:\python-G\phd\photo\py
uv run python -m downstreambench.parity --quick
uv run python -m downstreambench.parity
```
