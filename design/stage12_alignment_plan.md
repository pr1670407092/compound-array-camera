# 阶段 1/2 算法级对齐计划

日期：2026-12-07
依据：`design/algorithm_parity.md` §3.1/§3.2、`design/hires_results.md`、`design/quad_results.md`、`design/unified_chain.md`、`design/a3_results.md`
范围：512×256/lane、水平 overlap 64 的 demo；目标是对齐调研 Python 的算法结构与参数，不是只做 RTL↔定点 golden 对拍。

## 0. 判定口径

“对齐”分三层，三层都过才算算法级对齐：

| 层 | 对拍对象 | 现有状态 | 本计划要补 |
|---|---|---|---|
| L1 | RTL ↔ 定点 Python 模型 | 阶段 1 26/26；阶段 2 **4,310,528 项 0 错（18/18，含 2 路 total-map 245,760 项与 4 路 quad_totalmap 860,160 项）**；下游 3/4 87,173 项 0 错 | 保持，作为回归底线 |
| L2 | 定点模型 ↔ 调研 Python 浮点/理想实现 | **阶段 1–4 已闭环**：S1 BPC 0 / NUC ≤1 DN / 渐晕 ≤1 DN / 光度 ≤1 DN / e2e 76.8 dB（内部列，全帧 75.65 dB）；S2 核 vs cv2 89.29 dB、节点 p99 0.0299 px；S3 定点 vs float Pearson 0.99998、RMS 0.59 DN；S4 Q6 核 cosine 0.999618、matched RMS 1.45 DN（`design/two_lane_parity_status.md`） | 保持回归 |
| L3 | RTL/定点链 ↔ 调研 Python 的端到端算法指标 | **阶段 1–4 已闭环**：S1 vs GT 64.76 dB、AF 8/8、AE settle 5/15；S2 oracle 61.79 dB / dense 61.48 dB；S3 ΔAUC@FA≤100 −0.0001；S4 top-8 同预算 ΔPd +0.0341（单向 gate PASS；uncapped +0.0026）（`design/downstream_parity_results.md`） | 保持；边界见 §3 下游进度段 |

政策：空间参数（BPC 3×3、mesh 节点间距、ROI、统计窗口、overlap）随分辨率缩放；时间参数（IIR α、AE/AWB 时间滤波）不缩放。RTL 可以为 BRAM 降分辨率，但降分辨率后的算法结构和参数必须与同分辨率 Python 基准一致。

未上板：本计划只声明仿真、综合、实现；不写“已上板/已烧录/已抓 UART”。

> **2026-12-07 收口**：S3-INIT/EVAL（`FIRST_SCORE_FRAME=9`）、S4-ROI-SIZE（16×16）、S4-TOP-8（`N_ROI=8`）、S4-CENTROID-Q4（13 步除法、104-bit 打包）、S2-REG-REPLAY（phase/ECC 离线回放）、S2-RES-SCALE（4096²→65×65@64 冻結）与 AF 2×2 luma 预滤波均已落地；回归 pytest **132** / stage1 **26/26** / stage2 **5/5** / stage3 **18/18** / 下游 parity gate **PASS**。剩余边界见 `design/two_lane_parity_status.md` 的“未对齐/边界”。

## 1. 现状一句话

- **阶段 1**：BPC/列 NUC/渐晕/光度/3A 模块都在，L1 17/17；但所有板级 bitstream 的标定表是空/单位表，综合把 BPC/NUC/渐晕/光度折叠成直通；AWB 阈值、AE 默认控制器、AF 输入域/ROI/帧同步、TAP1 统计域、单路统计口径都与调研 Python 有差距。
- **阶段 2**：独立 hires 链的 bicubic/mesh/stitch 已与定点镜像模型 **4,310,528 项 0 错（stage3 18/18）**，含 identity mesh 全帧、垂直硬缝自检、mesh→bicubic 单次总映射 512×256 与 2 路 960×256 全帧；mesh 末格 blocker 已修（N=33）；双三次核已从 Catmull-Rom a=-0.5 改为 Keys cubic a=-0.75，全相位权重误差 0.5 LSB，vs OpenCV INTER_CUBIC PSNR 114.4 dB、max 1 DN（S2-C）；主链融合已从中点羽化改为**中点硬缝**（S2-D）；“棋盘标定→33×33 节点 .mem”生产导出已落地（S2-B，`py/tools/export_mesh_nodes.py`，生产 dense 15×8@32 p99 0.0299 px、PSNR 84.25 dB）；mesh 50 MHz 流水已重排（WNS -2.091→**+2.211 ns**，0 失败端点）。**S2-TOTALMAP 已落地 2 路 demo**：33×33 Q8.8 节点双线性→每像素 Q8.8 源坐标→8-bit 相位 4×256 Q16 权重表→16-tap Keys cubic a=-0.75→硬缝（`mesh_bicubic_lane.v`+`hires_totalmap_top.v`）；oracle e2e PSNR **61.79 dB**/接缝 5.52 DN/峰值 1.007，dense 标定 61.48/5.31/1.010；旧 8×6@38 靶标的接缝 17.7 DN 说明覆盖不足，**2026-12-07 生产配置已切换为 15×8@32（98 内角点）**，e2e 接缝降到 5.31 DN。4 路 **frame-replay** 已由 `S2-G-lite` 接入（`quad_totalmap_top.v`，960×448）；4 路 streaming（S2-G）仍未接入。

## 2. 验收载体：先把“算法验收”和“4 路系统集成”分开

这是本计划最重要的取舍。4 路 `quad` 主链的 288.5/365 BRAM 里有 256 块是 4 个 512×256 源 ROM；再叠加阶段 1 标定表和阶段 2 流式 rowbuf，资源会非常紧，而且 bicubic 在 50 MHz 下只有约 11 fps。用它做算法级验收，会把资源/吞吐问题混进算法问题。

| 用途 | 载体 | 理由 |
|---|---|---|
| 阶段 1 算法验收 | 2 路 `fpga/unified`，512×256/lane，C02+C03+C04+C06 真实表 | 当前 C05 demo 基线 5,624 LUT / 128 BRAM / 12 DSP，余量足够；标定启用版 18,054 LUT，仍远低于 134.6k |
| 阶段 2 算法验收 | 2 路 `fpga/hires_synth`，512×256/lane→960×256，mesh→bicubic→硬缝 | 与调研的“离线标定、静态图、一次重采样”最接近；frame-replay 源 ROM 已存在，不引入流式 rowbuf 风险 |
| 4 路系统集成 | `fpga/quad`，4×512×256→960×448 | 保留为系统 demo；阶段 2 是否进 4 路主链由资源/吞吐 gate 决定，不作为算法验收前提 |
| 下游 3/4 | 独立 downstream bitstream | 352/365 BRAM 已无余量；本计划不合并全链 bitstream |

