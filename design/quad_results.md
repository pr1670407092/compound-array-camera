# 4 路 2×2 实验记录（960×448）

日期：2026-12-04

## 目标与配置

- 4 路 Bayer 输入，每路 512×256 U16，水平 overlap 64，垂直 overlap 62。
- 输出 960×448：`960 = 2×512 − 64`，`448 = 2×255 − 62`。
- 两对 lane 分时复用 3A：上对先跑完，AWB/AE 统计出下一帧增益；下对仍用当前帧同一组增益；新增益在下一帧 `TOP_START` 生效，保证同一帧上下两半亮度一致。
- 简化：AWB/AE/AF 统计仍只取上对左路（TAP1），四路共用一组增益；不是四路统计平均。S1-F 量化见 `design/s1f_single_lane_results.md`；共享 `stats_fifo` 的指针按 `DEPTH` 回绕修复（2026-12-07）也影响 quad，需重建 quad bitstream，但 quad 的统计口径未变（仍 t0）。
- TAP1 仍在上对左路的 BPC + 列 NUC 之后；AF 直连该路 NUC。

## RTL 结构

```text
t0/t1 → 上限水平 stitch（960 宽）
b0/b1 → 下限水平 stitch（960 宽）
两路 960 流行 → vertical_stitch_pp
  top_y < 193          → 直接输出
  top_y 193..254       → 写入 topbuf（62×960×16）
  bot_y 0..30          → 取 topbuf（硬缝：193..223 行用 top）
  bot_y 31..61         → 取 bot 行（硬缝：224..254 行用 bottom）
  bot_y 62..254        → 直接输出
输出 0..447 行
```

## 关键修正

1. **bayer_source 握手重写**：旧实现中 ready 作用在“下一个像素”，而端口呈现的是上一拍像素，一旦被反压就会丢像素/丢 eol。改为“ROM 读 → 输出缓存 → ready 消费”的注册输出结构，像素在缓存中保持到被接收。
2. **源节奏**：新结构每 3 个时钟最多输出 1 像素。512 宽的一行约 1533 clk，慢于 960 宽串行拼接的 960 clk/行，因此单行缓存不会溢出。
3. **水平 stitch 反压**：上对 `ready` 接 stats FIFO 的 `fifo_ready`；下对不再需要额外降速。
4. **垂直融合流水**：所有下路像素统一延迟一拍，topbuf 预取一拍对齐；不再有 overlap 最后一像素与 direct 第一像素的写冲突。
5. **水平 stitch 银行切换**：新行第一个像素原先进旧 bank，导致奇数行第 0 列读到未初始化值；改为 `wr_bank_eff` 后第一个像素写入新 bank。BPC 3×3 丢最后一列，stitch 在读到索引 511 时回退到 510，消除 511/959 列的 X（不能写两次，否则 RAM 推断失败）。
6. **3A 增益按帧锁存**：上对统计出的 AWB/AE 增益写入 pending，下一帧 `TOP_START` 才生效；同一帧的上/下两半使用同一组增益，避免垂直拼接出现亮度台阶。
7. **S2-D 硬缝（2026-12-07）**：水平 `feather_w.mem` 改为中点阶梯（c<32 取左、c≥32 取右，重叠 448..479/480..959），软羽化另存 `feather_w_soft.mem`；垂直 `wq_now = (bot_y < VOVER/2) ? 65536 : 0`，输出行 193..223 取 top、224..254 取 bottom，混合器对两端精确返回单边像素。新增 `tb_vstitch_hard`（512 项 0 错）与 `tests/test_hard_seam.py`；stage3 7/7、stage1 25/25。重建后 quad LUT 8,684/FF 3,196/BRAM 288/DSP 27、WNS +2.430/WHS +0.065、DRC 0 错、SHA `ad7e44f7…`（2026-12-07 AF 2×2 预滤波重建）。

## 帧率

- 每路 511 像素/行 × 3 clk/像素 ≈ 1533 clk/行；255 行 ≈ 391k clk。
- 上、下两对分时，一帧约 782k clk；50 MHz 下约 15.7 ms/帧，即约 64 fps（静态 ROM 回放）。
- 这是 4 路分时 demo 的帧率；16 路 16384²@25 fps 的目标靠并行 lane 与更宽的总线，不在本 demo 范围内。

## 4 路 total-map frame-replay（S2-G-lite，2026-12-07）

在保留原 BPC/NUC/光度 quad 链的同时，新增一条**只做 warp 的 4 路 parity 演示**：把已验证的 2 路 `hires_totalmap_top` 实例化两次（上/下排各 2 条 `mesh_bicubic_lane` + 水平硬缝），再用 `vertical_stitch_pp` 合成 960×448。

```text
u_top (960x256) ─┐
                 ├─ 丢弃各自 row 255 → vertical_stitch_pp (HTOP=255, VOVER=62) → 960x448
u_bot (960x256) ─┘
```

