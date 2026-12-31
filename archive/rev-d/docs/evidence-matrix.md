# 证据矩阵：图片 → 设计决策 → 未证实部分

参考图位于 `docs/reference/`，文件名前两位为证据编号。所有图片由用户提供；未经原始工程文件交叉核对。

| 证据 | 图上可辨事实 | 本仓库采用的设计决策 | 不能据此证明/仍待实测 |
|---|---|---|---|
| `01_purple_board.jpg` | 紫色板，丝印含 `BEAR-Pi`/版本标识、树莓派标志；4 个黄色 Amass 类大电流接口；2 个 4 位接线端子；两路大电感 DCDC；顶部/底部安装孔 | `hardware/purple-bear-pi/`：独立设计为 **BEAR-Pi 双路 5V 电源分配板**。12V 经 XT60/DC 座输入；两路 LM2596S-5.0 分别输出 `5V_A`、`5V_B`；每路带指示灯，经 2 个 XT30 + 1 个 4P 3.96mm 端子输出 | 原板真实网络、继电器/元件准确型号、各接口电流定额、是否含通信功能、效率/温升、保护电路均未验证；本设计两路 5V 并联前未做均流/隔离，不能把两路输出并接使用 |
| `02_controller_pair.jpg` | 黑色手持控制器（双摇杆、显示屏、按键）与带屏接收机；无线模块/连接线 | 视为**现成遥控器套件/外设**，不伪装成自制 PCB；首版上位机/固件不绑定该套件私有协议，预留 MANUAL 速度和模式接口 | 不能证明其具体型号、射频协议、摇杆校准或与蓝板直接兼容性 |
| `03_green_render.jpg` | 绿色小板；中央 QFP 主控；4 个三针/大电流类输出；2 个绿色端子；DC 座/USB/按键/黄色大容量电容/两排 3x? 接口 | `hardware/green-ctrl/`：独立设计为 **四路 PWM 控制器**。STM32F103C8T6 + 8MHz 晶振；5V BEC/DC 输入；四路 3-pin `OUT1..OUT4`（5V/GND/PWM）；I²C、UART、RC 输入、SWD、按键与状态灯 | 原板芯片具体型号/数量、输出级驱动芯片、电流与隔离等级未知；本设计输出为逻辑级 PWM，不直接驱动大电流负载；需外部 ESC/驱动板 |
| `04_eda_3d.jpg` | 嘉立创 EDA 专业版；工程含 `Board1 → Schematic1` 三页（外设/电源/主控）与 `PCB1`；蓝板 3D 预览；可见 `PLUG MAP`、`PIG-BEAR`、`STM32F103VET6` | `hardware/blue-main/` 采用同层次的组织：一个 `Schematic1` 含三张图页（P1 电源、P4 主控、P3 外设）和一个 PCB；另建两套独立 EDA 工程 | 编辑器版本/保存时间与原工程的完整器件属性无法从截图恢复；本工程为新建工程，非原工程文件 |
| `05_eda_pcb_top.jpg` | PCB 截图左侧网络面板：网络(126)、飞线(2)、GND、VCC+3V3；顶层红/底层蓝；板内接口分区、PLUG MAP 与底部大电流接口 | 蓝板 2 层、外形 5100×3800 mil（129.54×96.52 mm）圆角；连接器沿板边分区，功能块与截图相近 | 126 网络是原截图状态，不是本仓库必须达到的数字；本重建 NET 数由 EDA 导出为准 |
| `06_eda_pcb_lcd.jpg` | 顶视图丝印 `LCD`、`SWD`、`USB`、`ON`、`XT60`、`DC`、`PLUG MAP`、`PB/PD/PE`、`PIG-BEAR STM32F103VET6 ROBOTZ` | 蓝板引出 `LCD_SPI` 8P、`J_SWD` 4P、USB-C 数据、XT60、DC 座、执行的 3-pin PWM 等；`J_SWD`、`J_EXP` 2×10 扩展口；`J_ACT1..4` 三针执行器口 | 原图里每个连接器的确切引脚顺序、电压脚位、端口映射仅部分可辨；本设计引脚表见 `docs/hardware-blue-main.md`，与固件一致但不是从原网表反推 |
| `07_eda_bottom.jpg` `08_bottom_render.jpg` | 底层走线/渲染；`I2C1`/`I2C2` 标注；底面说明 `IF YOU WANT TO USE AS UART4, DONT WELD R1,R2; IF YOU WANT TO USE AS I2C(SOFT) WELD R1,R2 WITH 4.7K` | 蓝板保留两个 4P I²C 接口及 4.7k 上拉配置；本独立设计使用硬件 I²C1/I²C2（不实现软件模拟 UART4 跳线复用） | 原板该跳线复用的精确电路未复现；本板 I²C1/I²C2 分别接传感器模块，不宣称兼容原跳线说明 |
| `09_top_render.jpg` | 顶层 3D 渲染：STM32F103VET6、晶振、去耦/电源、连接器、`PLUG MAP` 版面关系 | 蓝板关键件与布局分区按此靠近：中央 LQFP100 MCU；左侧电源/USB；上侧 LCD/扩展；右侧 4 组排针/执行器接口；下方测试扩展 | 3D 模型器件外观与高度不代表实际封装完全一致；结构干涉与面板开孔未验证 |

## 工程假设摘要

- 蓝板：12V标称输入；当前已有2.5A/32V慢断F_IN、SS54防反接和SMBJ15A TVS。J1 XT60与J2 DC座直接并联，必须二选一供电；ESP32-DevKitM-1自身USB可能向主板5V反灌，尚无power mux/理想二极管隔离。CAN终端固定120Ω，仅适用于总线端节点配置。
- 蓝板四个 `ACT` 接口输出的是 **5V/GND/3.3V PWM 逻辑信号**（TIM3 重映射到 PC6–PC9），不是 12V/24V 大电流功率输出；电缸/驱动器功率级外置。
- 绿板：设计为 **5V BEC/DC 输入** 的四路PWM控制器，并带四路IRLZ44N单向低边功率输出；MOSFET实际来源/5V栅压参数、逐路保护、总线载流和热设计仍需确认。J_DC/J_TERM并联为替代供电入口，不能同时接独立电源。
- 紫板：设计为两路独立5V稳压分配板，带XT30与4P端子；两路输出不能直接并联。当前输入顺序为VIN_RAW→F1→SW_MAIN→SS54→VIN12；SW_MAIN仅有3A/250VAC目录额定、无DC额定且已停产/无库存，属于生产放行阻塞项；两路Buck输入电容纹波余量与功率回路布局仍需优化。未含Qi无线充电。
- 引脚级约束以 `docs/hardware-blue-main.md`、`firmware/include/board.h` 和原理图/网表导出为准。

> 版本注（Rev C，2026-12-29）：上表记录的是从图片到首版设计的证据映射。后续按用户“板载化”要求：蓝板新增 MPU6050-TH/SHT30/MQ-2/ESP32-DevKitM-1 工位，绿板新增四路 IRLZ44N 低边功率级，紫板新增开关/5A 保险丝/SS54 防反接；Rev C 进一步修正 CAN 终端、MQ-2 分压/固件、晶振负载、母线电容等错误，并保留栅极驱动/电感满载/功率布线等 OPEN 项。详见 [`hardware-*.md`](hardware-blue-main.md)、[`verification.md`](verification.md) 与 [`design-review-rev-c.md`](design-review-rev-c.md)。
