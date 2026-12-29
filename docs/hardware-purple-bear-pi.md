# 紫板 BEAR-Pi Rev C（带输入保护的双路 5V 电源分配板）

## 定位
参考图 `docs/reference/01_purple_board.jpg` 为紫色电源/接口扩展板。原板网络无法从照片恢复；本工程为独立重建。Rev B 在 Rev A 双路 5V 配电板上新增 **输入开关、保险丝、防反接二极管**，并重排布局、补机械孔。**Rev C 后续改板**已将输入/输出电容升级为低 ESR 规格，并把两路电感由 1.8A 级换成 **5.5A 额定/5.7A 饱和**的 `AGA1040330MTB`；仍保留输入开关额定/保护协调、满载功率走线与温升等 OPEN 项，见 [`design-review-rev-c.md`](design-review-rev-c.md)。

## 电路
### 输入保护链（Rev B 新增）
1. `J_IN` XT60（Pin2 正/Pin1 负）与 `J_DC` DC-005（Pin1 正/Pin2/3 负）均接入 `VIN_RAW`；二选一供电，禁止同时接入两个不同电压源。
2. `SW_MAIN` KCD11-2P-W 电源开关：`VIN_RAW` → `VIN_SW`。
3. `F1` 保险座（含 5A 保险丝和保险盖）：`VIN_SW` → `VIN_FUSED`。
4. `D_REV` SS54 肖特基二极管防反接：A=`VIN_FUSED`，K=`VIN12`；后级双路 DCDC 由 `VIN12` 供电。
- 输入限流为 5A 保险丝，反接保护二极管 SS54 为 5A/40V；请勿把两路 5V 输出并联；大电流需要计算保险丝/二极管压降与温升。

### 双路 5V 稳压与输出
- 通道 A：`U1` LM2596S-5.0 + `L1` **AGA1040330MTB**（33µH±20%，额定 **5.5A**、Isat **5.7A**、DCR 78mΩ，SMD 11.6×10.1mm，C54570617）+ `D1` SS34 + `C1` **KNM2100UF35V149EC0055 100µF/35V 低 ESR 聚合物**（80mΩ@100kHz，纹波 1.516A@100kHz，C2982822）+ `C3` 100nF 输入滤波 + `C5` **KNM2220UF10V149EC0050 220µF/10V 低 ESR 聚合物**（ESR 35mΩ@100kHz，纹波 2.65A@100kHz，C2982820）+ `C7` 100nF 输出滤波 + `LED1/R1` 指示；输出 `5V_A` → `J_A1/J_A2` XT30（Pin2=5V，Pin1=GND）与 `J_TA` 4P 端子（Pin1/2=5V，Pin3/4=GND）。
- 通道 B：`U2` LM2596S-5.0 + `L2` **AGA1040330MTB**（同 L1）+ `D2` SS34 + `C2` **KNM2100UF35V149EC0055**（100µF/35V/80mΩ/1.516A）+ `C4` 100nF + `C6` **KNM2220UF10V149EC0050**（220µF/10V/35mΩ/2.65A）+ `C8` 100nF + `LED2/R2` 指示；输出 `5V_B` → `J_B1/J_B2` XT30 与 `J_TB` 4P 端子。
- 两路输出相互独立，不能并接均流。**Rev C 更新后的载流口径**：电感提升到 5.5A 额定/5.7A 饱和，输入/输出电容具有低 ESR/高纹波电流规格，因此 DCDC 功率链不再由原 1.8A 电感限制在 ≤1.5A/路；LM2596S-5.0 芯片自身 3A/路标称能力在电感/电容层面具备支撑，但仍须按输入电压、占空比、电感温升、MOS 热、PCB 铜宽及实际纹波/效率实测降额。**上游开关 `SW_MAIN` 仍仅 3A/250VAC、无 DC 额定，且位于 5A 保险丝之前**：两路合计输入电流应按开关 3A 额定保守限制（12V 输入时约 ≤2.8A 总输入、考虑效率），否则必须换更高 DC 额定开关并重排保护。

