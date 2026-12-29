# 蓝板 PIG-BEAR MAIN Rev D（全板载 STM32F103VET6 主控板；含 Rev C 历史沿革）

> **Rev D当前口径（2026-12-29）**：原生PCB/原理图、最终BOM/PNP/Gerber和丝印/标题栏均已更新为Rev D。详见[`rev-d-release-review.md`](rev-d-release-review.md)与[`engineering-audit/rev_d_audit_report.md`](../engineering-audit/rev_d_audit_report.md)。本页下方是Rev C设计沿革；其中有关旧绑定、旧导出字节数和“BOOT1疑似缺失”的表述均为当时审计状态。Rev D已将C1、C8/C9、R_MQ2_1、R_MQ2_2、R_SHT_R、R_TERM共7个器件在原理图与PCB重新绑定到正确的库器件，最终活动绑定/内嵌元数据/导出文件一致，原生交付清单重跑pass、DRC=0。最终核心指标：**88器件/69网络、2815段走线/369个有效过孔、2个GND铺铜**；最终产物以[`exports/`](../hardware/blue-main/exports/)和Rev D静态审计为准。J1/J2并接、ESP32 USB反灌、L1约1.8A额定以及蓝绿接口/语义风险仍未关闭。

### Rev D 原生修订摘要（2026-12-29）

- **库绑定修复**：7个器件的有效`DeviceName.uuid`与原理图`Device` UUID一致，内嵌DEVICE的MPN、Supplier Part、Value、封装与最终原生导出BOM/PNP一致。修复的是库引用，不是修改CSV。旧审计的“BOOT1无下拉”已由最终原生PAD_NET反证：`R_BOOT1=10kΩ`接`BOOT1–GND`，本轮未重复加件；`NRST`的RC/按键与Type-C CC的5.1kΩ下拉亦实际存在，旧ERC的boot/reset/type-c-cc为规则误报（原始告警仍保留在最终checklist中）。
- **版本标识**：PCB活动丝印由旧`REV B`改为`STM32F103VET6 / REV D`，P1/P3/P4/P5四页标题栏Version=`Rev D`。最终原生checklist：ERC 11 pass/0 fail/4 warn/0 skip；PCB审计0违规、2个告警（3V3 6mil×147、via-standard×6）；原生DRC 0；BOM 45行/88位号、PNP 88行。
- **未改内容**：未改电路拓扑、器件位置/旋转、走线/过孔或铺铜几何；未以改板名义掩盖L1电流能力、双输入并接、ESP32反灌和板间接口OPEN项。最终截图见[`docs/screenshots/blue_pcb_revD.png`](screenshots/blue_pcb_revD.png)。

## 版本定位
Rev B 是 Rev A 的布局/布线优化与“外接功能板载化”版本；**Rev C 在 Rev B 基础上修正设计审查发现的器件/网表/固件错误**（见 [`design-review-rev-c.md`](design-review-rev-c.md)）。仍是**基于图片与项目书的独立重实现**，不是原板 1:1 复刻。旧 Rev A/Rev B 保存在 Git 历史中。所有功能不再依赖外部飞线：MPU6050、SHT30、MQ-2 与 ESP32 开发板工位直接做在板内；原有 4P/3P 接口保留为测试/扩展口。

