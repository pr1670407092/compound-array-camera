# 2 路链路设计报告：Python 参考链与 RTL 实现链

日期：2026-12-07　｜　范围：2×512×256 Bayer → 960×255　｜　器件：XC7A200T-2FBG484，50 MHz

本文只描述“2 路板级链”——`fpga/unified/unified_top.v` 及其 Python 参考/黄金模型。3/4 级下游只作为拼后单流附注；4 路 `quad_top`、mesh/bicubic 配准链、真实板卡不在本文“已对齐”的范围内。

**一句话结论**：前端 BPC/NUC/渐晕/光度、双路 AWB/AE 统计、水平 stitch 在仿真/数值层面已经对齐；AF 仍是 lane L 单路，3/4 级仍是拼后单流，demo bitstream 未重建，且没有上板。

---

## 1. 总览

### 1.1 系统参数

| 项目 | 值 |
|---|---|
| lane 数 | 2（L/R），各自 512×256 |
| Bayer 排列 | RGGB：`phase = {y[0], x[0]}`；00=R，01=Gr，10=Gb，11=B |
| 像素域 | 线性 U16，0..65535 DN |
| 水平 overlap | 64 px；输出 `960 = 2×512 − 64` |
| 输出行数 | 255（BPC 的 3×3 窗口丢掉最后一行/列） |
| 3A 增益 | AE Q4.12；AWB R/B Q4.12，G 固定 1.0；每帧一组，双路共用 |
| 时钟/器件 | 50 MHz；xc7a200tfbg484-2 |
| 3A 取点 | TAP1：BPC + 列 NUC 之后，AWB 增益/渐晕/几何/拼接之前 |
| AF 取点 | lane L 的 NUC 输出（不经 stats FIFO） |

### 1.2 链路逻辑图

```text
L lane ROM 512x256 U16 ─┐
                       ├─► AE gain (Q4.12) ─► BPC (3x3 median) ─► 列 NUC (Q16)
R lane ROM 512x256 U16 ─┘                                              │
                                                                      ▼
                                         TAP1 sampler（L/R 每 2 px 交替）
                                              │  每路样本先过 photometric 预校正
                                              ▼
                                         stats FIFO 64×37
                                         ├─► AWB stats（四相和/直方图/SoG/WP-P99）
                                         └─► AE hist（256 bin、sum/count/p50/p99）
                                              │
                                              ▼
                                         AWB ctrl（WP-P99）/ AE ctrl M1
                                              │  每帧末尾锁存 gR/gB/ae
                                              ▼
                                         下一帧：两路共用增益

主像素路（不经过 stats FIFO 的控制回流）：
列 NUC ─► AWB gain (Q4.12) ─► 渐晕 (64×64 grid Q1.16) ─► 光度 (Q4.12+offset)
       ─► stitch_rowbuf_pp（overlap 64）─► 960×255

AF 支路（仅 L）：
列 NUC ─► af_luma2x2（2×2 box）─► win3x3 ─► Tenengrad ─► FV（ROI 126×126@(64,0)）

帧尾：frame_end ─► board_unified_top ─► UART A5 5C（14 B，115200 8N1）
```

### 1.3 TAP0 / TAP1 / TAP2

| 取点 | 位置 | 用途 |
|---|---|---|
| TAP0 | AE 增益前/坏点前 | 诊断、前后对比，不作主控制 |
| **TAP1** | BPC + 列 NUC 后，AWB/渐晕/几何/拼接前 | **AE/AWB/AF 主统计点**；本链的 3A 闭环取这里 |
| TAP2 | 拼接输出后 | 接缝健康监测，不作主控制 |

TAP1 的含义是“两路共同、已去坏点和列 FPN、但未被 AWB/渐晕/几何/拼接整形”的亮度口径。它也是本链唯一能同时满足“干净”和“控制可复现”的取点。

---

## 2. Python 参考链

### 2.1 三层角色

| 层 | 代码 | 数值类型 | 作用 |
|---|---|---|---|
| 研究/质量层（L0） | `py/a3bench/*`、`py/downstreambench/*`、`py/trackbench/*` | 默认 `numpy.float64`；下游帧/核用 `float32` | 场景生成、AE/AWB/AF 算法、检测指标；回答“算法对不对” |
| 黄金定点层（L1 参考） | `py/golden/correct.py`、`fixed.py`、`rtl_ref.py`、`*_ref.py` | `int64` 中间量、`uint16` 输出、Q16/Q4.12/Q6 | 逐位镜像 RTL 算术；回答“RTL 算得对不对” |
| 导出/桥接层 | `py/golden/*_export.py`、`stage1_chain_export.py` | 生成 `.mem`/`.npy`；定点 | 把场景、标定表、参考图写成 RTL 可读格式 |