结论：**阶段 1/2 的算法级证据先在 2 路参考链上做；4 路主链是集成里程碑，不与算法验收混在一起。** 若用户要求“必须 4 路同链”，则先做第 6 节的资源/吞吐 gate，再决定是否投入。本计划新增 RTL 只覆盖审计已列出的缺口（total mapping、streaming、hard seam、参数引出），不引入新算法或新功能；超出这个清单的改动回到范围评审。

## 3. 阶段 1 工作包

| ID | 工作包 | 优先级 | 依赖 | 工作量 | 改动 | 验收 |
|---|---|---|---|---|---|---|
| S1-0 | 阶段 1 parity harness（两列记分卡） | P0 | 无（块级可先跑） | M | 新增 `py/stage1_parity.py --all`：生成确定性 fixture，调用 xsim TB，同时跑“RTL vs 调研 Python”和“RTL vs py/golden 定点镜像”两列；输出 JSON/Markdown；先复现改造前审计事实（AWB 排除率、AE 轨迹差、AF 3 帧漂移、标定表被折叠） | 一条命令出记分卡；改造前快照复现审计数字；只有“RTL vs 调研 Python”列达标才算 PASS，定点镜像列只作实现检查 |
| S1-A | 标定启用参考 bitstream | P0 | 无 | M | 新增 `py/golden/stage1_demo_export.py`：优先生成 C-CAL 复合算例（C02 dead + C03 NUC + C04 vmap + C06 右路光度，无几何位移），单阶段表保留做归因；`fpga/unified/unified_top.v` 和 `board_unified_top.v` 增加并传入 `PH_GAIN_L/PH_OFFSET_L/PH_GAIN_R/PH_OFFSET_R`，非单位表；`py/rtl/quad_lane.v` 同样引出（为 4 路复用）；导出强制 `OFFSET=-round(o*g)` | 综合报告能看到 med9/死点位图/渐晕网格/光度乘法没有被折叠（看 LUT/LUTRAM/DSP 增量，不只看总 LUT）；L1 17/17；L2 误差见本节验收数字；WNS≥0、DRC clean、BRAM≤365；记录渐晕网格实际落 LUTRAM 还是 BRAM |
| S1-B | AWB 阈值/WP-P99/SoG/零有效相 | P0 | 可与 S1-A 并行 | M | `py/rtl/awb_stats.v:28-29` 改 `CLIP_DN=16'hFAE1`（64225）、`DARK_DN=16'h0083`（131）；这是 16-bit demo 口径，12-bit 传感器按位深换算（约 4013/8）另立契约；`py/a3bench/awb.py` 增加 Bayer 域 WP-P99（RTL 8-bit bin 语义 + 研究用插值分位两列），并加同一有效像素 mask；`py/rtl/awb_ctrl.v` 的 SoG 指数 43/256→10923/65536（Q16 的 1/6）；任一行/相 count==0 或 wp==0 时保持上一帧增益并置监视位；重跑 `a3_results.md` 三张表；补 AWB 序列指标（IIR α=1/8、deadband、slew、frame latch） | L1 AWB 三模式各 24 帧仍 0 错；RTL-bin WP99 与研究 WP99 的角误差差≤0.5°（Gehler/Cube+/NUS-8）；SoG 修正后 g=4 的 +1.09% 偏差消失；全暗/全饱和帧增益保持 [0.25,4] 且有定义行为；G 用几何平均的 0.02% 近似写文档；非默认 R1-PI/R2 参数差异文档化，不作为本轮 parity 验收 |
| S1-C | AE 默认 M1 + 更新后饱和 + Bayer 测光 | P0 | S1-A | M | `py/rtl/ae_ctrl.v` 更新后 clamp 到 [0x0400,0x8000]；`fpga/unified/unified_top.v:193-197`、`py/rtl/quad_top.v:192-196` 默认改 M1（必要时加 done wrapper 适配现有 FSM）；`py/a3bench/ae.py` StepM1 同步；测光域保持 Bayer raw 四相等权，新增 Python Bayer meter，luma 只作灰度参考 | 4× 阶跃 vs Python M1：稳定帧差≤1 帧、超调≤+2%、增益始终在 [0.25,8]；彩色序列 RTL Bayer-meter vs Python 稳态差≤1%；`tb_ae` 20/20；unified/quad 3 帧 smoke 不变 |
| S1-D | AF 帧同步与 ROI 口径 | P0 | S1-A | S/M | 修 `py/rtl/win3x3.v`/`af_fv` 的行回绕：用 `in_sof` 或行计数器在每帧首清零，消除每帧下移 1 行；ROI 用硬件可达最大方形（两级 3×3 后约 254×254，以 TB 实测为准），居中放置；128×128 只保留为 128×128 焦栈回放模式；`py/a3bench/af.py` 增加同窗口对照 | 连续 10 帧 AF ROI 坐标漂移 0 行；FV 曲线峰值位置与 Python 同 ROI luma 一致；Bayer-FV vs luma-FV 偏差有量化表；若峰值位置相同且峰值电平比在 0.9–1.1 才接受 Bayer，否则触发 2×2 luma 预滤波决策；`tb_af` 9 点 0 错 |
| S1-E | TAP1 渐晕 A/B | P1 | S1-A | M | `py/a3bench` 增加“统计前套 C04 渐晕”的开关；对 AWB/AE/AF 各跑开/关对照；根据结果决定是否把 TAP1 移到渐晕后 | 给出角误差/目标增益/FV 峰值差；若 AWB 角差>0.5° 或 AE 增益差>0.05 EV，另开 TAP1 重排任务；否则文档写明“统计在渐晕前” |
| S1-F | 单路统计口径量化 | P1 | S1-A | M | 构造 4 路合成场景（每路不同增益/渐晕），Python 全画布统计 vs 上对左路统计；比较 AWB/AE/AF | 给出 AWB 角差、AE 增益差、AF 峰值差；若超预算再讨论 per-lane 统计；否则把“单路 TAP1”写进验收边界 |
| S1-G | BPC 输出几何/全帧（条件项） | P2 | S2-G 决策 | M/L | 若 4 路主链要接 mesh+bicubic，修 `win3x3` 边界复制并输出完整 512×256；`VOVER` 从 62 改 64，保持 960×448 | 末行/末列坏点也被校正；输出 512×256；960×448 几何不变；全部回归更新后通过 |
| S1-H | 文档与回归 | P2 | 上述 | S | 更新 `algorithm_parity.md` 状态、`unified_chain.md`、`quad_results.md`、memory；补复现命令；写清 960×448 / 末列复制 / 255 或 448 行的输出约定 | 文档数字与 bitstream SHA/资源一致；stage1 17/17 |

