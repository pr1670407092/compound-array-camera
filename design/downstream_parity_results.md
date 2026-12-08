# 下游阶段 3/4 固定点↔研究算法 L2/L3 对齐

日期：2026-12-07　｜　脚本：`py/tools/downstream_parity.py`

## 口径

- 与 `parity_baseline_results.md` 同一批 84 序列（4 背景 × 7 SNR × 3 seed，24 帧，EVAL_START=9）。
- `fixed` = RTL 镜像链：2×2 两次移位平均、IIR α=13/256、8 帧 warm-up（首帧 score=9）、Q6 5×5 零均值 matched、top-4/top-8 CCL、整数加权质心、16×16 ROI。
- `half_ref` = 研究链 2×2 精确平均、α=0.05、float 5×5 σ=0.5 Gaussian、16×16 ROI；`floor_ref` 仅把降采样换成 RTL 的 floor；`warm8_float` 再换成 RTL warm-up（t≥9 输出），用来分解 L2 误差来源。
- `fixed_deploy` = 板上默认：THRESH=450、16×16 ROI、top-8；只作部署行为记录，不参与固定点↔浮点 gate。
- 阈值：每背景 20 帧噪声、Pfa=1e-5；`fixed` 用固定点噪声自标定，float 用浮点噪声自标定。
- L3 的全分辨率基线 `full_ref` 直接读 `data/downstreambench/parity_results.json`（同一确定性序列集）。

## L2：模块级固定点↔浮点

| 对比 | Pearson | mean abs | max abs | RMS | best scale | RMS after scale | mask IoU |
|---|---:|---:|---:|---:|---:|---:|---:|
| downsample_fixed_vs_mean | 1.00000 | 0.4991 | 1.0000 | 0.5856 | 1.0002 | 0.4306 | - |
| iir_fixed_vs_warm8 | 0.99998 | 0.5154 | 1.0493 | 0.5924 | 0.9999 | 0.5924 | 0.9928 |
| iir_warm8_vs_floor | 1.00000 | 0.0279 | 3.0350 | 0.0489 | 0.9996 | 0.0446 | 0.9992 |
| iir_fixed_vs_floor | 0.99998 | 0.5163 | 3.9218 | 0.5944 | 0.9995 | 0.5939 | 0.9936 |
| matched_fixed_vs_float | 0.99967 | 2.4603 | 90.3835 | 3.9433 | 1.0750 | 1.4539 | 0.9576 |

`downsample` 的误差单位是 DN；IIR/matched 的 fixed-vs-float 是同一输入下的算术差；`iir_fixed_vs_floor` 含 warm-up 差，`iir_warm8_vs_floor` 单独量化 warm-up。

Q6 matched kernel vs float Gaussian σ=0.5: cosine **0.999618**, best scale q6/float = **0.9277**, max |q6−scale·float| = **0.0115**。

## Stage 3：IIR score 的 AUC / Pd@FA≤1

| key | AUC@FA≤1 | AUC@FA≤10 | AUC@FA≤100 | Pd@FA≤1 | ΔAUC@100 vs half_ref | ΔPd@FA1 vs half_ref |
|---|---:|---:|---:|---:|---:|---:|
| `full_ref`(研究) | 0.7359 | 0.8655 | 0.9297 | 0.8386 | 0.0098 | 0.0228 |
| `half_ref` | 0.5879 | 0.8330 | 0.9199 | 0.8158 | 0.0000 | 0.0000 |
| `half_ref_top4` | 0.5879 | 0.8330 | 0.9199 | 0.8158 | 0.0000 | 0.0000 |
| `half_ref_top8` | 0.5879 | 0.8330 | 0.9199 | 0.8158 | 0.0000 | 0.0000 |
| `floor_ref` | 0.5879 | 0.8329 | 0.9199 | 0.8156 | -0.0000 | -0.0002 |
| `warm8_float` | 0.5879 | 0.8329 | 0.9199 | 0.8156 | -0.0000 | -0.0002 |
| `fixed` | 0.5878 | 0.8327 | 0.9198 | 0.8156 | -0.0001 | -0.0002 |
| `fixed_top8` | 0.5878 | 0.8327 | 0.9198 | 0.8156 | -0.0001 | -0.0002 |
| `fixed_uncapped` | 0.5878 | 0.8327 | 0.9198 | 0.8156 | -0.0001 | -0.0002 |
| `fixed_deploy` | 0.5878 | 0.8327 | 0.9198 | 0.8156 | -0.0001 | -0.0002 |

## Stage 3：IIR 阈值 + CCL（top-4 / top-8 / 不设上限）