## 工程文件与图页
- 原生工程：`hardware/blue-main/PIG_BEAR_MAIN/PIG_BEAR_MAIN.eprj3`（嘉立创 EDA Pro 4.1.128，文件夹式）。
- 原理图 `Schematic1` 四页：`P1` 电源，`P4` 主控核心，`P3` 外设接口，`P5` 板载传感器/无线模块。
- **输入 TVS（Rev C 后续）**：在 `VIN_12V`–GND 间新增 `D_TVS = SMBJ15A`（C357961，SMB，单向，Vrwm15V、VBR(min)16.7V、钳位24.4V@24.59A、600W@10/1000µs），阴极接 `VIN_12V`、阳极 GND；仅适用于 12V 标称输入。PCB 放在约 (-1750,1650) mil（避开 J1 机械固定脚），保留原布线并用 KEEP 自动布线补接 VIN_12V/GND，重建 GND 铺铜。全板 **83 器件/67 网络**，2762段/360过孔/2铺铜，DRC 0、交付清单 pass（ERC11/0/4/0，3V3审计计数140不变）；Gerber报告278,562 B、zip278,551 B；BOM 41行/83位号。后续已继续增加 `F_IN` 与 `D_REV`，最终输入链以本文件末尾“2026-12-29 原生网表复核”及 `docs/engineering-audit-2026-12-29.md` 为准；浪涌能量/热降额未实测。
- **输入保险丝（Rev C 后续）**：`J1` Pin2 与 `J2` Pin1 改接 `VIN_RAW`，经 **`F_IN=06T2.5A32V`**（C529801，0603 贴片保险丝，2.5A/32V，分断50A）至 `VIN_12V`；下游 `D_TVS/C1/C2/U1/R_VBAT1` 保持 `VIN_12V`。PCB 将 F_IN 放在约 (-1750,1450) mil，删除原 VIN_12V 走线并用 KEEP 重布 VIN_RAW/VIN_12V/GND等、重建铺铜。最终 **84 器件/68 网络**，2772段/363过孔/2铺铜，VIN_RAW/VIN_12V 38×24mil+1×16mil颈；DRC 0、交付清单 pass（ERC11/0/4/0）；Gerber报告282,834 B、zip282,796 B；BOM42行/84位号。过孔整理：VIN_12V 上1个新建过孔已改为标准0.30/0.61mm（12/24mil）；VIN_RAW两个过孔放大到0.30/0.61mm会与BOOT0走线/GND铺铜仅4.9/8.5mil（要求6/10mil），因此保留0.30/0.51mm，审计仍标2个via-standard warning，需改布局或确认制程。后续已串入 `D_REV=SS54` 完成反接阻断；保险丝启动涌流/温度降额/分断配合、二极管温升仍未实测，不能替代限流电源。
- **防反接二极管（Rev C 后续）**：在 F_IN 输出与 `VIN_12V` 之间串入 **`D_REV=SS54`**（C9900023219，SMA，5A/40V 肖特基）：`F_IN` Pin1→`VIN_FUSED`→D_REV 阳极(pin2)→阴极(pin1)→`VIN_12V`；输入反接时二极管阻断；D_TVS/C1/C2/U1/R_VBAT1 仍在 `VIN_12V`。PCB D_REV 放约 (-1300,1550) mil，删除旧输入走线后 KEEP 重布 `VIN_RAW/VIN_FUSED/VIN_12V` 等。最终 **85 器件/69 网络**（新增 `VIN_FUSED`），2784段/366过孔/2铺铜，DRC 0、交付清单 pass（ERC11/0/4/0）；Gerber报告284,840 B、zip284,833 B；BOM43行/85位号。PCB审计 warnings：3V3细线141计数 + via-standard 3个（VIN网络6个新建小过孔中3个已改标准0.30/0.61mm；23ba VIN_12V、5eeb VIN_RAW、1588 VIN_FUSED 放大与走线/铺铜冲突，保留0.30/0.51mm）；VIN12一处16mil颈。**SS54正向压降/温升、F_IN涌流/降额分断配合、TVS浪涌/热降额未实测，不能替代受控限流电源**。
- **SHT30 nRESET 改显式 NC（ChatGPT复核）**：按 ChatGPT 建议取消 `U_SHT.6 nRESET→3V3`（P5删除pin6引线并设No-Connect）；pin5 VDD仍3V3，pin7经R_SHT_R=0Ω到GND。PCB删除pin6支路4段（6bb556/233858/5dfe6700/083f1685）并把相邻3V3竖线fda3be28由24mil缩为12mil以清间距；DRC 0、清单pass；最终85器件/69网络、2784段/366过孔/2铺铜，GERBER报告284,826 B、zip284,809 B；3V3细线审计计数138、via-standard仍3个。**nRESET靠内部上拉释放、实际复位行为需实板确认**。
- **MQ-2 ADC 滤波增强（ChatGPT复核）**：P5 增加 `C_MQ2=100nF/50V X7R 0603`（C30926，0603B104K500NT），并放入原 `C_MQ1=100nF/50V X7R 0603`（C14663，CC0603KRX7R9BB104）；两电容均接 `MQ2_ADC`–GND，PCB放在分压节点附近 (800,-1480)/(800,-1600) mil，KEEP布线接至MQ2_ADC/GND、重建铺铜。最终 **86器件/69网络**，2785段/367过孔/2铺铜，DRC0、清单pass、ERC11/0/4/0；Gerber报告285,920 B、zip285,920 B；BOM44行/86位号；audit warnings：3V3细线138计数 + via-standard4（新增1个过孔692939）。两颗100nF并联后总标称电容约200nF；与等效120kΩ源阻抗的时间常数约24ms（5τ约120ms），只作ADC采样电荷缓冲/低通，不能消除漏电/温漂/建立误差；采样精度与固件时序需实板确认。
- **ESP32 5V近端去耦（ChatGPT复核）**：新增 `C_ESP3=CL21A106KAYNNNE 10µF/0805（C2980800）` 与 `C_ESP4=0603B104K500NT 100nF/0603（C30926）`，均跨 `5V`–GND；P1放置(300,200)/(450,200)，PCB放约(1900,-400)/(2100,-310) mil，接近U_ESP32 pin16(5V)(2000,-50)/pin17(GND)(2000,-150)；原C_ESP1/2保留。最终 **88器件/69网络**、2815段/369过孔/2铺铜，DRC0、清单pass、ERC11/0/4/0；Gerber报告288,728 B、zip288,719 B；BOM45行/88位号；P1原理图审计5pass/0fail/0warn/1skip（21器件）；3V3细线147计数、via-standard6。为避让既有走线/焊盘，局部将两条既有5V/GND线及三条新GND线缩为12mil。**仅补强pin16/17附近的5V去耦，未实现5V/USB真正互斥隔离、也未做UART隔离；仍禁止同时使用USB与主板5V供电，实际去耦效果需实板测量**。
- **原理图分区整理（Rev C 后续）**：四页逐一做几何/分区检查并修正——`P1` 电源页与 `P5` 传感器/无线页原布局已通过审计；`P3` 外设接口页保留通信/传感器/按键功能块，将原来压在标题栏的 `J_ACT3/J_ACT4` 移到左下角与 `J_ACT1/J_ACT2` 组成 2×2 执行器接口区（(110,150)/(290,150)/(110,60)/(290,60)），6 条带网络名短引线保持 `5V/GND/ACT3_PWM/ACT4_PWM`；`P4` 主控核心页保留晶振/去耦/复位/USB 功能块，将大型 100 脚 `U3` 由 (500,410) 上移到 (500,530)、把 `C_NRST/R_BOOT1/J_USB/R_USB1/R_USB2` 对齐 10-unit 网格，86 条与 U3/复位/USB 相连短引线按原网表重建。四页 `eda_schematic_audit` 均为 **5 pass / 0 fail / 0 warn / 1 skip**（图框/标题栏/无符号重叠/10-unit 网格全通过；label-overlap 因无 label anchors 跳过，最终标签外观需 EDA GUI 目视复核）；全工程网表保持 **82 器件/67 网络**，`P3` 100 条、`P4` 132 条引线，交付清单复跑 pass（ERC 11/0/4/0，PCB DRC0/审计警告保持原样）。
- PCB：`pcb/PCB1.epcb2`；板框 5100×3800 mil（129.5×96.5 mm），圆角 150 mil，2 层；4 个 φ3.2 mm 非金属安装孔 `MH1..MH4`。
- 导出：`exports/PIGBEAR_MAIN_BOM.csv`、`PIGBEAR_MAIN_PNP.csv`、`PIGBEAR_MAIN_GERBER.zip`、`eda_delivery_checklist.md`；画布截图 `docs/screenshots/blue_pcb.png`。

