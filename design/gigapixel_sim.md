# 16 图全流程与 1 GP 压缩对比（2026-12-05）

## 现有 py 仿真与数据

- `py/hiresbench`：已有的阵列相机矫正/拼接实验框架，支持 `ArrayConfig(grid_x, grid_y, lane_w, lane_h, overlap)`，默认 2×2；包含传感器/光度注入、坏点/列 NUC/渐晕/光度校正、仿射/网格配准、硬拼/羽化/多频段融合、PSNR/SSIM/接缝/目标保持指标。
- `py/golden`：2 路校正链与 C01–C10 合成用例；`py/a3bench`：3A 方法与公开集；`py/RealMFF` 只有 `imageA/001_A.png` 与 `Fusion/001_F.png` 两个样例。
- 数据集：`datasets/raw/gehler_shi/png` 568 张（2041×1359），`datasets/raw/hci4d` 3 场景 × 81 视角（512×512，另有深度/视差），`datasets/raw/real_mff` 为 57 MB rar 包；`py/RealMFF` 只解出 `001_A.png` 与 `001_F.png` 两个样例，未解全 30 场景。
- 现有测试：`py/tests/test_hiresbench.py` 覆盖 2×2 的配准/拼接/光度；`py/tests/test_chain.py` 覆盖 2 路 golden；新增 `test_gigapixelbench.py` 覆盖 4×4 + 1 GP 压缩的小尺寸端到端。
- HCI/Real-MFF 是**光场多视角**（同一场景的微小视差），不是空间相邻的拼接块；适合做配准/3A/视差实验，但不适合作为“16 块空间拼图”的无缝 ground truth。16 图空间拼接用 Gehler 大图切 16 个重叠 lane，ground truth 已知。

## 新增 `py/gigapixelbench`

- `pipeline.py`：
  - `run_stitch(lane, overlap, grid=4, ...)`：Gehler 图 → 4×4 重叠 lane → 传感器/光度注入 → 逐 lane 校正 → 羽化拼接 → 与 ground truth 对比。
  - `build_gp_canvas(...)`：把 16 图拼接结果平铺成 1 GP 画布（默认 32000² = 1.024 GP），加传感器噪声与已知高斯目标，供压缩测试。
- `compression.py`：按 4096² tile 做 JPEG 2000 代理编码（JPEG XS 的低延迟/帧内特性近似），支持 2:1/3:1/4:1；统计实际码率、PSNR、SSIM、平均/最大误差、目标局部对比度保持；输出 `compress_compare.png`。
- `run.py`：一条命令跑完整链路。
- `tests/test_gigapixelbench.py`：小尺寸端到端测试。

## 运行

```powershell
cd G:/python-G/phd/photo/py
uv run python -m gigapixelbench.run --lane 2048 --overlap 64 --grid 4 --side 32000 --tile 4096 --noise 6 --ratios 2,3,4 --outdir data/gigapixelbench
# 12-bit 等效 4:1：uint16 容器目标 5.333（3:1 用 4.0）
uv run python -m gigapixelbench.run --lane 2048 --overlap 64 --grid 4 --side 32000 --tile 4096 --noise 6 --ratios 5.333 --outdir data/gigapixelbench/r5333
```

- 16 图全流程：4×4、每 lane 2048²、overlap 64 → 8000²（64 MP）拼接画布；这是为控制内存/时间做的缩放版，pipeline 对 lane 尺寸参数化。
- 1 GP 压缩画布：把 8000² 拼接结果平铺 4×4 到 32000²（1.024 GP），加 σ=6 LSB 噪声与 24 个 +900 LSB 高斯目标；压缩按 4096² tile 独立进行。
- 严格全 1 GP 的 16 路 lane 拼接需要 8192²/lane 和 memmap/分块；当前脚本的 1 GP 部分只替换了“压缩画布”，拼接部分仍是 64 MP 缩放版，报告时需注明。

## 指标

- `psnr/ssim`：拼接输出 vs ground truth（边缘 4 px 掩掉）。
- `seam_step/seam_pct`：相邻 lane 接缝处的均值跳变。
- `peak`：已知点目标在拼接后的峰值保持。
- 压缩：`ratio_actual`（raw/compressed）、`psnr`、`ssim`、`mean_abs`、`max_err`、`peak_ratio`（目标局部对比度压缩后/前）。

