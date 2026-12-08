# 下游阶段 3/4 固定点↔研究算法 L2/L3 对齐

日期：2026-12-07　｜　脚本：`py/tools/downstream_parity.py`

## 口径

- 与 `parity_baseline_results.md` 同一批 84 序列（4 背景 × 7 SNR × 3 seed，24 帧，EVAL_START=9）。
- `fixed` = RTL 镜像链：2×2 两次移位平均、IIR α=13/256、8 帧 warm-up（首帧 score=9）、Q6 5×5 零均值 matched、top-4/top-8 CCL、Q4 加权质心（1/16 px）、16×16 ROI。
- `half_ref` = 研究链 2×2 精确平均、α=0.05、float 5×5 σ=0.5 Gaussian、16×16 ROI；`floor_ref` 仅把降采样换成 RTL 的 floor；`warm8_float` 再换成 RTL warm-up（t≥9 输出），用来分解 L2 误差来源。
- `fixed_deploy` = 板上默认：THRESH=450、16×16 ROI、top-8；只作部署行为记录，不参与固定点↔浮点 gate。
- 阈值：每背景 20 帧噪声、Pfa=1e-5；`fixed` 用固定点噪声自标定，float 用浮点噪声自标定。
- L3 的全分辨率基线 `full_ref` 直接读 `data/downstreambench/parity_results.json`（同一确定性序列集）。

## L2：模块级固定点↔浮点

| 对比 | Pearson | mean abs | max abs | RMS | best scale | RMS after scale | mask IoU |
|---|---:|---:|---:|---:|---:|---:|---:|
| downsample_fixed_vs_mean | 1.00000 | 0.4999 | 1.0000 | 0.5860 | 1.0002 | 0.3431 | - |
| iir_fixed_vs_warm8 | 0.99999 | 0.5193 | 1.0490 | 0.5947 | 1.0000 | 0.5947 | 1.0000 |
| iir_warm8_vs_floor | 1.00000 | 0.0668 | 3.3591 | 0.0940 | 0.9997 | 0.0888 | 1.0000 |
| iir_fixed_vs_floor | 0.99999 | 0.5229 | 3.6467 | 0.6020 | 0.9996 | 0.6011 | 1.0000 |
| matched_fixed_vs_float | 0.99967 | 5.3672 | 119.9838 | 6.9363 | 1.0764 | 2.4080 | 0.9115 |

`downsample` 的误差单位是 DN；IIR/matched 的 fixed-vs-float 是同一输入下的算术差；`iir_fixed_vs_floor` 含 warm-up 差，`iir_warm8_vs_floor` 单独量化 warm-up。

Q6 matched kernel vs float Gaussian σ=0.5: cosine **0.999618**, best scale q6/float = **0.9277**, max |q6−scale·float| = **0.0115**。

## Stage 3：IIR score 的 AUC / Pd@FA≤1

| key | AUC@FA≤1 | AUC@FA≤10 | AUC@FA≤100 | Pd@FA≤1 | ΔAUC@100 vs half_ref | ΔPd@FA1 vs half_ref |
|---|---:|---:|---:|---:|---:|---:|
| `full_ref`(研究) | 0.7359 | 0.8655 | 0.9297 | 0.8386 | -0.0149 | -0.0075 |
| `half_ref` | 0.6824 | 0.8849 | 0.9446 | 0.8462 | 0.0000 | 0.0000 |
| `half_ref_top4` | 0.6824 | 0.8849 | 0.9446 | 0.8462 | 0.0000 | 0.0000 |
| `half_ref_top8` | 0.6824 | 0.8849 | 0.9446 | 0.8462 | 0.0000 | 0.0000 |
| `floor_ref` | 0.6967 | 0.8870 | 0.9448 | 0.8462 | 0.0002 | 0.0000 |
| `warm8_float` | 0.6967 | 0.8871 | 0.9448 | 0.8462 | 0.0002 | 0.0000 |
| `fixed` | 0.7110 | 0.8886 | 0.9451 | 0.8462 | 0.0005 | 0.0000 |
| `fixed_top8` | 0.7110 | 0.8886 | 0.9451 | 0.8462 | 0.0005 | 0.0000 |
| `fixed_uncapped` | 0.7110 | 0.8886 | 0.9451 | 0.8462 | 0.0005 | 0.0000 |
| `fixed_deploy` | 0.7110 | 0.8886 | 0.9451 | 0.8462 | 0.0005 | 0.0000 |

