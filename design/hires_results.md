# 复合阵列高速/高分辨率预处理：算法量化与选型（2026-12-04）

本文件回答一个问题：**FPGA 端“高分辨率拼接 + 高速并行”这条链里，哪些算法是我们敢写进 RTL 的？** 口径沿用 3A：先冻结数据/指标，再跑基线—候选—消融，最后按“硬门槛 → 最小效应 → Pareto”选型；文献/估计数字不写成本机实测。

## 1. 范围与数据

- 目标：4×4 路 4096²、25 fps、相邻重叠 128、输出 16384²；本机演示仍是 2 路 512×256、重叠 64。
- 合成阵列：从 Gehler-Shi 线性 16-bit 图裁片生成 2×2 阵列（每路 256²、重叠 48；8 图×2 seed=16 个场景），真值已知：每路仿射（平移 ±0.6 px、旋转 ±0.14°、缩放 ±0.1%），并注入列 FPN、坏点、渐晕、逐路增益/偏置、噪声、1–3 px 点目标。
- 真实图来源：`datasets/raw/gehler_shi`，只作纹理/统计来源；**不声称是真实 4×4 阵列**。
- 复现：`py/hiresbench`，固定 seed；输出 `py/data/hiresbench/*_rows.csv` 与 `summary.json`。

## 2. 指标

| 指标 | 定义 | 方向 |
|---|---|---|
| PSNR / SSIM | 拼接输出 vs 干净真值，内缩 4 px | 越高越好 |
| 接缝阶跃 | 缝两侧列/行均值最大差（DN） | 越低越好 |
| 峰值保持 | 点目标峰值/真值峰值（r=7, ring=15） | ≥0.95 目标；≥0.90 一票否决 |
| 配准 RMS/P95/max | 映射网格点相对真值仿射的误差（px） | P95 ≤0.2 目标 |
| 资源/时序 | LUT/FF/BRAM/DSP、WNS/WHS | 先质量后资源；时序是硬门槛 |

## 3. 结果

### 3.1 单次重采样与插值（16 个 2×2 场景，lane=256，overlap=48）

`corr` = 坏点 + 列 NUC + 渐晕 + 逐路光度；所有方法用已知真值仿射，只改融合/插值。

| 方法 | PSNR 中位 | SSIM 中位 | 接缝阶跃中位 | 峰值保持中位 / 最差 |
|---|---|---|---|---|
| raw + feather（不矫正） | 36.8 | 0.957 | 64.4 | 3.05 / 0.86（受增益污染，不作质量结论） |
| corr + bilinear + feather | 55.74 | 0.9989 | 10.19 | 0.827 / 0.706 |
| corr + bicubic + feather | 56.55 | 0.9993 | 13.45 | **0.963 / 0.818** |
| corr + Lanczos3 + feather | **56.86** | **0.9993** | 18.10 | **0.965 / 0.844** |
| corr + bilinear + hard seam | 55.40 | 0.9985 | 8.49 | 0.821 / 0.704 |
| corr + bicubic + hard seam | 56.27 | 0.9988 | **8.06** | 0.955 / 0.810 |
| corr + Lanczos3 + hard seam | 56.41 | 0.9988 | **6.71** | 0.957 / 0.836 |
| corr + multiband（3 层） | 55.73 | 0.9989 | 35.28 | 0.827 / 0.706 |

结论：
- **双三次/Lanczos 是分水岭**：相对双线性，峰值保持中位从 0.83 提到 0.96，PSNR +0.8–1.1 dB；代价是接缝阶跃略增（振铃）。
- **硬缝在本合成集上不输羽化**：接缝阶跃更低，峰值保持与羽化同级或更好；这支持“先光度对齐 + 最优缝，羽化只作显示模式”，而不是默认大范围羽化。
- **多频段 Laplacian 在本任务上失败**：接缝阶跃 35 DN、峰值保持 0.83，明显差于硬缝/羽化；不作为实时链路候选（与“弱目标保峰值”目标冲突）。
- 最差峰值仍 ~0.81，说明**目标正好落在缝上**时固定缝会切目标；需要内容感知缝 LUT 或缝避让，列为下一版。

### 3.2 单次 warp vs 两次 warp（3 个场景）

同一真值仿射，先做一次 0.5 px 预移位（模拟“先畸变矫正、再配准”），再拼接；对比直接一次总映射。

| 方法 | PSNR | 接缝阶跃 | 峰值保持中位 / 最差 |
|---|---|---|---|
| single + bilinear | 56.91 | 13.66 | 0.816 / 0.795 |
| double + bilinear | 52.85 | 16.50 | 0.619 / 0.525 |
| single + bicubic | **57.43** | 14.55 | **0.946 / 0.923** |
| double + bicubic | 52.64 | 22.59 | 0.811 / 0.718 |

结论：**“只插值一次”不是口号**——两次 warp 即使都用双三次，峰值保持也从 0.946 掉到 0.811；双线性两次只有 0.619。RTL 必须把畸变/配准合成一个总映射。

### 3.3 配准估计（32 个邻接对，lane=256，overlap=96）

