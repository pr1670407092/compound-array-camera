# 二路四阶段算法级对齐状态（2026-12-07）

口径：三层对齐——**L1** RTL↔定点 Python 逐位；**L2** 定点↔研究 float 的模块/链路差；**L3** 定点链的研究算法指标。只有 L1+L2+L3 都过才算算法级对齐。所有数据为 2 路 512×256/lane、合成标定/合成序列，**无板级/真实相机验证**。

本轮部署口径：`FIRST_SCORE_FRAME=9`（warm-up 8 帧，第 8 帧仍做 IIR 更新但不输出，t=9 出首个 score）、CCL 质心 Q4（13 步除法，1/16 px）、默认 `N_ROI=8`（top-8）、ROI 16×16（半分辨率，对应 32×32 全分辨率视场）。

## 总表

| 阶段 | L1 RTL↔定点 | L2 定点↔研究 float | L3 定点链指标 vs 研究 | 结论 |
|---|---|---|---|---|
| 1 前端 + 3A | ✅ stage1 **26/26**；C-CAL `tb_cal_rtl`/`tb_cal_unified` 各 244,290 px 0 错；AF 2×2 预滤波 `tb_af_pre` 逐位 | ✅ BPC 0、NUC ≤1 DN、渐晕同网格 ≤1 DN、光度 ≤1 DN、e2e **76.8 dB**（内部列；全帧 75.65 dB；门 45）；AWB WP99 角差 ≤0.31°；AE int↔float 0.104% | ✅ vs GT **64.76 dB**；AF 彩色焦栈峰值位置 8/8；AE M1 settle 5/15 帧、超调 3.7%/5.6%；AF FV 30（raw 45），预滤波/luma 0.885–0.957 | **对齐**（合成场景） |
| 2 配准 + 拼接 | ✅ 2 路 total-map **245,760 px 0 错**；stage3 **18/18**（4,310,528 项） | ✅ 核 vs cv2.INTER_CUBIC **89.29 dB**/p99.9 4 DN/max 5 DN；Q16 权重 ≤0.5 LSB；33×33 节点 p99 0.0299/max 0.0351 px；4096² 缩放规则冻结（65×65@64、13-bit 坐标） | ✅ oracle **61.79 dB / seam 5.52 DN / peak 1.007**；生产 dense **61.48 / 5.31 / 1.010**；相位/ECC 配准回放 245,760 px 0 错 | **对齐**（512×256 demo） |
| 3 背景抑制 IIR | ✅ 下游 **87,173 项 0 错**；stage2 5/5 | ✅ 同输入 fixed vs float：Pearson 0.99998、RMS 0.59 DN、mask IoU 0.9928；2×2 max 1 DN；warm-up ΔPd -0.0001；α=13/256 vs 0.05 可忽略 | ✅ fixed vs half_ref：ΔAUC@FA≤100 **-0.0001**；AUC 0.9198 vs 0.9199 | **对齐** |
| 4 检测 + CCL/ROI | ✅ CCL 3 帧、ROI 2 次、4,224 字 0 错；stage2 5/5 | ✅ Q6 核 vs float Gaussian cosine **0.999618**、max 系数差 0.0115；matched Pearson 0.99967、RMS after scale 1.45 DN、mask IoU 0.9576；Q4 质心 ≤1/32 px（整数旧版 ±0.5 px） | ✅ 同一 8 候选预算：fixed_top8 vs half_ref_top8 ΔPd **+0.0341**（单向 gate PASS，固定点更优）、ΔFA -0.35/帧；无候选上限 ΔPd **+0.0026**；部署 THRESH=450/16×16 Pd 0.7168 | **对齐（top-8 部署）** |

## 阶段 3/4 关键数字（`design/downstream_parity_results.md`）

- 84 序列（4 背景 × 7 SNR × 3 seed，24 帧，EVAL_START=9），阈值每背景 20 帧噪声、Pfa=1e-5。
- 自检：重算 `half_ref` 与 `parity_results.json` 完全一致（ΔAUC=0、ΔPd=0）。
- Stage 3 AUC@FA≤100：`half_ref` 0.9199，`fixed` **0.9198**；逐 SNR 最大差 0.0004。
- Stage 4（排除 2-px 边界，公共 FOV）：`half_ref_top4` Pd 0.4018、`fixed`（top-4）**0.4288**；`half_ref_top8` 0.7410、`fixed_top8` **0.7751**；不设限 `half_ref` 0.8277、`fixed_uncapped` **0.8303**；`fixed_deploy` **0.7168**（THRESH=450）。FA 0.40/0.15/0.93/0.58/2.08/0.42 每帧。
- 2×2 舍入：`floor_ref` vs `half_ref_top4` ΔPd +0.0001；warm-up：ΔPd -0.0001。
- **Q4 质心**：`ds_ccl` 的二进制除法由 9 步（整数）扩到 13 步（Q4），打包字 96→104 bit，ROI 中心取 `cx_q4[12:4]`。整数质心 ±0.5 px 的舍入会吃掉 2 全分辨率 px 匹配半径的大部分；Q4 后 uncapped ΔPd 从 -0.045 收敛到 **+0.0026**。
- **gate 口径**：ΔAUC@100 ≤0.01、ΔFA ≤0.5/帧为双向；ΔPd 为单向——固定点不得比浮点差 0.01 以上。top-8 的 +0.0341 是 Q6 峰值量化下候选排序的有利余量（固定点在所有 SNR 均略高），不是算术不对齐；无候选上限时两者相差 0.0026。