### 阶段 1 关键验收数字（建议门槛，先写进测试，按实测可调）

- BPC：非坏点直通；坏点中值与 Python `np.median` 逐位一致；边界复制语义一致。
- 列 NUC：RTL Q16 vs 浮点 bias/gain，max |Δ|≤1 DN。
- 渐晕：Q16 双线性 vs 浮点，max |Δ|≤1 DN（审计已给“截断 vs rint≤1 LSB”）。
- 光度：Q4.12 vs Python Q16，max |Δ|≤8 DN（C06 实测≤2 DN，留余量）。
- AWB：RTL 定点 vs 研究浮点，角误差差≤0.5°；IIR 稳态与单帧估计的差异单独列，不混为“算法误差”；SoG 指数修正后 g=4 偏差≤0.5%。
- AE：M1 阶跃稳定帧差≤1 帧、超调≤+2%、增益在 [0.25,8]；彩色序列 Bayer-meter 稳态差≤1%。
- AF：硬件最大方形 ROI（约 254×254）、连续 10 帧不漂；FV 峰值位置一致；Bayer vs luma 峰值位置/电平比（接受区间 0.9–1.1）量化。
- 端到端：C02/C03/C04/C06 全帧 RTL vs 研究 Python，PSNR≥45 dB；不能只报“定点模型 0 错”。

**进度（2026-12-07）**：S1-A 的 2 路部分已落地。C-CAL 导出并入 `golden.stage1_chain_export`（未单开 `stage1_demo_export.py`），产物在 `py/data/stage1/chain/CAL/`；`tb_cal_rtl`（chain_top）与 `tb_cal_unified`（unified_top 首帧）各 244,290 px 0 错，stage1 回归当时 19/19（加入 S1-B 的 `awb_edge` 后 20/20）。L2 工具 `py/tools/compare_stage1_float.py` 输出 `CAL/l2.json` 并断言：BPC 0、NUC ≤1 DN、渐晕同网格 ≤1 DN、光度 ≤1 DN、端到端 76.8 dB（门槛 45 dB）；渐晕 64×64 网格近似是主要项（平均约 3 DN、角点 max 约 220 DN），不是舍入。标定启用 bitstream 的资源/时序/SHA，以及“标定表实际落 LUT 逻辑而非 BRAM/LUTRAM”的实测口径，见 `design/unified_chain.md`。发现并修复一个综合级问题：`bad_pixel_correct` 的 1-bit `dead` 表原声明被 Vivado 以 `invalid memory name` 忽略，旧构建的 BPC 因此被折叠；改为 `reg [0:0] dead [...]` 后正常读入。另把 BPC 中值从 36 级串行冒泡改为 9 输入 Batcher 网络并切成两级流水：单周期版本在 50 MHz 下 BPC OOC WNS -2.57 ns，两级后 +5.06 ns，CAL/c02 逐位结果不变（多 1 拍延迟，坐标同步延迟）。`quad_lane.v` 的光度参数引出未做（本包按 D1 只验 2 路）。

**S1-B 进度（2026-12-07）**：已落地。`awb_stats.v` 阈值改为 `0xFAE1/0x0083`，`awb_ctrl.v` SoG 指数改为 `10923/65536`（32-bit 乘积），并加 zero-effective 保持与 `zero_eff` 监视位；`py/golden/awb_ref.py`/`awb_export.py` 同步并新增 `sequence_metrics.json`；`py/a3bench/awb.py` 的 Bayer 估计器与 `bayer_stats` 加同一 per-pixel mask，新增 `WP-P99`/`WP-P99-rtl` 两列；新增 `py/tb/tb_awb_edge.v`、`py/tests/test_awb_wp99.py`、`py/tools/awb_wp99_parity.py`。L1 三模式各 24 帧仍 0 错，edge 6 帧 18 项 0 错；公开集 WP99 两列角误差差均值 0.309/0.109/0.133°（Gehler/Cube+/NUS-8），门 0.5° 通过；SoG 的 g=4 偏差从 +1.09% 降到 +0.004%。序列指标实测 α≈0.125，WP99 R 通道全程死区、SoG6 R 有 3 帧死区，slew 未触发；G 几何 vs 算术的 0.019%/0.115% 近似已写文档。`zero_eff` 未接 UART；标定启用 bitstream 随后于 2026-12-07 21:56 重建，现版本含 S1-B AWB + S1-C AE + S1-D AF + `af_luma2x2`（LUT 18,054、FF 2,736、BRAM 128、DSP 13、WNS +2.223/WHS +0.063 ns、SHA256 `76d94d91…`；旧 `66ce0752…`/`93462af4…`/`3280b73a…` 作废）。

**S1-C 进度（2026-12-07）**：已落地。`ae_ctrl.v` 改为先步进后 clamp 到 [0x0400,0x8000]；新增 `ae_ctrl_m1.v` 包装 start/done 握手；`unified_top.v`/`quad_top.v` 默认控制器改为 M1（目标 0x7333）；`a3_top` 保留 `ae_ctrl_v2` mode2（R1-PI）作 demo 例外。`py/a3bench/ae.py` 的 `StepM1`、`golden/ae_ref.py:ae_ctrl_simple` 同步，新增 `StepM1Float`、`step2` 剖面、`run_bayer_sequence`（Bayer raw / luma）与 CLI `ae-bayer`。L1：`tb_ae` 20/20、新增 `tb_ae_m1` 20/20；stage1 回归 **23/23**（日志 `py/sim/regress_stage1_23.log`）。AE 表重跑后 M1 settle 5/15 帧、超调 3.7%/5.6%、SSE 1.44%；整数 vs 浮点 M1 稳态差最大 0.104%（门 1%），增益全程在 [0.25,8]。Bayer raw vs luma 稳态差最大 19.96%（hue@4000K），设计以 Bayer raw 为准、luma 仅作参考。标定启用 bitstream 已于 2026-12-07 21:56 重建并包含 S1-C 与 `af_luma2x2`（LUT 18,054、FF 2,736、BRAM 128、DSP 13、WNS +2.223/WHS +0.063 ns，SHA256 `76d94d91…`；旧 `66ce0752…` 作废）。