| key | Pd pooled | FA/帧 | ΔPd vs half_ref |
|---|---:|---:|---:|
| `half_ref` | 0.8078 | 0.89 | 0.0000 |
| `half_ref_top4` | 0.3969 | 0.07 | -0.4109 |
| `half_ref_top8` | 0.7294 | 0.31 | -0.0784 |
| `floor_ref` | 0.3969 | 0.07 | -0.4109 |
| `warm8_float` | 0.3969 | 0.07 | -0.4109 |
| `fixed` | 0.3969 | 0.07 | -0.4109 |
| `fixed_top8` | 0.7291 | 0.30 | -0.0787 |
| `fixed_uncapped` | 0.8076 | 0.87 | -0.0002 |
| `fixed_deploy` | 0.7291 | 0.30 | -0.0787 |

## Stage 4：matched + CCL 的 Pd / FA / ROI

| key | Pd pooled | FA/帧 | ROI/帧 | ROI 像素占比 | ΔPd vs half_ref |
|---|---:|---:|---:|---:|---:|
| `full_ref`(研究) | 0.9073 | 3.00 | 11.80 | 4.61% | 0.0796 |
| `half_ref` | 0.8277 | 1.82 | 9.85 | 3.85% | 0.0000 |
| `half_ref_top4` | 0.4002 | 0.06 | 3.94 | 1.54% | -0.4275 |
| `half_ref_top8` | 0.7413 | 0.28 | 7.47 | 2.92% | -0.0863 |
| `floor_ref` | 0.4003 | 0.06 | 3.95 | 1.54% | -0.4274 |
| `warm8_float` | 0.4003 | 0.06 | 3.95 | 1.54% | -0.4274 |
| `fixed` | 0.4006 | 0.05 | 3.94 | 1.54% | -0.4271 |
| `fixed_top8` | 0.7295 | 0.35 | 7.42 | 2.90% | -0.0982 |
| `fixed_uncapped` | 0.7823 | 1.83 | 9.42 | 3.68% | -0.0453 |
| `fixed_deploy` | 0.6740 | 0.21 | 6.75 | 2.64% | -0.1537 |

## Stage 4（排除 2-pixel 边界，公共 FOV）

RTL `ds_matched5` 只在中心 2..W-3 / 2..H-3 输出有效值；为比较同一视场，下表只统计半分辨率坐标落在该区域的真值。

| key | Pd pooled | FA/帧 | ROI/帧 | ROI 像素占比 | ΔPd vs half_ref_top8 |
|---|---:|---:|---:|---:|---:|
| `half_ref` | 0.8277 | 2.54 | 9.85 | 3.85% | 0.0866 |
| `half_ref_top4` | 0.4018 | 0.40 | 3.94 | 1.54% | -0.3392 |
| `half_ref_top8` | 0.7410 | 0.93 | 7.47 | 2.92% | 0.0000 |
| `floor_ref` | 0.4019 | 0.40 | 3.95 | 1.54% | -0.3391 |
| `warm8_float` | 0.4018 | 0.40 | 3.95 | 1.54% | -0.3392 |
| `fixed` | 0.4288 | 0.15 | 3.94 | 1.54% | -0.3122 |
| `fixed_top8` | 0.7751 | 0.58 | 7.42 | 2.90% | 0.0341 |
| `fixed_uncapped` | 0.8303 | 2.08 | 9.42 | 3.68% | 0.0892 |
| `fixed_deploy` | 0.7168 | 0.42 | 6.75 | 2.64% | -0.0243 |

**按 SNR 的 Stage 3 AUC@FA≤100**

| key | SNR2 | SNR3 | SNR4 | SNR5 | SNR6 | SNR8 | SNR10 |
|---|---:|---:|---:|---:|---:|---:|---:|
| `half_ref` | 0.7730 | 0.9200 | 0.9197 | 0.9366 | 0.9688 | 0.9592 | 0.9655 |
| `half_ref_top4` | 0.7730 | 0.9200 | 0.9197 | 0.9366 | 0.9688 | 0.9592 | 0.9655 |
| `half_ref_top8` | 0.7730 | 0.9200 | 0.9197 | 0.9366 | 0.9688 | 0.9592 | 0.9655 |
| `floor_ref` | 0.7730 | 0.9199 | 0.9197 | 0.9365 | 0.9688 | 0.9591 | 0.9655 |
| `warm8_float` | 0.7730 | 0.9198 | 0.9197 | 0.9365 | 0.9688 | 0.9592 | 0.9656 |
| `fixed` | 0.7726 | 0.9196 | 0.9196 | 0.9365 | 0.9688 | 0.9592 | 0.9655 |
| `fixed_top8` | 0.7726 | 0.9196 | 0.9196 | 0.9365 | 0.9688 | 0.9592 | 0.9655 |
| `fixed_uncapped` | 0.7726 | 0.9196 | 0.9196 | 0.9365 | 0.9688 | 0.9592 | 0.9655 |
| `fixed_deploy` | 0.7726 | 0.9196 | 0.9196 | 0.9365 | 0.9688 | 0.9592 | 0.9655 |