“算法级对齐”看第一层；“逐位对齐”看第二层；两者不能互相替代。

### 2.2 逐级输入/输出/算法/参数/精度

| # | 级 | 输入（形状/类型/范围） | 输出 | 算法口径 | 关键参数 | 精度/定点 | 代码 |
|---|---|---|---|---|---|---|---|
| 1 | 源/场景 | L/R `(256,512)` uint16，0..65535 | 同形状 Bayer | C05 demo 或 CAL 合成 | dead/NUC/vignette/photo 表 | uint16 | `golden/board_export.py`、`stage1_chain_export.py` |
| 2 | AE 数字增益 | uint16 + `gain_q12` | uint16 | `y = sat((x·g + 2048)>>12)` | g∈[0.25,8.0] | Q4.12；48-bit 乘积 | `sim_exposure.v` / `rtl_ref.sim_exposure_rtl` |
| 3 | BPC | uint16 | uint16 | 3×3 中值；坏点用中值替换，非坏点直通；边缘复制 | dead 表 W×H 位 | uint16；int64 中值 | `correct.bad_pixel_correct`、`bad_pixel_correct.v` |
| 4 | 列 NUC | uint16 | uint16 | `y = sat(round((x−b)·G))` | b int16 DN；G=1/gain Q16 | Q16；40-bit 乘积 | `correct.column_nuc`、`column_nuc.v` |
| 5 | TAP1 AWB 统计 | uint16 Bayer | 四相 sum40/cnt24/clip24/under24；256×16 hist/相；SoG sum64；WP-P99 16 | 四相 R/Gr/Gb/B；有效像素 `131 < x < 64225`；SoG 用 256-bin 幂表；WP-P99 取每相 99% | 2 clk/像素 | 整数；hist BRAM | `awb_stats.v`、`golden/awb_ref.py` |
| 6 | TAP1 AE 统计 | uint16 | sum40/count24/clip24/under24；p50/p99 Q16 | 256-bin 直方图；bin=x[15:8]；clip≥0xF000，under≤0x0400 | 2 clk/像素 | 整数；hist BRAM | `ae_hist.v`、`golden/ae_ref.py` |
| 7 | TAP1 AF | lane L 的 NUC 输出 | FV 56-bit / sum_y 40-bit / count 24-bit | 2×2 luma `(a+b+c+d+2)>>2`；win3x3；Tenengrad `gx²+gy²` | ROI 126×126@(64,0)；预滤波域 | 整数；Sobel 1/2/1 | `af_luma2x2.v`、`af_fv.v`、`a3bench/af.py` |
| 8 | AWB 决策 | 四相统计 | `gR/gB` Q4.12 | 默认 WP-P99；log/exp LUT；G=1；死区/斜率/IIR | clamp [0.25,4]；IIR 1/8；slew ±1/8；deadband 1/128 | Q4.12；Q16 log/exp | `awb_ctrl.v`、`golden/awb_ref.py` |
| 9 | AE 决策 | sum/count | `ae_gain` Q4.12 | M1：目标 0x7333；band=total/64；大误差 ±25%，小误差 ±6.25%；clamp | 0x0400..0x8000；延迟 1 帧 | Q4.12；4 拍 FSM | `ae_ctrl.v` / `ae_ctrl_m1.v`、`golden/ae_ref.py` |
| 10 | AWB 增益 | uint16 + gR/gB | uint16 | 按 CFA 相位选 R/B 增益，G 为 1.0；round+sat | Q4.12；2 级流水 | 32-bit 乘积 | `awb_gain.v`、`rtl_ref.awb_gain_rtl` |
| 11 | 渐晕 | uint16 + 64×64 grid | uint16 | 64×64 逆渐晕网格，双线性；x 3-bit、y 2-bit 小数 | grid Q1.16；W/N=8，H/N=4 | Q1.16；2 级流水 | `vignette_correct.v`、`rtl_ref.vignette_rtl_fixed` |
| 12 | 光度 | uint16 + Q4.12 gain/offset | uint16 | `y = sat((x·g + o·4096 + 2048)>>12)` | 右路 CAL：g=4452，o=−130；`o = −round(o·g)` | Q4.12 | `photometric_correct.v`、`rtl_ref.photometric_rtl` |
| 13 | 水平 stitch | 两路 512 宽行 | 960×255 | overlap 64；demo 中点硬缝（c<32 取 L，c≥32 取 R）；CAL 参考链线性羽化 | WOUT=960；权重 Q16 | 整数 | `stitch_rowbuf_pp.v`、`hires_ref.stitch_rowbuf_pp_rtl` |
| 14 | 配准/拼接（独立 hires 链） | 两路 512×256 | 960×256 | 33×33 mesh Q8.8；Keys cubic a=−0.75 Q16；总映射只插值一次 | 4096² 规则：65×65@64，overlap 128/VOVER 126 | int64/uint16 | `golden/hires_ref.py`、`mesh_bicubic_lane_rtl` |
| 15 | 下游 3/4（拼后单流） | 960×448 → 480×224 | score/ROI | 2×2 平均；IIR α=13/256；Q6 5×5 零均值 matched；8 连通 CCL；top-8；16×16 ROI | Pfa=1e-5；THRESH=450（部署） | int64 / float32 研究 | `golden/downstream_ref.py`、`downstreambench/parity.py` |

