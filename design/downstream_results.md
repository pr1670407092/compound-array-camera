# 下游 P1 实验：背景抑制 / 粗检测 ROI / 关联

本文件由 `py/downstreambench/report.py` 从三个 `results.json` 自动生成；数字均为本次实际运行。

## 1. 运行配置

- 背景数：4（Gehler-Shi）
- 序列：24 帧，评估帧 9..end
- SNR：[2.0, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0]；种子：[0, 1, 2]
- 阶段 3 阈值：Pfa=1e-05/像素，20 帧噪声-only 标定
- 阶段 4：输入 registered frame difference，ROI=32×32，Pfa={'operating': 1e-05, 'dual_low': 0.01, 'dual_high': 0.0001}
- 阶段 8：20 场景 × 50 帧 × 20 目标；GOSPA cutoff=20.0 px

口径说明：阶段 3/4 是 512×512 的合成基准，不是 1 GP 全分辨率；阶段 8 是检测级合成场景，不是真实 MOT 视频。它们用于方法排序和实现选型，不用于对外宣称端到端 1 GP 性能。

## 2. 结论速览

- 阶段 3 主选 `iir_a005`，备选 `iir_a010`。
- 阶段 4 主选 `matched`，备选 `dual`。
- 阶段 8 主选 `jpda`，备选 `gnn`。

## 3. 阶段 3：背景抑制（512×512，12-bit，无 oracle 阈值）

输入是同一批 Gehler-Shi 背景 + 合成微弱目标序列；阈值只用 20 帧噪声-only 标定，Pfa=1e-5。
ROC 分数按每个方法/背景的 90 分位 floor 和 (threshold-floor) 做正仿射归一化，标定点在 ROC 网格的 1.0。

| 方法 | 类别 | Pd@SNR4 | Pd@SNR6 | AUC@SNR4 | AUC@SNR6 | FA/帧@SNR4 | Pd@FA≤1@SNR4 | Pd@FA≤1(4/6) | 运行时间 (s) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| frame_diff | registered temporal | 0.786 | 0.887 | 0.938 | 0.969 | 2.41 | 0.749 | 0.811 | 57.438 |
| IIR alpha=0.05 | causal IIR | 0.861 | 0.949 | 0.938 | 0.976 | 2.55 | 0.828 | 0.881 | 27.835 |
| IIR alpha=0.1 | causal IIR | 0.859 | 0.946 | 0.937 | 0.976 | 2.57 | 0.822 | 0.878 | 27.935 |
| IIR alpha=0.2 | causal IIR | 0.850 | 0.942 | 0.935 | 0.974 | 2.52 | 0.811 | 0.870 | 27.766 |
| temporal_median | causal temporal | 0.438 | 0.702 | 0.743 | 0.837 | 2.03 | 0.389 | 0.504 | 48.346 |
| tophat | morphology | 0.069 | 0.123 | 0.311 | 0.480 | 1.56 | 0.046 | 0.069 | 30.453 |
| ViBe | sample model | 0.056 | 0.134 | 0.657 | 0.697 | 2.92 | 0.000 | 0.008 | 316.244 |

**选型：** 主 `iir_a005`，备 `iir_a010`。ranked by mean ROC AUC over SNR 4 and 6 (available focus SNRs), tie-break mean Pd at FA<=1/frame; main iir_a005 (AUC=0.957), backup iir_a010 (AUC=0.956)

读法：主选看 AUC（同一 Pfa 扫描下的排序能力），备选看低 SNR 的 Pd 和实现成本；固定 Pfa=1e-5 在 512×512 上平均本来就有 ~2.6 个虚警/帧，所以 `FA/帧` 不是 0。ViBe 使用了配准后的样本模型；如果不配准，背景平移会把阈值推到 4000 LSB 量级，得到 Pd=0 的伪结果。

## 4. 阶段 4：粗检测 / ROI（输入统一为配准帧差）

所有检测器吃同一张 registered frame difference，比较的是粗检测器本身；阈值同样只用噪声帧标定。
ROI 按 32×32 计，ROI 像素占比 = N×32²/(H×W)，数据缩减 = 1/占比（假设 ROI 不重叠）。