| 方法 | 成功率 | RMS 中位 | RMS P95 | 最差 max | 耗时中位 |
|---|---|---|---|---|---|
| 相位相关（平移） | **1.00** | 0.285 px | 0.514 px | 0.79 px | 0.31 ms |
| ECC 仿射（相位初值） | 1.00 | **0.087 px** | 31.3 px | 194 px | 40 ms |
| ORB + RANSAC（部分仿射） | 0.88（28/32） | 0.147 px | 0.898 px | 3.75 px | 2.3 ms |

结论：**相位相关是唯一 100% 成功且毫秒级的估计器**，适合刚性阵列的重叠带粗配准；ECC 在好初值下精度最高，但有局部极小/离群，必须加置信度/回退；ORB 只作粗配准，不单独用于精配准。对纯平移（无机加工旋转/缩放）的校正后重叠带，相位残差可到 0.13–0.31 px；加入 ±0.14° 旋转/0.1% 缩放后，纯平移模型本身有 0.3–0.5 px 残差，需要仿射/网格模型。

### 3.4 光度对齐（4 个场景，lane=384，overlap=64）

| 方法 | PSNR 中位 | 接缝阶跃中位 | 峰值保持中位 |
|---|---|---|---|
| none | 50.64 | 12.25 | 0.850 |
| 逐路全局 g/o（估计） | 53.50 | **1.57** | 0.810 |
| 逐路全局 g/o（已知真值） | **59.84** | 1.98 | 0.837 |
| 8×8 分块 g/o | 50.52 | 1.68 | 0.833 |
| 2 阶/3 阶多项式曲面 | 53.27 / 53.26 | 1.68 / 1.62 | 0.799 / 0.798 |

结论：**全局 g/o 已把接缝从 12.3 DN 压到 1.6 DN**，是首选；分块/多项式在本数据上没有超过全局，且更容易过拟合/增加在线资源。光度对齐后再做缝选择；直方图 CDF 匹配会改辐射度、摊薄点目标，不做。

### 3.5 残留错位下的融合（3 个场景，lane=256，overlap=48）

人为给非参考路加 0/0.25/0.5/1/2 px 平移，仿真配准残差。

| 方法 | peak@0 | @0.25 | @0.5 | @1.0 | @2.0 |
|---|---|---|---|---|---|
| bilinear + feather | 0.854 | 0.794 | 0.754 | 0.821 | 0.776 |
| bicubic + feather | 0.998 | 0.924 | 0.872 | 0.954 | 0.907 |
| bicubic + hard seam | **1.000** | **0.959** | **0.932** | **0.996** | **0.994** |
| multiband | 0.854 | 0.796 | 0.735 | 0.822 | 0.772 |

结论：**双三次 + 硬缝对残留错位最稳**；羽化在 0.25–0.5 px 错位时峰值掉到 0.87–0.92，多频段没有帮助。配准残差应压在 ≤0.3 px，否则先修配准，不要靠融合掩盖。

### 3.6 镜头畸变：仿射 vs 单次 mesh（3 个场景，lane=256，overlap=48）

开启径向畸变（k1 0.015–0.045、k2 ±0.008）后，用已知畸变参数做对照；mesh 把“逆畸变 + 逆仿射”合成一张总映射，每个输出像素只 `remap` 一次。

| 方法 | PSNR | 接缝阶跃 | 峰值保持中位 / 最差 |
|---|---|---|---|
| 仿射 + 硬缝 + 双三次 | 52.77 | 32.92 | 0.934 / 0.931 |
| mesh + 硬缝 + 双三次 | **57.23** | **7.60** | **0.972 / 0.956** |

结论：畸变存在时，纯仿射模型本身不够；**mesh 是必要项，不是“高级选项”**。mesh 的代价是每路 33²（demo）/64²（目标分辨率）节点 LUT（约 2–4 BRAM）和每像素双线性取节点；本实验只验证算法上界，RTL 还要做定点/节点读取带宽验证。

**S2-A RTL 落地（2026-12-07）**：节点数从 32×32 改为 **33×33**（0/16/…/512 与 0/8/…/256），去掉 `min(N-2)` 末格钳位，`gx=out_x>>4`、`gy=out_y>>3`（0..31）。identity mesh 下 512×256 全帧输出==输入（`tb_mesh_identity` 131,072 px 0 错），随机 33×33 mesh 全帧 131,072 px 0 错（`tb_mesh_rtl`）；修复前的末格映射 x496→480、x511→495、y248→240、y255→247 已固化为 Python 测试。stage3 回归 **6/6**（`py/sim/regress_stage3_6.log`）。节点表 2×33×33×24 = 52.3 kbit；OOC 实测仍实现为分布式 LUT ROM，未额外占 BRAM（`u_mesh` 64 BRAM 全部为 512×256 源图 ROM）。

### 3.7 非 oracle 端到端（6 个场景，lane=256，overlap=64）

`oracle` 用真值仿射与真值光度；`estimated` 只用重叠带相位相关估计相对平移、重叠带全局 g/o 估计光度，再拼接。

| 方法 | PSNR | 接缝阶跃 | 峰值保持中位 / 最差 |
|---|---|---|---|
| oracle + 硬缝 + 双三次 | 56.75 | 11.50 | 0.988 / 0.975 |
| estimated + 硬缝 + 双三次 | 50.57 | 31.60 | 0.943 / 0.911 |

