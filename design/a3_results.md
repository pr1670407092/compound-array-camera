# 3A 量化对比与 RTL 结果（2026-12-04）

所有数字由 `py/a3bench` 一条命令重建；L0=离线数据集/合成，L1=BRAM 回放/数字增益，L2=真实传感器/镜头（本轮无 L2）。
**公开集本轮已入库**：Gehler-Shi 全量 **568**（86 Canon 1D + 482 Canon 5D，5D 黑电平 129）、Cube+ **200**（PNG_1_200，黑电平 2048，SpyderCube mask）、NUS-8 **64**（8 相机×8，GCC 预处理，AWB only）、Real-MFF **30/710 sets**、HCI 4D **3/3 场景（stripes/backgammon/dots）**。SICE/Kalantari/HDR+/FiveK 本轮 deferred 或 N/A，原因见 §6；不拿文献数字冒充本机结果。数据集本体在 `datasets/raw/`，manifest/SHA256 在各目录；不提交仓库、不再分发。

| 数据集 | 本机数量 | 关键口径 | manifest |
|---|---|---|---|
| Gehler-Shi | 568/568 | 1D 黑 0、5D 黑 129；文件名排序=GT 行序 | `datasets/raw/gehler_shi/manifest.json` |
| Cube+ | 200/1707 | 黑 2048、逐图标定饱和、SpyderCube mask | `datasets/raw/cube_plus/manifest.json` |
| NUS-8 | 64/1736 | 8 相机×8；GCC 预处理，AWB only | `datasets/raw/nus8/manifest.json` |
| Real-MFF | 30/710 sets | imageA/imageB/Fusion，8-bit，全焦参考 | `datasets/raw/real_mff/manifest.json` |
| HCI 4D | 3/3 scenes（stripes/backgammon/dots） | 每场景 81 视角，gt_disp，合成 sRGB | `datasets/raw/hci4d/manifest.json` |

## 1. AWB

### 1.1 合成线性 RGB / Bayer（L0）

按场景分三组：`colour`=Macbeth+12 色相+随机场；`mono_card`=大面积单色+白卡；`mono_no_ref`=纯单色无参考。角度误差单位度，median/mean。

| 方法 | colour median/mean | mono_card median/mean | mono_no_ref median/mean |
|---|---|---|---|
| GW | 6.98 / 7.14 | 26.81 / 32.89 | 48.72 / 45.85 |
| SoG p=2 | 5.91 / 6.88 | 6.95 / 16.98 | 48.71 / 45.85 |
| SoG p=6 | 5.13 / 6.39 | 0.04 / 11.48 | 48.68 / 45.82 |
| WP-P99 | 4.72 / 6.06 | 0.00 / 11.46 | 48.25 / 45.43 |
| Hybrid（GW+SoG6+高光 WP） | 5.68 / 6.51 | 10.86 / 20.09 | 48.70 / 45.80 |
| GW+CCT 投影 | 5.67 / 5.40 | 5.29 / 8.69 | 22.51 / 22.58 |
| SoG6+CCT 投影 | **3.92 / 4.62** | **0.00 / 5.09** | 22.51 / 22.57 |

Bayer 域（RTL 可落地，2026-12-07 按 RTL per-pixel mask 重跑）：colour 组 GW 6.83/7.35、SoG6 6.57/8.11、WP-P99 8.78/9.27、WP-P99-rtl 8.78/9.27、WP-max 8.85/9.59；mono_card 组 SoG6 0.04/8.51、GW 26.81/31.24、WP-P99 0.00/8.59、WP-P99-rtl 0.12/8.67。注意 Bayer 用单通道 per-pixel 有效门（`x>0.002 & x<0.98`），不再套 RGB 的“全三通道有效”mask；colour 组 WP99 因此比旧表差，这是与 RTL 口径一致后的真实结果。结论：纯单色无参考是物理不可解，所有方法 ~49°；有白参考时 SoG p=6 明显优于 GW；CCT 投影能把纯单色从 49° 压到 22°，但不能解决。

### 1.2 Gehler-Shi-568（L0，线性相机 RGB，非 Bayer；86 1D + 482 5D）

