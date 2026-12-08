# S4-INPUT：研究检测器在 RTL 同口径 IIR 输入上的复查

日期：2026-12-07　｜　脚本：`py/tools/s4_input_rebaseline.py`

## 口径

- 同一批 **84 序列**（4 背景 × 7 SNR × 3 seed，24 帧，EVAL_START=9），评价帧 t=9..23。
- 输入与 RTL 同口径：**2×2 floor 平均 → IIR α=13/256（浮点等价）→ 前 8 帧写通 → t≥9 出分**；这是 `downstream_parity.iir_warm8_float(mode="floor")` 的配置。
- 阈值只用每背景 20 帧噪声、经同一输入变换后在 Pfa=1e-5 标定；dual 沿用研究口径的 1e-2/1e-4 双阈值；真值不参与标定。
- 半分辨率（256×256）检测：8 连通组件 + float 加权质心（权重 score−threshold）；匹配半径 1 个半分辨率 px，真值按 (x−0.5)/2 映射。
- top-4 列用 `detect_components_np(top_k=4)`，按 peak、再按 area 排序；localmax 的 top-4 在局部极大掩膜上按同一 peak/area 规则取前 4（保留其检测语义）。
- “不设限”列不做候选数截断。

### 空间参数缩放

| 检测器 | 本次半分辨率参数 |
|---|---|
| `global` | no spatial kernel (IIR score) |
| `dual` | no spatial kernel (IIR score, low/high thresholds) |
| `ca_cfar` | 7x7 window / 3x3 guard (full-res 15x15 / 5x5 scaled by 1/2) |
| `os_cfar` | 7x7, 75th percentile (full-res 15x15 scaled) |
| `tophat` | 5x5 (full-res 9x9 scaled) |
| `matched` | 5x5 zero-mean Gaussian sigma=0.5 (full-res 9x9 sigma=1 scaled) |
| `localmax` | no spatial kernel (3x3 local maxima) |

## 分解表：从研究主基准到 RTL 定点

| 步骤 | Pd | 相对上一步 | 来源 |
|---|---:|---:|---|
| 配准帧差（研究主基准，matched，不设限） | 0.9651 | — | `coarse_results.json` operating_point_pooled.matched |
| IIR 全分辨率（full_ref，9×9，不设限） | 0.9073 | -0.0578 | `parity_results.json` stage4.full_ref.pooled |
| IIR 半分辨率（half_ref，5×5，不设限） | 0.8277 | -0.0796 | `parity_results.json` stage4.half_ref.pooled |
| top-4（half_ref_top4，同一 IIR 输入） | 0.4002 | -0.4275 | `downstream_parity.json` stage4.half_ref_top4.pooled |
| RTL 定点（fixed，interior 视场） | 0.4107 | +0.0105 | `downstream_parity.json` stage4_interior.fixed.pooled |

注：表中前四段（五个台阶）是同一研究口径下的逐步损失（输入 → 分辨率 → 4 候选上限）；最后一步的 0.4107 是 **interior 视场**（半分辨率坐标 2..W−3）的 RTL 定点结果，与同视场的 half_ref_top4（0.4018）差 +0.0089；与全视场 0.4002 相比的差值含视场口径差，不是纯算术差。

## 本次运行：7 个检测器在 RTL 输入上的指标

| 检测器 | Pd 不设限 | Pd top-4 | FA/帧 不设限 | FA/帧 top-4 | ROI/帧 不设限 | ROI/帧 top-4 | ROI 占比 16×16 (top-4) | ROI 占比 32×32 (top-4) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `global` | 0.8080 | 0.3969 | 0.89 | 0.07 | 8.73 | 3.92 | 1.53% | 6.12% |
| `dual` | 0.8498 | 0.3976 | 4.12 | 0.11 | 12.36 | 3.97 | 1.55% | 6.20% |
| `ca_cfar` | 0.7571 | 0.3971 | 0.83 | 0.11 | 8.17 | 3.96 | 1.55% | 6.19% |
| `os_cfar` | 0.0047 | 0.0047 | 0.66 | 0.66 | 0.71 | 0.70 | 0.27% | 1.10% |
| `tophat` | 0.7702 | 0.3807 | 1.28 | 0.20 | 8.75 | 3.89 | 1.52% | 6.08% |
| `matched` | 0.8280 | 0.4003 | 1.80 | 0.06 | 9.83 | 3.95 | 1.54% | 6.16% |
| `localmax` | 0.7676 | 0.3916 | 1.29 | 0.12 | 8.74 | 3.92 | 1.53% | 6.12% |

**排名（pooled Pd）**

- top-4：`matched` > `dual` > `ca_cfar` > `global` > `localmax` > `tophat` > `os_cfar`
- 不设限：`dual` > `matched` > `global` > `tophat` > `localmax` > `ca_cfar` > `os_cfar`

**按 SNR 的 top-4 Pd**