## 结果（16 图拼接，8000²）

- 4×4、每 lane 2048²、overlap 64 → 8000×8000（64 MP）。
- PSNR **61.93 dB（16-bit 容器）**，折合 12-bit 约 **37.85 dB**；SSIM 0.99705（按 16-bit 常数，数值偏高，作相对参考）；接缝均值跳变 **3.76 LSB（1.52%）**。
- 点目标峰值保持 0.075：目标 sigma 只有 0.7–1.2 px，经过 lane 重采样/校正后峰值被平滑，这个指标对亚像素点目标偏严；看压缩对目标的影响应看下面的 `peak_ratio`（同一压缩前后对比）。

## 1 GP 压缩结果（32000² = 1.024 GP，64 个 4096² tile）

压缩比口径：画布是 uint16 容器、12-bit 数据；同一个目标比在 16-bit 容器里要乘 4/3 才是 12-bit packed 的等效比。早期 16-bit 目标 2/3/4 实际只对应 12-bit 1.5/2.25/3.0，所以旧表里的“4:1”其实是 12-bit 3:1。下表按 12-bit 口径重算，并补跑 16-bit 目标 5.333（`r5333/`）。

| 12-bit 目标 | 实际比(12-bit) | PSNR12 | 平均误差 | 最大误差 | 目标对比度保持 | 1 GP@25fps 码率 |
|---:|---:|---:|---:|---:|---:|---:|
| 2:1 | **2.331:1（无损上限）** | ∞ | 0 | 0 | 1.0000 | 131.8 Gbit/s |
| 3:1 | **3.000:1** | **72.27 dB** | **0.71 LSB** | **8 LSB** | **0.99977** | 102.4 Gbit/s |
| 4:1 | **4.000:1** | **67.68 dB** | **1.31 LSB** | **11 LSB** | **0.99963** | 76.8 Gbit/s |

- 2:1：画布无损码率是 2.331:1，2:1 目标直接落在无损，逐像素相同；码率约 131.8 Gbit/s，单口 100G 不够。
- 3:1：平均 0.71 LSB、最大 8 LSB、PSNR12 72.27 dB，目标对比度保持 99.98%；102.4 Gbit/s 略高于 100G 有效载荷（约 96 Gbit/s），工程上要 2×100G 或 400G。
- 4:1：平均 1.31 LSB、最大 11 LSB、PSNR12 67.68 dB，目标对比度保持 99.96%；76.8 Gbit/s 能进单口 100G（约 80% 利用率）。
- 无损对照（codecbench）：JPEG-LS 2.314:1（约 132.8 Gbit/s）、FFV1 2.350:1（约 130.7 Gbit/s）、JPEG 2000 lossless 2.331:1（约 131.8 Gbit/s）；都超过单口 100G。
- 可见对比：`py/data/gigapixelbench/compare_12bit_visible.png`；原始指标：`compress_metrics.json`、`r5333/compress_metrics.json`、`codecbench/gp/results.json`。
- 拼接 16 图：8000²，PSNR 61.93 dB(16-bit) ≈37.85 dB(12-bit)，SSIM 0.997，接缝跳变 3.76 LSB（1.52%）。

## JPEG XS 文献口径（不是本地 JPEG 2000 代理）