| 方法 | median | mean | tri-mean | P95 |
|---|---|---|---|---|
| WP-P99 | **2.55** | **3.66** | 3.92 | 11.27 |
| SoG p=4 | 2.78 | 4.67 | 5.05 | 14.70 |
| SoG p=2 | 2.89 | 4.01 | 4.22 | 11.20 |
| SoG p=6 | 3.09 | 5.75 | 6.07 | 16.97 |
| Hybrid | 3.47 | 4.13 | 4.29 | **10.04** |
| GW | 3.53 | 4.53 | 4.79 | 11.60 |
| SoG p=8 | 3.68 | 6.44 | 6.78 | 18.44 |
| GE1-p6 | 3.86 | 7.01 | 7.40 | 20.26 |
| GE1-p1 | 5.39 | 5.93 | 6.05 | 11.29 |
| GE2-p1 | 5.56 | 6.23 | 6.34 | 12.11 |
| WP-max | 5.93 | 8.83 | 8.88 | 22.48 |
| SoG6+CCT | 16.98 | 17.16 | 17.13 | 21.36 |
| GW+CCT | 17.18 | 17.01 | 16.87 | 20.25 |

按相机：WP99 在 Canon-1D 2.43°/3.90°、Canon-5D 2.56°/3.62°；SoG6 在 1D 4.88°/6.11°、5D 2.91°/5.68°。CCT 投影在两台相机上都失效（~17°），不再作为默认。

公开集与合成集排序**不一致**：合成集 SoG6+CCT 最好，Gehler/Cube+/NUS-8 上 WP-P99/SoG2/SoG4/GW 更稳，CCT 投影在真实数据上明显变差。这说明不能把单一数据集的“最好”直接写死；RTL 保留 GW / SoG6 / WP99 三种模式（A3 top 默认 WP99），CCT 只作 Python 选项，不默认开启。工业上合理的默认是“GW/SoG + 高光 WP 置信 + CCT 限幅”的混合，但需要按传感器标定，不能直接用 Planckian 投影代替。

### 1.3 Cube+ 200 张（L0，线性 16-bit，SpyderCube GT）

| 方法 | median | mean | P95 |
|---|---|---|---|
| SoG p=4 | **1.32** | **2.30** | 7.76 |
| SoG p=6 | 1.48 | 2.36 | 8.03 |
| SoG p=8 | 1.57 | 2.61 | 7.96 |
| WP-P99 | 1.63 | 2.39 | 8.04 |
| SoG p=2 | 1.72 | 2.76 | 9.08 |
| Hybrid | 1.80 | 2.52 | 8.08 |
| GW | 2.26 | 3.36 | 10.24 |
| GE1-p6 | 2.41 | 4.17 | 14.32 |
| GW+CCT / SoG6+CCT | 18.74 / 18.61 | 18.66 / 18.45 | 20.94 / 20.47 |

### 1.4 NUS-8 64 张（8 相机 ×8，L0，GCC 预处理）

| 方法 | median | mean | P95 |
|---|---|---|---|
| WP-P99 | **1.26** | **2.00** | 5.79 |
| Hybrid | 1.84 | 2.13 | **4.86** |
| SoG p=4 | 2.08 | 2.35 | 5.14 |
| SoG p=8 | 2.16 | 2.68 | 6.32 |
| GE1-p6 | 2.21 | 3.14 | 8.18 |
| SoG p=6 | 2.24 | 2.47 | 5.85 |
| GW | 2.72 | 2.89 | 5.71 |
| GW+CCT / SoG6+CCT | 19.49 / 19.46 | 19.75 / 19.68 | 22.79 / 22.90 |

**跨三套公开集的一致结论**：WP-P99 在有白卡/色卡的自然场景里最稳（Gehler-568 2.55°、Cube+ 1.63°、NUS-8 1.26°），Hybrid 的 P95 最好；SoG p=2/4/p=6 次之；GW 是可用基线；CCT 投影在三套真实数据上都明显变差（17–19°），不能再默认开启。纯单色无白参考仍不可解。RTL 因此以 **WP99 + SoG6 + GW** 三模式落地，SoG4/SoG2 仍作 Python 候选（如需再省资源/调 p 值，下一版加 p 可配）。

