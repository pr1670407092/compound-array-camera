# 亿级像素微弱目标检测/跟踪基准：8 种方法实测

本文件由 `py/trackbench` 自动生成。所有数字均来自本次实际运行；未运行的项明确标注为 skipped / n/a。

## 1. 运行配置

- 背景数：4（Gehler-Shi `datasets/raw/gehler_shi/png`）
- 序列：16 帧，评估帧 9..15（共 7 帧/序列）
- SNR：4；种子：0
- 检测阈值：Pfa=1e-05/像素；粗 ROI 两级 Pfa=0.01 / 0.0001
- 匹配半径：2.0 px；无 oracle 阈值，全部由噪声帧标定

## 2. 背景与数据变换

| 背景 | 文件位深/模式 | 换算 | 原始 8-bit max | 12-bit max | 12-bit p99 | clutter sigma (LSB) |
|---|---|---:|---:|---:|---:|---:|
| 8D5U5524 | 16-bit RGB via cv2, 1-99% stretch | x0.0624857 | 3455 | 4095 | 4094.9 | 777.9 |
| IMG_0408 | 16-bit RGB via cv2, 1-99% stretch | x0.0624857 | 3569 | 4095 | 4095.0 | 637.5 |
| IMG_0615 | 16-bit RGB via cv2, 1-99% stretch | x0.0624857 | 1270 | 4095 | 4094.9 | 1055.5 |
| IMG_0903 | 16-bit RGB via cv2, 1-99% stretch | x0.0624857 | 2064 | 4095 | 4094.9 | 893.0 |

说明：本仓库中的 Gehler-Shi PNG 是 8-bit 文件，存放 12-bit 线性信号的高 8 位（与 `cache4/*.npy` 对比，相关系数 0.96、比值约 256），因此采用 `x12 = x8 * 256`，即请求中 `x12 = x16 * 4095/65535` 的 8-bit 等价形式。若遇到真正 16-bit PNG，代码会自动使用 4095/65535。

目标峰值幅度 = SNR × clutter sigma，其中 clutter sigma 是噪声-only 帧的**空间标准差**（包含背景杂波与传感器噪声）。若改用暗像素的时域 read-noise sigma（约 3–4 LSB），所有目标都会远低于背景杂波，SNR 2–10 的曲线将没有区分度。传感器模型仍使用 read noise 4 LSB、Poisson 散粒噪声、1% 列 FPN、2 LSB 列偏置、0.1% 坏点、12-bit 量化。

## 3. 方法表

| key | 方法 | 类别 | 说明 |
|---|---|---|---|
| `raw_thresh` | raw_thresh | pixel | Global threshold on the raw 12-bit frame |
| `tophat` | tophat | morphology | 9x9 grey-opening top-hat |
| `temporal_median` | temporal_median | temporal | Causal 9-frame temporal median subtraction |
| `frame_diff` | frame_diff | temporal | Globally registered frame difference |
| `matched` | matched | filter | Zero-mean Gaussian matched filter, sigma=1.0 |
| `coarse_roi_fine` | coarse_roi_fine | two-stage | Top-hat Pfa 1e-2 / 32x32 ROI / matched Pfa 1e-4 |
| `tbd_dp` | tbd_dp | track-before-detect | DP-TBD, 5 frames, 9 integer velocity hypotheses |
| `compressed_tophat` | compressed_tophat | compression | JPEG 2000 12-bit 4:1 (5.333:1 uint16) + top-hat |

## 4. 标定阈值（每个背景单独标定）

| 背景 | raw | tophat | temporal | diff | matched | coarse s1 | coarse s2 | DP | compressed |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 8D5U5524 | 4095.0 | 4088.0 | 3109.0 | 872.2 | 5925.9 | 2822.0 | 6306.0 | 20279.0 | 4048.7 |
| IMG_0408 | 4095.0 | 4037.0 | 2885.0 | 843.3 | 5908.2 | 939.0 | 6434.9 | 20199.0 | 4033.5 |
| IMG_0615 | 4095.0 | 3938.0 | 2214.0 | 849.2 | 4457.8 | 648.0 | 4708.6 | 20250.0 | 3935.2 |
| IMG_0903 | 4095.0 | 3412.0 | 732.0 | 849.2 | 1922.1 | 245.0 | 2259.5 | 17781.0 | 3406.5 |

## 5. 检测结果

### 5.1 Pd（固定标定阈值）

| 方法 | SNR 4 |
|---|---:|
| raw_thresh | 0.000 |
| tophat | 0.105 |
| temporal_median | 0.455 |
| frame_diff | 0.847 |
| matched | 0.433 |
| coarse_roi_fine | 0.404 |
| tbd_dp | 0.015 |
| compressed_tophat | 0.105 |

### 5.2 虚警/帧（同一工作点）

