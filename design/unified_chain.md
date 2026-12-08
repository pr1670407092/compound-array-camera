# 3A 与高分辨率拼接统一链路（2026-12-04）

> 4 路 2×2（960×448）扩展见 `design/quad_results.md` 与 `design/quad_chain.svg`。

## 结论

之前是三个独立 top，不是一条链路：
- `a3_top`：128×128 Bayer 单路 AWB/AE → UART；
- 链路图 `design/unified_chain.svg` 已标 demo 速率：输入 266.7 Mbit/s/lane、输出约 500 Mbit/s、UART 115.2 kbit/s；不是 64 MP CXP 目标。
- `chain_top`：2 路 512×256 BPC/NUC + stitch + 仅 AE；
- `hires_top`：2 路 bicubic + stitch，无 3A。

本轮新增 `fpga/unified/unified_top.v`，把 **BPC → 列 NUC → 3A 统计 → AWB 增益 → 渐晕 → 光度 → 2 路 ping-pong stitch** 放进同一个 top。第一版把 3A 统计放在 **源域/TAP0**（便于先打通 ready/valid）；目标 TAP1 需要把统计接到 NUC 输出并解决 2 拍/像素反压，列为下一版。

## 数据路

```text
bayer_source L/R (ready/valid)
  → sim_exposure (AE 增益)
  → bad_pixel_correct
  → column_nuc
  → TAP（AWB stats / AE hist / AF FV，当前在源域）
  → awb_gain（R/B，G=1）
  → vignette_correct
  → photometric_correct
  → stitch_rowbuf_pp（ping-pong 行缓存）
  → 960×256 输出
```

## 已验证

- ModelSim（TAP1 FIFO 版）：统一 top 连续输出 **3 帧 × 244,800 像素/帧**（BPC 裁剪后 960×255），帧尾正常；S1-C 后默认 M1 在 C05 灰度源保持 AE 4096、AWB 4096（`py/sim/regress/unified_smoke/xsim.log`）。S1-C 前的旧 R1-PI 版本曾为 AE 4096→5114→6385、FV 4/7/10；S1-D 后 raw-Bayer 路径 AF ROI 为 254×254@(128,0)；S1-AF-02 后 AF 前加 `af_luma2x2`，部署 ROI 为预滤波域 **126×126@(64,0)**（等效输入域 252×252@(128,0)），C05 smoke **FV=30**（raw 45）。AWB/AE 仍走 stats FIFO。
- 旧链 C02/C03/C05 仍 0 错；两个独立 bicubic/mesh kernel 仍 0 错。
- 第一版曾在源域统计；当前统一 top 已是 TAP1：`stats_fifo` 在 NUC 后，AWB/AE 从 FIFO 消费，AF 直连 NUC 输出。AWB 在灰度源上仍无法验证颜色增益。
- TAP1 侧 FIFO 已跑通：`stats_fifo` 在 NUC 后，AWB/AE 统计从 FIFO 消费，主路走 AWB 增益；ModelSim 3 帧通过。AF 后面改为 NUC 输出直连统计（TAP1），不再经 FIFO；S1-D 后 raw 路径 ROI 254×254，S1-AF-02 后经 `af_luma2x2` 预滤波，部署 ROI 126×126@(64,0)（等效输入域 252×252@(128,0)），C05 smoke FV=30。
- **S1-F 双路 TAP1（2026-12-07）**：TAP1 统计不再是 lane L 单路。sampler 每 2 个 accepted 像素交替 L/R（2-pixel group 保证每路都覆盖偶/奇列，四相不别名），每路样本先经与主路相同的 `photometric_correct`（`PG_L/PO_L`、`PG_R/PO_R`）预校正再进 `stats_fifo`；`fifo_ready` 反压保留，主路吞吐不变。`stats_fifo` 的 7 位指针改为按 `DEPTH` 显式回绕（原实现仿真会读到未初始化地址）。验证：`tb_cal_dual_stats` + `tools/check_dual_stats.py`，CAL 上 AE/AWB 四相均值与「L + 光度校正 R」理想值最大差 0.08%，且都更接近双路；`cal_unified` 244,290 项 0 错、`unified_smoke` 734,400 项、stage1 **27/27**。

## 阶段一 RTL↔Python 逐位对齐（2026-12-06）