结论：非 oracle 链路能跑通、峰值仍 ≥0.91，但 PSNR/接缝明显变差，说明**估计误差（尤其只做平移、未做仿射/mesh）是当前主缺口**。下一步必须用相位初值 + ECC/全局平差 + mesh，而不是把 oracle 数字当成交付性能。

### 3.8 非 oracle：棋盘标定 + phase/ECC + mesh（4 个场景，lane=320，overlap=128）

这一步按“先标定、再上双三次/mesh RTL”的顺序做。流程：
1. 每路拍/仿真一张 8×6 方格棋盘靶，检测 7×5 内角点，拟合 `ideal lane -> observed lane` 的 3 阶二维多项式（mesh 参数）；拟合残差 **0.04–0.08 px**（只用靶标角点与理想图案，不用场景真值）。
2. 用 mesh 把每路 rectified 到理想坐标（仅标定离线用）；在 rectified 重叠带上跑相位相关，ECC 仅在它与相位一致（<0.5 px、cc>0.8）时采用。
3. 在线仍只做一次重采样：canvas → 逆仿射 → mesh 多项式 → 源 lane；光度 g/o 从 rectified 重叠带估计。

（本节是 lane=320 的非 oracle 历史实验，靶标为 8×6@24；512×256 生产配置已改为 15×8@32，节点导出与 e2e 见 S2-B/S2-TOTALMAP。）

| 方法 | PSNR | 接缝阶跃 | 峰值保持中位 / 最差 |
|---|---|---|---|
| phase+ECC 仿射 | 42.79 | 18.75 | **0.952 / 0.891** |
| phase+ECC+mesh | **43.84** | **12.82** | 0.881 / 0.812 |

结论：**棋盘 mesh 标定本身是准的（0.04–0.08 px）**，mesh 把接缝从 18.8 降到 12.8 DN、PSNR +1.0 dB；但当前非 oracle 配准仍有 ~0.3–0.9 px 误差，mesh 的额外重采样会让点目标峰值从 0.95 掉到 0.88，**还没达到“峰值 ≥0.95”的硬门槛**。因此不能直接说“mesh 全面胜出”；下一步需要：
- 用**跨多路的大靶标/全局平差**把每路绝对仿射锁到 <0.2 px，而不是只靠重叠带相位；
- 或先用 phase 得到粗配准，再用 ECC/全局 bundle 精化，mesh 只吸收剩余畸变；
- 在 RTL 前先做定点 mesh + 双三次的峰值/过冲模型，确认不会把 0.95 的峰值再摊薄。

**S2-B 生产节点导出（2026-12-07）**：新增 `py/tools/export_mesh_nodes.py`，把棋盘标定结果固化为 RTL 所需的 33×33 Q8.8 节点：`--simulate K1 K2` 在 512×256 就地 `calibrate_lane`（**生产默认 15×8@32，14×7=98 内角点**；可用 `--square/--sx/--sy` 切回 8×6@38 coarse）并保存 `calib.json`（含 rms/square/sx/sy），`--calib` 从 JSON 重放，`--oracle`/`--identity` 提供上界与直通对照；`--affine/--phase` 在求畸变前折叠进理想坐标，节点保持 lane-local。输出 `py/data/mesh_nodes/sx33q.mem`、`sy33q.mem`、`meta.json`。`--check` 用节点双线性重建全帧源坐标并对精确多项式：dense calibrated **p99 0.0299 px / max 0.0351 px**（含最后 16 列/8 行）、端到端 warp vs 浮点 PSNR **84.25 dB**；旧 coarse 8×6@38 为 p99 0.0366/max 0.0424/82.7 dB，仅作对照；oracle p99 0.0302/max 0.0338 px、PSNR 84.17 dB（2026-12-07 修正：标定拟合 ideal→observed，oracle 用 inverse radial；旧 0.0486/0.0643/84.8 作废）；identity 逐像素精确。合成 `make_mesh` 仅保留为 stage3 功能激励。生产靶标 15×8@32 在 512×256 上纵向恰好满幅（y 边距 0）；实际拍摄需保证靶标覆盖全高，若需留边距可用 @30（98 角点仍在，p99 0.0317/PSNR 84.08 dB，略低于 @32）。

## 4. 选型（按信心）

| 层级 | 方法 | 理由 |
|---|---|---|
| **高信心，直接进 RTL** | 坏点中值 + 列 NUC + 渐晕网格 + 逐路全局 g/o + 单次总映射（畸变存在时用 **mesh**）+ **双三次** + **硬缝/最优缝 LUT** | 本机 16 场景峰值 0.955–0.963、接缝 6.7–8.1 DN；单次 warp 明显优于两次；mesh 在畸变下 PSNR 52.8→57.2、接缝 32.9→7.6；RTL 可定点化 |
| **中高信心，离线标定 + 在线 LUT** | 相位相关粗配准 + ECC/全局平差精配准；64² 网格 LUT 吸收畸变/配准残差 | 相位 100% 成功；ECC 精度高但需置信度回退；mesh 资源 6–24 KB/路 |
| **显示/离线对照** | 线性/余弦羽化、多频段 Laplacian | 观感好但峰值/接缝在本任务不占优；多频段接缝阶跃 35 DN，淘汰 |
| **不做/下一版** | 直方图 CDF 匹配、逐像素 mesh、ORB 单独精配准、Lanczos 全阵列 | 改辐射度/存储爆炸/离群/资源过界 |

