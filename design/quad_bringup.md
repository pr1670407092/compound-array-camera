# 4 路 960×448 上板准备与验收（2026-12-05）

状态：**bitstream / 预检 PASS；板未借到，未烧录、未抓 UART**。本页只做上板准备，不新增 RTL、不追 100 MHz（本周停止线）。

## 0. 交付物

- Bitstream：`fpga/quad/proj_board/quad_board.runs/impl_1/board_quad_top.bit`
  - 9,730,779 bytes；SHA256 `ad7e44f77e767991a480e738889f7f1b502ec910988729b4736ee0af13196e51`
  - LUT 8,684 / FF 3,196 / BRAM 288 / DSP 27；50 MHz WNS +2.430 ns、WHS +0.065 ns（AF 2×2 预滤波重建后；旧硬缝版 `51222563…` 作废）
- 烧录：`fpga/quad/program.tcl`（已改为优先选 `xc7a200t*`，无器件会报错）
- 预检/验收：`py/tools/quad_bringup.py`
- 记录：`design/quad_results.md`（RTL/ModelSim/资源）、`design/quad_chain.svg`

## 1. 一次性准备

- 达芬奇 Pro 按官方要求供电；JTAG 下载器接好；USB-UART（CH340）接好，确认 COM 口。
- Vivado 2025.2（`G:\app\vivado2025.2\2025.2`）。
- **不需要真实相机**：bitstream 内是 C05 静态 ROM 回放（4 路 512×256，U16）。
- 不需要 HDMI/DDR3；本链路只输出 UART 遥测，不输出视频。

## 2. 预检（板未到也可跑）

```powershell
cd G:/python-G/phd/photo
uv run --project py python py/tools/quad_bringup.py --preflight
```

期望：

```text
OK: SHA256 matches the implemented bitstream
OK: program.tcl present
mem files: 13
OK: pyserial available
self-test 1: frame=1 ... chk=0xF7C9DEA1 PASS
self-test 2: frame=2 ... chk=0xF7C9DEA1 PASS
PREFLIGHT PASS
```

## 3. 烧录

```powershell
vivado -mode batch -source G:/python-G/phd/photo/fpga/quad/program.tcl
```

期望日志出现 `PROGRAM_DEV ...` 和 `PROGRAM_DONE`；Vivado 以 0 退出。

## 4. LED

| LED | 含义 | 正常现象 |
|---|---|---|
| led[0] | 心跳（25 位计数器） | 约 0.75 s 翻转一次 |
| led[1] | 帧翻转 | 每帧翻转（约 64 fps，肉眼像常亮/微闪） |
| led[2] | UART busy | 发 14 字节包时闪 |
| led[3] | frame_end | 每帧一个脉冲，肉眼像微亮 |

## 5. UART 验收

- 115200 8N1，CH340；每帧 14 字节：`A5 5C + frame16 + gR16 + gB16 + ae16 + chk32`。
- **先按复位/重新上电，再启动抓包**，保证从 frame=1 开始。
- 抓包并验收：

```powershell
uv run --project py python py/tools/quad_bringup.py --port COM3 --frames 2
```

（把 `COM3` 换成实际 CH340 端口。也可以先保存原始字节到文件，再 `--file capture.bin` 离线验。）

期望：

```text
1: frame=    1 gR=1.000 gB=1.000 ae=1.000 chk=0xF7C9DEA1  PASS
2: frame=    2 gR=1.000 gB=1.000 ae=1.000 chk=0xF7C9DEA1  PASS
UART PASS
```

验收点：

- 每帧 430,080 像素（960×448）在 RTL/ModelSim 已验；板上看 UART 帧号连续。
- 首帧 `chk=f7c9dea1` 与硬缝数据路一致；第二帧 `f7c9dea1`。
- S1-C 后 quad 默认 AE M1 在该静态场景两帧均 4096（旧 R1-PI 的 1.249 不再出现）。
- gR/gB 保持 1.000（C05 灰度源）。

## 6. 故障排查

| 现象 | 先查 | 说明 |
|---|---|---|
| led[0] 不闪 | 供电、JTAG、bitstream、50 MHz 时钟 | 心跳是纯计数器，不依赖数据路 |
| led[1] 不翻转 | `frame_end`、帧循环、ROM 读 | 一帧约 15.7 ms（64 fps），肉眼可能像常亮；用 UART 帧号确认 |
| 无 UART | TX 引脚、CH340、COM 口、波特率、共地 | `uart_txd` 是 FPGA 直出；先确认 115200 8N1 |
| UART 乱码 | 波特率、时钟频率、共地 | 50 MHz 固定；不要接错 CH340 的 TTL 电平 |
| frame 从 0/重复 | 复位时机、`frame_end`、抓包起点 | 先复位再抓；frame 是 16 位，会回绕 |
| `chk` 不匹配 | 数据路、水平/垂直 stitch、ROM | 与 ModelSim 的 `f7c9dea1` 对照；先查 511/959 列与 224 行硬缝 |
| gR/gB 不是 1.000 | 3A 统计/控制、TAP1 | C05 灰度源应保持 4096 |
| 第二帧 AE 不是 1.000 | AE 增益锁存、pending | S1-C 后 M1 在 C05 场景两帧均 4096；旧 R1-PI 的 5114 不再出现 |
| 只有一帧 | 帧循环、`vert_fe`、`TOP_START` | ModelSim 已验 2 帧；板上先看 frame 号是否递增 |

## 7. 边界

- 这是 **4 路静态 ROM 回放 demo**，不是真实传感器；没有镜头、曝光、CFA 前端。
- 没有 DDR3 全帧、没有 HDMI 输出、没有 16 路全尺寸；这些不在本周停止线内。
- 50 MHz、约 64 fps 是 demo 帧率；不是 1 GP/25 fps 目标。
- 板上无法直接看“无 X”；用 UART 帧号/校验和与 ModelSim 对照判断数据路。

## 8. 可选 ILA（UART 仍不通时）

如果 UART 完全无包，可在 `frame_end`、`out_valid`、`chk` 上 `mark_debug`，用 Vivado ILA 看帧循环和校验和；这会重新综合/实现，属于调试，不是新增功能。先做预检和 LED，再决定是否加 ILA。

## 9. 上板顺序（一页）

1. 预检 `--preflight` → PASS。
2. 供电/JTAG/CH340；烧录 `program.tcl` → `PROGRAM_DONE`。
3. 看 LED0 心跳、LED1 帧翻转。
4. 复位后抓 UART：`--port COM3 --frames 2` → 两包 PASS。
5. 保存日志/截图；把结果补进 `design/quad_results.md` 的“上板记录”。