### 1.5 S1-B AWB 算法级对齐（2026-12-07）

RTL 与 Python 的同口径改动：

- `py/rtl/awb_stats.v`：`CLIP_DN 0xF000→0xFAE1(64225)`、`DARK_DN 0x0200→0x0083(131)`，即研究 mask `x<0.98 / x>0.002` 的 16-bit DN 形式；12-bit 传感器按位深另立合约（约 4013/8）。
- `py/rtl/awb_ctrl.v`：SoG 指数 `43/256→10923/65536`（Q16 1/6），乘积扩到 32-bit signed；任一行/相 `count==0` 或 `wp==0` 时保持上一帧增益并置 `zero_eff` 监视位。
- `py/a3bench/awb.py`：Bayer 估计器与 `bayer_stats` 使用同一 per-pixel mask；新增 `WP-P99`（插值分位，研究口径）与 `WP-P99-rtl`（16-bit DN、`in_data[15:8]` 直方图、`bin*257`、几何 G，RTL 口径）两列；新增 `sequence_metrics`。
- `py/golden/awb_ref.py` / `awb_export.py`：定点镜像同步阈值、指数、zero-effective 保持；导出 `sequence_metrics.json`。
- `py/tb/tb_awb_edge.v`：全暗 / 全饱和 / 恢复序列，三种方法并行。

**L1**：三种方法各 24 帧统计与增益仍逐位一致；`tb_awb_edge` 6 帧 18 项检查 0 错（暗/饱和保持 0x1000 与 0x1200，恢复帧更新到 0x13c0/0x1440）；stage1 回归新增该 case 后 20/20。

**SoG 指数**：`43/256` 使估计按 `x^1.0078125` 缩放，g=4 时 +1.089%；`10923/65536` 为 `x^1.0000305`，g=4 时 +0.004%。合成 4:1 相位目标实测 `0x2000/0x4000`（2.0/4.0），无 1% 偏差。

**WP-P99 两列角误差**（同 mask、downsample 4；`py/tools/awb_wp99_parity.py` → `data/a3bench/awb_wp99/summary.json`）：

| 数据集 | n | RTL-bin mean | 插值分位 mean | Δmean | ΔP95 | 门 0.5° |
|---|---:|---:|---:|---:|---:|---|
| Gehler-Shi-568 | 568 | 3.824° | 3.713° | 0.309° | 0.978° | PASS |
| Cube+ 200 | 200 | 2.371° | 2.405° | 0.109° | 0.330° | PASS |
| NUS-8 64 | 64 | 2.060° | 2.039° | 0.133° | 0.431° | PASS |

RTL-bin 列的 G 用几何平均（与 RTL log 域一致），研究列用算术平均；4% Gr/Gb 失衡时两者差约 0.019%（GW 口径）到 0.115%（SoG p=6），远小于公开集角误差。复现：`uv run python tools/awb_wp99_parity.py`；三套公开集 RGB 表也按 §1.2–1.4 的命令重跑，结果与 2026-12-04 原值逐位一致（RGB 路径未改）。

**序列指标**（24 帧回放，`data/stage1/awb/sequence_metrics.json`）：

| 方法 | α (R/B) | deadband holds (R/B) | slew clamps (R/B) | zero_eff 帧 |
|---|---|---|---|---|
| GW | 0.1260 / 0.1248 | 0 / 0 | 0 / 0 | 0 |
| SoG6 | 0.1268 / 0.1248 | 3 / 0 | 0 / 0 | 0 |
| WP99 | — / 0.1246 | 23 / 0 | 0 / 0 | 0 |

α 与 1/8 的偏差来自整数移位/量化；本次 trace 的步长未触发 slew。WP99 的 R 通道 24 帧都落在死区（目标与 0x1000 的差小于 `prev/128`），α 不可估，不是控制器异常。`frame_latch=1` 表示第 k 帧统计得到的增益从第 k+1 帧起生效。