**S1-D 进度（2026-12-07）**：已落地。`win3x3.v` 新增 `in_sof` 帧首复位：`x<=1, y<=0, wr<=0`，首像素写入 bank0，之后按帧重新旋转 bank；BPC 共用该模块且逐位结果不变。unified/quad 的 AF ROI 从 128×128@(192,64) 改为 **254×254@(128,0)**（511×255 lane 的最大居中方形；win3x3 输出格 510×254）。Python 新增 `RTL_LANE_WH/RTL_AF_ROI/fv_window/color_focus_stack/window_compare/_down2` 与 CLI `af-roi`，在同窗口比较 Bayer-FV 与 luma-FV，并建模 2×2 预滤波。新增 `tb_af_frame`：31×15 输入连跑 10 帧，修复后每帧 count=196、sum/sumy/首行一致（drift=0），修复前第 2 帧起 count=182；`tb_af` 9 级仍 0 错；新增 `tb_af_color`（128×128 hue@4000 彩色 Bayer 焦栈）9 级逐位且峰值=4；stage1 回归 **25/25**（日志 `py/sim/regress_stage1_25.log`）。同窗口结果：峰值 8/8 都在第 4 级；raw 电平比 1.084–1.198（平均 +15%）；2×2 预滤波模型 0.886–0.958。**决策（2026-12-07 更新）**：用户放开“不加 RTL 功能”后，`af_luma2x2` 已落地进 unified/quad（`tb_af_pre` 逐位、C05 灰度源 FV 45→30）。当前 `76d94d91…` bitstream（2026-12-07 21:56 重建）已包含 S1-D 的 AF 帧同步/ROI 与 2×2 预滤波。（部署修正：加 `af_luma2x2` 后 ROI 为预滤波域 **126×126@(64,0)**，等效输入 252×252@(128,0)；`tb_af_frame` 现为 32×16 输入、6×6 ROI、`count=36 drift=0`。）

**S2-A 进度（2026-12-07）**：已落地。`mesh_bilinear_lane.v` 默认 `N=33`，`gx_c=out_x[9:4]`、`gy_c=out_y[8:3]`（0..31），删除 `min(N-2)` 末格钳位；`hires_ref.mesh_bilinear_lane_rtl` 同步（gx=x>>4、gy=y>>3，去掉 n 参数）；`hires_export.py` 的 N 改 33，导出 `sx33/sy33.mem` 与 identity `sx_id/sy_id.mem`；`hires_kernels_top.v` 改 N=33 并指向 stage3 节点文件。新增 `tb_mesh_identity`（identity mesh 512×256 全帧输出==输入，131,072 px 0 错）、`tests/test_mesh_nodes.py`（identity 直通 + 修复前映射 x496→480、x511→495、y248→240、y255→247）。stage3 回归 **6/6**（`py/sim/regress_stage3_6.log`，568,320 项 0 错）。节点 ROM 2×33×33×24=52.3 kbit。**OOC 时序遗留（2026-12-07 重测）**：S2-C 后全核 4,108 LUT/1,381 FF/128 BRAM/18 DSP，WNS **-2.091 ns（69 失败端点）**，关键路径在 `u_mesh` 的 `out_y→节点插值→raddr`；该遗留已由 S2-MESH-TIMING 解决（见下）。

**S2-C 进度（2026-12-07）**：已落地。`bicubic_shift.v` 的 `cub_w` 改为 Keys cubic a=-0.75（OpenCV INTER_CUBIC）：用 64-bit 精确多项式分子 `-3F(F-2^16)^2`、`5F^3-9F^2·2^16+4·2^48`、`-5F^3+6F^2·2^16+3F·2^32`、`3F^3-3F^2·2^16`（分母 4·2^32），加 2^33 后算术右移 34 位取整，不再有 32-bit f2/f3 截断。`hires_ref.cubic_w_rtl` 逐位同步。新增 `tests/test_bicubic_weights.py`：全部 65,536 相位 vs 浮点 a=-0.75 最大 **0.5 LSB**、权重和误差 **≤2 LSB**；64×64 随机图 vs `cv2.INTER_CUBIC` 内部区域 PSNR **114.41 dB**、p99.9 与 max |Δ|=**1 DN**。TB 参考图已用新权重重导出，stage3 回归 **6/6**（`py/sim/regress_stage3_6_a075.log`，568,320 项 0 错），pytest **83 passed**。OOC 综合（`fpga/hires_synth/build_synth_a075.log`）用于记录 64-bit 乘加的 LUT/FF/DSP/BRAM 与 WNS：层次报告 `u_bicubic` 886 LUT/1,158 FF/64 BRAM/6 DSP，route 后全核 4,108 LUT/1,381 FF/128 BRAM/18 DSP；当时的 WNS -2.091 ns 关键路径在 mesh，已由 S2-MESH-TIMING 修复（见下）。

**S2-D 进度（2026-12-07）**：已落地。水平方向新增 `hires_ref.hard_seam_weights(overlap)`（c<32→65536，c≥32→0）并用于 `golden.hires_export` 与 `golden.board_export`：`py/data/stage3/feather_w.mem`、`py/data/board/C05/feather_w.mem` 均为中点阶梯，线性羽化另存 `feather_w_soft.mem` 作配置/显示模式。垂直方向把 `vertical_stitch_pp.v` 的 `wq_now` 改为 `(bot_y < VOVER/2) ? 65536 : 0`，VOVER=62 时输出行 193..223 取 top、224..254 取 bottom，混合器对 65536/0 精确返回单边像素。新增 `py/tb/tb_vstitch_hard.v`（W=16/HTOP=32/VOVER=8，32 行×16 列，512 项 0 错）并加入 stage3 回归；新增 `tests/test_hard_seam.py`（水平重叠无混合、t=479/480 切换；垂直 224 行切缝）。stage3 回归 **7/7**（568,832 项 0 错，含 vstitch_hard），stage1 回归 **25/25**，pytest **85 passed**。board_hires/quad bitstream 重建（含 a=-0.75 + 硬缝）的数字见 `hires_results.md`/`quad_results.md`。

**S2-B 进度（2026-12-07）**：已落地。新增 `py/tools/export_mesh_nodes.py`：`--simulate K1 K2` 在 512×256 就地 `calibrate_lane`（**生产默认 15×8@32，98 内角点；`--square/--sx/--sy` 可切回 8×6@38 coarse**），`--calib` 读取标定 JSON，`--oracle` 用解析径向、`--identity` 用单位节点；在 x=16i(0..512)、y=8j(0..256) 的 33×33 节点求源坐标，`--affine/--phase` 在求畸变前折叠进理想坐标（节点保持 lane-local），输出 Q8.8 signed 24-bit `sx33q.mem`/`sy33q.mem` + `meta.json` + `calib.json`（含 rms/square/sx/sy）到 `py/data/mesh_nodes/`。`--check` 用节点双线性重建全帧源坐标并与精确多项式比较：生产 dense calibrated **p99 0.0299 px / max 0.0351 px / e2e PSNR 84.25 dB**（含最后 16 列/8 行），旧 coarse 8×6@38 为 p99 0.0366/max 0.0424/82.7 dB；oracle p99 0.0302/max 0.0338/PSNR 84.17 dB（2026-12-07 修正 oracle 方向为 inverse radial；旧 0.0486/0.0643/84.8 作废），identity 逐像素精确；带仿射+相位时 p99 0.0374/max 0.0443/PSNR 86.0 dB；`calib.json` 重放节点逐字节一致。新增 `py/tests/test_export_mesh_nodes.py` 8 项（含 dense 生产靶标 98 角点、checked-in 节点锁定、`--calib` 元数据/phase、null rms），pytest **99 passed**。stage3 向量仍用合成 `make_mesh` 作功能激励，生产节点文件独立，互不覆盖。