统一回归入口 `py/stage1_regress.py`：先重跑全部 golden 导出，再对 **26** 个 case（含 C-CAL 的 `cal`/`cal_unified`、S1-B 的 `awb_edge`、S1-C 的 `ae_m1_wrap`、S1-D 的 `af_frame`/`af_color`、AF 预滤波 `af_pre`）做 xsim 编译/仿真/断言，结果 **26/26 PASS**（日志 `py/sim/regress_stage1_q4.log`）。复现：`cd py && uv run python stage1_regress.py`（默认查找 `G:/app/vivado2025.2/2025.2/Vivado/bin`，可用 `VIVADO_BIN` 覆盖）。

| 段 | 证据 | 结果 |
|---|---|---|
| BPC / 列 NUC / stitch | `tb_c02/c03/c05` | 60,354 / 60,354 / 59,396 像素，0 错 |
| 整链全帧 | `tb_c04_rtl` / `tb_c06_rtl` | 各 244,800 像素（960×255，含 x=0/959），0 错 |
| 渐晕模块 | `tb_vig_rtl` | 131,072 像素，0 错；修复边界映射后与参考逐位一致 |
| 光度模块 | `tb_photo_rtl`（GAIN=4452, OFFSET=-130） | 131,072 像素，0 错 |
| AWB | `tb_awb_rtl`（GW / SoG6 / WP99）+ `tb_awb_edge` | 三种模式各 24 帧四相 sum/count/clip、SoG、WP-P99、gR/gB 逐位一致（`AWB_PASS method=0/1/2`）；全暗/全饱和/恢复 6 帧保持上一帧增益并置 `zero_eff`（`AWB_EDGE_PASS frames=6 checks=18`）。S1-B：阈值 `0xFAE1/0x0083`、SoG `10923/65536` |
| 增益作用 | `tb_gain_rtl`（`awb_gain` + `sim_exposure`） | 4 帧（AWB 开/关 × 4 个曝光增益）65,536 像素数据与 x/y 坐标逐位一致（`GAIN DONE checked=65536`） |
| AE | `tb_ae_hist` / `tb_ae` / `tb_ae_m1` / `tb_ae_v2` | 直方图逐位；简单控制器 20/20 帧；`ae_ctrl_m1` 包装 20/20 帧（含下限 0x0400 段）；v2 mode1、mode2 各 60/60 帧（`AEH_PASS` / `AE_PASS` / `AE_M1_PASS` / `AEV_PASS`）。S1-C：unified/quad 默认 M1，更新后限幅 |
| AF | `tb_af`（mode1 3+2、mode0 全扫）+ `tb_af_frame` + `tb_af_color` + `tb_af_pre` | 9 级 sum/sum_y/lap/count/fv_log 逐位；两种搜索均 best=4（`AF_PASS`）；31×15 输入连跑 10 帧，每帧 count=196 且 sum/sumy/首行一致（旧 TB；当前 `tb_af_frame` 为 32×16 输入、6×6 ROI，`AF_FRAME_PASS frames=10 count=36 drift=0`）；128×128 彩色 Bayer 焦栈 9 级逐位且峰值=4（`AF_COLOR_PASS levels=9 peak=4`）；2×2 整数 luma 预滤波逐位（`AF_PRE_PASS`），C05 FV 45→30。S1-D：win3x3 帧首复位，ROI 254×254 |

本轮修掉的真实问题：

1. **渐晕边界**：`vignette_correct` 旧映射把 x=504..511（最后一格）送到 gx=62，末段用了错误节点；改为 `gx=63` 后 4,064 个像素与参考不再有差异（旧参考最大差 223 LSB）。
2. **光度表达式**：`$signed(OFFSET) <<< 12` 触发 xsim 2025.2 elaboration 崩溃（`XSIM 43-3294`）；改为算术等价的 `OFFSET * 32'sd4096`。
3. **AE v2 积分器**：RTL 用非阻塞更新，`d` 加的是更新前积分；Python 模型原来用更新后积分，进入积分区后差 2 个码（第 35/36 帧），已按 RTL 语义修正。
4. **board_top 声明顺序**：`gain_now` 在实例化后声明，xvlog 报隐式声明冲突；移到实例化前。
5. **awb_gain 旁路时序**：`enable=0` 时 `out_data` 走 `d2`（比 valid 多一拍），整帧像素相对 valid 滞后一拍；旁路改用 `d1` 后与使能路径同为两拍。回归用 4 帧开/关测试覆盖；unified/quad 的 `enable` 恒为 1，综合会裁掉该旁路，netlist 不变；a3 的 `awb_en` 是运行期信号，bitstream 已重建。