**边界**：`zero_eff` 目前只在 `awb_ctrl` 模块边界，未接 unified/quad 的 UART 遥测；全暗/全饱和时保持的是上一帧增益（复位后 0x1000），并受 [0.25,4] clamp。标定启用 bitstream 已于 2026-12-07 22:54 双路 TAP1 重建（LUT 18,197、FF 2,778、BRAM 128、DSP 14、WNS +1.185/WHS +0.060、DRC 0 错、SHA256 `bf3731bb…`）；21:56 的单路版 `76d94d91…` 作废。

## 2. AE（L0，数字增益 L1，4× 阶跃）

7 个场景族 ×3 seed ×6 控制器；表中为相对阶跃的收敛帧（中位/P95）、超调（中位/最大，EV）、稳态误差、末 30 帧近饱和比例。

| 控制器 | settle 中位 | settle P95 | OS 中位 | OS 最大 | SSE 中位 | clip 末值 |
|---|---|---|---|---|---|---|
| M0 固定 | nan | nan | 0 | 0 | 0.75 | 0 |
| M1 步进（S1-C 后） | **5** | **15** | 0.037 | 0.056 | 0.0144 | 0.266 |
| R1 对数 P | 9 | 13 | **0** | **0** | 0.0195 | 0.256 |
| R1 PI | 7 | 23 | 0.086 | 0.169 | 0.0136 | 0.262 |
| R1 前馈+PI | **4** | 21 | 0.114 | 0.143 | 0.0126 | 0.262 |
| R2 p50+PI | 7 | 21 | 0.088 | 0.273 | 0.0173 | 0.301 |

结论：在本 L1 数字增益、0.25–8 限幅、4× 阶跃下，M1 已经很有竞争力；对数 P 的价值是**零超调**，不是更快；前馈+PI 最快但超调 11.4%，未过硬门槛（≤10%）。因此 RTL 默认保留 M1，R1/R1-PI 作为可切换的平滑模式，R2 只在亮背景/高光子集上替换（需第二周数据）。6× 阶跃在数字增益 0.25 下限下不可达（1/6<0.25），本轮用 4×；6× 属 L2 曝光时间分配。

### 2.5 S1-C AE 对齐证据（2026-12-07）

- **RTL**：`ae_ctrl.v` 改为“先步进、后限幅”到 [0x0400,0x8000]（旧实现只在步进前判断，增益可达 0.188–9.99）；新增 `ae_ctrl_m1.v`，把 `ae_ctrl` 的 `done`-in 核包装成 unified/quad 使用的 `start/done` 握手；`unified_top.v`/`quad_top.v` 默认控制器从 `ae_ctrl_v2` mode2 改为 `ae_ctrl_m1`（目标 0x7333）。`a3_top` 仍保留 `ae_ctrl_v2` mode2（R1-PI），作为 A3 demo 的例外记录在 `algorithm_parity.md`。
- **Python**：`StepM1.update` 与 `golden/ae_ref.py:ae_ctrl_simple` 同步为更新后 clamp；`StepM1Float` 提供研究浮点对照；`run_bayer_sequence` 新增 Bayer raw / luma 两种测光与 `step2`（2×）曝光剖面。
- **L1 逐位**：`tb_ae` 20/20 帧；`tb_ae_m1` 20/20 帧（含 0x0400 饱和段第 4–9 帧，验证下限）；stage1 回归 **23/23**（日志 `py/sim/regress_stage1_23.log`）。
- **Bayer 测光**：`ae_hist` 契约是四相等权直接 sum/count。整数 RTL 模型 vs 浮点 M1 的稳态增益差最大 **0.1043%**（门 1%），所有场景增益均在 [0.25,8]。Bayer raw vs luma 稳态差：macbeth@4000K 16.38%、hue@4000K **19.96%**、macbeth@6500K 3.06%、hue@6500K 0%——**设计以 Bayer raw 为准**，luma 只作研究参考；这正是“彩色场景测光域”必须写进验收边界的原因。
- **复现**：`cd py && uv run python -m a3bench.runner ae`（表 2）、`uv run python -m a3bench.runner ae-bayer`（Bayer/luma 对照，`data/a3bench/ae_bayer/summary.json`）、`uv run python stage1_regress.py`。
- **bitstream 状态**：2026-12-07 21:56 的标定启用 bitstream（SHA256 `76d94d91…`）已包含 S1-C 的 AE M1、S1-D 的 AF 帧同步/ROI 与 `af_luma2x2` 预滤波（LUT 18,054、FF 2,736、DSP 13、WNS +2.223 ns、WHS +0.063 ns、DRC 0 错）。