**S2-MESH-TIMING 进度（2026-12-07）**：已落地。`mesh_bilinear_lane.v` 改为 Variant B 流水：状态 1 锁存节点地址，状态 2 同步读节点表，状态 3 插值并寄存 `sx_q_r/sy_q_r/ffx/ffy`，状态 4 clamp+基址，状态 5 图像 ROM 等待，状态 6 4-tap 捕获，状态 7 双线性，状态 8 推进；每像素 14 clk。运算表达式和寄存器边界外结果逐位不变，`hires_ref.mesh_bilinear_lane_rtl` 无需改动。OOC 50 MHz：`u_mesh` **2,766 LUT/330 FF/64 BRAM/16 DSP**（原 3,162/199/64/12），全核 **3,562 LUT/1,488 FF/128 BRAM/22 DSP**，WNS **+2.211 ns**、WHS **+0.086 ns**（5,373 端点，0 失败；原 -2.091 ns/69 失败），当前最差路径为 bicubic 累加链。stage3 **7/7**（568,832 项）、stage1 **25/25**、pytest **89 passed**。

**S2-TOTALMAP 进度（2026-12-07）**：已落地 2 路 demo。新增 `py/rtl/mesh_bicubic_lane.v`：33×33 Q8.8 节点双线性→逐像素 Q8.8 源坐标；取低 8 位相位查 4×256 Q16 Keys cubic a=-0.75 权重表（`w_k[f]=cubic_w_rtl(f<<8,k)`，f=0..255），对 4×4 邻域 16-tap 累加，`+32768` 四舍五入并饱和到 16-bit；坐标/图像/权重 ROM 全部同步读，8 状态流水约 39 clk/px。`hires_totalmap_top.v` 例化两路 + `stitch_rowbuf_pp`（overlap 64、中点硬缝），输出 960×256；节点 lane-local，画布平移由 stitch 负责。`hires_ref.py` 新增 `mesh_coords_rtl`/`bicubic_weight_table`/`mesh_bicubic_lane_rtl`/`totalmap_top_rtl`，`hires_export.py` 导出权重表和 2 路向量；新增 `tb_mesh_bicubic_rtl`（512×256）、`tb_mesh_bicubic_identity`（identity==laneL）、`tb_hires_totalmap_rtl`（960×256）。stage3 **18/18、4,310,528 项 0 错**（S2-G-lite 后）；pytest **99 passed**。核级 vs `cv2.INTER_CUBIC`（同一 Q8.8 坐标场）natural lane **89.29 dB/p99.9 4 DN/max 5 DN**；`totalmap_e2e` oracle **61.79 dB/5.52 DN/1.007**，dense 标定 **61.48/5.31/1.010**；旧 8×6@38 coarse 55.11/**17.67**/1.0037（仅作对照，不进入生产路径）。OOC 50 MHz：**8,182 LUT（7,478 logic+704 LUTRAM）/2,863 FF/136 BRAM（128 RAMB36+16 RAMB18）/33 DSP，WNS +0.564 ns / WHS +0.086 ns**（14,112 端点 0 失败；最差路径 `u_l/wy0_r_reg→acc_reg[63]` 19.430 ns），见 `fpga/hires_synth/totalmap_util.rpt`/`totalmap_timing.rpt`。边界：`start` 只在该核状态 0 被接受，控制器需单周期脉冲或等 `done`；`start` 持续为高时帧尾不会拉低 `frame_run`（单帧 TB 未覆盖连续帧重启）；换分辨率/N 需按 `S2-RES-SCALE` 重算地址/坐标位宽。吞吐 [计算]：39 clk/px → 5,111,808 clk/帧 → 102.2 ms @50 MHz → **9.78 fps/路**（2 路并行，960×256）；S2-G 的 25 fps 需要 2 taps/clk 版本。

**S2-G-lite 4 路 frame-replay（2026-12-07）**：新增 `fpga/hires_synth/quad_totalmap_top.v`，两次例化 `hires_totalmap_top`（4 条 total-map lane + 2 个水平硬缝）+ `vertical_stitch_pp`，输出 960×448；两排 row 255 在垂直缝前 gating，下排在上排输出行 195 时启动。`hires_ref.quad_totalmap_rtl` 用 `concat(top[:224], bot[31:])` 镜像。向量新增 `laneBL/laneBR`、`mb_bl/br_sx/sy`、`ref_quad_totalmap`；`tb_quad_totalmap_rtl` 2 帧 **860,160 px 0 错**，实测 9,006,462 clk/帧（50 MHz 180.13 ms ≈ **5.55 fps**）。OOC 50 MHz：**16,053 LUT/5,804 FF/304 BRAM tiles（288 RAMB36+32 RAMB18，83.29%）/72 DSP，WNS +0.596 ns / WHS +0.086 ns**（29,485 端点 0 失败，DRC 0 error）。stage3 **18/18（4,310,528 项）**、pytest **99**、stage1 25/25、stage2 5/5。边界：frame-replay（非 streaming/25 fps），未接 3A/未上板。

**下游 3/4 L2/L3 进度（2026-12-07 晚；以下主体是 Q4/top-8 之前的口径，当前结论见段末“Q4/top-8 收口后更新”）**：新增 `py/tools/downstream_parity.py`，在同一 84 序列协议上跑“定点链 vs 研究 float 链”。L2：2×2 平均 max |Δ| 1 DN；IIR 同输入 fixed vs float Pearson 0.99998 / RMS 0.59 DN / mask IoU 0.9928；Q6 匹配核 vs float 5×5 σ=0.5 cosine 0.999618 / max 系数差 0.0115，matched 输出 Pearson 0.99967 / RMS 1.45 DN；整数质心 vs float ≤0.5 px。L3：Stage 3 AUC@FA≤100 **0.9198 vs 0.9199**（Δ −0.0001），逐 SNR 最大差 0.0004；Stage 4 在**同一 4 候选预算、排除 2-px 匹配滤波边界**的公共 FOV 上，fixed Pd **0.4107** vs `half_ref_top4` 0.4018（Δ **+0.0089**），FA 0.31 vs 0.40/帧；部署 THRESH=450/32×32 为 Pd **0.4063**（Δ +0.0045；该差来自 THRESH=450，不是 ROI 尺寸）、FA 0.26/帧。自检重算 `half_ref` 与 `parity_results.json` 完全一致。边界：研究不设限 Pd 0.8277，压到 top-4 后 0.4018——这是 RTL 取数预算的系统限制，不是算术不对齐；2-px 边界、32×32 部署 ROI、Bayer AF 域与合成/无板条件见 `design/two_lane_parity_status.md`。全量回归：pytest **102 passed**、stage1 25/25、stage2 5/5、stage3 18/18。**Q4/top-8 收口后更新**：质心升级 Q4（1/16 px）、部署 top-8/16×16，top-8 ΔPd +0.0341（单向 PASS，固定点更优）、无候选上限 +0.0026、ΔAUC −0.0001；stage1 26/26、stage2 5/5（87,173 项）、pytest 132。