| 方法 | 类别 | Pd@SNR4 | FA/帧@SNR4 | ROI/帧@SNR4 | ROI 像素占比 | 数据缩减 | 运行时间 (s) |
|---|---|---:|---:|---:|---:|---:|---:|
| Global Pfa=1e-5 | threshold | 0.786 | 2.41 | 10.1 | 0.039 | 25.4 | 21.310 |
| Dual Pfa 1e-2/1e-4 | threshold | 0.937 | 23.83 | 33.0 | 0.129 | 7.8 | 22.773 |
| CA-CFAR 15x15/5x5 | cfar | 0.796 | 2.61 | 10.4 | 0.041 | 24.7 | 26.966 |
| OS-CFAR p75 | cfar | 0.771 | 2.58 | 10.1 | 0.039 | 25.4 | 545.466 |
| 9x9 top-hat | morphology | 0.704 | 2.63 | 9.5 | 0.037 | 27.0 | 29.231 |
| Gaussian matched filter | filter | 0.979 | 6.74 | 16.3 | 0.064 | 15.7 | 32.708 |
| 3x3 local maxima | peak | 0.786 | 2.53 | 10.2 | 0.040 | 25.1 | 22.455 |

**选型：** 主 `matched`，备 `dual`。matched: highest pooled Pd=0.965 among methods with 16.9 <= 100 ROI/frame (FA/frame=7.50); backup dual Pd=0.921 at 33.0 ROI/frame

### ROI 预算曲线（Pd vs 每帧 ROI 数）

| 方法 | 10 | 30 | 100 | 300 | 1000 |
|---|---:|---:|---:|---:|---:|
| Global Pfa=1e-5 | 0.773 | 0.905 | 0.941 | 0.962 | 0.966 |
| Dual Pfa 1e-2/1e-4 | 0.793 | 0.917 | 0.956 | 0.975 | 0.980 |
| CA-CFAR 15x15/5x5 | 0.743 | 0.873 | 0.929 | 0.961 | 0.966 |
| OS-CFAR p75 | 0.749 | 0.882 | 0.931 | 0.959 | 0.965 |
| 9x9 top-hat | 0.704 | 0.887 | 0.942 | 0.962 | 0.969 |
| Gaussian matched filter | 0.941 | 0.959 | 0.962 | 0.965 | 0.966 |
| 3x3 local maxima | 0.773 | 0.905 | 0.941 | 0.962 | 0.966 |

这条曲线才是 ROI 前移的真正口径：在同样的 ROI/帧预算下比召回，而不是只看固定 Pfa 的虚警。

### 主选方法的 ROI 数据率（12-bit、25 fps、不重叠 32²/64²）

| 目标 ROI/帧 | 实际 ROI/帧 | Pd | 32² Mbit/s | 64² Mbit/s |
|---:|---:|---:|---:|---:|
| 10 | 10.0 | 0.941 | 3.1 | 12.3 |
| 30 | 30.0 | 0.959 | 9.2 | 36.9 |
| 100 | 100.0 | 0.962 | 30.7 | 122.9 |
| 300 | 300.0 | 0.965 | 92.2 | 368.6 |
| 1000 | 1000.0 | 0.966 | 307.2 | 1228.8 |

换算口径：Mbit/s = ROI/帧 × ROI 像素 × 12 bit × 25 fps。这是 ROI 像素流，不含包头/对齐/重传；实际链路留 20–30% 余量。

1 GP 外推：ROI 预算应按**目标数/密度**定，不是按像素总数定。本基准 512²/10 目标下 10 ROI/帧就有 ~94% 召回；若 1 GP 场景有 N 个目标，按 1–3 ROI/目标，64² 12-bit 25 fps 下 1k/3k/10k ROI ≈ 1.2/3.7/12.3 Gbit/s。100G 链路足够；稀疏场景（几十个目标）只有几十–几百 Mbit/s。

注意：这里的 Pfa/FA 是 512×512 口径；扩到 1 GP 时必须换算成每帧候选数或分块 CFAR，不能把 1e-5/像素直接当成 1 GP 的虚警预算。

## 5. 阶段 8：关联（检测级合成场景，20 目标 / 50 帧 / 8 杂波/帧）

