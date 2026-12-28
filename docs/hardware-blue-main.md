# 蓝板 PIG-BEAR MAIN（STM32F103VET6，独立重实现）

## 定位与证据

`docs/reference/04..09` 是嘉立创 EDA Pro 截图与蓝板 3D 渲染。可见信息：`PIG-BEAR STM32F103VET6 ROBOTZ`、三页原理图（外设/电源/主控）、中央 LQFP100 主控、`PLUG MAP`、`SWD`/`USB`/`LCD`、`I2C1`/`I2C2`、XT60/DC 类电源入口、多个 3-pin 执行器接口、板截图左栏约 126 网络/2 飞线。

原工程文件缺失，因此本工程是 **围绕相同主控与项目书需求重建的新蓝板**，不宣称与原板逐线一致，也不宣称达到原板性能。原截图 126 网络不是验收目标；本工程自己的网表、器件数和验证结果见下。

## 工程文件与图页

| 路径 | 说明 |
|---|---|
| `hardware/blue-main/PIG_BEAR_MAIN/PIG_BEAR_MAIN.eprj3` | 嘉立创 EDA Pro 4.1.128 文件夹式原生工程入口 |
| `hardware/blue-main/PIG_BEAR_MAIN/sch/Schematic1/` | 三页原理图源 `.esch2`（EDA 自动保留 P1/P4/P3 页名） |
| `hardware/blue-main/PIG_BEAR_MAIN/pcb/PCB1.epcb2` | PCB 源（EDA 自动命名为 `PCB1.epcb2`） |
| `hardware/blue-main/exports/PIGBEAR_MAIN_BOM.csv` | 嘉立创 EDA 导出的 UTF-16LE 制表符 BOM |
| `hardware/blue-main/exports/PIGBEAR_MAIN_PNP.csv` | 坐标文件 |
| `hardware/blue-main/exports/PIGBEAR_MAIN_GERBER.zip` | Gerber + 钻孔等 15 个条目 |
| `hardware/blue-main/exports/eda_delivery_checklist.md` | 本轮 `eda_delivery_checklist` 实测报告 |
| `docs/screenshots/blue_pcb.png` | 完成走线/铺铜后的 EDA 画布截图（已目视核对） |

> 页名说明：EDA 创建/删除图页后自动分配了 `P1`、`P4`、`P3`；逻辑对应关系为 **P1 电源、P4 主控核心、P3 外设接口**。`docs/firmware.md` 与引脚表按逻辑功能命名，不依赖页序号。

## 板框、叠层与工艺基线

- 2 层、板框 4000×3800 mil（约 101.6×96.5 mm），圆角 120 mil。
- 布线：用户明确许可后使用嘉立创 EDA ULTRA_FAST 自动布线初稿，再做人工纠正：
  1. 首轮初稿存在 5 mil 细线、1 个类别 DRC 违规且无铺铜；
  2. 重跑布线（8/24 mil、8 mil 间距、12 mil 孔间距、24/12 mil 过孔、双面 GND 铺铜），仍有 185 段 5 mil 细颈；
  3. 人工将这 185 段加宽到 6 mil，重建双面 GND 铺铜；
  4. 定位到 J_USB 屏蔽孔与 2 个 GND 缝合过孔间距 11.1/11.2 mil（<11.8 mil），删除 e486/e487 两个冗余 GND 过孔并重建铺铜；
  5. 最终 DRC 0 违规；`eda_delivery_checklist` verdict = **pass**（ERC 0 fail，PCB 审计 0 fail，Gerber/BOM 导出成功）。
- 该板是 **两面板初稿**；阻焊开窗/装配/丝印清整/热与 EMC 评审仍需工程师签核。未执行任何下单操作。

## 引脚与接口表（与固件 `firmware/include/board.h` 一致）

### 主控最小系统与调试

| 功能 | 器件/连接 |
|---|---|
| MCU | `U3` STM32F103VET6，LQFP100，512 KiB Flash/64 KiB SRAM |
| 时钟 | `Y1` 8 MHz 无源晶振 + `C8/C9` 20 pF；Rev A **不装** 32.768 kHz LSE/纽扣电池，RTC 不使用 |
| 调试/启动 | `J_SWD` 4P：1=3V3, 2=SWDIO/PA13, 3=SWCLK/PA14, 4=GND；`R_BOOT0` 10k 下拉到 GND，`JP_BOOT` 跳线可将 BOOT0 接 3V3；`R_BOOT1` 10k 下拉 PB2 |
| 复位/启动 | `R_NRST` 10k→3V3、`C_NRST` 100nF→GND、`SW_RST` 到 GND；BOOT0 默认下拉 |
| 去耦 | `C12` 10µF + `C13..C18` 6×100nF；VDDA 经 `FB1` 磁珠 + `C_VDDA1` 10µF + `C_VDDA2` 100nF；VREF+ 接 VDDA，VREF- 接地 |

### 电源

- `J1` XT60 与 `J2` DC-005 均可输入 12V 标称（脚 2 为正或脚 1 为正，详见原理图；二选一，禁止同时接两个不同源）。
- `U1` LM2596S-5.0 + `L1` 33µH + `D1` SS34 + `C1` 100µF/25V、`C2` 100nF、`C3` 220µF/16V、`C4` 100nF → `5V`。
- `U2` AMS1117-3.3 + `C5` 10µF（5V 输入）、`C6` 10µF（3V3 输出）、`C7` 100nF → `3V3`；`LED1`/`R1` 为 3V3 电源指示。
- 设计未包含输入保险丝/反接保护/过压保护；USB-C VBUS 未接入电源轨，Rebuild Rev A 的 USB-C 仅用于数据/服务（引脚配置见下）。