**一句话结论**：有信心的不是某个“高级融合”，而是 **“离线标定 → 一张总映射 → 双三次一次重采样 → 全局光度 → 硬缝/最优缝”** 这条链；高分辨率靠 16 路空间并行，高速度靠行缓存/多路并行，算法上最重要的取舍是**只插值一次 + 保点目标峰值**。

**当前证据等级**：§3.1–3.6 的主表多数使用已知真值仿射/畸变参数（oracle 上界），用于证明“模型/插值/融合的收益方向”；§3.7 的非 oracle 估计链路已跑通但 PSNR/接缝还没达到 oracle 水平。因此本文件是**选型与 RTL 方向**，不是“最终交付性能”；下一步先做非 oracle 的 phase+ECC+mesh 联合标定，再冻结 RTL 参数。

## 5. RTL 落地与资源

- 当前 `chain_top` 含坏点/列 NUC/渐晕/光度/整像素拼接+羽化（3.9K LUT、128 BRAM、8 DSP、100 MHz WNS -0.149）。
- 本轮已把 `vignette_correct`（64² 网格、双线性）与 `photometric_correct`（g/o）接进 `chain_top`：C02/C03/C05 60354/60354/59396 像素、0 错，C04/C06 各 244,800 像素全帧、0 错；两个模块各 131,072 像素 0 错。非恒等参数验收见 `design/unified_chain.md` 的“阶段一 RTL↔Python 逐位对齐”。综合：100 MHz 下 LUT 3954、FF 1171、BRAM 128、DSP 8，WNS **-0.149 ns（6 个失败端点）**，不称 100 MHz 时序收敛；50 MHz 板级工程 WNS **+7.096 ns**，已生成 `fpga/board_chain/proj/board_chain.runs/impl_1/board_top.bit`（SHA256 `a1344dde…eb4f`）。
- 两个 RTL 核已完成与独立 Python 定点模型的逐位对拍：`bicubic_shift.v` 9 组位形共 45,056 像素、`mesh_bilinear_lane.v` 512×256 全帧 131,072 像素，均 **0 错**（xsim 2025.2）；模型与向量见 `py/golden/hires_ref.py`、`py/golden/hires_export.py`。两者都支持整数/小数坐标、边界 clamp 和 signed 坐标；双三次覆盖负偏移、非精确 Q16 相位、FX=65535 的边界相位、IX=-2048 的 12-bit bx 回绕，并单列 512×16 全宽分数相位。
- **同步 ROM 修复已完成**：把 `pdata <= img[raddr]` 从带异步复位的 always 块拆到独立的 `always @(posedge clk)`，Vivado 才把它推断为 BRAM。双核合并（`fpga/hires_synth/hires_kernels_top.v`）早期（N=32、a=-0.5）route 后曾报告 LUT 1,890、FF 1,356、BRAM 128、DSP 18、50 MHz WNS +0.079 ns。**2026-12-07 在 S2-A（N=33）/S2-C（a=-0.75）后重测**：`u_bicubic` 886 LUT/1,158 FF/64 BRAM/6 DSP，`u_mesh` 3,162 LUT/199 FF/64 BRAM/12 DSP，全核 4,108 LUT/1,381 FF/128 BRAM/18 DSP；WNS **-2.091 ns（69 失败端点）**，关键路径是 `u_mesh` 的 `out_y→节点插值→raddr`。**S2-MESH-TIMING 后（2026-12-07 最终）**：`mesh_bilinear_lane.v` 改为 8 状态流水（节点地址→同步节点读→插值→clamp/基址→图像行等待→4-tap→双线性→推进，14 clk/px），运算表达式不变、结果逐位一致；`u_mesh` **2,766 LUT/330 FF/64 BRAM/16 DSP**，全核 **3,562 LUT/1,488 FF/128 BRAM/22 DSP**，50 MHz WNS **+2.211 ns** / WHS **+0.086 ns**（5,373 端点，0 失败），最差路径转为 bicubic 累加链（data 17.514 ns，slack +2.211）。旧 1,890/+0.079 是早期 mesh 结构的数字，已不适用。
- 2 路 bicubic 版板级 bitstream 已用 a=-0.75 核 + 中点硬缝重建：`fpga/board_hires/proj/board_hires.runs/impl_1/board_hires_top.bit`（9,730,780 bytes），LUT 2,678（logic 1,974 + LUTRAM 704）、FF 2,607、BRAM 128、DSP 5、50 MHz WNS **+6.552 ns** / WHS +0.052 ns、DRC 0 错；Stage-3 全帧对拍 **245,760 像素 0 错**（`EDGE_REPLICATE=0`，硬缝参考）。SHA256 `824a150fe04347e80a0c217707ec0d559d77c74d2e3f6b66937a939489bc2914`。旧 a=-0.5/羽化版本 `3c2bad97…` 作废。
- 2 路 bicubic 版 `hires_top` 的早期构建曾综合/实现（中间版本报告已被后续重建覆盖；`fpga/hires_synth/top_util.rpt`/`top_timing.rpt` 的 mtime 为 11:30，早于 S2-C 的 a=-0.75（16:48）与 S2-D，只作旧版记录；当前 2 路板级资源/时序以 16:59 的 board_hires **2,678 LUT / +6.552 ns** 为准）；当时功能仿真对 C05 参考仍有约 3 万像素不匹配。定位到根因不是 bicubic 核，而是 `stitch_rowbuf` 只有单行缓存、且没有反压：bicubic 连续输出下一行时会覆盖当前输出行，导致行序/像素混叠。已实现 `stitch_rowbuf_pp`（ping-pong 双行缓存 + 行有效计数），并用与 bicubic 移位一致的重建参考重跑：2 路 top 在 **59,396 像素上 0 错**。关键修复是 `row_count` 位宽从 8-bit 扩到 11-bit——8-bit 在 512 宽行上溢出，导致第二行没有切 bank、覆盖了第一行；这是之前 718/3 万错像素的根因。两个 kernel 单独也都是 0 错。100 MHz 不追。Stage-3 有序全帧校验又暴露并修复了 `stitch_rowbuf_pp` 的重复 ready（见 §8）。
- 4 路 2×2 演示：4×512×256 → 960×448；AF 预滤波重建后 8,684 LUT (6.45%)、3,196 FF、288/365 BRAM (78.90%)、27 DSP；BRAM 主要被 4 个静态帧 ROM 占用；50 MHz WNS +2.430 ns / WHS +0.065 ns，bitstream SHA256 `ad7e44f7…`。详见 `design/quad_results.md`。
- 4 路 total-map frame-replay（S2-G-lite，2026-12-07）：新增 `fpga/hires_synth/quad_totalmap_top.v`，把已验证的 2 路 `hires_totalmap_top` 实例化两次 + `vertical_stitch_pp`，输出 960×448；`tb_quad_totalmap_rtl` 2 帧 860,160 像素 0 错，仿真 9,006,462 clk/帧（50 MHz 下 180.13 ms ≈ 5.55 fps，frame-replay 节拍，不是 25 fps）。OOC 50 MHz：LUT 16,053（14,645 logic + 1,408 LUTRAM）/FF 5,804/BRAM 304 tiles（288 RAMB36+32 RAMB18，83.29%）/DSP 72，WNS +0.596 ns / WHS +0.086 ns（29,485 端点 0 失败，最差 `u_bot/u_r/wy0_r_reg→acc_reg[62]`），DRC 0 error；stage3 18/18（4,310,528 项），pytest 102。边界：无 streaming/3A/板上验证。
- 全尺寸 16 路：按每路 1.5–3K LUT、4–16 DSP 外推，30–50K LUT、64–256 DSP；IO/DDR3 是硬瓶颈，16 路真采不可行，只能少路真采 + 片内回放；4 pix/clk@105 MHz 是满速节拍，1 px/clk 需 419 MHz 不可达。