## 3. AF（L0，合成双侧焦栈 9 级，清晰级 k=4）

| 算子 | clean 单峰率 | 30 dB 单峰率 | 20 dB 单峰率 | 10 dB 单峰率 | clean 峰值/邻点 | 10 dB 峰值/邻点 |
|---|---|---|---|---|---|---|
| Tenengrad | 1.00 | 0.83 | 0.83 | **0.75** | 1.94 | **1.28** |
| Tenengrad-L1 | 1.00 | 0.83 | 0.83 | 0.67 | 1.12 | 1.08 |
| Laplacian | 1.00 | 0.83 | 0.83 | 0.50 | 16.2 | 1.16 |
| Brenner | 1.00 | 0.83 | 0.83 | 0.67 | 2.27 | 1.22 |

搜索：全扫 9 点 97% 成功；粗到精 3+2 只用 5 次测量、97% 成功；5+2 用 7 次、93%；爬山 5 次、95%、1 次越峰。**Tenengrad + 3+2** 是精度/资源/鲁棒性最平衡的组合；Laplacian 在合成低纹理上未表现出超过 10% 的改善，Brenner 只作低资源基线。补充：Real-MFF 30 组的 pairwise 一致性上 Laplacian 的 block 胜率 0.81 高于 Tenengrad 0.70，但这不是峰值/搜索指标；因此 Tenengrad 仍是默认，Laplacian 作为真实聚焦图的可选模式。

### 3.2 Real-MFF 30 组（真实两焦面 + 全焦 GT，L0）

Real-MFF 每个 set 有 `imageA/imageB/Fusion` 三张 625×433 8-bit 图；Fusion 是全焦参考，但没有连续焦位，不能算 9 级峰值/搜索。指标改为“Fusion 的 FV 是否高于两个源的较大值”和 32×32 block 胜率：

| 算子 | Fusion 胜率（全局） | block 胜率 | block margin | 全局 margin 中位 |
|---|---|---|---|---|
| Tenengrad | 1.00 | 0.70 | 0.079 | 0.182 |
| Tenengrad-L1 | 0.97 | 0.74 | 0.042 | 0.108 |
| Laplacian | **1.00** | **0.81** | **0.200** | **0.320** |
| Brenner | 0.97 | 0.72 | 0.114 | 0.171 |

结论：在 30 组真实图上，Laplacian 的“全焦参考更清晰”一致性最好（block 81.3%、margin 0.20），Tenengrad 次之；这不等于真实 AF 峰值/搜索，只证明 FV 在全焦参考上方向正确。

### 3.3 HCI 4D 三场景（合成光场重聚焦，L0，3/3）

HCI 4D `stripes`/`backgammon`/`dots` 各 81 视角（9×9，512²，8-bit sRGB），`gt_disp` 范围分别 -0.197..0.488、-1.553..0.529、-0.552..0.794。重聚焦用行优先 Cam000..080、shift-and-sum（downsample=2，sign=-1），**三次插值（order=3）**；线性插值会把亚像素视差的 FV 峰值系统性地拉向 0（backgammon gt=-0.255 时线性峰值在 -0.005，三次插值回到 -0.255）。每场景 4 个低视差方差 ROI 的结果：

| 场景 | Tenengrad 峰值误差中位/最差 | 四算子最差 | 单峰率 | 峰值/邻点（四算子中位范围） |
|---|---|---|---|---|
| stripes | 1 / 1 级 | 2 级 | 1.00 | 1.001–1.006 |
| backgammon | 0 / 1 级 | 2 级 | 1.00 | 1.002–1.011 |
| dots | 0 / 0 级 | 0 级 | 1.00 | 1.002–1.008 |