### 2.3 计算类型与“浮点多少”

| 代码 | 主要类型 | 说明 |
|---|---|---|
| `a3bench/ae.py` | `float64` | 场景、meter、StepM1Float、指标；`StepM1` 用整数 g |
| `a3bench/awb.py` | `float64` | 照度估计、角误差、ΔE00；`bayer_stats` 用整数统计 |
| `a3bench/af.py` | `float64` | Gaussian PSF、Sobel、FV、归一化；场景用 uint16 |
| `a3bench/color.py` | `float64` | 场景/照度/mosaic；`to_u16` 才量化 |
| `golden/correct.py` | `float64`→`int64` | 标定参数是浮点，逐级量化到 Q16/Q4.12；输出 uint16 |
| `golden/rtl_ref.py` | `int64`/`uint16` | 逐位镜像 RTL，不用浮点 |
| `golden/awb_ref.py`/`ae_ref.py`/`af_ref.py` | `int64`/`uint16` | 定点镜像；mask 24/40/64 bit |
| `downstreambench/parity.py` | `float32` | 帧、Gaussian 核、IIR/匹配滤波；指标再升 float64 |
| `golden/downstream_ref.py` | `int64` | Q6 matched、CCL、Q4 质心、104-bit 打包 |
| `golden/hires_ref.py` | `int64`/`uint16` | Q16 cubic/Q8.8 mesh、13-bit 坐标 |

结论：研究链的“算法”主要跑 `float64`（下游帧/核 `float32`）；黄金定点层和 RTL 没有浮点。汇报时不要把“研究浮点”和“RTL 定点”混成一个精度口径。

### 2.4 已跑出的对齐数字

| 检查 | 结果 | 日志/文件 |
|---|---|---|
| stage1 完整回归 | **27/27 PASS** | `py/sim/regress/*/xsim.log`、`py/sim/check_stage1.log` |
| CAL 逐位（C-CAL 2 路） | `cal` 244,290 项、`cal_unified` 244,290 项，0 错 | `sim/regress/cal_unified/xsim.log` |
| 双路 TAP1 统计 | AE/AWB 四相均值 vs「L+光度校正 R」最大差 **0.08%** | `sim/regress/cal_dual_stats/xsim.log`、`tools/check_dual_stats.py` |
| C05 3 帧 smoke | 734,400 像素 | `sim/regress/unified_smoke/xsim.log` |
| stage2 | 5/5（87,173 项） | `py/sim/check_stage2.log` |
| stage3 | 18/18 | `py/sim/check_stage3.log` |
| L2 端到端（CAL） | interior 76.80 dB；full 75.65 dB；fixed vs GT 64.76 dB | `py/data/stage1/chain/CAL/l2.json` |
| 下游 84 序列 gate | ΔAUC −0.00014；top-8 ΔPd +0.0341（单向 PASS）；ΔFA −0.3516；`pass: true` | `py/data/downstreambench/downstream_parity.json` |
| pytest | **134 passed** | 2026-12-07 |

### 2.5 复现命令

```powershell
cd G:\python-G\phd\photo\py
uv run python stage1_regress.py --no-export
uv run pytest -q
uv run python -m tools.s1f_single_lane
uv run python -m tools.check_dual_stats
```

---

## 3. RTL 链路

### 3.1 顶层端口与参数

`unified_top`（`fpga/unified/unified_top.v`）：

