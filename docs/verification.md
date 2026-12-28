# 验证记录（Rev B 全板载版，2026-12-29）

> 原则：数值必须来自实际执行记录；**目标构建/宿主测试/软件在环**不等于**实板通过**。本文件只汇总 lead 在本机复核过的结果与 EDA 工具实际输出。本文件记录的是 Rev B（三块板均重排布局布线并新增板载功能/保护，补 4×φ3.2 mm 非金属安装孔）。

## 1. Python 软件栈（协议、仿真、导航、上位机、TCP 端到端）

环境：`C:\ProgramData\anaconda3\python.exe` 3.13.5；PyQt5、numpy、matplotlib、pytest、pyserial、ziglang 已安装。

```powershell
cd C:\Users\Administrator\Documents\deepseek-harness\default-workspace\pig-bear-robotz-repro
C:\ProgramData\anaconda3\python.exe -m pytest tests -q
```

Rev B 后实测输出：`84 passed in 35.05s`（0 failed / 0 skipped；此前 2026-12-28 复跑为 `84 passed in 30.35s`）。测试分布：

| 文件 | 用例 | 覆盖 |
|---|---:|---|
| `tests/test_protocol.py` | 26 | CRC、编码、解码、流式解析、分片/粘包/坏帧重同步、测试向量 |
| `tests/test_sim.py` | 21 | 差速/悬挂/环境/安全状态机、500 ms 看门狗、ESTOP、故障/告警、场景 |
| `tests/test_navigation.py` | 20 | A* 栅格避障、路径有效性、DWA 安全速度、碰撞检查、闭环 |
| `tests/test_host_core.py` | 9 | 航位推算、告警、CSV/HTML 报告、端点解析、串口缺失报错 |
| `tests/test_e2e.py` | 6 | 真实 TCP 子进程/线程服务：握手、ARM、驱动、AUTO、ESTOP、断链、过温、气体 |
| `tests/test_gui.py` | 2 | 真实 PyQt5 MainWindow 离屏连接线程仿真，点击控件、导出、截图 |

> Rev B 只改动了硬件工程/生产资料/硬件与验证文档；软件未改。pytest 会重新生成 `docs/screenshots/host_dashboard.png`，本次复跑后的截图已随 Rev B 提交。

### 真实 TCP 闭环演示（软件未改，沿用 2026-12-28 lead 复跑）

```powershell
C:\ProgramData\anaconda3\python.exe -m sim.demo --timeout 25 --print-every 2.0
```

实际末尾输出：

```text
[demo] result: REACHED goal=(4.10,2.30) dist=0.144m elapsed=8.17s samples=33 nav_status=reached replans=10 fault_flags=0x00
```

（真实 TCP 的线程/进程调度使耗时与距离有小幅波动；实现工程师另一轮为 `dist=0.133m elapsed=8.37s`，结论一致。）

## 2. STM32 固件目标构建

```powershell
C:\ProgramData\anaconda3\python.exe firmware\build.py
```

- 工具链：pip `ziglang 0.17.1`（`zig cc` / `clang version 22.1.8`），目标 `thumb-freestanding-eabi -mcpu=cortex_m3 -Os -nostdlib`。
- 10 个目标 C 源文件（含启动文件）编译、链接；**compiler warnings = 0**；入口 `Reset_Handler = 0x08000159`（ELF machine 40 = ARM）。
- 体积（[`firmware/build/size.txt`](../firmware/build/size.txt)）：`.isr_vector` 304 B、`.text` 12388 B、`.ARM.exidx` 64 B → FLASH 镜像 **12796 / 524288 B（2.44%）**；`.data` 4 B、`.bss` 1612 B → 静态 RAM **1616 / 65536 B（2.47%）**，另保留 4 KiB 栈。
- Rev B 板载 MPU6050-TH、SHT30、MQ-2、ESP32-DevKitM-1 工位仍接原 I²C1/I²C2/PA0/USART1 网络，CAN/PWM/LCD 等引脚不变，因此固件引脚表无需改动；MPU6050-TH AD0 接地（0x68）、SHT30 ADDR 接地（0x44）、MQ-2 采用 10k 负载电阻与 5V 供电，与固件约定一致。ESP32 侧未提供或编译独立固件。
- 这是 ARM 目标 ELF/BIN/HEX 构建结果，不是实板亮机或时序测试。

## 3. 固件宿主 C 测试与跨语言协议对拍

```powershell
C:\ProgramData\anaconda3\python.exe firmware\tests\run_tests.py
```