| 方法 | SNR 4 |
|---|---:|
| raw_thresh | 0.00 |
| tophat | 1.57 |
| temporal_median | 2.68 |
| frame_diff | 2.82 |
| matched | 1.29 |
| coarse_roi_fine | 5.11 |
| tbd_dp | 1.32 |
| compressed_tophat | 1.93 |

### 5.3 质心 RMSE（px，仅匹配上的检测）

| 方法 | SNR 4 |
|---|---:|
| raw_thresh | n/a |
| tophat | 0.504 |
| temporal_median | 0.315 |
| frame_diff | 0.848 |
| matched | 0.182 |
| coarse_roi_fine | 0.192 |
| tbd_dp | 0.736 |
| compressed_tophat | 0.469 |

### 5.4 ROC AUC（FA/frame 0–cap，阈值扫描）

| 方法 | SNR 4 |
|---|---:|
| raw_thresh | 0.022 |
| tophat | 0.269 |
| temporal_median | 0.752 |
| frame_diff | 0.963 |
| matched | 0.660 |
| coarse_roi_fine | 0.477 |
| tbd_dp | 0.240 |
| compressed_tophat | 0.267 |

ROC 的 FA 轴截断到 min(100, 各 SNR 下所有方法的最大 FA) per frame；本次 cap 取值：[100.0]。

### 5.5 粗 ROI 方法各阶段候选数/帧

| 背景 | stage1 像素 | stage2 连通域 | stage3 ROI | stage4 检测 |
|---|---:|---:|---:|---:|
| all (pooled) | 2711.8 | 518.4 | 518.4 | 9.1 |

## 6. 跟踪（最佳检测方法）

最佳方法：`frame_diff`（按 SNR 4/6 的平均 Pd，FA/frame ≤ 1 优先）。

| SNR | 覆盖率 | 假航迹数 | ID 切换 | 确认航迹数 | 平均航迹长度 | 序列数 |
|---:|---:|---:|---:|---:|---:|---:|
| 4 | 0.615 | 11 | 0 | 46 | 6.0 | 4 |

## 7. 压缩影响

| 背景 | 实测压缩比（vs 12-bit） | vs uint16 | 12-bit PSNR (dB) | RMSE (LSB) |
|---|---:|---:|---:|---:|
| 8D5U5524 | 4.01 | 5.34 | 34.50 | 77.13 |
| IMG_0408 | 4.01 | 5.34 | 53.21 | 8.95 |
| IMG_0615 | 4.01 | 5.35 | 52.16 | 10.10 |
| IMG_0903 | 4.01 | 5.34 | 54.15 | 8.03 |

## 8. Caveats（务必阅读）

1. **数据位深**：仓库内 Gehler-Shi PNG 实际是 8-bit，保存 12-bit 信号的高 8 位，因此使用 `x8 * 256` 还原到 12-bit；这不是请求中假设的 16-bit 文件。
2. **SNR 定义**：目标峰值 = SNR × 噪声-only 帧的空间标准差（clutter-referenced）。这包含背景杂波；若用 read noise 4 LSB 作为 sigma，目标会全部淹没在背景里，曲线无区分度。报告同时给出 read noise/Poisson/FPN/坏点的仿真参数。
3. **坏点**：0.1% 坏点建模为 stuck-at-0（死像素）。热像素需要第 1 阶段坏点校正，本基准的 8 个方法都不含该预处理；用热像素会让所有方法在 Pfa=1e-5 下阈值被顶到 4095，结果退化。
4. **背景运动**：合成背景为 0.2 px/帧的全局平移；frame_diff 用前几帧梯度法估计一个全局平移量（非 oracle），再用于整段序列。
5. **DP-TBD**：9 个整数速度假设 {-1,0,1}²，5 帧因果滑窗；目标速度 0.3–1.5 px/帧，整数速度失配会损失部分得分。
6. **ROC 定义**：候选为分数图局部极大值；目标分数取真值 5×5 窗内最大值；虚警候选为距所有真值 >2 px 的局部极大值。AUC 在 FA/frame 0–cap 上积分，cap 见 5.4 节。
7. **8 阶段流水线范围**：本基准覆盖文章中的背景抑制/检测（top-hat、时域中值、帧差、匹配滤波、CFAR 式阈值、粗 ROI + 精检测、DP-TBD）与压缩链路；第 1 阶段坏点/NUC 校正、第 3 阶段去噪、第 7 阶段 CNN 精分类、第 8 阶段亚像素/量化没有作为独立方法实现。它们不是“忘了加”，而是本轮 benchmark 的可控范围；坏点和 FPN 作为传感器损伤被注入，用来暴露缺少这些阶段的代价。
8. **运行裁剪**：若本次运行使用了 `--quick` 或减少帧/种子，报告 meta 中的 `n_frames`/`snrs`/`seeds` 会如实反映；未运行的压缩方法标注为 skipped。

运行耗时：23.5 s；calibration 12.8 s，sequences 10.1 s。