| 端口 | 方向/宽度 | 含义 |
|---|---|---|
| `clk`, `rst_n` | in | 50 MHz；异步复位低有效 |
| `out_valid` | out 1 | 拼接输出有效 |
| `out_data[15:0]` | out 16 | 960×255 像素 |
| `out_x[9:0]` / `out_y[8:0]` | out | 输出坐标（960/255 范围） |
| `frame_end` | out reg | 每帧末尾 1 拍 |
| `g_r_mon/g_b_mon/ae_gain_mon[15:0]` | out | 增益监视（Q4.12） |
| `fv_mon[15:0]` | out | FV 高位监视 |

参数：`W=512`、`H=256`、`OVERLAP=64`、`PG_L/PO_L/PG_R/PO_R`（Q4.12/DN）、各 `.mem` 文件名。

板级 `board_unified_top` 再加 `sys_clk/sys_rst_n/key0/led[3:0]/uart_txd`；`board_unified_cal_top` 只是把 C05 表换成 CAL 表并把 `PG_R=4452/PO_R=-130`。

### 3.2 RTL 语言里的链路

实际例化顺序（省略端口，保留模块和信号宽度）：

```verilog
bayer_source   #(.W(512),.H(256)) u_lsrc  (... valid, data[15:0], sof, eol, x[9:0], y[8:0], done);
sim_exposure                     u_lexp  (... in_data[15:0], gain_q12[15:0] -> out_data[15:0]);
bad_pixel_correct #(.W(512),.H(256)) u_lbpc (... out_data[15:0], out_x[9:0], out_y[8:0]);
column_nuc     #(.W(512))        u_lnuc  (... in_x[9:0] -> out_data[15:0]);

// TAP1：L/R 每 2 px 交替，先进 stats 侧光度预校正
photometric_correct #(.GAIN_Q12(PG_L),.OFFSET(PO_L)) u_stats_ph_l (...);
photometric_correct #(.GAIN_Q12(PG_R),.OFFSET(PO_R)) u_stats_ph_r (...);
stats_fifo #(.DEPTH(64)) u_stats_fifo (... 37-bit 记录：data16+x10+y9+sof+eol);
awb_stats  #(.W(512),.H(256)) u_awb_stats (... sum/cnt/clip/sog/wp);
ae_hist                       u_ae_hist   (... sum[39:0], count[23:0]);

// 主像素路
awb_gain                         u_lawb/u_rawb (... gR/gB Q4.12);
vignette_correct #(.N(64))       u_lvig/u_rvig (... 64x64 grid Q1.16);
photometric_correct              u_lph/u_rph (... PG/PO);
stitch_rowbuf_pp #(.OVERLAP(64)) u_stitch    (... out_data[15:0], out_x[9:0], out_y[8:0]);

// AF 仅 L
af_luma2x2 #(.W(512),.EOL_AT(510)) u_af_pre (... 255x127);
af_fv      #(.W(512),.H(256))      u_af     (.roi_x0(64),.roi_y0(0),.roi_w(126),.roi_h(126));
```

### 3.3 逐模块说明

