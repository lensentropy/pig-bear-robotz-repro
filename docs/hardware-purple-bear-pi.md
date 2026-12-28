# 紫板 BEAR-Pi（独立重实现）

## 定位与证据

参考图 `docs/reference/01_purple_board.jpg` 显示一块紫色电源/接口扩展板：4 个黄色 Amass 大电流连接器、2 个红/绿 4 位端子、两路大电感 DCDC、树莓派标志和安装孔。原板具体网络无法从照片恢复，本工程把它实现为 **双路独立 5V 电源分配板（PDB）**，不是原板逐线克隆。

## 电路

- 输入：`J_IN` XT60（12V，脚 2 为正、脚 1 为地）与 `J_DC` DC-005（脚 1 为正、脚 2/3 为地）二选一供电；两个输入口在同一 `VIN12` 网络上，禁止同时接入两个不同电压源。
- 通道 A：`U1` LM2596S-5.0 + `L1` 33 µH + `D1` SS34 + `C1`/`C3` 输入滤波 + `C5`/`C7` 输出滤波 + `LED1`/`R1` 指示；输出 `5V_A`。
- 通道 B：`U2` LM2596S-5.0 + `L2` 33 µH + `D2` SS34 + `C2`/`C4` 输入滤波 + `C6`/`C8` 输出滤波 + `LED2`/`R2` 指示；输出 `5V_B`。
- 输出：每路 2 个 XT30（`J_A1/J_A2`、`J_B1/J_B2`）和 1 个 4P 3.96 mm 接线端子（`J_TA`/`J_TB`，脚 1/2=5V，脚 3/4=GND）。XT30 的 3/4 脚为机械固定脚，显式 NC。
- 两路 `5V_A` 与 `5V_B` **不并联**，可分别给逻辑负载与执行器/外设供电。

## 工程数据

| 项目 | 值 |
|---|---|
| 原生工程 | `hardware/purple-bear-pi/BEAR_PI/`（嘉立创 EDA Pro 4.1.128 文件夹式 eprj3） |
| 原理图 | `Schematic1` / `P1` |
| PCB | `PCB1`，3940×3150 mil（100.1×80.0 mm），圆角 120 mil，2 层 |
| 器件数 | 26 |
| 网络数 | 8（GND, VIN12, SW_A, 5V_A, LED_A, SW_B, 5V_B, LED_B） |
| 布线 | ULTRA_FAST 极速引擎初稿（已获用户明确许可）；规则 width=8 mil、clearance=8 mil、holeToHole=12 mil、过孔 24/12 mil（外径/孔径），电源类 24 mil；顶/底 GND 铺铜 |
| 导出 | `hardware/purple-bear-pi/exports/BEAR_PI_BOM.csv`、`BEAR_PI_PNP.csv`、`BEAR_PI_GERBER.zip`、`eda_delivery_checklist.md` |

## 已跑检查

- EDA 网表：26 个器件、8 个网络，无单端网络；`U1/U2` 的 FB 接各自 5V 输出，ON/OFF 接地使能。
- EDA DRC（`pcb_Drc.check(true,false,true)`）：**0 违规**。
- 走线最小宽度：**8 mil**（不存在 <6 mil 的线段）；共 228 段。
- 过孔：27 个，采用规则文件中的 0.61/0.30 mm 标准。
- 顶层/底层 GND 铺铜已重建；PCB 丝印加入 `BEAR-Pi`、版本与“INDEPENDENT REBUILD”标识。
- `eda_delivery_checklist`：**verdict=pass**，0 failedSteps，0 skippedSteps；网表 ERC 0 fail（7 pass / 2 warn / 5 skip，无电源/多页相关项），PCB 审计仅提示缺少安装孔；Gerber 导出成功（90,078 字节）。
- 完成截图：`docs/screenshots/purple_pcb.png`。

## 限制与未验证

- **没有**实板效率、纹波、温升、带载与瞬态测试；LM2596 输入输出电容和电感选型是工程基线，不是实测最优值。
- 没有保险丝/反接保护/过流保护/热插拔抑制；两路输出不可并接均流。
- 未复现原板可能存在的继电器/开关/通信功能；紫色照片无法证明这些网络的真实用途。
- 因未重新布板避开安装孔，Rev A 工程未放置机械安装孔；结构安装前需补孔并重跑 DRC/铺铜。
- 嘉立创生产资料包仅作工程交付，未经用户下单确认，不调用任何下单 API。