6. **S1-B AWB 口径（2026-12-07）**：阈值改为 `0xFAE1/0x0083`，SoG 指数 `43/256→10923/65536`，零有效相保持上一帧增益并置 `zero_eff`；golden/TB/公开集基准同步（见 `a3_results.md` §1.5）。`AWB_EDGE_PASS` 与回归覆盖；该逻辑已包含在 2026-12-07 21:56 的标定启用 bitstream（SHA `76d94d91…`，含 S1-C/S1-D/AF 预滤波）。

7. **S1-C AE 口径（2026-12-07）**：`ae_ctrl.v` 改为更新后限幅到 [0x0400,0x8000]；新增 `ae_ctrl_m1.v` 把 4 拍 `done`-in 核适配为 `start/done`；unified/quad 默认控制器改为 M1（`a3_top` 仍为 v2 mode2）。`StepM1`/`ae_ctrl_simple` 同步，AE 表重跑（M1 settle 5/15、OS 3.7%/5.6%）；`tb_ae_m1` 与 `ae_m1_wrap` 覆盖。16:30 bitstream 已包含该改动。

8. **S1-D AF 口径（2026-12-07）**：`win3x3` 用 `in_sof` 帧首复位 `x/y/wr`（首像素写 bank0），消除每帧 1 行相位漂移；unified/quad 的 raw-Bayer AF ROI 改为 254×254@(128,0)（511×255 lane 最大居中方形）；加 `af_luma2x2` 后部署 ROI 为预滤波域 126×126@(64,0)（等效输入域 252×252@(128,0)）。`tb_af_frame` 10 帧 0 漂移；`tb_af` 9 级仍逐位；BPC 共用模块，`tb_cal`/全帧逐位不变。Bayer vs luma 同窗口：峰值 8/8 一致，raw 电平 +8..20%。**2026-12-07 收口**：新增 `af_luma2x2`（2×2 整数 luma 预滤波 `(a+b+c+d+2)>>2`），插在 AF ROI 与 `af_fv` 之间；`tb_af_pre` 逐位、C05 FV 45→30、预滤波/luma 比值 0.885–0.957（残留 4–11% Bayer 偏置）；`af_fv`/`win3x3` 未改。

边界：AF 的 `af_norm`/`af_search` 只在仿真中对齐，不在 bitstream 里；unified top 含 `af_luma2x2 + af_fv`。未上板，本轮只声明仿真/综合/实现，不声明上板。unified top 的 3 帧 xsim smoke：每帧 244,800 像素；S1-C 后默认 M1、S1-D 后帧首同步，部署 ROI 126×126@(64,0) 预滤波域（等效输入 252×252@(128,0)），C05 灰度源上 AE 三帧都保持 4096（源均值已在 M1 目标带内）、AWB 4096、`fv=30/30/30`（raw luma 为 45）。

## 标定启用 C-CAL（2026-12-07）

目标：消掉“板级 bitstream 全是空/单位标定表，BPC/NUC/渐晕/光度被综合折叠成直通”的证据缺口。C-CAL 是一个复合算例：C02 坏点 + C03 列 FPN（gain/bias）+ C04 渐晕（角点 0.60，64×64 网格）+ C06 右路光度（a=0.92，b=120），无几何位移。注入顺序为列 NUC → 渐晕 → 右路光度；校正链为 BPC → 列 NUC → 渐晕 → 右路光度 → feather 拼接。

生成/回归入口：`cd py && uv run python stage1_regress.py`（`EXPORTS` 会重跑 `golden.stage1_chain_export`，输出到 `py/data/stage1/chain/CAL/`）。`manifest.json`：960×255 参考 checksum 4,823,371,387；266 个坏点；列 gain 0.93849–1.06102、bias −50.05–59.86 DN；光度 Q4.12 `4452 / −130`。

### L1（RTL ↔ 定点模型）

`tb_cal_rtl` 用 `chain_top`（无 AWB/AE）跑 C-CAL，比较 stitched x=1..958、y=0..254：**`CAL DONE checked=244290 errors=0`**。`tb_cal_unified` 用 `unified_top`（与标定板级 bitstream 同一个 top）跑首帧：AWB/AE 增益在首帧仍为复位值 4096，因此输出应逐位等于同一参考，实测 **`CAL_U DONE checked=244290 errors=0 gR=4096 gB=4096 ae=4096`**。`stage1_regress.py` 现为 25 个 case（含 S1-B `awb_edge`、S1-C `ae_m1`、S1-D `af_frame`/`af_color`）。`bad_pixel_correct` 的中值改为 9 输入 Batcher 网络并切成两级流水（原 36 级串行冒泡在 50 MHz 下时序失败）；数据、`out_x/out_y` 与 valid 同步延迟，逐位结果不变。