## 4. 阶段 2 工作包

| ID | 工作包 | 优先级 | 依赖 | 工作量 | 改动 | 验收 |
|---|---|---|---|---|---|---|
| S2-A | mesh 末格修复 + identity 自检 | P0 | 无 | S | `py/rtl/mesh_bilinear_lane.v:44-47` 改为 `NX=W/16+1=33`、`NY=H/8+1=33`，`gx=out_x>>4`(0..31)、`gy=out_y>>3`(0..31)，去掉 `min(N-2)`；`py/golden/hires_ref.py:76-122` 同步 n=33；`hires_export.py` 的 `make_mesh` 改 33×33 | identity mesh 下输出==输入（512×256 全帧 0 错）；修前应复现 x=496→480、x=511→495、y=248→240、y=255→247；33×33 随机 mesh 全帧 0 错；L1 mesh 131,072 项 0 错；stage3 6/6；每 lane 节点表 2×33×33×24=52.3 kbit（OOC 实测落分布式 LUT ROM，不占额外 BRAM） |
| S2-B（2026-12-07 已完成） | 棋盘标定→33×33 节点 .mem | P0 | S2-A | M | 新增 `py/tools/export_mesh_nodes.py`：`calibrate_lane` → `eval_mesh_poly` 在 x=16i(0..512)、y=8j(0..256) 求源坐标 → Q8.8 signed `.mem`；`--check` 自检；支持 oracle/calibrated 两种节点；支持把 phase 平移/ECC 仿射合进节点；明确“节点是 lane-local，画布平移由 stitch 负责”；在 512×256 就地标定，生产默认 15×8@32 棋盘（14×7 内角点）；`--square/--sx/--sy` 可切回 8×6@38 对照 | `uv run python -m tools.export_mesh_nodes --check`：33×33 节点双线性 vs 精确多项式 p99≤0.05 px、max≤0.2 px（含最后 16 列/8 行）；identity 节点坐标逐像素精确等于输出坐标；端到端 warp vs 浮点 PSNR≥50 dB；节点文件可由 calibration JSON 复现；生产路径不再用合成 pattern |
| S2-C | 双三次核 a=-0.75 | P0 | 无 | S | `py/rtl/bicubic_shift.v:26-41` 的 `cub_w` 改成 a=-0.75；`py/golden/hires_ref.py` 同步；更新 9 组位形 TB | 权重和 `|Σw−65536|≤2 LSB` 覆盖全部 65,536 个相位；权重 vs 浮点 a=-0.75 ≤1 LSB；RTL vs OpenCV INTER_CUBIC 浮点：PSNR≥50 dB、p99.9|Δ|≤8 DN；L1 bicubic 45,056 项 0 错；stage3 7/7 |
| S2-D | 硬缝（水平/垂直） | P0 | 无 | S | 水平：`feather_w.mem` 换成中点阶梯（t<480→左，t≥480→右；c<32→0x10000，c≥32→0），软羽化保留 `feather_w_soft.mem`；垂直：`py/rtl/vertical_stitch_pp.v:40` 的 `wq_now` 改为 `bot_y<VOVER/2?65536:0`（VOVER=62 时输出 193..223 取 top、224..254 取 bottom）；保留羽化作配置 | 水平 t=479 取 L、t=480 取 R；垂直 193..223=top、224..254=bottom，无混合；对齐合成场景接缝阶跃 0 DN（定点≤1 DN）；L1 stitch 7,680 项 0 错；新增 `tb_vstitch_hard` 512 项；stage3 7/7、stage1 25/25；硬缝模式与 Python `stitch_hard` 对齐；羽化模式仅作回归 |
| S2-E（2026-12-07 已完成 2 路 demo） | mesh→bicubic 单次总映射（2 路 frame-replay） | P1 | S2-A/B/C/D | L | 新增 `py/rtl/mesh_bicubic_lane.v`：33×33 节点双线性→每像素 Q8.8 源坐标→8-bit 相位选 4×256 Q16 权重→16-tap bicubic（a=-0.75）；`fpga/hires_synth/hires_totalmap_top.v` 用两套替换 `bicubic_shift`；`hires_ref.py` 加 `mesh_coords_rtl`/`mesh_bicubic_lane_rtl`/`totalmap_top_rtl`；导出权重表与 2 路向量；冻结边界模式（RTL clamp-to-edge 与 Python `BORDER_REPLICATE` 一致；研究基准 BORDER_CONSTANT 的差异写文档）；节点坐标域=lane-local，画布平移由 stitch 负责，phase/ECC 的旋转/缩放先合进节点 | 2 路 960×256；total-map TB 512×256=131,072 px 0 错 vs 新镜像；核级 vs cv2.INTER_CUBIC(a=-0.75)：内部 PSNR≥50 dB、p99.9|Δ|≤8 DN；接缝阶跃≤1 DN；峰值差≤0.01；oracle 几何 PSNR≥55 dB、接缝≤10 DN、峰值≥0.95；calibrated PSNR≥50 dB、接缝≤12 DN、峰值≥0.90；L1 245,760 项 0 错；资源/时序记录。**实测**：stage3 total-map 131,072 + 2 路 245,760 项 0 错；核级 natural PSNR **89.29 dB**/p99.9 4 DN/max 5 DN；oracle e2e **61.79/5.52/1.007**；生产 dense 15×8@32 标定 **61.48/5.31/1.010**；旧 8×6@38 coarse 55.11/17.67/1.0037（仅作对照）；OOC 50 MHz **8,182 LUT/2,863 FF/136 BRAM/33 DSP、WNS +0.564 ns/WHS +0.086 ns** |
| S2-F | 阶段 2 算法级端到端验证 | P1 | S2-E | M | 在 `py/hiresbench` 增加 512×256/overlap 64 的固定配置；同一标定/同一场景下，浮点研究链 vs RTL 定点链；输出 PSNR/接缝/峰值/配准误差 JSON | 指标表可复现；明确“L1 0 错不等于算法指标”；残余误差写进边界；审计 §3.2 的 4 个 blocker 都有证据 |
| S2-G | 4 路 streaming 集成 + 吞吐（gate） | P2 | S2-E/F | L | 把 frame-replay 的 mesh/bicubic 改成流式 ring buffer（32 行×4 lane）+ 4 路并行 warp，接进 `quad_lane`/`quad_top`；垂直硬缝；不做 4 个全帧 capture RAM；2 taps/clk 作为 parity 交付构建，1-tap 保留 bit-exact 调试 | 4 路 960×448；xsim 2 帧×960×448 与 Python 镜像逐像素 0 错、顺序/无 X/校验和一致；ring 深度 `max|sy−y|+6≤RING_ROWS`；2 taps/clk≈10 clk/px→约 38 fps，1-tap≈35 clk/px→约 10.9 fps；BRAM≤365、WNS≥0、DRC clean；若未达 25 fps，写实际 fps 并明确“降低帧率 parity 模式”待确认 |
| S2-H | 缩放规则与文档 | P2 | S2-E | S | 冻结：mesh 节点间距 16×8@512×256、overlap 64、VOVER=62（=2×255−448）、缝在中点、羽化宽=overlap/2；写清 4096² 时 N/间距/overlap 怎么缩放；确认 `hires_top.v` 唯一源 | 文档规则与 Python/RTL 参数一致；换分辨率检查表可执行 |