### 信号与外设

| 接口/功能 | 连接器/引脚（MCU 端口） | 说明 |
|---|---|---|
| USB-C 数据 | `J_USB` A6/B6→`USB_CONN_DP`→22Ω→PA12；A7/B7→`USB_CONN_DM`→22Ω→PA11；A5/B5 CC 各 5.1k→GND；外壳/地脚→GND；VBUS/SBU NC | 自供电 USB FS；固件未实现 USB 栈，仅预留 |
| CAN1 | `U4` SN65HVD230QD：TXD=U4.1←PB9，RXD=U4.4→PB8；VCC=3V3，RS=GND；`C_CAN` 100nF；`J_CAN` 2P（CANH/CANL）；`R_TERM` 120Ω CANH–CANL | 120Ω 固定终端，仅建议作为总线端节点；未实测 |
| I²C1 | `J_I2C1` 4P：1=3V3, 2=GND, 3=PB6 SCL, 4=PB7 SDA；`R_I2C1_SCL/SDA` 4.7k→3V3 | 用于 MPU6050 模块；原图 UART4/I²C 软硬件复用跳线未复刻 |
| I²C2 | `J_I2C2` 4P：1=3V3, 2=GND, 3=PB10 SCL, 4=PB11 SDA；`R_I2C2_SCL/SDA` 4.7k→3V3 | 用于 SHT30 模块 |
| USART1 | `J_UART1` 4P：1=5V, 2=GND, 3=PA9 TX, 4=PA10 RX | ESP32/调试口，115200 |
| USART2 | `J_UART2` 4P：1=3V3, 2=GND, 3=PA2 TX, 4=PA3 RX | GPS 串口，9600；无 NMEA 解析 |
| SPI LCD | `J_LCD` 8P：1=GND, 2=3V3, 3=PA5 SCK, 4=PA7 MOSI, 5=PB1 RST, 6=PB0 DC, 7=PA4 CS, 8=PB5 BL | 8P 排针接常见 SPI LCD 模块；固件仅初始化 SPI 未写面板驱动 |
| 可燃气体 MQ-2 | `J_MQ2` 3P：1=5V, 2=GND, 3=MQ2_AOUT；30k 串联 + 20k 对地 → `MQ2_ADC`→PA0；100nF 对地 | ADC 只能承受 0–3.3V；最大 5V AOUT 分压为 2.0V；R0/ppm 未标定 |
| 电池采样 | `VIN_12V`→100k→`VBAT_ADC`→PA1；20k 对地；100nF 对地 | 分压比 6.0，3.3V 满量程 ≈19.8V |
| 四路执行器 PWM | `J_ACT1..4` 3P：1=5V, 2=GND, 3=PWM；PWM 依次 PC6/PC7/PC8/PC9 | TIM3 全重映射 CH1..4；**仅 3.3V 逻辑 PWM（20kHz，50% 中位）**，不是功率输出 |
| 按键 | `SW_KEY1` KEY1(PB12)−GND + 10k→3V3；`SW_KEY2` KEY2(PB13)−GND + 10k→3V3 | 低有效；固件仅提供 `hw_key_pressed` |
| 状态灯 | `LED2` + `R_LED2`：3V3→1k→LED2 A→K→PC13 | 低电平点亮 |
| 扩展口 | `J_EXP` 2×10 2.54：1=3V3, 2=GND, 20=GND；3..19 依次为 PB4, PB14, PB15, PD0..PD7, PE0..PE5 | 其余 MCU 引脚显式 NC |

## 实测验证记录（EDA 工具，2026-12-28）

| 检查 | 结果 |
|---|---|
| 网表 | 72 器件、66 网络 |
| EDA 网表 ERC | **0 fail**；11 pass；4 warn。4 条 warn 为：未连引脚计数（这些引脚已在原理图显式 No-Connect，但冒烟脚本仍按空网络计数 41 个）、NRST RC、BOOT1 下拉、Type-C CC 5.1k 的启发式误报（网表实际为 NRST–C_NRST–GND、BOOT1–R_BOOT1–GND、USB_CC1/2–R_CC1/2–GND）。详见 `exports/eda_delivery_checklist.md` |
| PCB 审计（最终） | 2456 段走线、334 过孔、2 个 GND 铺铜、1 个板框；走线最小宽度 **6 mil ≥ 6 mil 门限**；过孔合规；网络名合法；DRC **0 违规** |
| 交付清单 | `eda_delivery_checklist`：**verdict=pass**，0 failedSteps，0 skippedSteps；Gerber 249,852 字节；BOM/坐标/网表/ERC 与 PCB 审计全部完成 |
| 剩余警告 | ① `3V3` 有 158 段 12 mil 走线低于 16 mil 建议（属建议级并非硬违规；建议下次重排把主干电源整体加粗）；② 没有 3.2mm 非金属安装孔（本轮未加，结构定型时需补孔并重布/复查）；③ ERC 的 4 条启发式 warn 如上 |
| 未完成/未测 | 实物 bring-up（时钟、SWD、USB、CAN、I²C、ADC、PWM、功耗/纹波/EMC）全部未测；未进行下单/DFM 工厂审核 |

## 设计边界

本板是用于四轮差速+主动悬挂路线的控制/接口母板重建：4 路 PWM 仅送外部驱动，传感器按模块接入，USB 仅预留，CAN 电机协议为仓库自定义且没有实机验证。无人机协同、Qi 无线充电、大功率电缸驱动不在本 Rev A 范围。