**限制**：HCI 的 ROI 曲线仍很平（峰值/邻点 ~1.00），三场景只能验证“重聚焦公式/符号/插值/数据通路”正确，**不能用于 AF 算子选型**；选型仍以合成 9 级焦栈 + Real-MFF 为准。`backgammon`/`dots` 的单连接吞吐低，最终用 16 段 range 并发下载并校验 SHA256/CRC。

### 3.4 S1-D AF 帧同步/ROI 与 Bayer 同窗口对照（2026-12-07）

- **帧同步（RTL）**：`win3x3.v` 原来完全忽略 `in_sof`。BPC/NUC 每 lane 只输出 511×255，而 AF 例化的 win3x3 按 H=256 在 `y==H-1` 才回绕，所以第 2 帧起窗口相位每帧下移 1 行。现改为帧首 `in_sof` 复位 `x/y/wr` 并把首像素写入 bank0，BPC 共用同一模块（256 行帧，`tb_cal`/`c04`/`c06` 逐位结果不变）。
- **ROI（RTL）**：win3x3 输出格为 510×254（中心坐标系 `out_x = 输入 x`），故 511×255 lane 的最大居中方形是 **254×254 @ (128, 0)**；unified/quad 从 128×128@(192,64) 改为此口径，Python `RTL_AF_ROI` 同步。**2026-12-07 补充**：加入 `af_luma2x2` 后部署路径为 255×127 预滤波域、win3x3 输出 254×126，ROI 为 **126×126@(64,0)**（等效输入域 252×252@(128,0)）；254×254 是 raw-Bayer 无预滤波路径。
- **帧漂移证据**：`tb_af_frame` 用 31×15 输入（H=16）连跑 10 帧：修复后每帧 `count=196`、`sum_fv/sum_y/首个 ROI 行`完全一致，`AF_FRAME_PASS frames=10 count=196 drift=0`；修复前同一 TB 第 2 帧起 `count=182`、sum 每帧变化。`tb_af` 9 级逐位结果仍 0 错。
- **Bayer-FV vs luma-FV（同窗口，9 级焦栈，峰值应在第 4 级）**：

| 场景 | 峰值 Bayer/luma | raw 电平比 | 2×2 预滤波后 | raw 门 0.9–1.1 | 预滤波门 |
|---|---|---|---|---|---|
| macbeth@4000K | 4 / 4 | 1.198 | 0.917 | 否 | 是 |
| macbeth@6500K | 4 / 4 | 1.110 | 0.886 | 否 | 否（低 1.4%） |
| hue@4000K | 4 / 4 | 1.192 | 0.958 | 否 | 是 |
| hue@6500K | 4 / 4 | 1.084 | 0.936 | 是 | 是 |

峰值位置 **8/8 全部正确**；Bayer raw 的 CFA 伪梯度把 FV 电平抬高 +8…+20%，逐场景平均 +15%；2×2 盒式预滤波把偏差压到 −11%…−4%，仅 macbeth@6500K 略低于 0.9。另做 **RTL 彩色焦栈验证**（`tb_af_color`：128×128 hue@4000K、127×127 窗口）：9 级 Bayer sum/count 与 `golden.af_ref` 逐位一致，RTL 归一化 FV 曲线峰值=4，与 Python 同窗口 Bayer/luma 峰值一致（该裁片 Bayer/luma 电平比 1.452）。**2026-12-07 收口**：`af_luma2x2` 已进入 unified/quad 的 AF 通路（2×2 整数 luma 预滤波 `(a+b+c+d+2)>>2`），`tb_af_pre` 逐位；C05 灰度源 FV 45→30，`af_fv`/`win3x3` 未改。复现：`cd py && uv run python -m a3bench.runner af-roi`（`data/a3bench/af_roi/summary.json`）、`uv run python tools/af_color_export.py`。

## 4. RTL 验证（L1）

