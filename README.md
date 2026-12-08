# 复合阵列相机 · FPGA 预处理 + 3A

2 路 512×256 Bayer → 960×255 的 FPGA 实时预处理链：BPC / 列 NUC / TAP1 双路 3A / AWB / 渐晕 / 光度 / 水平拼接。仓库同时包含 Python 研究/黄金模型、xsim 回归、设计记录与 HTML 文档。

## 当前状态（2026-12）

- 2 路 `unified_top` 已实现；TAP1 统计为 **L/R 每 2 px 交错 + 逐路光度预校正**，主路吞吐不变。
- stage1 回归 **27/27**；pytest **134 passed**。
- CAL bitstream：LUT 18,197 / FF 2,778 / BRAM 128 / DSP 14 / WNS +1.185 ns / SHA256 `bf3731bb…`。
- AF 仍为 lane L 单路；3/4 级为拼后单流；没有板上验证。

## 目录

| 路径 | 内容 |
|---|---|
| `py/` | Python 研究/黄金模型与 RTL：`a3bench`、`golden`、`downstreambench`、`trackbench`、`rtl`、`tb`、`tests`、`tools` |
| `fpga/` | 板级 top、约束、Vivado 构建脚本（不含工程/bitstream） |
| `design/` | 设计记录与结果 |
| `docs/` | HTML 文档；入口 `docs/index.html`，2 路可视化报告 `docs/08_two_lane_chain.html` |

## 未包含的数据/产物

以下内容不在仓库中（体积/许可原因）：

- `datasets/`：raw 数据集（约 22 GB）
- `py/data/`、`py/py/`：生成的 `.mem`/`.npy`/JSON（约 4 GB）
- `py/RealMFF/`、`py/sim/`、`py/.venv/`
- `fpga/*/proj*`：Vivado 工程；`*.bit` / `*.dcp` / `*.rpt` / `*.log`
- 正点原子 PDF、芯片数据手册、开发板原理图/资料
- 备份 tar、临时目录、`.claude`

需要复现实验时，按 `py/` 的 `*_export.py` 重新生成 `py/data`，并把 raw 数据集放回 `datasets/raw`（见 `py/a3bench/datasets.py`）。部分测试与 xsim 参考依赖这些数据。

## 快速开始

```powershell
cd py
uv sync
uv run pytest -q

# 需要 Vivado xsim；会重新编译 RTL 与 TB
uv run python stage1_regress.py --no-export

# 双路 TAP1 统计核对（需要先跑出 cal_dual_stats 日志）
uv run python -m tools.check_dual_stats
```

## 文档

- 总览：`docs/index.html`
- 2 路链路可视化报告：`docs/08_two_lane_chain.html`
- 3A 结果：`docs/03_3a_results.html`
- 达芬奇 Pro 链路：`docs/04_board_chain.html`
- 下游 P1：`docs/07_downstream_p1.html`

## 边界

- 只做 xsim / 综合 / 实现；未烧录、未抓 UART、未接真实相机。
- 2 路链的前端 + 双路 AWB/AE + 水平 stitch 在仿真/数值层面对齐；AF 单路、3/4 单流、mesh warp 是独立链。
- 所有数字都有数据域与边界，详见 `design/` 与 `docs/`。