### L2（定点链 ↔ 研究浮点链）

`py/tools/compare_stage1_float.py` 用同一输入分别跑浮点链（原始浮点 bias/gain/vmap）与 RTL 导出表，输出 `py/data/stage1/chain/CAL/l2.json`。内部列（去掉 BPC 首列/末列）：

| 环节 | 对比对象 | max |Δ| | mean |Δ| | PSNR |
|---|---|---|---|
| BPC L/R | 浮点 vs 定点 | 0 | 0 | ∞ |
| 列 NUC L / R | Q16 表 vs 浮点 bias/gain | 1 / 1 | 0.242 / 0.258 | 102.5 / 102.2 dB |
| 渐晕量化 L / R | 同 64×64 网格、同一输入，浮点 vs 定点 | 1 / 1 | 0.093 / 0.100 | 106.6 / 106.3 dB |
| 渐晕网格近似 L / R | 64×64 浮点网格 vs 全分辨率 map | 180.8 / 220.2 | 2.93 / 3.17 | 74.0 / 73.1 dB |
| 光度量化 R | Q4.12 vs 浮点，同一输入 | 1 | 0.390 | 100.4 dB |
| 端到端 | 浮点链 vs 定点链，内部列 | 206.6 | 2.37 | **76.8 dB** |

结论：定点量化本身满足计划门槛（NUC ≤1 DN、渐晕 ≤1 DN、光度 ≤8 DN；级联时渐晕见到 2 DN，来自上游 NUC 的 ±1 被渐晕增益放大）；端到端 76.8 dB 远高于 45 dB 门槛。渐晕的主要 L2 误差来自 64×64 节点网格对全分辨率渐晕图的近似（约 3 DN 平均、角点最大约 220 DN），不是定点舍入；若要进一步压低，需要提高节点数而不是改舍入。L3 对 C02 干净基准：PSNR 64.76 dB、内部 max 1637 DN（坏点簇中值估计与网格近似的残余）。

### 标定启用 2 路板级构建

`fpga/unified/board_unified_cal_top.v` 用 CAL 表实例化 `board_unified_top`（`PG_L=4096/PO_L=0`，`PG_R=4452/PO_R=-130`），`fpga/unified/build_board_cal.tcl` 生成独立工程 `proj_board_cal`，不覆盖 C05 demo bitstream。Vivado 2025.2 / xc7a200tfbg484-2 / 50 MHz：