- **行 gating**：total-map lane 输出 256 行，而 960×448 画布只使用上排 0..223、下排 31..254；两排的 row 255 在进入垂直 stitch 前丢弃，避免 topbuf 越界。
- **启动协议**：`start` 单周期脉冲；`run` 在帧内保持，`frame_end` 后清 0。即使 `start` 持续为高，也只会在 `!run` 时启动下一帧。下排在上排最终输出第一次出现 `(out_y==195, out_x==0)` 时启动——此时上排 VSTART=193 行已写入 topbuf（约 2 个 row time 余量）。下排启动过晚不会错，只是帧率略降。
- **参考模型**：`golden/hires_ref.quad_totalmap_rtl` 先把每条 lane 切到 255 行，再做两次 `stitch_rowbuf_pp_rtl`，最后 `concat(top[:224], bot[31:])`。不要用 `vertical_stitch_hard_rtl`（它假设 bot 已是 448 行画布）。
- **向量**：新增 `laneBL/laneBR.mem`、`mb_bl/br_sx/sy.mem`、`ref_quad_totalmap.mem`（430,080 项）。下排源图和节点表独立，能抓住接错 ROM/节点表的问题。
- **验证**：`tb_quad_totalmap_rtl` 连跑 2 帧，逐帧检查顺序/数据/无 X/frame_end/无多余输出，`QUAD_TM DONE checked=860160 errors=0 frames=2`；仿真测得每帧 **9,006,462 clk**，50 MHz 下 **180.13 ms/帧 ≈ 5.55 fps**（这是 frame-replay 的实测节拍，不是 25 fps 目标）。stage3 回归 **18/18**（4,310,528 项 0 错），pytest **102 passed**，stage1 25/25、stage2 5/5。
- **资源/时序（50 MHz OOC，`fpga/hires_synth/quad_totalmap_util.rpt`/`quad_totalmap_timing.rpt`）**：LUT **16,053**（14,645 logic + 1,408 LUTRAM）/FF **5,804**/BRAM **304 tiles**（288 RAMB36 + 32 RAMB18，83.29%）/DSP **72**；WNS **+0.596 ns** / WHS **+0.086 ns**，29,485 端点 0 失败，最差路径 `u_bot/u_r/wy0_r_reg→acc_reg[62]`（19.404 ns）。DRC 0 error（只有 OOC 的 CFGBVS、流水规则与 RAMB 异步控制 warning）。这是 OOC 实现，不生成 board bitstream。
- **边界**：这是降速 parity demo —— 无 streaming 反压、无在线相位/ECC 估计、无 3A、无板级验证；不声明烧录/真实相机结果。

## 验证

ModelSim（`py/tb/tb_quad.v`，C05 数据）：

```text
QFRAME 1 pixels=430080 rows=448 yerr=0 xerr=0 lenerr=0 gR=4096 gB=4096 ae=4096 fv=30
QFRAME 2 pixels=860160 rows=448 yerr=0 xerr=0 lenerr=0 gR=4096 gB=4096 ae=4096 fv=30
QPASS 2 frames 960x448
```

- 顶层已加帧循环：`vert_fe` 后回到 `TOP_START` 连续出帧；S1-C 后默认 M1 在 C05 场景两帧均保持 4096，AF FV 30（部署预滤波域 126×126@(64,0) ROI，等效输入 252×252@(128,0)；raw 254×254 路径为 45）。
- 历史：S1-C 前的 R1-PI 版本首帧 4096、帧末算出 5114，第 2 帧整帧 5114，AF FV 4→7；该行为已被 M1 取代。

- 每行严格 960 像素，x 连续 0..959。
- 行号严格 0..447 连续，无重复、无缺失。
- 上对水平 stitch：255 行；下对水平 stitch：255 行。
- AE：S1-C 后 quad 默认 M1，在 C05 灰度场景两帧均 4096；AWB 灰度源保持 4096；AF FV=30（部署预滤波域 126×126@(64,0) ROI）。
- AF FV 用 Python 独立复算（laneL × AE 增益做 Tenengrad ROI）：S1-C 前 4096/5114/6385 → FV=4/7/10（128×128 ROI）；S1-D 后 raw 254×254 ROI 在 4096 增益下 FV=45；S1-AF-02 加 2×2 luma 预滤波后部署 ROI 126×126@(64,0)（等效输入 252×252@(128,0)）、FV=30。
- 输出转储 `py/sim/quad/quad_out.mem`：无 X；S2-D 硬缝后可见接缝在 **223→224**（193..223 取 top、224..254 取 bottom），相邻行平均差 84.5，邻域 218..228 为 84.1–86.7，无接缝尖峰；上/融合带/下半区均值 19672.6 / 19704.6 / 19615.8，无亮度台阶。旧羽化版的 192→193 与 254→255 过渡差 87.8 / 77.0 已不再有混合带。
- 下对输入用镜像构造的竖直全景（从第 193 行开始，再镜像折返），使垂直 overlap 内容与上对一致；这是测试数据构造，不是几何配准算法。

## 回归

- 2 路上层 `unified_top`：3 帧 × 244,800 像素，AE 4096/4096/4096（M1），AWB 4096；FV 30（预滤波后）。
- `a3_top` UART 报文仿真：正常收到 3 包并 `A3_DONE`。
- Python：28 个测试全部通过。