**按 SNR 的 Stage 4 Pd（interior）**

| key | SNR2 | SNR3 | SNR4 | SNR5 | SNR6 | SNR8 | SNR10 |
|---|---:|---:|---:|---:|---:|---:|---:|
| `half_ref` | 0.5889 | 0.7902 | 0.8072 | 0.8676 | 0.9262 | 0.9162 | 0.8988 |
| `half_ref_top4` | 0.3562 | 0.4066 | 0.4160 | 0.4098 | 0.4144 | 0.4106 | 0.3991 |
| `half_ref_top8` | 0.5555 | 0.7123 | 0.7388 | 0.7853 | 0.8148 | 0.7947 | 0.7869 |
| `floor_ref` | 0.3569 | 0.4066 | 0.4160 | 0.4098 | 0.4144 | 0.4106 | 0.3991 |
| `warm8_float` | 0.3562 | 0.4066 | 0.4160 | 0.4098 | 0.4144 | 0.4106 | 0.3991 |
| `fixed` | 0.3808 | 0.4309 | 0.4391 | 0.4389 | 0.4468 | 0.4364 | 0.4287 |
| `fixed_top8` | 0.5776 | 0.7410 | 0.7631 | 0.8233 | 0.8574 | 0.8363 | 0.8284 |
| `fixed_uncapped` | 0.5958 | 0.7895 | 0.8116 | 0.8708 | 0.9293 | 0.9169 | 0.8994 |
| `fixed_deploy` | 0.4111 | 0.6494 | 0.7096 | 0.7973 | 0.8294 | 0.8123 | 0.8102 |

## 分解与 gate

| 对比 | ΔAUC@100 | ΔPd (stage4, interior) | ΔFA/帧 | 结论 |
|---|---:|---:|---:|---|
| fixed vs warm8_float (IIR/matched fixed-point) | -0.0001 | +0.0270 | -0.24 | 记录 |
| warm8_float vs floor_ref (warm-up) | +0.0000 | -0.0001 | +0.00 | PASS |
| floor_ref vs half_ref_top4 (2x2 rounding) | -0.0000 | +0.0001 | +0.00 | PASS |
| fixed vs half_ref_top4 (same 4-candidate budget) | -0.0001 | +0.0270 | -0.24 | 记录 |
| fixed_top8 vs half_ref_top8 (same 8-candidate budget) | -0.0001 | +0.0341 | -0.35 | PASS |
| half_ref vs half_ref_top4 (CCL candidate cap 4) | +0.0000 | +0.4258 | +2.14 | 记录 |
| half_ref vs half_ref_top8 (CCL candidate cap 8) | +0.0000 | +0.0866 | +1.61 | 记录 |
| fixed_uncapped vs half_ref (Q6/border, no cap) | -0.0001 | +0.0026 | -0.45 | PASS |
| fixed_deploy vs fixed_top8 (THRESH=450/16x16 ROI) | +0.0000 | -0.0583 | -0.16 | 记录 |

Gate：固定点↔同输入浮点的 ΔAUC@100 ≤0.01、ΔFA ≤0.5/帧；ΔPd 为单向门限——固定点不得比浮点差 0.01 以上，优于浮点按量化/候选排序余量记录、不判失败。对齐 gate 用 `fixed_top8` vs `half_ref_top8`（同一 8 候选预算，匹配部署 N_ROI=8）；`fixed_uncapped` vs `half_ref` 单独量化 Q6/边界算术差（无候选上限）；`half_ref` vs `half_ref_top4`/`half_ref_top8` 量化 CCL 候选上限的系统损失；`fixed_deploy` 的 THRESH=450/16×16 ROI 是部署配置，单独记录。

## 结论

- 固定点链 vs 研究 half_ref_top8（同一 8 候选预算，部署 N_ROI=8）：ΔAUC@FA≤100 = -0.0001，ΔPd = +0.0341，ΔFA = -0.35/帧；L2 gate PASS。 阶段 3/4 的 RTL 镜像链与 half_ref 算术对齐：AUC/FA 双向达标、Pd 无劣化；top-8 的 ΔPd 是 Q6 峰值量化下候选排序的有利余量，无候选上限时 ΔPd = +0.0026。 top-8 候选上限使研究 half_ref 的 stage4 Pd 变化 -0.0866；这是 RTL 的取数带宽约束，不是算术不对齐。 自检：重算 half_ref 与 parity_results.json 的 ΔAUC=+0.000000、ΔPd=+0.000000。

## 复现

```powershell
cd G:\python-G\phd\photo\py
uv run python -m tools.downstream_parity --quick
uv run python -m tools.downstream_parity
```