## Rev B 新增板载功能
| 功能 | 器件/电路 | 连接 |
|---|---|---|
| 6 轴 IMU | `U_IMU` MPU6050-TH（6P 通孔，3.3V 供电、AD0 接地 → I²C 地址 0x68） | SCL=PB6 `I2C1_SCL`，SDA=PB7 `I2C1_SDA`，3V3/GND；INT 显式 NC |
| 温湿度 | `U_SHT` SHT30-DIS-B2.5KS（DFN-8+EP），`C_SHT1` 100nF、`C_SHT2` 10µF 去耦，`R_SHT_R` 0Ω 将 R(pin7) 按数据手册接 VSS | SDA→`I2C2_SDA`(PB11)，SCL→`I2C2_SCL`(PB10)，ADDR→GND（0x44），nRESET(pin6)显式NC，VDD→3V3，VSS/EPAD→GND；ALERT NC |
| 可燃气体 | `MQ2` 裸 MQ-2 传感器（6P：加热丝 H-H 接 5V/GND；A0/A1 接 5V；B0/B1 接 `MQ2_AOUT`）＋ `R_MQ2_LOAD` 10k 负载到 GND | `MQ2_AOUT` 经 Rev C `R_MQ2_1=300kΩ` / `R_MQ2_2=200kΩ` 分压（0.4×）到 PA0；实际传感器负载为 10k‖(300k+200k)=9803.92Ω，与固件 `BOARD_MQ2_RL_OHM` 同步；`J_MQ2` 测试口保留 |
| WiFi/串口桥 | `U_ESP32` ESP32-DEVKITM-1（34P 通孔模块工位），`C_ESP1` 10µF、`C_ESP2` 100nF | 5V/GND 供电；模块 TX→MCU `UART1_RX`(PA10)，模块 RX→MCU `UART1_TX`(PA9)；其余引脚 NC |
| 机械固定 | 4× φ3.2 mm NPTH 安装孔 | 位于四角内侧，与器件/走线/铺铜保持间距 |