| 模块 | 验证内容 | 结果 |
|---|---|---|
| AWB stats | 128×128 Bayer 四相 sum/count/clip 与 Python 逐位 | 完全一致（R 36,771,031 / Gr 72,139,628 / Gb 72,136,182 / B 40,798,388；count 2816/3840/3840/4096） |
| AWB stats SoG | 8-bit 直方图 + p=6 pow LUT，帧末扫描 | `sog_sum` 与 Python 直方图模型一致；直方图每帧清零后恒定 |
| AWB ctrl | GW / SoG6 / WP99 增益、IIR 1/8、死区、限幅 | SoG6 24 帧 gR=1.646、gB=1.704（目标 1.686/1.728）；WP99 24 帧 gR=1.648、gB=1.527（目标 1.681/1.519）；三种模式各 24 帧统计与增益均与 Python 逐位一致（`AWB_PASS method=0/1/2`） |
| AE hist | 128×128 亮度直方图、p50/p99/sum | 逐位一致：sum=377,700,708、count=16384、p50=23130、p99=38036 |
| AE ctrl v2 | 60 帧 R1-P 增益序列（mode1 / mode2） | 各 60 帧逐帧逐位一致（`AEV_PASS`；末值 0x0400） |
| AF FV | 9 级焦栈 Tenengrad 曲线 | 峰值在第 4 级；fv_log 曲线 -928/-859/-782/-573/-190/… 对称；sum/sum_y/lap/count/fv_log 与 Python 逐位一致 |
| AF search | 全扫 / 粗到精 3+2 | 全扫 best=4 steps=9；3+2 只测 0/4/8/3/5，best=4 steps=5；两种模式均 `AF_PASS` |
| AF luma2x2 | 2×2 整数 luma 预滤波 `(a+b+c+d+2)>>2`，插在 AF ROI 与 `af_fv` 之间 | `tb_af_pre` 逐位 0 错；C05 灰度源 FV 45→30；预滤波/luma 比值 0.885–0.957 |
| A3 top | 128×128 Bayer 帧循环 + AWB/AE + UART | 24 字节包 `A5 5B + frame + gR + gB + ae_gain + sum32 + p50 + p99 + clip16 + chk32`；WP99 模式 gR/gB 逐帧收敛（0x115A/0x1108 → 0x1289/0x11EF），AE 增益逐帧上升 |

A3 top（AWB+AE，不含 AF）实现后资源（post-route，50 MHz 工程，Vivado 2025.2，`fpga/a3_synth/util.rpt`）：**LUT 3,506（2.60%）、LUTRAM 352（0.76%）、FF 1,327（0.49%）、BRAM 8.5 tile（2.33%）、DSP 10（1.35%）**。布局布线后 **WNS +1.362 ns、WHS +0.108 ns、TNS/THS 0**（50 MHz，`timing.rpt`；5,456 端点 0 失败、DRC 0 错）。第一版曾因直方图双读口被推成 LUT/FF（82,522 LUT），改成单读单写 + 组合单周期写使能后降到当前规模。AF 只做 xsim，不在这份资源里。Bitstream：`fpga/a3_synth/a3_synth_top.bit`（2026-12-07 20:54 用当前源重建；9,730,777 bytes，SHA256 `64e8b6dd918e06d22fe74b58fd50f4866668505a5e317965aa13a7cd865c11e5`；旧 `f391287c…` 作废）。

### 4.2 数据集 loader 变更（本轮）