## Stage 3：IIR 阈值 + CCL（top-4 / top-8 / 不设上限）

| key | Pd pooled | FA/帧 | ΔPd vs half_ref |
|---|---:|---:|---:|
| `half_ref` | 0.8308 | 0.86 | 0.0000 |
| `half_ref_top4` | 0.4154 | 0.14 | -0.4154 |
| `half_ref_top8` | 0.7692 | 0.57 | -0.0615 |
| `floor_ref` | 0.4154 | 0.14 | -0.4154 |
| `warm8_float` | 0.4154 | 0.14 | -0.4154 |
| `fixed` | 0.4154 | 0.14 | -0.4154 |
| `fixed_top8` | 0.7692 | 0.57 | -0.0615 |
| `fixed_uncapped` | 0.8308 | 0.86 | 0.0000 |
| `fixed_deploy` | 0.7692 | 0.57 | -0.0615 |

## Stage 4：matched + CCL 的 Pd / FA / ROI

| key | Pd pooled | FA/帧 | ROI/帧 | ROI 像素占比 | ΔPd vs half_ref |
|---|---:|---:|---:|---:|---:|
| `full_ref`(研究) | 0.9073 | 3.00 | 11.80 | 4.61% | 0.0458 |
| `half_ref` | 0.8615 | 0.43 | 8.43 | 3.29% | 0.0000 |
| `half_ref_top4` | 0.4154 | 0.14 | 4.00 | 1.56% | -0.4462 |
| `half_ref_top8` | 0.8000 | 0.29 | 7.71 | 3.01% | -0.0615 |
| `floor_ref` | 0.4154 | 0.14 | 4.00 | 1.56% | -0.4462 |
| `warm8_float` | 0.4154 | 0.14 | 4.00 | 1.56% | -0.4462 |
| `fixed` | 0.4308 | 0.00 | 4.00 | 1.56% | -0.4308 |
| `fixed_top8` | 0.8000 | 0.43 | 7.86 | 3.07% | -0.0615 |
| `fixed_uncapped` | 0.8154 | 0.71 | 8.29 | 3.24% | -0.0462 |
| `fixed_deploy` | 0.7077 | 0.14 | 6.71 | 2.62% | -0.1538 |

## Stage 4（排除 2-pixel 边界，公共 FOV）

RTL `ds_matched5` 只在中心 2..W-3 / 2..H-3 输出有效值；为比较同一视场，下表只统计半分辨率坐标落在该区域的真值。

| key | Pd pooled | FA/帧 | ROI/帧 | ROI 像素占比 | ΔPd vs half_ref_top8 |
|---|---:|---:|---:|---:|---:|
| `half_ref` | 0.8727 | 1.57 | 8.43 | 3.29% | 0.0364 |
| `half_ref_top4` | 0.4545 | 0.43 | 4.00 | 1.56% | -0.3818 |
| `half_ref_top8` | 0.8364 | 1.14 | 7.71 | 3.01% | 0.0000 |
| `floor_ref` | 0.4545 | 0.43 | 4.00 | 1.56% | -0.3818 |
| `warm8_float` | 0.4545 | 0.43 | 4.00 | 1.56% | -0.3818 |
| `fixed` | 0.4909 | 0.14 | 4.00 | 1.56% | -0.3455 |
| `fixed_top8` | 0.8909 | 0.86 | 7.86 | 3.07% | 0.0545 |
| `fixed_uncapped` | 0.9091 | 1.14 | 8.29 | 3.24% | 0.0727 |
| `fixed_deploy` | 0.7818 | 0.57 | 6.71 | 2.62% | -0.0545 |