> 说明：MPU6050、ESP32 采用**板载模块工位**（器件直接装在 PCB 上，不是外部飞线）；SHT30 与 MQ-2 为板载器件级实现。所有器件进入 BOM，未标 DNP/空贴。原 `J_I2C1/J_I2C2/J_MQ2/J_UART1` 接口保留为测试/扩展，不要求外接。

## 原有电路与引脚（保持不变，与固件 `firmware/include/board.h` 对齐）
- MCU `U3` STM32F103VET6（LQFP100）；`Y1` NDK NX3225GD 8MHz（库参数 CL=8pF）+ `C8/C9` **10pF±1% 50V C0G**；不装 32.768kHz LSE/纽扣电池；SWD 4P（3V3/SWDIO PA13/SWCLK PA14/GND）；BOOT0 10k 下拉+跳线；NRST RC+复位键；`C12` 10µF + 6×100nF，VDDA 经 `FB1` 磁珠与 10µF+100nF。
- 电源：XT60 `J1` 或 DC 座 `J2` 12V 输入；`U1` LM2596S-5.0 + `L1=XRNR8040-33uH/M` + SS34 → `5V`；`L1` 目录额定约1.8A、饱和约2.05A，不能把LM2596芯片3A标称值等同于蓝板3A连续输出能力；输入/母线 `C1` 为 **100µF/35V 聚合物**（C48970600，当前目录未提供足以完成纹波签核的完整数据）；`U2` AMS1117-3.3 → `3V3`；`LED1/R1` 电源指示；最终输入链为 `J1/J2→VIN_RAW→F_IN(2.5A/32V慢断)→VIN_FUSED→D_REV(SS54)→VIN_12V`，`D_TVS=SMBJ15A` 跨接 VIN_12V-GND。J1与J2直接并联，必须二选一供电。
- CAN：`U4` SN65HVD230QD（3.3V）；TXD←PB9，RXD→PB8；`J_CAN` 2P 含固定 **120Ω** 终端 `R_TERM`（Rev C 已把 Rev B 的 12Ω 错值改为 `0603WAF1200T5E`/C22787）。
- I²C1→PB6/PB7（4.7k 上拉）；I²C2→PB10/PB11（4.7k 上拉）；USART1→PA9/PA10（`J_UART1` 4P+板载 ESP32）；USART2→PA2/PA3（GPS 4P）；SPI LCD 8P：3V3/GND/SCK PA5/MOSI PA7/RST PB1/DC PB0/CS PA4/BL PB5；USB-C 数据 A6/B6→22Ω→PA12、A7/B7→22Ω→PA11，CC1/2 5.1k→GND，VBUS NC（自供电、仅数据/预留）。
- 执行器：`J_ACT1..4` 3P（5V/GND/3.3V PWM），PWM 由 PC6/PC7/PC8/PC9（TIM3 全重映射 CH1..4，20kHz，50% 中位）；仅逻辑 PWM，外部需驱动级。
- 按键 `SW_KEY1/2` PB12/PB13＋10k 上拉；状态灯 PC13 低有效（3V3→1k→LED2→PC13）。
- 扩展口 `J_EXP` 2×10：1=3V3、2/20=GND、其余为 PB4/PB14/PB15/PD0..PD7/PE0..PE5；未用 MCU 引脚显式 NC。