## 板级 UART 仿真

`py/tb/tb_quad_board.v` 直接例化 `board_quad_top`，按 115200 8N1 解包：

```text
QPKT f=1 g_r=1000 g_b=1000 ae=1000 chk=f7c9dea1
QPKT f=2 g_r=1000 g_b=1000 ae=1000 chk=f7c9dea1
QBOARD_DONE bad=0
```

- 首帧校验和与硬缝数据路一致：`f7c9dea1`（S2-D 前为 `f7c78ec1`）。
- 2026-12-07 S1-C/S1-D/S2-D 后用 xsim 复跑 `tb_quad_board`：f=1/f=2 `chk=f7c9dea1`、`bad=0`（AE M1 在 C05 场景保持 4096）。
- 第 2 帧 AE 仍为 0x1000=4096：S1-C 后 quad 默认 M1 控制器在该静态场景已达目标，不再出现旧 R1-PI 的 5114。
- 包格式与 2 路统一 top 相同：`A5 5C + frame + gR + gB + ae + chk32`，每帧 14 字节。

## 文件

- RTL：`py/rtl/quad_top.v`、`quad_lane.v`、`vertical_stitch_pp.v`、`stitch_rowbuf_pp.v`、`bayer_source.v`
- 板级：`fpga/quad/board_quad_top.v`、`build_board.tcl`、`program.tcl`
- 仿真：`py/tb/tb_quad.v`、`py/tb/tb_quad_board.v`
- 数据：`py/golden/board_export.py` 生成 C05 的 `laneLb.mem/laneRb.mem`（镜像竖直全景）
- 链路图：`design/quad_chain.svg`
- 图中速率框（demo，50 MHz）：输入 266.7 Mbit/s/lane、输出约 440 Mbit/s、UART 115.2 kbit/s；这是静态 ROM demo，不是 64 MP CXP 目标。

## 上板准备（2026-12-05）

- 预检工具 `py/tools/quad_bringup.py --preflight` 已 PASS：bitstream 9,730,779 字节、SHA256 `ad7e44f77e767991a480e738889f7f1b502ec910988729b4736ee0af13196e51` 与实现记录一致；14 个 C05 `.mem`、pyserial、A5 5C 解析/校验和自测均通过。
- 详细步骤、期望 UART 包、LED/故障排查/验收标准见 `design/quad_bringup.md`。
- 仍无板：未烧录、未抓 UART；上板后把结果补到本文件。

## 上板步骤（板到手后）

```powershell
cd G:/python-G/phd/photo
uv run --project py python py/tools/quad_bringup.py --preflight
vivado -mode batch -source G:/python-G/phd/photo/fpga/quad/program.tcl
uv run --project py python py/tools/quad_bringup.py --port COM3 --frames 2
```

- 预检 PASS 后再烧录；烧录日志应有 `PROGRAM_DONE`。
- UART 115200 8N1，CH340；每帧 14 字节 `A5 5C ...`；首帧 `chk=f7c9dea1`，第二帧 `chk=f7c9dea1`（S2-D 硬缝 + S1-C AE M1）。
- LED：led[0] 心跳、led[1] 帧翻转、led[2] UART busy、led[3] frame_end。
- 当前无板，未烧录、未抓包；上述步骤尚未执行。

## 综合/实现

- 综合：0 error / 0 critical warning；RAMB36 288、RAMB18 1、DSP48E1 32。
- 实现后资源（S2-D 硬缝）：LUT 8,684（6.45%；logic 4,747 + LUTRAM 3,937）、FF 3,196（1.19%）、Block RAM 288/365（78.90%）、DSP 27（3.65%）。硬缝把垂直 `(VOVER-bot_y)*65536/VOVER` 的运行期除法换成比较选择，较旧羽化版（9,827 LUT/32 DSP）LUT −1,143、DSP −5；AF 2×2 预滤波重建后 WNS +2.430 ns（硬缝版 +2.962）。
- 50 MHz 时序（AF 2×2 预滤波重建）：WNS **+2.430 ns**（TNS 0）、WHS **+0.065 ns**（THS 0）、WPWS +8.870 ns，全部满足；硬缝版旧值 +2.962/+0.060 已被 AF 预滤波版取代。
- Bitstream：`fpga/quad/proj_board/quad_board.runs/impl_1/board_quad_top.bit`（9,730,779 字节，SHA256 `ad7e44f77e767991a480e738889f7f1b502ec910988729b4736ee0af13196e51`）。AF 2×2 预滤波版 50 MHz WNS +2.430 / WHS +0.065 ns、DRC 0 错；旧硬缝版 `51222563…` 与羽化版 `a07d3cd8…` 作废。
- 关键点：水平 stitch 的行缓存必须保持单写口，否则 Vivado 不推断 RAM（曾变成 65k FF）；改为读索引回退后恢复 LUTRAM。
- BRAM 主要被 4 个 512×256×16 静态帧 ROM 占用（4×64=256）；真实相机由传感器实时送流，不需要这些 ROM，16 路扩展时 BRAM 压力会小很多。