- Gehler：按 basename `8D5U*`（1D，黑 0）/`IMG_*`（5D，黑 129）分类；GT 行来自 `gehler_manifest.json`（1D 排序 0–85、5D 排序 86–567），不再用 `i*step` 位置推断；部分 5D 提取也不会错行。
- 内存：downsample 后强制 `.copy()`；另建 `cache4/`（568 张、downsample=4、uint16）与 16 进程 `tools/cache_gehler.py`，全量 568 只解码一次。
- Cube+：`load_cube_plus` 按 `int(stem)` 排序（避免 `1,10,100` 字典序），黑电平 2048、逐图 `max(raw)-2` 饱和、SpyderCube 右下 mask；GT 第 i 行配 `i.PNG`。
- NUS-8：`load_nus8` 读 `all_cameras_meta.json`，8 相机各 8 张；GCC 预处理已减暗电平并归一化，AWB only；mask 门控；保留 per-camera 表。
- `load_png_u16` 优先 OpenCV `IMREAD_UNCHANGED`（16-bit 保留、RGB 顺序修正），pypng 回退；`load_png_linear` 用 bitdepth 决定 white（8-bit 不再被 4095 除）。
- Real-MFF：`focus_data.py` 读 `imageA/imageB/Fusion` 710 组，30 组等距子集；`af.py` 增加 RGB→luma 与 8-bit/16-bit 自动尺度；指标是“Fusion 比两个源更清晰”的全局/32×32 block 胜率，不是 AF 峰值。
- HCI：`focus_data.py` 读 PFM、9×9 行优先视角、cubic shift-and-sum 重聚焦；三场景各 4 个低视差方差 ROI，仅作公式 sanity check；线性插值会把亚像素视差峰值拉向 0，已改为 order=3。
- 单测：`tests/test_datasets.py` 覆盖 8-bit/16-bit、黑电平、GT 行映射、step/limit 一致性、Cube/NUS loader；`tests/test_focus_data.py` 覆盖 RGB FV、HCI PFM/视角、合成视差重聚焦符号和 Real-MFF 文件配对。

板级准备：A3 top 的综合/实现报告见 `fpga/a3_synth/util.rpt`、`timing.rpt`（50 MHz，XDC 同 board_chain，未上板）；UART 115200 包已在 xsim 中解析；AF 只做 xsim + 焦栈回放，不承诺真实自动对焦；AWB 是合成 Bayer L1，不含真实相机 CFA 前端。注意 `a3_top` 是 3A demo，AF 仍吃 raw Bayer；unified/quad 的 AF 已加 `af_luma2x2` 2×2 预滤波，两者口径不同。

## 5. 复现命令

```powershell
cd G:\python-G\phd\photo\py
uv run python -m a3bench awb-synth
uv run python -m a3bench ae
uv run python -m a3bench af
PYTHONPATH=. uv run python tools/cache_gehler.py   # 16-process downsample-4 cache
uv run python -m a3bench awb-gehler --downsample 4 --no-de
uv run python -m a3bench awb-cube --downsample 4
uv run python -m a3bench awb-nus8
uv run python -m a3bench af-realmff
uv run python -m a3bench af-hci
uv run pytest -q
powershell -ExecutionPolicy Bypass -File sim\run_a3.ps1
```

综合/bitstream：`vivado -mode batch -source G:\python-G\phd\photo\fpga\a3_synth\build_synth.tcl`；上板：`program.tcl`（JTAG），UART 115200 用 `py/tools/uart_parse.py --port COMx`。

## 6. 边界与下一步

- 公开集已补全 Gehler-Shi 568、Cube+ 200、NUS-8 64、Real-MFF 30/710、HCI 4D 3/3；SICE/Kalantari/HDR+/FiveK 本轮 deferred（原因：吞吐/体积/许可/格式），不是“不可用”或“已跑”。
- Deferred 具体原因：HCI 4D 单连接 <20 KB/s，改用 16 段 range 并发下载后 `stripes`/`backgammon`/`dots` 三场景均已入库；SICE 4.16 GB RAR5、8-bit JPEG、无明确 license；Kalantari test 603 MB、约 151 KB/s；HDR+ curated 37 GiB、非天然 AE ladder；FiveK 50 GiB 单曝光 DNG。DDFF 站点探针冲突、未下载；原始 Cube/NUS 主机不可达，已用 Cube+ 200 / GCC-NUS 镜像替代。Real-MFF RAR 用 Windows `bsdtar` 直接解压，已取 30/710 组。
- AWB RTL 目前是 GW/SoG6/WP99 三模式，无 CCM/demosaic；hybrid 是公开集 P95 最好的候选，下一版加置信融合与 CCM。
- AE 只做数字增益 L1；6× 阶跃、50/60 Hz 防闪烁、曝光时间/模拟增益分配需要 L2 相机。
- AF 无马达/无相机，FV 与搜索是算法级 L1；真实 AF 需要镜头（Real-MFF/HCI 已作 FV 方向复核，但不能替代真实焦位/搜索）。
- 纯单色无参考场景 AWB 物理不可解，报告必须写失败模式，不能用均值掩盖。