## Rev B 布局/布线优化与检查
- 采用功能分区重排：左侧为 12V 输入/两级电源，中心为主控与去耦/晶振，上/右边缘为 LCD、扩展口与右侧新模块湾，底部为执行器 PWM 接口；新增模块集中布置在右侧扩展湾，减少与原接口的交叉。
- 布线使用 ULTRA_FAST（用户已授权的自动布线初稿 + 人工复核）；规则 width 8/24 mil、clearance 8 mil、holeToHole 12 mil、过孔 24/12 mil（外径/孔径）；GND 顶底层正片铺铜；`PWR` 网络目标 24 mil、信号 8 mil，初稿局部细颈降到 5 mil（222 段）后已人工统一加宽到 6 mil；最终最小线宽 6 mil、DRC 0。
- **最终验证数值见 `docs/verification.md` 与 `exports/eda_delivery_checklist.md`**（本文件避免在检查前写死结果）。

## 限制
- 未做实物 bring-up；模块工位依赖市场通用 MPU6050-TH/ESP32-DevKitM-1/SHT30 样片封装（以 JLCEDA 库 footprint 为准），结构/高度/QFN 贴装需打样确认；MPU6050-TH 模块的 LDO 压降/上拉与实物引脚需核对。
- 固件按 MPU6050 寄存器与 SHT30 0x44 编写；Rev C 修复 I²C 单字节读（WHO_AM_I）等驱动错误，但只在宿主编译/单测层面验证，**未实板运行**。ESP32 模块未提供独立固件；官方不同文档的 UART 引脚标记有冲突，库符号为 pin32=TX/pin33=RX，到货须按实物核对；模块 5V 与 USB 同时接入的互斥要求未加隔离二极管/跳线。
- `U_SHT.6 nRESET` 当前为显式 NC；Sensirion SHT3x-DIS 数据手册建议未使用时悬空，或经至少2kΩ串联电阻接VDD。pin7 R经0Ω接VSS。该连接符合未使用 nRESET 的推荐方式，仍需实板确认上电复位与通信恢复。
- MQ-2 实际外部分压负载已由 300k/200k 降为可忽略（有效 RL=9803.9216Ω，固件已同步）；但 R0/ppm 仍用标称值、未做传感器标定；`R_MQ2_LOAD`、分压电阻精度与 ADC 源阻抗需实测确认。
- 120Ω CAN 终端固定，仅适合总线端节点；未做 USB 栈。最终checklist仍记录3V3细线审计计数147、via-standard warning 6；J1/J2输入源并联、ESP32自身USB可向主板5V反灌等仍OPEN。**BOOT1下拉并非缺失**：Rev D已核实`R_BOOT1=10kΩ`接BOOT1–GND，旧ERC告警为规则误报。不能声称完整电源完整性或量产签核；详见 [`engineering-audit-2026-12-29.md`](engineering-audit-2026-12-29.md)（历史审计正文）及[`rev-d-release-review.md`](rev-d-release-review.md)（当前状态）。


