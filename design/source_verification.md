# 12 阶段调研来源核对（2026-12-05，代理开启后重试）

本文件是代理开启后对 `docs/06_target_tracking.html` 和板卡/成本调研的**逐条来源核对**。结论：不是“访问不到”，74 个 arXiv 编号全部能解析；问题是有 7 条标签/年份/指标需要修正，3 组工业指标查不到来源，板卡价格/交期需要更新。

## 1. 学术引用核对

74 个 arXiv ID 全部解析成功，没有 404/撤稿。大部分标题与用途匹配；需要修正的如下。

| ID | 原说法 | 核对结果 | 处理 |
|---|---|---|---|
| 2606.19813 | TIDY：RAW 域去噪 | 论文是**热红外图像去噪**（小波域熵 + 方向条纹指数，约 34 Hz），标题/摘要没有 “RAW” | 保留论文，但不要写 “RAW 去噪”；改“热红外去噪” |
| 2609.00666 | DGNet/ADGNet 双文本引导 | 只有 DGNet，没有 ADGNet | 删掉 ADGNet |
| 2612.01224 | CCSDS 123 的 2026 论文 | 该编号对应 2024 年论文/实现 | 引用年份改为 2024 |
| 2604.21435 | UHR-DETR 自适应 slicing | 论文存在，但不是 “slicing” 方法 | 不要写 “slicing”；改“超高分辨率检测” |
| 2611.04623 | PnP-PDA 用于红外 | 论文是 RGB/高光谱 RPCA，没有红外实验 | 红外用途只能写“可类比”，不能写“已验证” |
| 2611.18671 | STI 背景减除方法 | 是时空切片**表示**论文，BS 只是两个试点之一 | 不要写成“专用 BS 方法” |
| 2605.24831 | YOLO26 小目标专用 | 是 YOLO26 vs YOLOv8 的通用架构基准（VOC+VisDrone） | 不要写“小目标专用” |

可直接引用的代表：LCMamNet 2607.24184、CNSF 2609.16054、LiAM-SAM 2609.28078、JPEG XS raw 2607.12636、UniISP 2605.07359、Two-Stage 2512.05171、Radon PSF 2609.06929、HGSQ 2609.13306、FoveaDet 2611.15579、DP-TBD 2512.11170、PMBM+Gibbs 2604.24010、BindAdapt 2611.38995、VQ-LIC 2609.29727、检测驱动缩减 2610.12182 等。

## 2. 板卡、价格、交期

| 项 | 核对结果 |
|---|---|
| Alveo V80 | XCV80，32 GB HBM2e / 820 GB/s，10,848 DSP，4×QSFP56 200G，**Gen4 x16 或 2×Gen5 x8**（不是 Gen5 x16），190 W。MSRP $9,495 是首发价；Digi-Key 现价 **$10,643.90，0 库存，24 周**。 |
| Alveo U55C | XCU55，16 GB HBM2 / 460 GB/s，9,024 DSP，2×QSFP28 共 200G，115 W。$4,747 已过时；现价 **$5,546.87，30 周**。 |
| VPK180 | XCVP1802，14,352 DSP，12 GB LPDDR4，6×QSFP-DD 400G；AMD 价 $17,995，Digi-Key **$20,362.65**。 |
| VEK280 | XCVE2802，304 AIE-ML，1,312 DSP，12 GB LPDDR4，228 TOPS INT8；AMD 价 $6,995，Digi-Key **$7,722**。 |
| VHK158 | 评估套件已停产；AMD 没给停产日期，2026 年页面才出现 Discontinued。只确认套件停产，不代表 VH1582 硅片停产。 |
| Alveo U280 | EOL/404 确认；Digi-Key 三个料号都标 Obsolete、0 库存。 |
| 16×CXP-12 单板 | **没有**。市面最大 8 link；16 台 4-lane 相机 = 64 link，需要 8 块 8-link 板或定制 64-lane 板。 |
| Kaya Komodo III Octo | 8×CXP-12、100 Gbit/s 聚合、4 GB DDR4、PCIe 3.0 x16、33 W；价格 $4k–8k **无公开来源，需询价**。 |
| Euresys Coaxlink Octo | 8×CXP-12、8 GB、PCIe 4.0 x8、24.3 W；价格需询价。 |