| 模块 | 功能 | 端口/宽度 | 延迟/吞吐 | 定点/资源 |
|---|---|---|---|---|
| `bayer_source` | XPM ROM 帧源，ready/valid | `data16, x10, y9, sof, eol, done`；`ready` 反压 | ROM 1 拍 + 输出缓冲，约 2 拍/像素 | 2 Mbit BRAM；17-bit 地址 |
| `sim_exposure` | AE 数字增益 | `gain_q12[15:0]` | 1 拍 | 48-bit 乘；Q4.12 |
| `win3x3` | 3×3 行缓存窗口；`in_sof` 帧首复位 | 9×16-bit 窗 | 1 拍 | 3×512×16 distributed RAM |
| `bad_pixel_correct` | 3×3 中值 + 坏点替换 | 16-bit | 窗口 1 拍 + 两级 Batcher ≈ 4 拍 | 9 输入排序网络；dead 表 1 bit/像素 |
| `column_nuc` | 列 bias/gain 校正 | 16-bit | 1 拍 | 18-bit diff、40-bit product；Q16 |
| TAP1 sampler | L/R 每 2 px 交替 + 光度预校正 | 16-bit | 1 拍预校正 + FIFO | 2 个 Q4.12 乘；FIFO 64×37 |
| `awb_stats` | 四相和/直方图/SoG/WP | sum40/cnt24/clip24；hist 256×16/相；sog64；wp16 | 2 clk/像素 | 4×256×16 BRAM；POW LUT 48-bit×256 |
| `ae_hist` | 256-bin 直方图 + sum/count/p50/p99 | sum40/count24/clip24/under24 | 2 clk/像素 | 256×24 BRAM；扫描 256×2 拍 |
| `awb_ctrl` | WP-P99（method 2）/SoG/GW；log/exp LUT；死区/斜率/IIR | `gain_r_q12/gain_b_q12` | 6 状态 FSM，若干拍 | Q4.12；log/exp LUT |
| `ae_ctrl_m1` | M1 步进控制器 + start/done 包装 | `sum40,count24,target16` | 4 拍核心 + 包装 | Q4.12；clamp 0x0400..0x8000 |
| `awb_gain` | 按相位施加 R/B 增益 | 16-bit | 2 级流水 | 32-bit 乘；Q4.12 |
| `vignette_correct` | 64×64 逆渐晕网格双线性 | 16-bit | 2 级流水 | grid Q1.16；4 个异步读口 |
| `photometric_correct` | 逐路 Q4.12 gain/offset | 16-bit | 1 拍 | 32-bit 乘；offset DN |
| `af_luma2x2` | 2×2 box/luma；511×255→255×127 | 16-bit | 1 对像素/拍 | 128×17 pair-sum RAM |
| `af_fv` | win3x3 + Tenengrad/Laplacian/Brenner；ROI | `sum_fv56,sum_y40,count24` | 窗 1 拍 + 累加 | 56-bit 累加；ROI 可编程 |
| `stitch_rowbuf_pp` | 双 bank 行缓冲 + 权重混合；960×255 | `l/r valid,data,x`；`out 960` | 无背压；输入行周期 > 962 clk | 4×512×16 distributed RAM；wgt 64×17 |
| `uart_tx` | 8N1 发送 | `start,data8,tx,busy` | 每字节 10 bit；DIV=434 | 50 MHz / 115200 |

### 3.4 吞吐与时序

- 主像素路本身是 1 px/clk 的流水；`stats_fifo` 以 **1 px/2 clk** 消费，`fifo_ready = count < DEPTH−8`（56）会反压 `bayer_source`，所以整链平均被 stats 侧限速。
- `cal_dual_stats` 的 CAL 帧 0 在第 **394,288 clk** 进入 `WAIT_FE` 的 `fe` 拍（约 7.9 ms @50 MHz）；这是仿真实测，不写成板上 fps。
- `stitch_rowbuf_pp` 无背压，要求输入行周期 > `WOUT+2 = 962` clk；实测 ~3 clk/像素 × 512 = 1536 clk，满足。
- 输出 `frame_end` 在 `row_done && out_y >= H−2` 时寄存一拍，和最后一行对齐；UART 用它触发发送。

### 3.5 双路 TAP1（2026-12-07 改动）

**为什么改**：原 TAP1 只接 `l_nuc_valid`，右路从未进入统计；S1-F 量化显示，CAL 上“只取 L”相对“L + 光度校正 R”的 AE 差 −6.46%（场景内容残余），而未校正的两路合并差 −2.72%。2 路链可以把两路统计合并，代价是统计支路改造。

**怎么做**：

```verilog
reg  [1:0] samp_cnt;
wire samp_lane  = samp_cnt[1];          // 0/1 各 2 个像素
wire samp_valid = l_nuc_valid && r_nuc_valid;

photometric_correct #(.GAIN_Q12(PG_L), .OFFSET(PO_L)) u_stats_ph_l (
    .in_valid(samp_valid && !samp_lane), .in_data(l_nuc_data), ...);
photometric_correct #(.GAIN_Q12(PG_R), .OFFSET(PO_R)) u_stats_ph_r (
    .in_valid(samp_valid &&  samp_lane), .in_data(r_nuc_data), ...);

wire fifo_wr = sph_l_valid | sph_r_valid;
wire [15:0] fifo_wr_data = sph_l_valid ? sph_l_data : sph_r_data;
```

- **每 2 个 accepted 像素换一次 lane**，不是每 1 个。逐像素交替会让 L 只落在偶列、R 只落在奇列，四相统计被拆成“L 的 R/B + R 的 Gr/Gb”；每 2 个像素一组后每路都覆盖偶/奇列，四相平衡。
- 每路样本先过与主路相同的 `photometric_correct`（`PG_L/PO_L`、`PG_R/PO_R`），再进 `stats_fifo`。这是 TAP1 上的“统计前光度预校正”；主路的光度仍在渐晕之后，不在主路加第二级。
- `fifo_ready` 反压保留，主路吞吐不变；`samp_cnt` 只在 `samp_valid` 时前进，stall 不丢像素。
- 顺手修了 `stats_fifo` 的既有 bug：7 位 `wptr/rptr` 原来按 128 回绕，而 `DEPTH=64`；仿真在地址 64..127 读到未初始化 X。现在 `wptr/rptr` 显式按 `DEPTH` 回绕。