场景是检测级：常速目标 + 3 组交叉 + 进入/离开，检测概率 0.9、量测噪声 1.5 px、Poisson 8 杂波/帧。四个跟踪器共用 CV Kalman 运动模型。

| 方法 | GOSPA (px) | 基数误差 | IDSW | 纯度 | 虚假航迹 | 运行时间 (s) |
|---|---:|---:|---:|---:|---:|---:|
| GNN-Kalman | 11.953 | 1.08 | 78 | 0.985 | 21 | 0.403 |
| JPDA-Kalman | 11.404 | 1.06 | 62 | 0.997 | 15 | 3.944 |
| GM-PHD | 21.958 | 2.34 | 1609 | 0.994 | 151 | 1.974 |
| LMB-GNN | 11.977 | 0.82 | 78 | 0.986 | 62 | 0.500 |

**选型：** 主 `jpda`，备 `gnn`。JPDA-Kalman has the lowest mean GOSPA (11.404 px); GNN-Kalman is next (11.953 px) with runtime 0.40 s vs 3.94 s.

读法：GOSPA 是主指标（越低越好）；IDSW/纯度只对带标签的 GNN/JPDA/LMB 严格成立，GM-PHD 是无标签滤波器，它的 IDSW 是把提取结果按 5 px 最近邻回贴标签后的启发式值，不能和 JPDA 的 IDSW 直接等价。GM-PHD 的默认参数（birth w=0.1、extract w>0.5）在漏检时会掉目标，基数误差偏大；它需要单独调 birth/extract，这次先保留默认值作为“未调参基线”。

## 6. 对板卡/链路的影响

- 阶段 3 的赢家是 IIR α=0.05（AUC 0.957，28 s，1 MB），帧差次之；边缘 PL 的 IIR 背景 + 行缓存即可，不需要 HBM。
- 阶段 4 的 ROI 预算曲线决定边缘到 GPU 的带宽和 GPU 负载：本基准 512²/10 目标下，10 ROI/帧就有 94.1% 召回，64² 只有 12.3 Mbit/s；30 ROI/帧 95.9%（36.9 Mbit/s）；100 ROI/帧 96.2%（123 Mbit/s）。1 GP 若 1k/3k/10k 目标，按 1–3 ROI/目标，64² 约 1.2/3.7/12.3 Gbit/s；100G 链路都够。真正的瓶颈是 GPU 的 ROI 推理吞吐，不是网络。
- ROI 尺寸口径：本基准打包按 32²；项目 06 页的基线是 64²。两种数据率都给了；如果 GPU 精检测需要更多上下文，用 64²；如果只做点目标，32² 可把 ROI 数据率再降 4×。
- 阶段 8 的 JPDA/GNN/LMB 都在 CPU 上毫秒级（JPDA 3.9 ms/帧、GNN 0.4 ms/帧），25 fps 都够；GM-PHD 默认参数（birth w=0.1、extract w>0.5）在漏检时掉目标，需单独调参后才公平。

## 7. 边界

- 阶段 3/4 使用同一批合成目标，目标模型是 Gaussian PSF；真实红外/可见光目标、云边缘、海杂波未覆盖。
- 阶段 4 的 ROI 占比按不重叠 32×32 计；实际打包有重叠/对齐开销。
- 阶段 8 是检测级场景，未使用真实 MOT17/20；IDSW/纯度对 GM-PHD 是启发式回贴标签。
- 尚未跑 5/6 的学习型 CNN、7 的 TBD、11 的 JPEG XS/CCSDS 对比；这些是 P2。

## 8. 复现

```powershell
cd G:\python-G\phd\photo\py
uv run python -m downstreambench.run_bg
uv run python -m downstreambench.run_coarse
uv run python -m downstreambench.run_assoc
uv run python -m downstreambench.report
```

## 9. RTL↔Python 对齐（逐位 + 算法级，2026-12-07）

阶段 3/4 的实际 RTL 链是 `ds_downsample2 → ds_bg_iir → ds_matched5 → ds_ccl → ds_roi_pack`（`downstream_top` 不含 `ds_nms3`，NMS 点候选路径由 CCL 取代）。逐位模型在 `py/golden/downstream_ref.py`，导出在 `py/golden/downstream_export.py`：192×96、12 帧、warm-up 8 帧、`FIRST_SCORE_FRAME=9`（前 3 个 score/CCL 帧）、THRESH=200、ROI 16×16、N_ROI=8、Q4 质心；同一批帧同时驱动 RTL 与 Python 模型。