## 6. 边界

- 本机数据是 **Gehler 裁片合成的 2×2 阵列**，不是真实 4×4 传感器；真实镜头的畸变/视差/温漂未测。
- 配准/光度估计在离线 Python 上验证；RTL 只做固定映射/参数回放，不做在线估计。
- 峰值指标对目标是否正好落在缝上敏感；最差 0.81 说明固定缝会切目标，内容感知缝 LUT 是下一版必做。
- 全尺寸 16384²@25 fps、13.4 GB/s、真实 16 路同步与接口电气链路均未实现；不能把估算写成实测。

## 7. 复现命令

```powershell
cd G:\python-G\phd\photo\py
uv run python -m hiresbench.runner basic --scenes 8 --lane 256 --overlap 48 --seeds 2
uv run python -m hiresbench.runner registration --scenes 4 --lane 256 --overlap 96 --seeds 2
uv run python -m hiresbench.runner photometric --scenes 4 --lane 384 --overlap 64
uv run python -m hiresbench.runner misalign --scenes 3 --lane 256 --overlap 48
uv run python -m hiresbench.runner double --scenes 3 --lane 256 --overlap 48
uv run python -m hiresbench.runner mesh --scenes 3 --lane 256 --overlap 48
uv run python -m hiresbench.runner nonoracle --scenes 4 --lane 320 --overlap 128
uv run python -m hiresbench.runner end2end --scenes 6 --lane 256 --overlap 64
uv run pytest -q
```

RTL 对拍：`py/sim/run_all.ps1` 串联 stage-1/2/3；stage-3 为 `cd py && uv run python stage3_regress.py`（xsim 2025.2，18/18）。旧版文档中的“XSim `EXCEPTION_ACCESS_VIOLATION`”已随同步 ROM 修复消失，本轮 C02/C03/C05 也在 xsim 上重跑通过：60354/60354/59396 像素、0 错。

## 8. RTL↔Python 逐位对齐（2026-12-07）