| 检测器 | SNR2 | SNR3 | SNR4 | SNR5 | SNR6 | SNR8 | SNR10 |
|---|---:|---:|---:|---:|---:|---:|---:|
| `global` | 0.3394 | 0.3985 | 0.4091 | 0.4110 | 0.4117 | 0.4052 | 0.4036 |
| `dual` | 0.3503 | 0.3997 | 0.4080 | 0.4059 | 0.4111 | 0.4052 | 0.4030 |
| `ca_cfar` | 0.3618 | 0.3979 | 0.4040 | 0.4076 | 0.4059 | 0.4035 | 0.3990 |
| `os_cfar` | 0.0046 | 0.0057 | 0.0091 | 0.0011 | 0.0035 | 0.0085 | 0.0006 |
| `tophat` | 0.3062 | 0.3883 | 0.4017 | 0.3990 | 0.3967 | 0.3882 | 0.3846 |
| `matched` | 0.3589 | 0.4036 | 0.4091 | 0.4110 | 0.4117 | 0.4047 | 0.4030 |
| `localmax` | 0.3394 | 0.3979 | 0.4074 | 0.4104 | 0.4036 | 0.3893 | 0.3932 |

> **OS-CFAR 口径警告**：7×7 有符号 p75 在噪声尾部可接近 0，Pfa=1e-5 极值分位由近零分母决定（本次各背景阈值 60739–128898；首个背景局部 p75<1 的像素 1246/720896），导致该检测器几乎无检出。其排名是窗口缩放到 7×7 后的标定病态，不应解读为检测器本身优劣；其余 6 个检测器不受影响。

## 结论

- **matched 在 RTL 输入上**：top-4 Pd **0.4003**、不设限 Pd **0.8280**；top-4 排名第 **1**，不设限排名第 **2**。
- **选型结论：matched 仍是首选**。RTL 链每帧只取 top-4 候选，在该预算下 matched 的 Pd 居首，且 top-4 FA/帧处于最低档；空间参数按分辨率缩放没有翻转研究主基准的结论。
- 不设限口径下 `dual` 的 Pd 比 matched 高 +0.0218，但 FA/帧 4.12 vs 1.80、ROI/帧 12.36 vs 9.83；RTL 只取 top-4，故不改变选型。
- top-4 上 matched 对第二名的领先为 +0.0027；较研究主基准（匹配帧差上 0.9651 对 dual 0.9205）明显收窄，后续若再改窗口或阈值，应重新复核该选型。
- 分解表的关键差值：配准帧差→IIR 全分辨率 -0.0578（输入分布），IIR 全→半分辨率 -0.0796（分辨率），半分辨率→top-4 -0.4275（4 候选上限，最大掉点源），→RTL 定点 +0.0105（同视场，算术一致性）。
- ROI 成本：matched top-4 的 16×16 ROI 像素占比 1.54%；若部署用 32×32 半分辨率 ROI，占比 6.16%。

## 与既有 half_ref 口径的差异

- 本次使用 `--match-radius 1`：1 个半分辨率 px = parity.py `half_ref` 的 **2 个全分辨率 px** 匹配口径，绝对 Pd 与 0.8277/0.4002/0.4018 直接可比。
- 本次 84 序列的 matched 不设限/top-4 是“研究检测器 + RTL 输入”的组合，不属于 RTL 定点链；RTL 定点数字仍取 `downstream_parity.json`。

## 阈值（每背景，20 帧噪声，Pfa=1e-5）

| 背景 | global | dual low | dual high | localmax | ca_cfar | os_cfar | tophat | matched |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 8D5U5524 | 435.217 | 213.546 | 373.901 | 435.217 | 5.699 | 119811.250 | 640.606 | 440.647 |
| IMG_0408 | 477.008 | 65.266 | 429.287 | 477.008 | 16.483 | 128897.641 | 492.151 | 457.748 |
| IMG_0615 | 353.346 | 77.680 | 275.991 | 353.346 | 8.514 | 60738.988 | 511.014 | 348.835 |
| IMG_0903 | 161.469 | 68.265 | 140.821 | 161.469 | 6.844 | 77557.836 | 225.888 | 155.483 |

## 复现

```powershell
cd G:\python-G\phd\photo\py
uv run python -m tools.s4_input_rebaseline --quick
uv run python -m tools.s4_input_rebaseline
```

## 2026-12-07 收口补记：Q4 质心与 top-8

本报告的分析口径仍是 **top-4 / 整数质心**，用于回答“研究检测器换到 RTL 同口径输入后排序是否改变”。RTL 收口后部署与 parity 数字如下（`design/downstream_parity_results.md`）：

- 质心升级为 **Q4**（13 步除法，1/16 px）后，`fixed`（top-4）interior Pd 0.4288 vs `half_ref_top4` 0.4018（Δ +0.0270）；不设限 `fixed_uncapped` 0.8303 vs `half_ref` 0.8277（Δ **+0.0026**），证明算术对齐。
- 部署扩展为 **N_ROI=8**：`fixed_top8` 0.7751 vs `half_ref_top8` 0.7410（Δ **+0.0341**，单向 gate PASS，固定点更优）；候选上限使研究 `half_ref` 从 0.8277 降到 0.7410（−0.0866）。
- 结论不变：最大掉点源是候选上限，不是输入口径或算术；Q4 消除了整数质心的 ±0.5 px 量化损失。
