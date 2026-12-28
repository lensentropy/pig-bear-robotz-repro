# 紫板 BEAR-Pi Rev B（带输入保护的双路 5V 电源分配板）

## 定位
参考图 `docs/reference/01_purple_board.jpg` 为紫色电源/接口扩展板。原板网络无法从照片恢复；本工程为独立重建。Rev B 在 Rev A 双路 5V 配电板上新增 **输入开关、保险丝、防反接二极管**，并重排布局、补机械孔。

## 电路
### 输入保护链（Rev B 新增）
1. `J_IN` XT60（Pin2 正/Pin1 负）与 `J_DC` DC-005（Pin1 正/Pin2/3 负）均接入 `VIN_RAW`；二选一供电，禁止同时接入两个不同电压源。
2. `SW_MAIN` KCD11-2P-W 电源开关：`VIN_RAW` → `VIN_SW`。
3. `F1` 保险座（含 5A 保险丝和保险盖）：`VIN_SW` → `VIN_FUSED`。
4. `D_REV` SS54 肖特基二极管防反接：A=`VIN_FUSED`，K=`VIN12`；后级双路 DCDC 由 `VIN12` 供电。
- 输入限流为 5A 保险丝，反接保护二极管 SS54 为 5A/40V；请勿把两路 5V 输出并联；大电流需要计算保险丝/二极管压降与温升。

### 双路 5V 稳压与输出
- 通道 A：`U1` LM2596S-5.0 + `L1` 33µH + `D1` SS34 + `C1` 100µF/25V、`C3` 100nF 输入滤波 + `C5` 220µF/16V、`C7` 100nF 输出滤波 + `LED1/R1` 指示；输出 `5V_A` → `J_A1/J_A2` XT30（Pin2=5V，Pin1=GND）与 `J_TA` 4P 端子（Pin1/2=5V，Pin3/4=GND）。
- 通道 B：`U2` LM2596S-5.0 + `L2` 33µH + `D2` SS34 + `C2` 100µF/25V、`C4` 100nF + `C6` 220µF/16V、`C8` 100nF + `LED2/R2` 指示；输出 `5V_B` → `J_B1/J_B2` XT30 与 `J_TB` 4P 端子。
- 两路输出相互独立，不能并接均流；每路实际带载能力需按芯片散热、电感饱和电流、端子/走线降额实测。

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
- 未做实物效率/纹波/温升/带载/反接/短路测试；保险丝 5A 为标称规格，需按实际负载降额。
- 未复刻原照片中可能的继电器/额外开关/通讯电路；本工程为独立功能设计。
- 未设每路独立限流/过流保护，仅在总输入设保险丝与防反接；如需独立保护请后续增加。
- 旧 Rev A 保存在 Git 历史中。