## 2026-12-29 原生网表复核（当前最终状态）

- `F_IN` 为 Hongda `06T2.5A32V`（C529801，0603，2.5A/32V，慢断，50A分断能力，典型I²t约0.14A²s）；`D_REV` 为 SS54，`D_TVS` 为 SMBJ15A。保护链是 `VIN_RAW → F_IN → VIN_FUSED → D_REV → VIN_12V`，TVS接在VIN_12V-GND。保险丝/TVS/SS54仍需按实际输入源、启动涌流和热条件核算。
- `J1` XT60 与 `J2` DC座直接并联到 `VIN_RAW`，无输入源OR-ing；只能接一个电源。
- `L1` 仍为 `XRNR8040-33uH/M`（C5339769，33µH，额定约1.8A、饱和约2.05A、DCR约97mΩ）。LM2596S-5.0本身的3A标称能力不代表整板3A输出；必须先建立5V负载预算，特别是ESP32、MQ-2加热器、LCD及J_ACT外设供电。若需更高电流，可评估33µH、4A/6A的XR1050-330M，但其11.5×10.1mm封装不同于当前8×8mm器件，需重新布板，不是drop-in替换。
- `C_MQ1` 与 `C_MQ2` 均为100nF并联在 `MQ2_ADC`-GND，总标称200nF；分压等效源阻抗约120kΩ，τ≈24ms，5τ≈120ms。
- `U_SHT.6 nRESET` 显式NC；`U_SHT.7 R` 经0Ω接GND。
- **Rev D更正**：旧审计曾称`BOOT1`未见明确外部下拉，但最终原理图原生网表/PCB PAD_NET显示`R_BOOT1=10kΩ`已接在`BOOT1–GND`，本地`eda_netlist_erc`的`boot`提示为位号/拓扑识别误报。无需也不应重复增加下拉。
- `U_ESP32` pin16直接接主板5V。通过ESP32-DevKitM-1自身USB口供电时，可能向主板5V轨及LM2596输出反灌；在增加power mux/理想二极管/明确断开跳线前，禁止同时接入模块USB和主板5V。
- `J_UART1` pin1=5V、pin3=UART1_TX、pin4=UART1_RX；绿板对应pin1=3V3、pin3=TX、pin4=RX。不得用直通排线连接。`J_ACT1..4`是蓝板PWM输出，绿板`J_OUT1..4`也是输出，二者不是可直接互连的输入/输出接口。

### EDA库器件绑定复核（2026-12-29）

原理图属性与BOM的MPN、Supplier Part、Value一致，但PCB库器件名仍保留了旧型号，PNP的Device列也会显示这些旧名称：

| 位号 | PCB库器件名 | 原理图/BOM MPN | 原理图值 |
|---|---|---|---|
| C1 | RST100UF25V004 | RYHV35V100UF6*7 | 100µF / 35V物料 |
| C8/C9 | C0603C200J5GAC7867 | CGA0603C0G100F500JT | 10pF |
| R_MQ2_1 | 0603WAF3002T5E | 0603WAF3003T5E | 300kΩ |
| R_MQ2_2 | 0603WAF2002T5E | 0603WAF2003T5E | 200kΩ |
| R_SHT_R | 0603WAF1002T5E | 0603WAF0000T5E | 0Ω |
| R_TERM | 0603WAF120JT5E | 0603WAF1200T5E | 120Ω |

这不是原理图/BOM属性冲突，当前BOM的实际料号和值彼此一致；但PCB Device绑定与PNP Device名称仍旧，可能误导后续维护或装配审核。应在JLCEDA中将这些器件重新绑定到正确库器件/封装，再重新导出PNP并重跑一致性检查。