## 工程数据
- 原生工程：`hardware/purple-bear-pi/BEAR_PI/BEAR_PI.eprj3`（嘉立创 EDA Pro 4.1.128）。
- 原理图 `Schematic1` / `P1`；PCB `PCB1.epcb2`。
- 板框：4400×3600 mil（111.8×91.4 mm），圆角 150 mil，2 层；4 个 φ3.2 mm NPTH 安装孔。
- 器件/网络：**29 / 11**（GND, VIN_RAW, VIN_SW, VIN_FUSED, VIN12, SW_A, 5V_A, LED_A, SW_B, 5V_B, LED_B）。
- 布局优化：电源输入/保护链沿左上方布置（J_IN→SW_MAIN→F1→D_REV→U1/U2），XT30 与端子分列两侧/右缘，两个 DCDC 对称分区；**Rev C 后续换用较大电感后重新放置 L1（约 x=0,y=800 mil）与 L2（约 x=700,y=-700 mil），C1/C2/C5/C6 采用新封装焊盘的原工程位置**；所有器件完全落位、无空贴。
- 布线：Rev C 换用新电感/电容后重新执行 ULTRA_FAST 全板布线；规则 width 8/24 mil、clearance 8 mil、holeToHole 12 mil、via 24/12 mil；`PWR` 类（GND/VIN_RAW/VIN_SW/VIN_FUSED/VIN12/SW_A/SW_B/5V_A/5V_B）24 mil/neck 12，`SIG` 8 mil/neck 8；双面 GND 铺铜；最终 **241 段走线、31 过孔、2 个 GND 铺铜、最小线宽 8 mil（24mil×235 段、8mil×6 段）**，DRC 0、交付清单 pass、PCB 审计 0 警告；Gerber 报告 108,036 B（zip 108,054 B）。
- 导出：`exports/BEAR_PI_BOM.csv`、`BEAR_PI_PNP.csv`、`BEAR_PI_GERBER.zip`、`eda_delivery_checklist.md`；截图 `docs/screenshots/purple_pcb.png`。
- 最终验证数值见 `docs/verification.md`。

## 限制与未验证
- Rev C 已修正物料：`C1/C2` 由 100µF/25V 通用电解升级为 **100µF/35V/80mΩ/1.516A** 低 ESR 聚合物（C2982822）；`C5/C6` 由 220µF/16V 通用件升级为 **220µF/10V/35mΩ/2.65A** 低 ESR 聚合物（C2982820）；`L1/L2` 由 1.8A/2.05A 的 `XRNR8040` 升级为 **5.5A/5.7A 的 AGA1040330MTB**（C54570617）。四类物料均已从原理图/PCB 重新绑定新封装并更新 BOM/PNP/Gerber。
- **输入保护协调仍 OPEN**：`SW_MAIN` KCD11-2P-W 库额定 **3A/250VAC、无 DC 额定**，位于 `F1`（含 5A 保险丝）之前；5A 保险丝不能保护该开关。即使两路 DCDC 功率器件/电容/电感现在具备 3A/路标称余量，**整机输入电流仍应不超过开关的 3A 保守额定**（12V 输入时两路合计约 ≤2.8A 总输入，实际按效率/温升降额）；如要按 5A DC 输入使用，需换 DC 额定 ≥5A 的开关/继电器并重排保护顺序，或把保险丝换成 3A 并确认降额。
- **防反接/逐路保护 OPEN**：`D_REV` SS54（SMA 5A/40V）在 1–3A 的导通损耗/温升需实测；无每路独立过流/短路保护；电容/电感升级只改善纹波/饱和余量，不等于整机效率、纹波、温升已测通过。
- **大电流走线仍 OPEN**：`5V_A/5V_B/SW_A/SW_B/VIN12` 等主体虽多为 24mil 自动布线，但大电流路径（电感、输入/输出电容、输出端子、DCDC 开关节点）尚未按 3A/路做加宽/铺铜/热过孔；需要按实际载流/温升设计重做，不能只凭 DRC 0 宣称满载可用。
- 未做实物效率/纹波/温升/带载/反接/短路测试；保险丝 5A 为标称规格，需按实际负载降额。
- 未复刻原照片中可能的继电器/额外开关/通讯电路；本工程为独立功能设计。
- 未设每路独立限流/过流保护，仅在总输入设保险丝与防反接；如需独立保护请后续增加。
- 旧 Rev A/Rev B 保存在 Git 历史中。