- 资源：LUT 18,197（logic 16,045 + LUTRAM 2,152）、FF 2,778、BRAM 128/365、DSP 14。
- 时序：WNS +1.185 ns、WHS +0.060 ns，TNS/THS=0，全部约束满足。
- DRC：0 错误（routed DRC；Methodology 报告单独留存）。
- bit：`fpga/unified/proj_board_cal/unified_board_cal.runs/impl_1/board_unified_cal_top.bit`（9,730,786 bytes，SHA256 `bf3731bbb9c1b42c16ee09a673d0009f7a1b435be18a6781820e131f87856fdd`）。
- 2026-12-07 21:56 重建：加入 **`af_luma2x2`**（2×2 整数 luma 预滤波 `(a+b+c+d+2)>>2`，AF ROI 与 `af_fv` 之间），即 21:56 版含 S1-B AWB + S1-C AE M1 + S1-D AF 帧同步/ROI + AF 预滤波。相对 16:49 版本（LUT 18,056/FF 2,737/WNS +1.451/WHS +0.017、SHA `66ce0752…`）：LUT −2、FF −1、BRAM/DSP 不变，WNS 提到 +2.223 ns。旧 `66ce0752…`/`3280b73a…`/`93462af4…` 作废。
- **2026-12-07 22:54 重建（双路 TAP1，当前）**：TAP1 统计改为 L/R 每 2 px 交错 + 逐路光度预校正，`stats_fifo` 指针按 `DEPTH` 回绕。相对 21:56 单路版（LUT 18,054/FF 2,736/BRAM 128/DSP 13/WNS +2.223/WHS +0.063，SHA `76d94d91…`）：LUT +143、FF +42、DSP +1、WNS −1.038 ns（仍 >0）。旧 `76d94d91…` 作废。
- 注意：S2-D（2026-12-07）已把 `py/data/board/C05/feather_w.mem` 改为中点硬缝（S2-C/S2-D 的 board_hires/quad 重建已包含）；16:49 的 cal bit 用的是 CAL 参考链的**软羽化**表（`stage1_chain_export` 仍生成线性羽化，`CAL/feather_w.mem` 是 10000/0fbf0/…），与 C05 主链的中点硬缝不同。这不是“重建即可”的问题：若要让 CAL 链也硬缝，需先改 CAL 导出再重建。
- 落点（`cal_util_hier.rpt` / `cal_ram.rpt`，S1-C 前层次报告）：BPC 每路 1,769/1,762 LUT（1,241/1,234 logic + 528 LUTRAM，win3x3 行缓存落 LUTRAM，med9/死点表落 logic）；渐晕每路约 2.72k/2.71k LUT logic、0 BRAM（64×64 网格有 4 个异步读口，`rom_style="block"` 未生效）；NUC 表落 LUT logic；AWB stats 836 LUT（484 logic + 352 LUTRAM）、AWB ctrl 1,007 LUT（730 logic + 253 FF）。BRAM 仍只有两路源图 ROM 与 FIFO，共 128。2 路 LUT 17.9k 远低于 134.6k；4 路复用前建议把表改成同步读 XPM ROM，否则 LUT 约线性翻倍。
- 综合修正：`reg dead [0:W*H-1]` 在 Vivado 2025.2 下 `$readmemh` 报 `invalid memory name` 被忽略（旧构建 BPC 被折叠）；改 `reg [0:0] dead [...]` 后读入成功，BPC 的 1.77k LUT 证明中值/死点逻辑确实在网表中。
- 时序修正：36 级串行冒泡中值在整链 physopt 估计 WNS −5.07 ns；改为 9 输入 Batcher 网络并切两级流水后，BPC OOC +5.06 ns、整链 WNS +0.884 ns。多 1 拍延迟，x/y/valid 同步延迟，L1 逐位结果不变（20/20，加入 `awb_edge` 后）。
- 注意：C05 demo bitstream 已于 **2026-12-07 21:58 用当前 RTL 重建**（含 `af_luma2x2`；SHA `5c27ad03…`，LUT 5,624 / FF 2,072 / BRAM 128 / DSP 12，WNS +2.548 / WHS +0.071）。旧 20:53 的 `63c5969a…`（LUT 5,589 / FF 2,073 / WNS +2.840）早于 AF 预滤波，已作废。新 demo 仍使用空标定表的 C05 直通配置，**标定启用的逐位证据用 21:56 的 cal bit**；C05 demo 现在可作为当前 RTL 的 demo 行为参考（AE 4096、AF FV=30，已含 `af_luma2x2`）。

## 阻塞

1. `bayer_source` 的 512×256 ROM 在综合时改用 XPM `xpm_memory_sprom`，避开 RAMB36 ADDR15 级联 DRC。统一板级 bitstream 已出（2026-12-07 21:58 用当前 RTL 重建，含 `af_luma2x2`）：**LUT 5,624（logic 3,467 + LUTRAM 2,157）、FF 2,072、BRAM 128/365、DSP 12、50 MHz WNS +2.548 ns / WHS +0.071 ns**（22,482 端点 0 失败、DRC 0 错），文件 `fpga/unified/proj_board/unified_board.runs/impl_1/board_unified_top.bit`（9,730,782 bytes，SHA256 `5c27ad03ee0ed178019876debbb0a733e04951b4cb16a34c4c5a932825abeabb`）。这是 C05 直通 demo；标定启用的 2 路构建 `board_unified_cal_top` 见上节。旧 `63c5969a…`/`03039e15…` 作废。
2. 统计 ready/valid 在 NUC 输出域存在相位死锁风险；第一版用源域绕开，下一版要在 TAP1 加一个像素级 skid buffer/FIFO。
3. 统一 top 已有 UART 遥测（`A5 5C + frame + gR + gB + ae + chk32`）和 board wrapper/bitstream；AWB 在灰度源上无法验证颜色增益；AF 已改为 NUC 输出直连统计，部署预滤波域 ROI 126×126@(64,0)（等效输入 252×252@(128,0)）下 FV=30；当前无板，未烧录/抓包。2 路输出 960×255。

## 下一步

1. 把 `bayer_source` 的 `img` 改为独立同步 ROM（地址寄存器 + 输出寄存器），综合出 128 BRAM 内；
2. 把 AWB/AE/AF 从源域移到 NUC 后 TAP1，用一个轻量 skid buffer 解决 2 拍统计反压；
3. 加 UART 24 字节包（gR/gB/ae_gain/p50/p99/clip/FV）并出统一 bitstream。