- Rev B 后复跑：**24/24 test cases passed，1342/1342 checks passed，0 failed**，退出码 0。
- 覆盖：CRC 向量、HELLO/HEARTBEAT/TELEMETRY/COMMAND/ACK/EVENT 帧、坏帧、任意字节分片、粘包、垃圾前导重同步、启动默认态、未 ARM 限制、速度/角速度/高度限幅、ESTOP 优先、500 ms 链路超时与恢复、环境/倾角故障、看门狗、悬挂反馈无效保护、互补滤波、四路 PID 饱和/抗饱和/闭环收敛、遥测换算、传感器换算、CAN 电机帧、板级引脚表。
- C 编码器与 `firmware/tests/reference_protocol.py`、`protocol/test_vectors.json` 的 6 类规范帧逐字节一致；4 条 CRC 向量与 canonical HELLO 对拍通过。
- 运行日志保存在 `firmware/build/host/test_run_output.txt`（构建产物目录不随源码强推）。

## 4. 嘉立创 EDA 专业版 Rev B 验证

工具：JLCEDA Pro 4.1.128（官方 CLI + dsh-eda-mcp）。三块板均在 Rev B 工程上直接执行 `pcb_Drc.check(true,false,true)` 与 `eda_delivery_checklist`（`pcbDrc=true`），报告写入各板 `exports/eda_delivery_checklist.md`。最终结果：

| 板 | 器件/网络 | 板框 / 机械孔 | DRC 违规 | 交付清单 | 走线/过孔/铺铜 | 最小线宽 | ERC | 最终报告 |
|---|---:|---|---:|---|---|---:|---|---|
| 蓝板 PIG-BEAR MAIN Rev B | 82 / 67 | 5100×3800 mil（129.5×96.5 mm），2 层，4×φ3.2 mm NPTH | **0** | **pass**（0 failed / 0 skipped） | 2756 段、360 过孔、2 个 GND 铺铜 | 6 mil | 11 pass / 0 fail / 4 warn / 0 skip | [`blue-main/exports/eda_delivery_checklist.md`](../hardware/blue-main/exports/eda_delivery_checklist.md) |
| 紫板 BEAR-Pi Rev B | 29 / 11 | 4400×3600 mil（111.8×91.4 mm），2 层，4×φ3.2 mm NPTH | **0** | **pass**（0 failed / 0 skipped） | 240 段、29 过孔、2 个 GND 铺铜 | 8 mil | 7 pass / 0 fail / 2 warn / 5 skip | [`purple-bear-pi/exports/eda_delivery_checklist.md`](../hardware/purple-bear-pi/exports/eda_delivery_checklist.md) |
| 绿板 GREEN-CTRL Rev B | 60 / 32 | 3150×4000 mil（80.0×101.6 mm），2 层，4×φ3.2 mm NPTH | **0** | **pass**（0 failed / 0 skipped） | 667 段、80 过孔、2 个 GND 铺铜 | 6 mil | 9 pass / 0 fail / 4 warn / 2 skip | [`green-ctrl/exports/eda_delivery_checklist.md`](../hardware/green-ctrl/exports/eda_delivery_checklist.md) |

### 4.1 Rev B 改动与逐板验证说明