## S4-INPUT：研究检测器换到 RTL 同口径输入（`design/s4_input_rebaseline.md`）

- 同一 84 序列协议，输入改为与 RTL 相同：2×2 floor 平均 → IIR α=13/256（浮点等价）→ 前 8 帧写通 → t≥9 出分；阈值每背景 20 帧噪声、同一输入、Pfa=1e-5。
- **top-4 预算（parity 同口径，`--match-radius 1`）**：matched **0.4003** > dual 0.3976 > ca_cfar 0.3971 > global 0.3969 > localmax 0.3916 > tophat 0.3807 > os_cfar 0.0047。matched 保持第 1，领先 +0.0027；0.4003 与既有 `half_ref_top4` 0.4002 基本一致。
- **不设限（同口径）**：dual 0.8498 > matched 0.8280 > global 0.8080 > tophat 0.7702 > localmax 0.7676 > ca_cfar 0.7571；dual 的 FA/帧 4.12 vs matched 1.80。
- **任务口径（2 半分辨率 px）**：top-4 matched 0.4020 > dual 0.3995 > global/localmax 0.3984 > ca_cfar 0.3978 > tophat 0.3839；不设限 dual 0.8610 > matched 0.8480。排名结论与同口径一致（matched 在 top-4 第 1）。
- **分解**：配准帧差 0.9651 → IIR 全分辨率 0.9073（−0.0578）→ IIR 半分辨率 0.8277（−0.0796）→ top-4 0.4002（−0.4275）→ RTL 定点 Q4 0.4288（同视场 +0.0270）。最大掉点源是候选上限，不是算术；top-8 部署把该损失减半（0.7410/0.7751）。
- **口径**：主表用 parity 同口径（`--match-radius 1`，1 半分辨率 px = 2 全分辨率 px）；另有任务口径 2 半分辨率 px 的完整结果，两者排名结论一致。

## 未对齐/边界（必须写进汇报）

1. **候选数上限**：部署 `N_ROI=8`。研究 `half_ref` 不设限 stage 4 Pd **0.8277**；压到 top-8 后 **0.7410**，top-4 后 **0.4018**。这是 ROI 取数带宽/队列的系统限制，不是算术不对齐；`N_ROI` 是 RTL 参数（4/8 均可构建，top-4 输出是 top-8 的前缀）。
2. **2-pixel 边界**：`ds_matched5` 只在中心 2..W−3 / 2..H−3 输出有效值；L3 表已排除该边界真值。若目标会落在最外 2 px，RTL 需要边界扩展（reflect/replicate），当前未做。
3. **ROI 尺寸**：部署改为 16×16（与研究工作点一致，半分辨率），32×32 仍可构建；两者 Pd/FA 不变，32×32 的代价是 4× ROI 数据量。`fixed_deploy` 相对 `fixed_top8` 的 −0.0583 来自 THRESH=450，不是 ROI 尺寸。
4. **AF 域**：RTL 已加 2×2 整数 luma 预滤波（`af_luma2x2`），FV 45→30；预滤波/luma 比值 0.885–0.957，仍残留 4–11% Bayer 域偏置。无真实相机焦栈验证。
5. **合成数据**：阶段 1 的 C02/C03/C04/C06 与阶段 2 的棋盘标定、下游 84 序列都是合成/已知参数；没有真实镜头/相机数据。
6. **无板**：只做了 xsim、Python 评测、综合/实现；没有烧录、UART 抓包或真实相机验证（板未借到）。

## 复现

```powershell
cd G:\python-G\phd\photo\py
uv run pytest -q
uv run python stage1_regress.py
uv run python stage2_regress.py
uv run python stage3_regress.py
uv run python -m tools.downstream_parity
```

本轮结果：pytest **132 passed**；stage1 **26/26**；stage2 **5/5**；stage3 **18/18**；下游 L2/L3 gate **PASS**（top-8，Q4 质心）。