阶段 2（配准/拼接）的现有 RTL 只覆盖固定映射的回放：`bicubic_shift → stitch_rowbuf_pp`，加上独立的 `mesh_bilinear_lane`。本轮为这三块建立逐位定点模型并做全帧有序对拍。

- 模型：`py/golden/hires_ref.py` 的 `cubic_w_rtl`（Q16、Keys cubic a=-0.75、64-bit 精确多项式、+2^33 舍入、算术右移 34）、`bicubic_shift_rtl`（16 tap、12-bit bx/by 截断、40-bit 权重选择、64-bit 累加、+32768 四舍五入）、`mesh_bilinear_lane_rtl`（Q8.8 节点、Q4/Q3 双线性、40-bit 中间量、8-bit 小数）和 `stitch_rowbuf_pp_rtl`（左/右/羽化、Q16 混合、0..65535 裁剪）。
- 向量：`py/golden/hires_export.py` → `py/data/stage3/`。双三次 9 组位形（负 IX/IY、Q16 分数、非精确 Q16 相位、FX=65535 边界相位、IX=-2048 的 12-bit bx 回绕）×64² 与 512×16 全宽；mesh 512×256（33² 节点含四边越界 clamp，另有 identity mesh 自检）；stitch 8×960（`EDGE_REPLICATE=0/1` 两种；S2-D 后权重表为中点硬缝，软羽化另存 `feather_w_soft.mem`）；hires 全链 960×256（L 恒等、R +3/+2 移位，硬缝）。
- 结果：`tb_bicubic_rtl` 45,056、`tb_mesh_rtl` 131,072、`tb_mesh_identity` 131,072、`tb_stitch_pp_rtl` 7,680、`tb_stitch_er_rtl` 7,680、`tb_hires_rtl` 245,760、`tb_vstitch_hard` 512，合计 **568,832 项检查 0 错**；`STAGE3_REGRESS_PASS 7/7`（2026-12-07 加入 identity mesh 与垂直硬缝，见 `py/sim/regress_stage3_7.log`；mesh 流水重排后复跑 `py/sim/regress_stage3_7_meshpipe.log` 仍 7/7）。stage-1 25/25（`regress_stage1_25_meshpipe.log`）、stage-2 5/5 未受影响；quad/unified 的 xsim smoke 仍通过（S1-C/S1-D 后 AE 保持 4096、FV 恒为 45）。
- 修复的真实 RTL 问题：`stitch_rowbuf_pp` 在 `l_x>=W-2` 时连续两列都置 `ready`；读者清掉第一次后，x=511 又把 `ready` 置回，行尾即用旧 `full_bank/row_y0` 再输出一遍同一行。旧 TB 按 `out_y` 取参考、且不校验输出顺序，重复行仍与同一参考行匹配，于是“118,792 px 0 错”实际是 2×59,396 的重复计数。修复为每行只置一次 ready（`row_marked`）；修复后有序全帧 960×256 通过，旧 tb_hires（C05 参考数据）的 `checked` 也从 118,792 回到 59,396（62×958），直接确认重复行消失。
- 第二轮审计又修复了两处：`hires_top` 的 `frame_end` 原来在输出第 254 行后触发（`l_y==255`），会丢整帧最后一行，改为 `row_done && out_y==255` 并加 `frame_run` 保持单周期 `start` 的帧使能；`stitch_rowbuf_pp` 在 `run=0` 时未清流水线，已清 `p_valid/t_r/lq_r/rq_r/wq_r` 并用 `run` 门控 RAM 写。TB 新增帧尾/多余输出检查与 12-bit bx 回绕位形。
- **S2-C 核对齐（2026-12-07）**：双三次核从 Catmull-Rom a=-0.5 改为 Keys cubic a=-0.75（OpenCV INTER_CUBIC）。`cub_w` 用 64-bit 精确多项式分子（w0=-3F(F-2^16)^2、w1=5F³−9F²·2^16+4·2^48、w2=−5F³+6F²·2^16+3F·2^32、w3=3F³−3F²·2^16，分母 4·2^32），加 2^33 后算术右移 34 位取整，消除旧 32-bit f²/f³ 截断。`tests/test_bicubic_weights.py`：全部 65,536 相位 vs 浮点 a=-0.75 最大 **0.5 LSB**、权重和误差 **≤2 LSB**；64×64 随机图 vs `cv2.INTER_CUBIC` 内部区域 PSNR **114.41 dB**、p99.9 与 max |Δ|=**1 DN**。参考向量已按新权重重导出，stage3 回归 **6/6**、568,320 项 0 错（`py/sim/regress_stage3_6_a075.log`），pytest **83 passed**。OOC 综合数字见 `fpga/hires_synth/util.rpt`/`timing.rpt`（本次重建后）。
- **S2-D 硬缝（2026-12-07）**：主链融合从中点线性羽化改为**中点硬缝**。水平：`hires_ref.hard_seam_weights(64)`（c<32→65536，c≥32→0）写入 `py/data/stage3/feather_w.mem` 与 `py/data/board/C05/feather_w.mem`，线性羽化另存 `feather_w_soft.mem` 作显示配置；重叠区 448..479 取左、480..959 取右，输出不再有混合值。垂直：`vertical_stitch_pp.v` 的 `wq_now` 改为 `(bot_y < VOVER/2) ? 65536 : 0`，VOVER=62 时输出行 193..223 取 top、224..254 取 bottom。新增 `tb_vstitch_hard`（512 项 0 错）与 `tests/test_hard_seam.py`；stage3 回归 **7/7**（568,832 项 0 错），stage1 **25/25**，pytest **85 passed**。board_hires/quad 重建后的资源/时序/SHA 见 §5。
- 共享该模块的 bitstream 已全部重建（数字为当前实现）：hires 板级 **参数化 stitch 后为 2,675 LUT / 2,606 FF / 128 BRAM / 5 DSP、WNS +6.547 / WHS +0.054、SHA256 `84fe60b5…`**（S2-C/S2-D 版 2,678/2,607、+6.552/+0.052、`824a150f…` 已作废）；hires_top 的旧报告 2,650 LUT / 2,489 FF、WNS +6.697 / WHS +0.086（mtime 11:30，早于 S2-C，不再引用）；hires kernels **S2-MESH-TIMING 后** 3,562 LUT / 1,488 FF / 128 BRAM / 22 DSP、WNS **+2.211** / WHS +0.086；quad 重建后 **8,684 LUT / 3,196 FF / 288 BRAM / 27 DSP、WNS +2.430 / WHS +0.065、SHA256 `ad7e44f7…`**（AF luma2x2 版；S2-D 硬缝旧版 `51222563…`、旧羽化 `a07d3cd8…` 作废）；unified **5,624 LUT / 2,072 FF / 128 BRAM / 12 DSP、WNS +2.548 / WHS +0.071、SHA256 `5c27ad03…`**（2026-12-07 21:58 含 AF 预滤波；旧 20:53 的 5,589/2,073/12、`63c5969a…` 与 6,491/2,164/128.5/17、`03039e15…` 均作废）；downstream **34,498 LUT / 10,769 FF / 352 BRAM / 31 DSP、WNS +1.067 / WHS +0.043、SHA256 `4ed529ba…`**（2026-12-07 21:58 Q4 质心版；旧 20:49 的 34,118/7,981/352/31、`5bea1d87…` 缺 Q4，14:28 的 35,146/8,057/36/`4eb4f070…` 因源列表不一致，均作废）。
- **S2-TOTALMAP 单次总映射（2026-12-07）**：新增 `mesh_bicubic_lane.v`（33×33 Q8.8 节点双线性→逐像素 Q8.8 源坐标；低 8 位相位查 4×256 Q16 Keys cubic a=-0.75 权重表→4×4 邻域 16-tap 累加；约 39 clk/px）与 2 路 `hires_totalmap_top.v`（960×256，overlap-64 中点硬缝）。`hires_ref.py` 新增 `mesh_coords_rtl`、`bicubic_weight_table`、`mesh_bicubic_lane_rtl`、`totalmap_top_rtl`；`hires_export.py` 导出 `mb_w0..w3.mem`、`mb_l/r_sx/sy.mem`、`ref_mesh_bicubic(_id).mem`、`ref_hires_totalmap.mem`。新增 `tb_mesh_bicubic_rtl`、`tb_mesh_bicubic_identity`、`tb_hires_totalmap_rtl`：stage3 **18/18（4,310,528 项 0 错）**，pytest **102 passed**，stage1 25/25、stage2 5/5。核级 vs `cv2.INTER_CUBIC` 用同一量化 Q8.8 坐标场（隔离权重误差）：natural lane PSNR **89.29 dB**、p99.9 4 DN、max 5 DN，说明 8-bit 相位足够。`py/tools/totalmap_e2e.py` 名义畸变：oracle e2e **61.79 dB / 接缝 5.52 DN / 峰值 1.007**，生产 dense 15×8@32 标定 **61.48 / 5.31 / 1.010**；旧 8×6@38 coarse 为 55.11 / **17.67** / 1.0037，接缝超 12 DN，仅保留为 `calibrated-coarse` 对照，不进入生产路径。OOC 50 MHz 资源/时序：**8,182 LUT（7,478 logic+704 LUTRAM）/2,863 FF/136 BRAM（128 RAMB36+16 RAMB18）/33 DSP，WNS +0.564 ns / WHS +0.086 ns（14,112 端点 0 失败；最差路径 `u_l/wy0_r_reg→acc_reg[63]` 19.430 ns）**，见 `fpga/hires_synth/totalmap_util.rpt`、`totalmap_timing.rpt`；层次 `u_l` 3,658 LUT/1,354 FF/64+8 BRAM/16 DSP，`u_r` 3,627/1,352/64+8/16，`u_stitch` 1,012/155/1。吞吐 [计算]：39 clk/px → 102.2 ms/帧 @50 MHz → 9.78 fps/路（2 路并行，960×256）。边界：2 路 + 4 路 frame-replay demo；4 路 streaming/在线估计未接。`start` 只在状态 0 被接受，控制器需用单周期脉冲或等待 `done`；若 `start` 持续为高，`frame_run` 在帧尾不会拉低、`stitch_rowbuf_pp` 不逐帧复位（2 路 total-map TB 为单帧；4 路 `tb_quad_totalmap_rtl` 已跑 2 帧 860,160 px，连续帧重启至少验证到 2 帧）。分辨率 >512×256 或改 N 需按 `S2-RES-SCALE` 重算 `out_x[9:0]`/`out_y[8:0]`/`raddr[17:0]` 与 clamp 位宽。复现：`cd py && uv run python -m tools.export_mesh_nodes --simulate 0.03 0.005 --check && uv run python -m tools.totalmap_e2e --mode all --check`（`--mode all` 只跑 oracle + 生产 dense calibrated，不含 coarse；旧靶标对照用 `uv run python -m tools.totalmap_e2e --mode calibrated-coarse`，该模式 `--check` 会因接缝 17.67 DN 而失败，属预期）。本轮日志：`py/sim/export_mesh_dense.log`、`py/sim/totalmap_e2e_dense.log`/`.json`、`py/sim/pytest_dense_calib.log`、`py/sim/regress_stage3_10_dense_calib.log`。
- **S2-G-lite 4 路 frame-replay（2026-12-07）**：新增 `fpga/hires_synth/quad_totalmap_top.v`，两次例化已验证的 `hires_totalmap_top`（共 4 条 `mesh_bicubic_lane` + 2 个水平硬缝）再加 `vertical_stitch_pp`，输出 960×448；两排的 row 255 在进垂直缝前 gating，下排在上排输出行 195 时启动。`hires_ref.quad_totalmap_rtl` 用 `concat(top[:224], bot[31:])` 镜像 RTL（不要把 `vertical_stitch_hard_rtl` 直接用于 255 行 bot）。向量新增 `laneBL/laneBR.mem`、`mb_bl/br_sx/sy.mem`、`ref_quad_totalmap.mem`（430,080 项）。`tb_quad_totalmap_rtl` 2 帧 860,160 像素 0 错；实测 9,006,462 clk/帧（50 MHz 180.13 ms ≈ 5.55 fps）。stage3 **18/18**（4,310,528 项 0 错），pytest **102**，stage1 25/25、stage2 5/5。50 MHz OOC：LUT 16,053（14,645 logic+1,408 LUTRAM）/FF 5,804/BRAM 304 tiles（288 RAMB36+32 RAMB18，83.29%）/DSP 72，WNS **+0.596 ns** / WHS +0.086 ns（29,485 端点 0 失败），DRC 0 error。边界：frame-replay，不是 streaming/25 fps；未接 3A、未上板。
- 边界：RTL 仍是固定映射/整像素 bicubic 回放与 2 路 mesh→bicubic total-map；在线 phase/ECC 估计、双三次与 mesh 并进 4 路主链、16 路全尺寸都不在本轮。未上板，只声明仿真/综合/实现。