**验证**：

| 检查 | 结果 |
|---|---|
| `tb_cal_unified`（第 0 帧，增益 4096） | 244,290 项 0 错 |
| `tb_cal_dual_stats` + `tools/check_dual_stats.py` | AE 14,661 vs 理想 14,658（+0.02%）；AWB R/Gr/Gb/B 最大差 0.08%；均更接近双路而非单 L |
| `unified_smoke`（C05，3 帧） | 734,400 像素 |
| stage1 完整回归 | 27/27 |
| pytest | 134 passed |

**边界**：TAP1 上的光度预校正与主路“渐晕后光度”不是逐位同一级；CAL 上两者差值 <0.08%（offset 项被渐晕缩放很小）。统计支路是均值级核对，不是逐位 golden；`tb_cal_unified` 只比第 0 帧（增益 4096），增益更新后的多帧没有逐位参考。

### 3.6 状态机

`unified_top` 的主 FSM（3 位状态）：

| 状态 | 条件 | 动作 |
|---|---|---|
| `IDLE` | `stats_ready && fifo_ready` | `l_start=r_start=1`，清 seen/start，进 `RUN` |
| `RUN` | `l_done && r_done` | 清 start，进 `WAIT_FE` |
| `WAIT_FE` | `gap > 32 && stats_ready && fifo_empty` | `fe=1`（1 拍），进 `WAIT_STATS` |
| `WAIT_STATS` | `awb_done && ae_hist_done` | `awb_start=ae_start=1`，进 `CTRL` |
| `CTRL` | `awb_ctrl_done && ae_ctrl_done` | 锁存 `g_r/g_b/ae_gain`；清 seen，回 `IDLE` |

- `fe` 是 1 拍脉冲；AE/AWB 在 `WAIT_STATS` 里用它做帧尾锁存。
- 增益在 `CTRL` 写入 `g_r/g_b/ae_gain`，**下一帧**才生效（延迟 1 帧）。同一帧内两路共用一组增益。
- 板级 UART 由 `frame_end` 触发；`send_req` 在 `board_unified_top` 的 4 状态 TX FSM 里逐字节发送。

### 3.7 UART 通信

`board_unified_top` 发送 A5 5C 包，14 字节：

| 字节 | 字段 |
|---|---|
| 0 | `0xA5` |
| 1 | `0x5C` |
| 2..3 | `frame_id[15:0]` |
| 4..5 | `g_r[15:0]`（Q4.12） |
| 6..7 | `g_b[15:0]`（Q4.12） |
| 8..9 | `ae_gain[15:0]`（Q4.12） |
| 10..13 | `chk[31:0]`：整帧输出像素和（32-bit） |

- 115200 8N1；`uart_tx` 的 `DIV = 50_000_000 / 115200 = 434`（实际 115207 baud，误差 0.006%）。
- 一包 14×10=140 bit ≈ 1.22 ms；CAL 帧约 7.9 ms，UART 不阻塞帧率。
- LED：`led[0]` 心跳（`hb[24]`）、`led[1]` 帧翻转、`led[2]` `tx_busy`、`led[3]` `frame_end`。
- 其他构建：A3 top 用 A5 5B（24 B），下游用 A5 5D（138 B）；本文 2 路 unified 只用 A5 5C。

### 3.8 构建

| 项目 | 值 |
|---|---|
| 工具/器件 | Vivado 2025.2；xc7a200tfbg484-2 |
| 时钟约束 | `create_clock -period 20.000 -name sys_clk`（50 MHz） |
| XDC | `fpga/board_chain/chain_board.xdc`（sys_clk=R4、rst=U7、key0=T4、led V9/Y8/Y7/W7、uart D17） |
| 构建脚本 | `fpga/unified/build_board_cal.tcl`（CAL）；`build_board.tcl`（C05 demo） |
| 流程 | `synth_1` → `impl_1 -to_step write_bitstream` → `report_utilization/report_timing_summary` |
| CAL 资源 | LUT **18,197**（logic 16,045 + LUTRAM 2,152）、FF **2,778**、BRAM **128/365**、DSP **14** |
| CAL 时序 | WNS **+1.185 ns**、WHS **+0.060 ns**，TNS/THS=0 |
| CAL DRC | **0 errors** |
| CAL bit | 9,730,786 bytes；SHA256 `bf3731bbb9c1b42c16ee09a673d0009f7a1b435be18a6781820e131f87856fdd` |