- 4:1 是码率比，不是分辨率比；1.024 GP 仍是 1.024 GP。12-bit raw/Bayer 的 4:1 = **3 bpp**；12-bit RGB 4:4:4 的 4:1 = 9 bpp。Bayer 应先压 raw，再去马赛克/拼接。
- 委员会 raw-Bayer 测试（20 张 8288×5520、14-bit，Light/Main/HighBayer）在 3 bpp 的 raw 域 PSNR 约 **54.5/56.8/58 dB**，折合 12-bit RMSE 约 **5–8 LSB**；4 bpp 约 60.5–63 dB；2 bpp 约 49.5–52.8 dB；1.5 bpp 约 46.5–50 dB；6 bpp（12-bit 2:1）已超出公开曲线，接近无损。
- 8-bit 4:4:4 的委员会 RD 曲线在 4:1（6 bpp）为 **34.9–53.7 dB**（纹理 Tools vs 平滑 Alexa），内容差异远大于档位差异。
- “视觉无损”由 ISO/IEC 29170-2 闪烁测试定义：典型 2:1–6:1，硬内容要 9–13 bpp（约 1.5–2.2:1）；它是观察者阈值，不是最大误差约束，标准没有给出 max-error/SSIM 表。
- 机器视觉证据：工业 CT 中 SNR<5 的目标压缩后不可识别，q≥50 时多数表面偏差 <0.1 voxel；JPEG 质心位移可到 0.2 px；乳腺 1 mm 低对比盘在 J2K 30:1 显著退化。结论：4:1 适合全景传输/预筛，计量 ROI 与最终判定应保留 raw 或数学无损，并用本任务缺陷集做 raw-vs-compressed ROC/召回验证。
- 硬件延迟：1 级垂直 DWT 约 13 行、2 级约 29 行，vendor IP 亚毫秒；1 GP 25 fps 的 raw 码率是 307.2 Gbit/s，4:1=76.8、3:1=102.4、2:1=153.6 Gbit/s。
- 主要来源：
  - https://jpeg.org/jpegxs/
  - https://doi.org/10.1109/JPROC.2021.3080916
  - https://ds.jpeg.org/documents/jpegxs/wg1n100275-096-COM-JPEG_XS_in-depth_series_raw_image_compression.pdf
  - https://infoscience.epfl.ch/bitstreams/bd646722-20d0-4404-86ec-9dae63fd845a/download
  - https://doi.org/10.58286/30716
  - https://doi.org/10.5194/isprsannals-II-5-235-2014
  - https://doi.org/10.1007/s10278-003-1728-x

## 结论

- 对这套内容，**2:1 是“免费”的（无损上限 2.33:1）**；3:1 平均 0.71 LSB、4:1 平均 1.31 LSB，都还是视觉无损级别。但 3:1 的 102.4 Gbit/s 进不了单口 100G，4:1 的 76.8 Gbit/s 才能进单口 100G。
- 文献的 JPEG XS 4:1（3 bpp）在 raw Bayer 上约 54.5–58 dB / 5–8 LSB RMSE，比本地 JPEG 2000 代理的 67.7 dB 更保守；本地数字只能做管线 sanity，不是 JPEG XS 证据。
- “视觉无损”不等于“测量无损”；4:1 用于全景/预筛，计量/弱目标 ROI 保留 raw 或数学无损；最终用缺陷集 ROC/召回验证。
- 8:1 的早期 1024² 压力测试（未在本次 1 GP 保存输出中复核）出现平均 2.7 LSB/最大 18 LSB（12-bit），明显大于 4:1；不要把它当无损。

## 代码与运行

- `py/gigapixelbench/pipeline.py`：16 图 4×4、传感器/光度注入、校正、羽化拼接、1 GP 画布构造。
- `py/gigapixelbench/compression.py`：2/3/4:1 tile 压缩与指标。
- `py/gigapixelbench/run.py`：一条命令全流程；`report.py`/`visualize.py` 出表和图。
- 测试：`py/tests/test_gigapixelbench.py`；全量 `pytest` 29 passed。

```powershell
cd G:/python-G/phd/photo/py
uv run python -m gigapixelbench.run --lane 2048 --overlap 64 --grid 4 --side 32000 --tile 4096 --noise 6 --ratios 2,3,4 --outdir data/gigapixelbench
# 12-bit 等效 4:1：uint16 容器目标 5.333（3:1 用 4.0）
uv run python -m gigapixelbench.run --lane 2048 --overlap 64 --grid 4 --side 32000 --tile 4096 --noise 6 --ratios 5.333 --outdir data/gigapixelbench/r5333
```

## 口径

- 1 GP 画布由 16 图拼接结果（8000²）平铺 4×4 并加 σ=6 LSB 噪声/目标构成，不是真实 1 GP 传感器一次曝光；16 路全 1 GP 拼接需要 8192²/lane + memmap/分块，代码参数化但本次未跑。
- 压缩用 JPEG 2000 代理（16-bit、帧内小波），不是真正的 JPEG XS；比值/趋势可参考，最终需用 JPEG XS 编码器在真实缺陷集上复核。
- 表内比例是 **12-bit packed 口径**；uint16 容器里的 16-bit 目标要乘 4/3 才是 12-bit 等效比，旧表“4:1”实为 12-bit 3:1，已用 `r5333/` 补跑修正。