### 阶段 2 关键验收数字（建议门槛）

- mesh identity：输出==输入，0 错；这是当前会失败的测试，必须先红后绿。
- 节点近似：p99≤0.05 px、max≤0.2 px（审计实测 k1=0.03 时 p99 0.031/max 0.037，留余量）。
- bicubic：权重和 `|Σw−65536|≤2 LSB`（全 65,536 相位）；RTL vs OpenCV 浮点 PSNR≥50 dB、p99.9|Δ|≤8 DN。
- 总映射：RTL vs Python float（同一映射）PSNR≥50 dB、p99.9|Δ|≤8 DN、接缝≤1 DN、峰值差≤0.01；绝对质量 oracle PSNR≥55 dB/接缝≤10 DN/峰值≥0.95；calibrated PSNR≥50 dB/接缝≤12 DN/峰值≥0.90（<0.90 不接受）。
- 吞吐：1-tap 35 clk/px≈10.9 fps；2 taps/clk 10 clk/px≈38 fps（4 路并行 warp）；25 fps 门槛 15.26 clk/px。

## 5. 资源与吞吐

### 5.1 现有基线（均为实现后报告，不是估算）

| 设计 | LUT | FF | LUTRAM | BRAM | DSP | WNS/WHS @50 MHz | SHA256 |
|---|---:|---:|---:|---:|---:|---|---|
| unified 2 路 | 5,624 | 2,072 | 2,157 | 128 | 12 | +2.548/+0.071 | `5c27ad03…` |
| quad 4 路（AF 预滤波） | 8,684 | 3,196 | 3,937 | 288 | 27 | +2.430/+0.065 | `ad7e44f7…` |
| hires 2 路（S2-C/D） | 2,675 | 2,606 | 704 | 128 | 5 | +6.547/+0.054 | `84fe60b5…` |
| downstream 3/4（Q4） | 34,498 | 10,769 | 18,761 | 352 | 31 | +1.067/+0.043 | `4ed529ba…` |

### 5.2 增量估算与 gate

| 变更 | 估算增量 | 估算后 | 结论 |
|---|---|---|---|
| S1-A 2 路标定启用 | +2.4–3.4k LUT（med9）、+4k RAMD64E（死点位图）、+2.3k RAMD64E（渐晕网格）、+2 DSP | ~9.1–10.1k LUT、~8.6k LUTRAM、128.5 BRAM、17–19 DSP | 可放；优先把位图/网格放 LUTRAM，保留 BRAM |
| S2-E 2 路 mesh+bicubic frame-replay | 实测 +4.6k LUT（相对 3,562 基线）、+11 DSP、+8 BRAM | **8,182 LUT、136 BRAM、33 DSP、2,863 FF、50 MHz WNS +0.564 ns** | 可放；但节点 ROM 4 读副本落 LUT 使 LUT 明显高于 2.5–3.5k 估算；4 路 streaming（S2-G）必须共享/搬移节点表并去掉 2 份整帧源 ROM |
| S2-G 4 路 streaming | +9–14k LUT、+24–62 DSP、+40 BRAM（ring 32 行×4 lane=32 + mesh 8；若去掉 62×960 topbuf 则净 +14） | ~19–24k LUT、~302.5–328.5 BRAM、~56–94 DSP | 可能可放，但很紧；必须单独综合验证 |
| 全链 1+2+3/4 合并 | downstream 已 352 BRAM | >365 | **不合并**；保持独立 bitstream |

关键提醒：`bicubic_shift.v` 和 `mesh_bilinear_lane.v` 现在都例化整帧源 ROM，不能直接搬进 4 路流式主链。4 路集成要新写带行缓存的 streaming 版本；不要用 frame-replay 的 128 BRAM 数字去估 4 路主链。

### 5.3 吞吐

- 现有 quad 源 1 px/3 clk，4 路分时约 64 fps；下游不是瓶颈。
- `bicubic_shift` 16 tap×2 clk + 开销≈35 clk/px；4 路 4 套引擎、50 MHz：`4×512×256×35/50e6 ≈ 0.367 s/帧 ≈ 10.9 fps`；2 套引擎分时 4 路≈5.5 fps。
- 25 fps 在 4 套引擎下需要约 `2M clk / 131,072 px ≈ 15.26 clk/px`；2 taps/clk 全流水约 `16/2+2=10 clk/px` → 约 38 fps，满足 25 fps；1 tap/clk 全流水约 18 clk/px → 21.2 fps，仍不够。**本计划不追 100 MHz**，优先功能 parity，帧率作为单独 gate。

## 6. 执行顺序与里程碑

| 里程碑 | 内容 | 预计 | 出口条件 |
|---|---|---|---|
| M0 | 决策冻结 + S1-0 harness + S2-A/C/D（便宜 blocker）+ S1-B Python WP99 | 1 天 | 两列记分卡能跑；identity mesh 自检先红后绿；AWB WP99 两列口径跑通 |
| M1 | S1-A 标定启用 bitstream + S1-C AE M1 + S2-B 节点导出 | 2–3 天 | 2 路 unified 真实表 bitstream；资源/时序/DRC；L1 17/17；33×33 `.mem` 可复现 |
| M2 | S1-D AF 同步 + S1-E/F（P1） | 1–2 天 | AF 不漂；TAP1/单路统计有量化结论 |
| M3 | S2-E 总映射 + S2-F 端到端指标 + 2 路 parity bitstream | 2–3 天 | S2-E 已完成（2 路 frame-replay OOC，oracle/dense 指标达标）；S2-F 研究链对照与 total-map 板级 bitstream 尚未做 |
| M4（可选） | S2-G 4 路 streaming + S1-G 全帧 BPC | 2–4 天 | 4 路 bitstream 或明确“资源/吞吐不达标，延后” |