**蓝板（82 器件 / 67 网络；BOM 38 个物料行，合计 82 个位号）**
- 新增第四页 `P5`，10 个新增板载器件：`U_IMU`(MPU6050-TH，3.3V，AD0→GND，INT NC)、`U_SHT`(SHT30-DIS-B2.5KS，ADDR→GND，nRESET→3V3，R 脚经 `R_SHT_R` 10k→GND，ALERT NC)、`C_SHT1` 100nF、`C_SHT2` 10µF、`MQ2`(板载 MQ-2 裸传感器：H-H 5V/GND，A0/A1→5V，B0/B1→`MQ2_AOUT`)、`R_MQ2_LOAD` 10k 负载到 GND、`U_ESP32`(ESP32-DEVKITM-1，5V/GND，TX→`UART1_RX`，RX→`UART1_TX`，其余 NC)、`C_ESP1` 10µF、`C_ESP2` 100nF。原 I²C1/I²C2/MQ2/UART1 接口保留为测试/扩展。
- 布局：在蓝板右侧新增模块湾，板宽由 4000 mil 扩到 5100 mil；原功能分区保留并把新增模块集中到右侧，U_IMU/SHT30/MQ2 垂直排列，ESP32 天线端朝上靠边；四角新增 `MH1..MH4` NPTH 安装孔。
- 布线：Rev B 重新执行 ULTRA_FAST（用户已授权自动布线初稿+人工复核），`PWR` 类（GND/3V3/5V/VIN_12V）目标 24 mil，其余 8 mil；初稿产生 222 段 5 mil 细颈，已全部人工改为 6 mil；人工调整 `R_MQ2_LOAD` 避开 MPU6050-TH 模块右侧安装孔、调整 `R_VBAT1` 避开 3V3 走线与焊盘、删 2 个 USB 屏蔽孔冗余 GND 过孔、用 GND-only KEEP 自动补线修复删除段，并重建双面 GND 铺铜；最终直接 `pcb_Drc.check` 为空数组，最小线宽 6 mil。
- 交付清单：`netlist-erc` 11 pass/0 fail/4 warn/0 skip（82 器件、67 网络）；`pcb-audit` violations 0、warnings 1；Gerber 15 条目，zip 文件 276,939 B。
- 4 条 ERC warn（均为启发式计数/误报，不是电气 fail）：① `unconnected-pin` 71 个 pin 在空网络——新增模块未用脚与原有未用脚都已在原理图用 NC 标记，netlist 中其 net 为空；② `reset` 2 项——实际存在 `R_NRST`/`C_NRST`/`SW_RST` 网络；③ `boot`——实际存在 `R_BOOT1` 10k 下拉与 `R_BOOT0`/`JP_BOOT`；④ `type-c-cc`——实际存在 `R_CC1`/`R_CC2` 各 5.1k 到 GND。
- 剩余审计警告 1 条：`3V3` 有 140 段 6 mil 细颈/分支低于 16 mil 建议；不触发硬 DRC（硬门限 6 mil 通过且最小线宽=6）。
- Rev B 新板载器件全部进入 BOM 与坐标文件；未标 DNP。原 Rev A 工程保存在 Git 历史。

**紫板（29 器件 / 11 网络；BOM 15 个物料行，合计 29 个位号）**
- 工程用干净 Rev B 重建：`Schematic1/P1` 重画 29 器件；输入保护链 `J_IN/J_DC → VIN_RAW → SW_MAIN(KCD11-2P-W) → VIN_SW → F1(保险座含5A保险丝和保险盖) → VIN_FUSED → D_REV(SS54，A→VIN_FUSED，K→VIN12) → VIN12`；后级 U1/U2 双路 LM2596S-5.0、L1/L2、D1/D2、C1..C8、LED1/2、R1/2、J_A1/A2/B1/B2、J_TA/J_TB 与原设计一致。新增 `SW_MAIN`、`F1`、`D_REV` 3 个器件；网络新增 `VIN_RAW/VIN_SW/VIN_FUSED/D_REV 后 VIN12` 的保护分区（净增 3 个网络：11 对 8）。
- 布局：板框 4400×3600 mil；保护链沿左上角排布，J_IN 在左缘、J_DC 在左下，双路 DCDC 上下对称，输出 XT30/4P 端子靠右/上下边缘；4 个 NPTH；新增丝印 `BEAR-Pi REV B`、输入/保护说明、`5V_A/5V_B`、`12V IN`、`SW_MAIN`（修复初始“无丝印文本”审计警告）。
- 布线：ULTRA_FAST，`PWR` 类 24 mil/neck12、信号 8 mil；重布 2 次修正 `D_REV` 与邻近器件重叠后 DRC 0；最终 240 段、29 过孔、2 个 GND 铺铜、最小线宽 8 mil；`eda_delivery_checklist` pass，ERC 7 pass/0 fail/2 warn/5 skip，**PCB 审计 violations 0 / warnings 0**。
- ERC 2 warn：① `unconnected-pin` 10 个 pin（XT60/DC-005 机械脚与 J_A1/A2/B1/B2 固定脚等，已显式 NC）；② `power-rail` 未被脚本识别——脚本只识别 3V3/5V/VCC/VDD/VBAT 命名，本板输出网络为 `5V_A/5V_B`，实际由 U1/U2 产生。5 skip 为无 USB/晶振/复位/BOOT/Type-C 的不适用检查。
- Gerber 15 条目，zip 文件 107,911 B；BOM 15 行/29 位号。