**按 SNR 的 Stage 3 AUC@FA≤100**

| key | SNR4 |
|---|---:|
| `half_ref` | 0.9446 |
| `half_ref_top4` | 0.9446 |
| `half_ref_top8` | 0.9446 |
| `floor_ref` | 0.9448 |
| `warm8_float` | 0.9448 |
| `fixed` | 0.9451 |
| `fixed_top8` | 0.9451 |
| `fixed_uncapped` | 0.9451 |
| `fixed_deploy` | 0.9451 |

**按 SNR 的 Stage 4 Pd（interior）**

| key | SNR4 |
|---|---:|
| `half_ref` | 0.8727 |
| `half_ref_top4` | 0.4545 |
| `half_ref_top8` | 0.8364 |
| `floor_ref` | 0.4545 |
| `warm8_float` | 0.4545 |
| `fixed` | 0.4909 |
| `fixed_top8` | 0.8909 |
| `fixed_uncapped` | 0.9091 |
| `fixed_deploy` | 0.7818 |

## 分解与 gate

| 对比 | ΔAUC@100 | ΔPd (stage4, interior) | ΔFA/帧 | 结论 |
|---|---:|---:|---:|---|
| fixed vs warm8_float (IIR/matched fixed-point) | +0.0002 | +0.0364 | -0.29 | 记录 |
| warm8_float vs floor_ref (warm-up) | +0.0000 | +0.0000 | +0.00 | PASS |
| floor_ref vs half_ref_top4 (2x2 rounding) | +0.0002 | +0.0000 | +0.00 | PASS |
| fixed vs half_ref_top4 (same 4-candidate budget) | +0.0005 | +0.0364 | -0.29 | 记录 |
| fixed_top8 vs half_ref_top8 (same 8-candidate budget) | +0.0005 | +0.0545 | -0.29 | PASS |
| half_ref vs half_ref_top4 (CCL candidate cap 4) | +0.0000 | +0.4182 | +1.14 | 记录 |
| half_ref vs half_ref_top8 (CCL candidate cap 8) | +0.0000 | +0.0364 | +0.43 | 记录 |
| fixed_uncapped vs half_ref (Q6/border, no cap) | +0.0005 | +0.0364 | -0.43 | 记录 |
| fixed_deploy vs fixed_top8 (THRESH=450/16x16 ROI) | +0.0000 | -0.1091 | -0.29 | 记录 |

Gate：固定点↔同输入浮点的 ΔAUC@100 ≤0.01、ΔFA ≤0.5/帧；ΔPd 为单向门限——固定点不得比浮点差 0.01 以上，优于浮点按量化/候选排序余量记录、不判失败。对齐 gate 用 `fixed_top8` vs `half_ref_top8`（同一 8 候选预算，匹配部署 N_ROI=8）；`fixed_uncapped` vs `half_ref` 单独量化 Q6/边界算术差（无候选上限）；`half_ref` vs `half_ref_top4`/`half_ref_top8` 量化 CCL 候选上限的系统损失；`fixed_deploy` 的 THRESH=450/16×16 ROI 是部署配置，单独记录。

## 结论

- 固定点链 vs 研究 half_ref_top8（同一 8 候选预算，部署 N_ROI=8）：ΔAUC@FA≤100 = +0.0005，ΔPd = +0.0545，ΔFA = -0.29/帧；L2 gate PASS。 阶段 3/4 的 RTL 镜像链与 half_ref 算术对齐：AUC/FA 双向达标、Pd 无劣化；top-8 的 ΔPd 是 Q6 峰值量化下候选排序的有利余量，无候选上限时 ΔPd = +0.0364。 top-8 候选上限使研究 half_ref 的 stage4 Pd 变化 -0.0364；这是 RTL 的取数带宽约束，不是算术不对齐。

## 复现

```powershell
cd G:\python-G\phd\photo\py
uv run python -m tools.downstream_parity --quick
uv run python -m tools.downstream_parity
```