- 全链路 TB `py/tb/tb_ds_chain_rtl.v`：比较 downsample 12 帧 55,296 点（含坐标）、background/matched5 各 3 帧 13,824 点、3 帧 CCL 的 count / 8×104-bit 记录 / overflow / ROI 中心、2 次 ROI 打包的 n/count/chk/crc 元数据、4,224 个打包字；结果 **`DS DONE checks=87173 errors=0`**。
- 回归入口 `py/stage2_regress.py`：**5/5 PASS**（`ds_chain`、旧 `tb_downstream`、`tb_ccl`、`tb_ccl_rand`、`tb_roi_pack`），日志 `py/sim/regress2`。`py/sim/run_all.ps1` 现在串联 stage-1 与 stage-2。
- 半分辨率算法对齐（2026-12-07 晚，针对 `S3-ALPHA`/`S4-MF-KERNEL`/`S4-MF-SIGMA`/`S4-CENTROID`）：
  1. **IIR α**：`ds_bg_iir` 改为 `ALPHA_NUM=13`/`ALPHA_SHIFT=8`，即 α=13/256=0.05078，对齐 P1 的 α=0.05；`diff` 18-bit、`13·diff` 22-bit、`bg_sum` 23-bit，避免 ±4095 输入溢出。
  2. **匹配滤波核**：`ds_matched5` 从 5×5 全正二项式改为 5×5 零均值 Q6 核（`−4·Σ25+60·centre+9·plus4+diag4`，系数和 0、L2 范数 59.4，输出 `>>>6`），逼近半分辨率 σ≈0.5 的 Gaussian（与精确 float 5×5 零均值 σ=0.5 核余弦相似度 0.9996，最佳拟合 σ≈0.513）；5×5 半分辨率支撑=10 个全分辨率像素。行缓存改为 5×480×18 bit。
  3. **加权质心（Q4）**：`ds_ccl` 统计记录增加 `sw=Σ(score−THRESH)`、`sx=Σx·w`、`sy=Σy·w`（44/54/54 bit，记录 231 bit、FIFO 207 bit），帧末对 top-8 做 **13 步二进制除法**（每步比较/减去 `sw<<bit`，无乘法），被除数取 `16·sx`，末尾 round-half-up 输出 Q4 质心（1/16 px）；`downstream_top` 用 `cx_q4[12:4]−2` 作为 ROI 中心补偿群延迟。CCL 输出 104 bit，`{cy_q4[11:0],cx_q4[12:0]}` 替换旧 `{cy[7:0],cx[8:0]}`，ROI 宽高由 bbox 重算。整数质心 ±0.5 px 的舍入会吃掉 2 全分辨率 px 匹配半径的大部分；Q4 后 uncapped ΔPd 从 -0.045 收敛到 +0.0026。
  4. **时序**：`ds_bg_iir` 增加 `FIRST_SCORE_FRAME=9`，帧 0..7 写通、t=8 仍更新、t≥9 才置 `out_valid/out_score`，与 `iir_warm8_float` 的 t≥9 输出同口径。
  5. **THRESH 重标（12-bit Q6 域）**：旧 300 不再对应 Pfa=1e-5。`py/tools/calibrate_rtl_thresh.py` 在 4 张 Gehler-Shi 背景的 20/100 帧噪声-only 序列上跑逐位 RTL 链，稳态 q(1e-5)=397/435/368/148（max=435），20 帧协议为 399/431/324/142；取 **450**（max 向上取整，留场景/尾部漂移余量）。旧 300：pooled p=2.67e-4、板级 480×224 约 28.7 超阈像素/帧（最坏背景 66.6）；450：最坏背景 p=3.4e-6、0.36/帧（pooled 0.10）。60 条合成目标序列（4 背景×3 seeds×SNR 2/4/6/8/10，6,431 真值）验证：300→450 的 top-4 Pd@2 0.4026→0.3906，误检连通域 9.3→0.03/帧（430 为 0.17/帧、top-4 0.3951）。默认值已改到 `downstream_top`/`ds_ccl`/`board_downstream_top`；数据在 `py/data/downstreambench/rtl_thresh_cal.json` 与 `rtl_thresh_pdfa.json`（60 序列 Pd/FA 表）。阈值是 12-bit 域；16-bit C05 类运动场景同链分位约 623–732，需另行标定。
  - 84 序列半分辨率基线（`design/parity_baseline_results.md`）：阶段 3 pooled AUC@FA≤100 0.920 vs 0.930（−0.0098）；阶段 4 pooled Pd 0.828 vs 0.907（−0.0796），FA 1.82 vs 3.00/帧，ROI 9.85 vs 11.80/帧。旧 5×5 正核 pooled Pd 0.183，9×9 σ=1 为 0.368；Q6 核在 60 序列子集上相对精确 float 5×5 的 Pd 差 0.0019、FA 差 0.11。
  - `tb_downstream` 新数值：第 8–11 帧目标 ROI 中心 (48..51,24)，另有 (45..48,22)/(45..48,25) 两个旁瓣组件；`max_bg=2250`、`max_mf=1996..2009`（Q6 输出尺度），第 9/10/11 帧打包 `n=3`。