**绿板（60 器件 / 32 网络；BOM 21 个物料行，合计 60 个位号）**
- 新增第二页 `P2`，22 个新增功率级器件：`Q1..Q4` IRLZ44NPBF（TO-220，低边，S→GND、D→`OUT_DRAINn`）；`R_G1..4` 100Ω（`OUTn_PWM→GATEn`）；`R_GS1..4` 10k（`GATEn→GND`）；`D_F1..4` SS54（A→`OUT_DRAINn`，K→`VLOAD`）；`J_POUT1..4` KF301-2P（Pin1=`VLOAD`，Pin2=`OUT_DRAINn`）；`J_VLOAD` KF301-2P（`VLOAD/GND`）；`C_VLOAD` 100µF/25V。原有 MCU/电源/接口/逻辑 PWM 头全部保留。
- 布局：板框 3150×4000 mil；原控制/接口区整体上移 300 mil，底部划出功率级：4×TO-220 一行、栅极电阻近栅极、续流二极管居中、4 个 2P 功率输出端子与 J_VLOAD/C_VLOAD 靠板子下缘；4 个 NPTH；更新丝印为 Rev B/功率输出说明。
- 布线：ULTRA_FAST（neck6/8、PWR 24 mil、信号 8 mil，规则 width8/clearance8/holeToHole12/via24/12），一次自动布线得到 667 段、80 过孔、2 个 GND 铺铜，最小线宽 6 mil；重建铺铜后直接 DRC 空数组；`eda_delivery_checklist` pass，ERC 9 pass/0 fail/4 warn/2 skip，PCB 审计 violations 0、warnings 1（`3V3` 29 段 8 mil 低于建议 16 mil；非硬违规）。
- ERC 4 warn：`unconnected-pin` 21 个已显式 NC 的未用 pin；`crystal` 2 项（实际 Y1 8MHz + C_Y1/C_Y2 20pF 存在）；`reset` 2 项（R_RST/C_RST/SW_RST 存在）；`boot`（实际 R_BOOT 10k 下拉存在）。2 skip 为无 USB/Type-C 的不适用检查。Gerber 15 条目，zip 文件 123,042 B；BOM 21 行/60 位号。

> 关于“全部元件都实现”的口径：三块板的所有 BOM 位号（82+29+60=171 个）均在 PCB 上放置、完成连线并纳入 BOM/坐标文件，无 DNP/空贴。蓝板 MPU6050 与 ESP32 为**板载模块工位**（模块直接装在主板上；MPU6050-TH 为 6P 通孔模块、ESP32 为 34P 开发板模块），SHT30 与 MQ-2 为器件级；并非把所有模块拆成裸芯片重画；ESP32 的 WiFi 功能仍需用户写入现成/自研 ESP32 固件。

## 5. 已产出的生产资料

| 板 | BOM（UTF-16LE TSV） | 坐标（Pick&Place） | Gerber zip | 校验 |
|---|---|---|---|---|
| 蓝板 | `PIGBEAR_MAIN_BOM.csv`（38 物料行 / 82 位号） | `PIGBEAR_MAIN_PNP.csv` | `PIGBEAR_MAIN_GERBER.zip`（15 条目，276,939 B） | zip `testzip()` 无损坏；目录 `hardware/blue-main/exports/` |
| 紫板 | `BEAR_PI_BOM.csv`（15 物料行 / 29 位号） | `BEAR_PI_PNP.csv` | `BEAR_PI_GERBER.zip`（15 条目，107,911 B） | zip `testzip()` 无损坏；目录 `hardware/purple-bear-pi/exports/` |
| 绿板 | `GREEN_CTRL_BOM.csv`（21 物料行 / 60 位号） | `GREEN_CTRL_PNP.csv` | `GREEN_CTRL_GERBER.zip`（15 条目，123,042 B） | zip `testzip()` 无损坏；目录 `hardware/green-ctrl/exports/` |

> Gerber zip 包括顶层/底层铜、丝印、阻焊、锡膏、板框、钻孔等；属于工程文件，不构成生产签核。未调用任何下单 API。`eda_delivery_checklist` 的 PASS 文案自带“可以下单，仍需用户确认”，实际投产仍需用户确认并建议先打样验证。

## 6. 三态账本

### 已完成（有产物 + 可复跑检查）

- 三块板 Rev B 原生 eprj3 工程、原理图、PCB、双面 GND 铺铜、4×NPTH 安装孔、最终丝印与导出资料；
- 蓝板 Rev B 全板载 MPU6050-TH/SHT30/MQ-2/ESP32-DevKitM-1 工位；绿板 Rev B 四路板载 IRLZ44N 低边功率级；紫板 Rev B 输入开关/5A 保险丝/SS54 防反接；
- 所有 171 个 BOM 位号落位并进入 BOM/PNP；三块板 DRC 0、交付清单 pass；
- 蓝板 STM32F103VET6 固件源码、目标 ELF/BIN/HEX 构建、宿主 24/24 用例（Rev B 后复跑）；
- 协议 v1、仿真、A*/DWA、PyQt5 上位机、84 项 pytest 与真实 TCP E2E（Rev B 后复跑 84 passed/35.05 s）；
- 硬件文档、需求脱敏摘要、证据矩阵、验证记录与 Rev B 截图。