补充漏掉的选项：

- **CoaXPress-over-Fiber (CoF)**：长距离/远程相机头；Kaya Predator II CoF、Euresys Coaxlink QSFP28。
- **Kaya FMC II CoaXPress 12G**：4×CXP-12 的 FMC 卡，带 CXP FPGA IP，适合直接插边缘 FPGA；只有 4 link。
- **Teledyne DALSA Xtium2-CXP PX8**：4×CXP-12、PCIe Gen3 x8、2 GB 缓冲；比 8-link 板便宜。
- **BitFlow Cyton CXP4 / Claxon CXP4**：4-link 采集卡。
- **Euresys Coaxlink Quad CXP-12 Value**：低成本 4-link 板。
- **MikroTik CRS504-4XQ-IN**：4×100G，<45 W，$699–800；**CRS804-4DDQ**：4×400G，$1,295 目录/约 $1,100 街价。比企业级交换机便宜很多。

## 3. 标准与已部署系统

- **CCSDS 123.0-B-2**：标准本身不规定 285 MSamples/s；这个数字来自 KCU105 实现论文。6 引擎是 **1590 MSamples/s（25.44 Gb/s）**，不是 6×285=1710。标准免费（2019-02），另有 CCSDS 121.0-B-3（2020-08，无损）和 122.0-B-2（含 3D 扩展）。
- **JPEG XS**：官方典型压缩比可到 10:1，intoPIX 说 2:1–15:1；原写 “2–6:1” 偏窄。亚毫秒延迟成立（intoPIX 0.1 ms @4K）。“Vanguard FPGA IP” **查不到来源**，删掉；FPGA IP 确认的是 intoPIX。
- **ZTF**：读出 **10 s**，16 颗 e2v 6k×6k CCD（不是 wafer-scale）；47 平方度、600 MP 正确。
- **LSST/Rubin**：2 s 是并行读出设计值；当前优化读出约 **3 s**（arXiv:2606.31806）。
- **WAMI/ARGUS-IS**：1.8 GP、368×5 MP 相机、约 39 km² 视场可核实；“15 cm GSD、>12 Hz、>40 km²” **查不到来源**，不要写成实测。
- **KBMOD**：2021 论文没有 “11 帧/300 s、Jetson Xavier NX、43 s” 这些数字；标为未核实。
- **SMR-JPDA**：Crossref/arXiv 没找到匹配论文；“0.051 s/帧、SpotGEO/NEOSSat” 标为未核实。

## 4. 对 docs 的修改清单

1. 06 页：ZTF 8 s→10 s；“wafer-scale CCD”→16×6k×6k；LSST 2 s→当前 3 s；WAMI 15 cm/>12 Hz/>40 km² 改为“1.8 GP/368 相机/约 39 km²；15 cm 与 12 Hz 未核实”；KBMOD 43 s 和 SMR-JPDA 0.051 s 标未核实；JPEG XS 2–6:1→2:1–15:1；CCSDS 6×285→1590 MSamples/s；删 Vanguard。
2. 01/板卡页：V80 现价 $10,643.90/24 周，U55C $5,546.87/30 周，VPK180 $20,362.65，VEK280 $7,722；V80 写 “Gen4 x16 或 2×Gen5 x8”；“16×CXP-12 单板”写“无，最大 8 link”。
3. 补 CoF、Kaya FMC II 4×CXP-12、Teledyne Xtium2-CXP PX8、BitFlow、Euresys Quad Value、CCSDS 121.0-B-3、MikroTik CRS504/CRS804。
4. 与 P1 结果对齐：阶段 4 的 ROI 预算按 `design/downstream_results.md` 的实测曲线写，不再用“1k–10k ROI 一定成立”的假设。

## 5. 仍待询价/复现

- 待询价：Kaya Octo、Euresys Octo、45–50 MP CXP-12 相机、16×CXP-12 定制板、VHK158 供货。
- 待复现：WAMI/KBMOD/SMR-JPDA 的具体指标、CXP-12 8b/10b、JPEG XS 的 Vanguard IP（大概率不存在）。
- ROI 尺寸/PFA 尺度：已由 P1 补上（见 `design/downstream_results.md`）；1 GP 外推仍需真实数据复核。