## 9. S2-RES-SCALE / S2-REG-REPLAY / 参数化 stitch（2026-12-07 收口）

- **分辨率缩放规则冻结**（`py/golden/scaling.py`、`py/tools/res_scale_check.py`）：lane 缩放 `SX/SY` 取 2 的幂，网格 `NX/NY=ceil(W/SX)+1`，水平 overlap `OVERLAP=even(clamp(W//32,64,128))`，垂直 `VOVER=OVERLAP-2`；坐标位宽按 `ceil(log2(W*SX))`。4096² 输入 → `SX=SY=64`、33×33 节点变 **65×65@64**、overlap **128**、VOVER **126**、13-bit 坐标、输出 8064×8064。4096² JSON 名义畸变 dense 标定 p99 **0.0720 px** / max **0.0869 px**（demo 512×256 为 0.0299/0.0351）。
- **RTL 参数化**：`mesh_bilinear_lane`/`mesh_bicubic_lane`/`stitch_rowbuf_pp`/`vertical_stitch_pp` 的 NX/NY、SHIFT、地址/坐标/累加位宽全部参数化；demo 参数下逐位结果不变（stage3 向量仍通过）。`hires_top` 仍 `.H(256)`、`hires_kernels` `.NX(33)`；4 路 total-map 顶层为参数透传。
- **板级 rebuild**（参数化 stitch 后）：`fpga/board_hires/proj/board_hires.runs/impl_1/board_hires_top.bit`，LUT **2,675** / FF **2,606** / BRAM **128** / DSP **5**，50 MHz WNS **+6.547 ns** / WHS **+0.054 ns**，DRC 0；SHA256 `84fe60b526c0f3147268d16debb6f1770d45e7b09fd4533a2fa07780dc12596a`。旧 `824a150f…`（2,678/2,607/128/5、+6.552/+0.052）作废。
- **S2-REG-REPLAY（离线配准回放）**：`py/tools/export_registration.py` 从相位相关/ECC 估计生成 `registration.json` 与 `reg_params.vh`（S=-M[:,2]，IX/IY/FX/FY，snap 容差）；C05 估计 phase (2.951571, 1.999928)、ECC (3.012908, 1.997502)，snap 后 (3,2,0,0)，raw 分数 (2,1,62362,65531)。新增 `tb_hires_reg_rtl`/`tb_hires_totalmap_reg_rtl` 覆盖 snapped 与 `-d REG_FRAC` 非零 FX/FY，245,760 px 0 错。**边界**：参数离线估计/冻结，RTL 不做在线估计。