### 部分完成 / 必须披露

- 三块板仅完成**工程验证（目标构建/EDA DRC/ERC/交付清单）**，未打样、未上电、未做实物 bring-up、装配、热/EMC/电源纹波/带载测试；
- 蓝板 ERC 启发式 warns（71 个 NC pin 计数、reset/boot/CC 误报）与绿板 ERC 启发式 warns（21 个 NC pin、crystal/reset/boot 误报）仍在；蓝/绿板 3V3 有 6/8 mil 细颈/分支低于 16 mil 建议；均不是 DRC 硬违规，交付清单 pass；
- 蓝板新模块为板载**模块工位**（MPU6050-TH、ESP32-DevKitM-1），未绘制/未验证裸 MPU6050 QFN24 或 ESP32 模组 RF 电路；ESP32 未提供独立固件；MQ-2 未标定 R0/ppm；SHT30 的裸芯片 DFN-8 贴装与 `R_SHT_R` 保留脚处理需按样片确认；
- 绿板功率级为**单向低边 MOSFET 开关**，不是 H 桥；MCU 3.3V 栅压未达到 IRLZ44N 数据手册 4.5–5V 的 Rds(on) 测试条件，只适合中低电流演示/验证，满载需栅极驱动与热设计；VLOAD 建议 ≤24V（C_VLOAD 25V 限制）；无过流/短路/反接保护；绿板仍无独立固件；
- 紫板为 5A 输入保险丝座（含保险丝）+ SS54 防反接，总输入限流 5A 且存在二极管压降；两路 5A 通道不可并接；未实测纹波/效率/温升/反接/短路；
- 上位机串口未接实机；ROS 2 仅源码脚手架未构建；固件与仿真/上位机的轮半径/轮距与报警阈值默认仍不一致（固件 0.0325 m/0.160 m；仿真/上位机 0.060 m/0.32 m），实机前需统一或标定。

### 阻塞与解锁

| 阻塞 | 原因 | 解锁步骤 |
|---|---|---|
| 1:1 原版复现 | 原 EDA 工程、完整网表、BOM、固件缺失 | 取得原始 eprj/eprj3、原理图/PCB、固件或实物后逐项 diff；本仓库只可作为独立重建 |
| 实板验证 | 无蓝/绿/紫样机与外设 | 打样/装配 → 上电限流 bring-up → SWD 烧录 `firmware/build/pigbear_firmware.elf` → 逐项验证时钟/串口/I²C/ADC/PWM/CAN → 接入 ESP32/上位机后闭环 |
| 绿板满载功率验证 | 3.3V 栅压/热/端子/铜箔载流未实测 | 增加栅极驱动/散热与电流采样，做降额与温升测试后再声明电流指标 |
| ESP32 功能 | 仅硬件工位与 UART 连线 | 烧录现成 AT/桥接固件或编写 ESP32 固件，并在实板验证串口握手 |
| ROS 2 实机 | 本机无 ROS 2、无 RPLIDAR/底盘接口 | 在安装 ROS 2 的目标机 `colcon build`，把 `ros2_ws` 节点与真实底盘/雷达接通；目前仅 `py_compile` |
| 机械/无人机/无线充电 | 无 CAD 输入与实物，且不在本次 Rev B 范围 | 另行补齐机械模型、Qi 模块选型与安全设计 |

## 7. 原始运行证据位置

- 固件：`firmware/build/size.txt`、`firmware/build/host/test_run_output.txt`、`firmware/build/pigbear_firmware.{elf,bin,hex,map}`（二进制不进 Git，按 `firmware/build.py` 可重建）
- EDA：每板 `exports/eda_delivery_checklist.md` 与 BOM/PNP/Gerber；工程源在各板 eprj3 文件夹
- 上位机截图：`docs/screenshots/host_dashboard.png`（由 `tests/test_gui.py` 真实 `QWidget.grab().save()` 生成）
- 各板 Rev B PCB 截图：`docs/screenshots/blue_pcb.png`、`purple_pcb.png`、`green_pcb.png`
- 协议向量：`protocol/test_vectors.json`