- 修正的两个真实 RTL 问题：
  1. **`ds_downsample2` 16-bit 加法溢出**：2×2 两个和都按 16 位回绕，全 60000 的块原输出 27232；改成 17-bit 求和后输出 60000。
  2. **匹配滤波群延迟未补偿**：`ds_matched5` 在 (x,y) 的输出实际中心是 (x−2,y−2)，原 `downstream_top` 把坐标原样送给 CCL/ROI，ROI 中心偏 +2 个半分辨率像素（全分辨率 +4）；当时 top 用 `(min+max−4)/2` 补偿，ROI 中心由 (50..53,25) 回到 (48..51,23)。本次加权质心改造后，top 改用 `cx/cy−2`，ROI 中心为 (48..51,24)。
- 边界：`ds_nms3` 不在 `downstream_top`/bitstream 中，本阶段未纳入；RTL 与定点 Python 参考逐位一致。阶段 3/4 的算法结构已按半分辨率对齐（α=13/256、5×5 零均值 Q6 核 σ≈0.5、Q4 加权质心、top-8），剩余差异是半分辨率折中（stage-4 uncapped pooled Pd −0.0796）、候选上限（top-8 −0.0866）、Q6 量化排序余量（top-8 +0.0341，固定点更优）；固定阈值已在 12-bit 域重标为 450（`S4-THRESH` 闭环），但场景/域变化仍需运行时或回放标定。2-px 匹配滤波死区仍保留。
- 板级 bitstream 已随本轮算法对齐改造（α=13/256、5×5 零均值 Q6 核、Q4 加权质心、THRESH 300→450、top-8/16×16 ROI）**并用当前 Q4 RTL 重建**（2026-12-07 21:58）：`fpga/downstream/proj_downstream/downstream_board.runs/impl_1/board_downstream_top.bit`（9,730,785 bytes），LUT **34,498（25.78%；logic 15,737 + LUTRAM 18,761）**、FF **10,769（4.02%）**、BRAM **352/365（96.44%）**、DSP **31（4.19%）**，50 MHz WNS **+1.067 ns** / WHS **+0.043 ns**（174,518 个端点 0 失败），DRC 0 错；SHA256 `4ed529ba90bd574170634d2546582b6479a3e866bf33503512b4a815aef2a23a`。相对 20:49 版（LUT 34,118 / FF 7,981 / LUTRAM 20,169 / WNS +0.802 / SHA `5bea1d87…`）：LUT +380、FF +2,788（Q4 13 步除法状态机与 104-bit 记录）、LUTRAM −1,408、BRAM/DSP 不变，WNS 提到 +1.067 ns。日志 `fpga/downstream/build_q4.log`，报告 `board_*_utilization/timing/drc`（21:58）。**旧 14:28 / 20:49 构建作废**（20:49 版缺 Q4 质心；14:28 版源列表只有 `ae_ctrl_v2.v`）。
- 复现：`cd py && uv run python stage2_regress.py`；只跑全链路 `uv run python stage2_regress.py --no-export ds_chain`。