一周窗口的最小可交付：M0–M1 的 P0 项（S1-0/A/B/C、S2-A/B/C/D）加 S1-D；S2-E 总映射已作为 P1 原型完成（2 路 frame-replay，oracle/dense 达标，生产 dense 15×8@32 标定接缝 5.31 DN）；S2-G-lite 4 路 frame-replay 已完成（960×448、5.55 fps、OOC WNS +0.596）；4 路 streaming 集成（S2-G）与 S2-F 端到端研究链对照仍属下一阶段。阶段 2 可写“2 路单次总映射 + 4 路 frame-replay 已对齐”，但 streaming 4 路主链仍未对齐。

如果“4 路同链”是本周硬指标，把 S2-G 升到 P1、S1-E/F 降到 P2，先做 ring buffer + 2 taps/clk；但算法验收仍以 2 路参考链为准，4 路只证明系统集成，不替代算法指标。

## 7. 需要拍板的决策（附建议）

| # | 问题 | 建议 | 理由 |
|---|---|---|---|
| D1 | 算法验收用 2 路还是必须 4 路？ | 先用 2 路参考链 | 4 路 BRAM/吞吐会把系统问题混进算法验收；2 路与离线研究链最接近 |
| D2 | AE 默认 M1 还是 R1-PI？ | M1 | 选型文档主选 M1；R1-PI 保留为零超调模式 |
| D3 | AF ROI 用 128×128 还是硬件最大方形？ | 硬件最大方形（约 254×254） | 政策要求 ROI 随 min(W,H) 缩放；128×128 只有约 1/4 面积、FV 方差约 2×，只保留为回放模式 |
| D4 | 阶段 2 插值用 mesh 双线性还是 mesh+bicubic？ | mesh+bicubic 总映射 | 调研选型明确“只插值一次 + 双三次”；双线性只能作 fallback，且不能宣称对齐 |
| D5 | 25 fps 是否硬指标？ | 先功能 parity，帧率单列 gate | 50 MHz 4 路约 11 fps；25 fps 需 2-tap/cycle（4 套引擎）或 4-tap/cycle（2 套引擎），不追 100 MHz |
| D6 | 单路 TAP1 是否要改成多路/全画布？ | 先量化，超预算再改 | 4 路统计资源/时序代价大；先用数据决定 |
| D7 | TAP1 是否移到渐晕后？ | 先做 A/B，显著再移 | 移动会改 ready/valid 和主链顺序，代价不小 |
| D8 | AF 接受 Bayer FV 的条件？ | 峰值位置相同且峰值电平比 0.9–1.1；否则加 2×2 luma 预滤波 | 灰度等价，彩色 CFA 伪梯度偏差未知；不加无依据的 RTL 功能，但也不能把未量化的域差异称为对齐 |

## 8. 验证与回归

### 8.1 现有回归（必须保持）

```powershell
cd G:\python-G\phd\photo\py
uv run python stage1_regress.py
uv run python stage2_regress.py
uv run python stage3_regress.py
uv run pytest -q
```

- stage1 17/17；下游 3/4 `stage2_regress.py` 5/5；hires `stage3_regress.py` 5/5；pytest 全过。
- 任何阶段 1 尺寸/时序改动都要同步更新 TB 的期望像素数，不能只改 RTL。

### 8.2 新增 L2/L3 工具（建议）

| 工具 | 用途 |
|---|---|
| `py/stage1_parity.py` | 阶段 1 总入口：AWB/AE/AF/chain 两列记分卡（RTL vs 调研 Python、RTL vs 定点镜像） |
| `py/tools/compare_stage1_float.py` | C02/C03/C04/C06：浮点研究链 vs RTL 导出，输出 max/RMS/PSNR |
| `py/tools/compare_stage2_float.py` | 512×256/overlap 64：浮点 mesh+bicubic+hard vs RTL，输出 PSNR/接缝/峰值 |
| `py/tools/export_mesh_nodes.py` | 标定 JSON→33×33 Q8.8 `.mem`，支持 phase/ECC 合成 |
| `py/tests/test_awb_wp99.py` | RTL-bin WP99 vs 研究插值分位 |
| `py/tests/test_ae_m1.py` | M1 阶跃/饱和 |
| `py/tests/test_af_roi_sync.py` | 10 帧 ROI 不漂 |
| `py/tests/test_mesh_identity.py` | identity mesh 512×256 0 错 |

### 8.3 综合/实现 gate

- 50 MHz WNS≥0、WHS≥0、0 failing endpoints；DRC clean；BRAM≤365。
- 资源报告要记录“标定表是否真的没被折叠”：看 med9/位图/网格/光度乘法的 LUT/LUTRAM/DSP 增量，不只看总 LUT。
- 每个 bitstream 记录 SHA256 和实现时间；文档中的数字必须来自实现后报告，不写估算为实测。

## 9. 不做（本计划边界）

- 不做在线 phase/ECC/FFT；配准仍离线估计、RTL 回放。
- 不做 4096² 全尺寸、16 路真采、DDR3/HDMI 4K。
- 不追 100 MHz；XPM 只保留现有一次经验，不再试。
- 不做内容感知最优缝（列为下一版）；硬缝先对齐。
- 不把阶段 1/2/3/4 合成一个全链 bitstream（BRAM 不够）。
- 不把非默认 AE R1-PI/R2、AWB 时间滤波、羽化模式纳入本轮 parity 验收；它们保留为模式，参数差异写文档。
- 不把 frame-replay 的 128 BRAM 资源当成 4 路 streaming 的资源；4 路要单独综合。
- 不做真实传感器/镜头采集与 L2 标定；本计划的 C02/C03/C04/C06、棋盘标定仍是合成/已知畸变数据，真实靶标和相机数据待硬件条件具备后另立任务。
- 不加新算法（Lanczos、多频段、直方图 CDF、per-tile 光度等落选项保持落选）。
- 不把“L1 0 错”写成“算法已对齐”；L3 指标才是验收。

## 10. 建议的第一个动作

先做 **S1-0 + S1-A + S1-B + S1-C + S1-D**：用 2 路 unified 出第一版“真实标定表启用”的 bitstream，同时把 AWB 阈值/WP99、AE 默认 M1、AF 帧同步对齐。它直接消掉阶段 1 最大的证据缺口（板级模块全是直通），而且不依赖阶段 2。S2-A/C/D 可以作为一个半天的并行快速项，先让 identity mesh 自检变绿，为后面的总映射铺路。