**重要边界**：CAL bitstream 已按双路 TAP1 重建；C05 demo bitstream 的重建在写报告时被停止，**没有**新的双路 demo bit。旧 `5c27ad03…` 早于双路 TAP1，不能作为当前实现的证据。CAL 与 C05 的 seam 也不同：CAL 用参考链的线性羽化，C05 demo 用中点硬缝。

### 3.9 仿真

- 入口：`py/stage1_regress.py`；用 `xvlog`/`xelab`/`xsim`，编译 `py/rtl/*.v` + `fpga/unified/unified_top.v` + 指定 TB，按 pass marker 判定。
- 27 个 case：C02/C03/C05/C04/C06、C-CAL（`cal`/`cal_unified`）、`cal_dual_stats`、`unified_smoke`、`quad_smoke`、AWB 三模式/edge、AE hist/simple/M1/v2、AF mode0/1/pre/frame/color。
- TB 与判据：

| TB | 判据 |
|---|---|
| `tb_cal_unified` | `CAL_U DONE checked=244290 errors=0` |
| `tb_cal_dual_stats` | `DUAL_STATS ae_sum=… ae_count=…`；Python checker 再核均值 |
| `tb_unified` | `FRAME 3 pixels=734400` |
| `tb_c02/c03/c05/c04/c06` | 各自 `DONE checked=… errors=0` |
| `tb_awb_rtl`/`tb_awb_edge` | `AWB_PASS` / `AWB_EDGE_PASS` |
| `tb_ae`/`tb_ae_m1`/`tb_ae_v2` | `AE_PASS` / `AE_M1_PASS` / `AEV_PASS` |
| `tb_af*` | `AF_PASS` / `AF_PRE_PASS` / `AF_FRAME_PASS` / `AF_COLOR_PASS` |
| `tb_quad` | `QPASS 2 frames 960x448` |

- 纯 Python：`pytest -q` **134 passed**；`tools/check_dual_stats.py` 读 `sim/regress/cal_dual_stats/xsim.log` 做数值核对。
- 未做：板上烧录、UART 抓包、真实相机输入；因此所有结论只能写“仿真/综合/实现通过”。

---

## 4. 对齐矩阵

| 块 | 状态 | 证据 | 边界 |
|---|---|---|---|
| 前端 BPC/NUC/渐晕/光度（2 路） | **逐位** | `cal_unified` 244,290 项 0 错 | C-CAL 合成标定算例 |
| AWB/AE 统计（TAP1） | **双路、数值对齐** | `cal_dual_stats` + checker ≤0.08% | 均值级，不是逐位 golden |
| AWB/AE 决策 | 模块级 L1 | `tb_awb*`、`tb_ae*`；stage1 27/27 | 增益更新后的多帧没有逐位参考 |
| AF | **lane L 单路** | `af_luma2x2`/`af_fv` 只接 L；ROI 126×126@(64,0) | 项目不做马达/相位 AF；逐路 AF 未量化 |
| 水平 stitch | **逐位** | `cal_unified` 同一 244,290 项 | CAL 软羽化 / C05 硬缝两套配置 |
| mesh→bicubic 配准 | 独立 hires 链 | stage3 18/18；`mesh_identity_r2` 524,288 | 不在 `unified_top` 内 |
| 3/4 下游 | **拼后单流** | 84 序列 gate PASS；一个 `downstream_top` | 不是每路 512×256 各一条 |
| 板级 | **无** | 只有 xsim/综合/实现 | 未烧录、未抓 UART、未接真实相机 |

### 回答“2 路是不是全部对齐了”

- 如果指 **前端 + 双路 AWB/AE + 水平 stitch**：是，仿真/数值层面已对齐。
- 如果指 **每一帧都逐位**：不完全是。`cal_unified` 只比第 0 帧（增益 4096）；双路统计是均值级核对；增益更新后的多帧没有逐位 golden。
- 如果指 **AF 双路、3/4 逐路、mesh warp 并入 2 路 top**：都没有；分别是设计口径/独立链/单流算法。

---

## 5. 附录

### 5.1 关键常量

