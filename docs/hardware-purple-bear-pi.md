# 紫板 BEAR-Pi Rev C（带输入保护的双路 5V 电源分配板）

## 定位
参考图 `docs/reference/01_purple_board.jpg` 为紫色电源/接口扩展板。原板网络无法从照片恢复；本工程为独立重建。Rev B 在 Rev A 双路 5V 配电板上新增 **输入开关、保险丝、防反接二极管**，并重排布局、补机械孔。**Rev C 将输入母线电容改为 100µF/35V 聚合物，并明确电感/开关/满载保护与载流降额的 OPEN 项**，见 [`design-review-rev-c.md`](design-review-rev-c.md)。

## 电路
### 输入保护链（Rev B 新增）
1. `J_IN` XT60（Pin2 正/Pin1 负）与 `J_DC` DC-005（Pin1 正/Pin2/3 负）均接入 `VIN_RAW`；二选一供电，禁止同时接入两个不同电压源。
2. `SW_MAIN` KCD11-2P-W 电源开关：`VIN_RAW` → `VIN_SW`。
3. `F1` 保险座（含 5A 保险丝和保险盖）：`VIN_SW` → `VIN_FUSED`。
4. `D_REV` SS54 肖特基二极管防反接：A=`VIN_FUSED`，K=`VIN12`；后级双路 DCDC 由 `VIN12` 供电。
- 输入限流为 5A 保险丝，反接保护二极管 SS54 为 5A/40V；请勿把两路 5V 输出并联；大电流需要计算保险丝/二极管压降与温升。

### 双路 5V 稳压与输出
- 通道 A：`U1` LM2596S-5.0 + `L1` 33µH + `D1` SS34 + `C1` **100µF/35V 聚合物**（C48970600，Rev C 由 100µF/25V 通用件替换）、`C3` 100nF 输入滤波 + `C5` 220µF/16V、`C7` 100nF 输出滤波 + `LED1/R1` 指示；输出 `5V_A` → `J_A1/J_A2` XT30（Pin2=5V，Pin1=GND）与 `J_TA` 4P 端子（Pin1/2=5V，Pin3/4=GND）。
- 通道 B：`U2` LM2596S-5.0 + `L2` 33µH + `D2` SS34 + `C2` **100µF/35V 聚合物**（C48970600）、`C4` 100nF + `C6` 220µF/16V、`C8` 100nF + `LED2/R2` 指示；输出 `5V_B` → `J_B1/J_B2` XT30 与 `J_TB` 4P 端子。
- 两路输出相互独立，不能并接均流。**Rev C 校正的载流口径**：`L1/L2` = `XRNR8040-33uH/M`，LCSC 库参数额定电流 **1.8A**、饱和电流 **2.05A**、DCR 97mΩ；按 12V→5V、150kHz、33µH 纹波估算，建议每路连续输出用 **≤1.5A 量级**并实测温升/饱和，**不能按 LM2596 芯片 3A/路宣称满载**。

## 工程数据
- 原生工程：`hardware/purple-bear-pi/BEAR_PI/BEAR_PI.eprj3`（嘉立创 EDA Pro 4.1.128）。
- 原理图 `Schematic1` / `P1`；PCB `PCB1.epcb2`。
- 板框：4400×3600 mil（111.8×91.4 mm），圆角 150 mil，2 层；4 个 φ3.2 mm NPTH 安装孔。
- 器件/网络：**29 / 11**（GND, VIN_RAW, VIN_SW, VIN_FUSED, VIN12, SW_A, 5V_A, LED_A, SW_B, 5V_B, LED_B）。
- 布局优化：电源输入/保护链沿左上方布置（J_IN→SW_MAIN→F1→D_REV→U1/U2），XT30 与端子分列两侧/右缘，两个 DCDC 对称分区；所有器件完全落位、无空贴。
- 布线：ULTRA_FAST（用户授权）；规则 width 8/24 mil、clearance 8 mil、holeToHole 12 mil、via 24/12 mil；`PWR` 类（GND/5V_A/5V_B/VIN12/VIN_RAW/VIN_SW/VIN_FUSED）24 mil/neck 12，`SIG` 8 mil；双面 GND 铺铜。
- 导出：`exports/BEAR_PI_BOM.csv`、`BEAR_PI_PNP.csv`、`BEAR_PI_GERBER.zip`、`eda_delivery_checklist.md`；截图 `docs/screenshots/purple_pcb.png`。
- 最终验证数值见 `docs/verification.md`。

## 限制与未验证
- Rev C 已修正：`C1/C2` 由 100µF/25V 通用电解换为 100µF/35V 聚合物（同封装字符串、未改走线）。
- **输入保护协调 OPEN**：`SW_MAIN` KCD11-2P-W 库额定 **3A/250VAC、无 DC 额定**，位于 `F1`（含 5A 保险丝）之前；5A 保险丝不能保护该开关。按上述每路 ≤1.5A 降额使用时两路总输入约 ≤1.5A（12V 输入、考虑效率），低于开关 3A 额定，但**故障/短路电流不能依赖 5A 保险丝保护开关**；如要按 5A DC 使用，需换 DC 额定 ≥5A 开关/继电器并重排保护顺序，或改 3A 保险丝并确认降额。
- **滤波/防反接 OPEN**：C48970600 库未给 ESR/100kHz 纹波数值；输出 `C5/C6` 仍是通用 220µF/16V（120mA@120Hz），LM2596 高频输入/输出纹波电流余量未证明；`D_REV` SS54（SMA 5A/40V）在 1–2A 的导通损耗/温升需实测，且无每路独立过流/短路保护。
- **大电流走线 OPEN**：`5V_A/5V_B/SW_A/SW_B/VIN12` 等主体仍为自动布线 24 mil，未按满载做加宽/铺铜/热过孔；需按目标电流重做。`PWR` 类别名只是自动布线约束，不等于满载载流签核。
- 未做实物效率/纹波/温升/带载/反接/短路测试；保险丝 5A 为标称规格，需按实际负载降额。
- 未复刻原照片中可能的继电器/额外开关/通讯电路；本工程为独立功能设计。
- 未设每路独立限流/过流保护，仅在总输入设保险丝与防反接；如需独立保护请后续增加。
- 旧 Rev A/Rev B 保存在 Git 历史中。