| 常量 | 值 | 位置 |
|---|---|---|
| `W/H/OVERLAP` | 512/256/64 | `unified_top.v` |
| `WOUT` | 960 | `stitch_rowbuf_pp` |
| AE target | `0x7333`（0.45 FS） | `ae_ctrl_m1.v` |
| AE clamp | `0x0400..0x8000`（0.25–8.0） | `ae_ctrl.v` |
| AE band/step | 1/64；±1/4 或 ±1/16 | `ae_ctrl.v` |
| AWB clamp | `0x0400..0x4000`（0.25–4.0） | `awb_ctrl.v` |
| AWB IIR/slew/deadband | 1/8；±1/8；1/128 | `awb_ctrl.v` |
| AWB valid mask | 131 < x < 64225 | `awb_stats.v` |
| NUC Q | Q16（1/gain ×65536） | `column_nuc.v` |
| Vignette grid | 64×64，Q1.16 | `vignette_correct.v` |
| Photometric | Q4.12；`o=−round(o·g)` | `photometric_correct.v` |
| AF ROI | 126×126@(64,0) 预滤波域；等效输入 252×252@(128,0) | `unified_top.v` |
| UART | A5 5C，14 B，115200 8N1，DIV=434 | `board_unified_top.v`/`uart_tx.v` |
| Downstream IIR | α=13/256 | `downstream_ref.bg_iir_rtl` |
| Downstream matched | Q6 5×5；中心 56、轴 5、对角 −3、其余 −4；sum 0 | `downstream_ref.matched5_rtl` |
| Downstream CCL/ROI | 8 连通；top-8；16×16 | `downstream_ref.ccl_rtl` |
| Downstream THRESH | 450（部署） | `downstream_parity.py` |

### 5.2 文件地图

| 文件 | 作用 |
|---|---|
| `fpga/unified/unified_top.v` | 2 路 RTL 顶层 |
| `fpga/unified/board_unified_top.v` | 板级顶层（UART/LED） |
| `fpga/unified/board_unified_cal_top.v` | CAL 表 + 右路光度 4452/−130 |
| `fpga/unified/build_board_cal.tcl` | CAL 构建 |
| `fpga/unified/build_board.tcl` | C05 demo 构建 |
| `fpga/board_chain/chain_board.xdc` | 50 MHz/引脚约束 |
| `py/rtl/*.v` | 各功能模块 |
| `py/golden/correct.py`、`fixed.py`、`rtl_ref.py` | 黄金/逐位模型 |
| `py/golden/stage1_chain_export.py` | CAL 参考链导出 |
| `py/golden/board_export.py` | C05 demo 表导出 |
| `py/a3bench/*` | 研究 3A 算法/场景/指标 |
| `py/golden/awb_ref.py`/`ae_ref.py`/`af_ref.py` | 3A 定点镜像 |
| `py/downstreambench/*`、`py/golden/downstream_ref.py` | 3/4 级 |
| `py/tools/check_dual_stats.py` | 双路统计数值核对 |
| `py/tb/tb_cal_dual_stats.v` | 双路统计定向 TB |

### 5.3 复现命令

```powershell
cd G:\python-G\phd\photo\py
uv run python stage1_regress.py --no-export cal_unified cal_dual_stats unified_smoke
uv run python -m tools.check_dual_stats
uv run pytest -q

cd G:\python-G\phd\photo\fpga\unified
& "G:\app\vivado2025.2\2025.2\Vivado\bin\vivado.bat" -mode batch -source build_board_cal.tcl -log build_board_cal.log -journal build_board_cal.jou
```

### 5.4 术语

- **BPC**：bad-pixel correction，3×3 中值替换坏点。
- **NUC**：non-uniformity correction，逐列 bias/gain。
- **TAP1**：BPC+NUC 后、AWB/渐晕/光度/拼接前的统计取点。
- **FV**：focus value，Tenengrad 清晰度指标。
- **CCL**：connected-component labeling，8 连通。
- **Q4.12/Q16/Q6**：定点小数位宽（Q4.12 = 4 整数位 + 12 小数位）。
- **A5 5C**：本项目 UART 遥测包类型。

### 5.5 变更记录（2026-12-07）

- TAP1 由 lane L 单路改为 **L/R 每 2 px 交错 + 逐路光度预校正**；主路吞吐不变。
- 修 `stats_fifo` 7 位指针按 `DEPTH=64` 回绕；否则仿真读到未初始化 X。
- 新增 `tb_cal_dual_stats` + `tools/check_dual_stats.py`；CAL 统计均值与理想双路最大差 0.08%。
- CAL bitstream 重建：LUT 18,197 / FF 2,778 / BRAM 128 / DSP 14 / WNS +1.185 / WHS +0.060 / SHA `bf3731bb…`。
- C05 demo bitstream 未重建（构建被停止）；旧 `5c27ad03…` 早于双路 TAP1，不作当前证据。
- `quad_top` 仍取上对左路 t0；4 路双路统计是另一个任务。
