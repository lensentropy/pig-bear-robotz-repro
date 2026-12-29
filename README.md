# PIG-BEAR 巡检机器人复现工程（Rev C 设计审查修正版）

> **定位：基于证据的独立重实现，不是原工程的 1:1 逐线克隆。**
>
> 输入只有一份学生创新训练项目申请书和 9 张参考图片，没有原始嘉立创 EDA 工程、网表、BOM、固件或实物。项目书脱敏摘要见 [`docs/project-requirements.md`](docs/project-requirements.md)，每条图片证据如何落到设计见 [`docs/evidence-matrix.md`](docs/evidence-matrix.md)。
>
> 当前层次：**工程静态审计 + 软件在环/仿真验证，尚未达到生产放行**。Rev C已修正CAN终端、MQ-2分压/滤波、晶振负载、SHT30 nRESET、蓝板输入保护、绿板TC4427驱动/VLOAD保护、紫板F1前置/SS54防反接/TVS及电感电容升级。2026-12-29对上传的原生PCB、BOM、PNP和Gerber进行了独立静态审计：三板位号集合一致、原理图/BOM关键属性无冲突、Gerber ZIP CRC通过；另发现蓝板7处、绿板2处PCB库Device名称与实际MPN不一致，需更新库绑定后重新导出PNP。仍有关键硬件OPEN项：蓝板L1约1.8A额定/2.05A饱和、BOOT1默认下拉、ESP32 USB反灌、输入源并联和板间UART/PWM不兼容；绿板驱动器到MOSFET栅极布线约26–46mm、MOSFET物料来源与5V参数未核验、逐路保护/固件缺失；紫板SW_MAIN没有DC额定且停产、输入电容纹波余量小、Buck功率回路布局需紧凑化。实板、热、浪涌、EMC和ROS 2实机联调均未验证。详见[`docs/engineering-audit-2026-12-29.md`](docs/engineering-audit-2026-12-29.md)、[`docs/design-review-rev-c.md`](docs/design-review-rev-c.md)和[`docs/verification.md`](docs/verification.md)。

## 2026-12-29 上传快照审计说明

- 本次审计基于上传的项目ZIP；ZIP不含`.git`，因此不能验证提交历史、remote或直接推送GitHub。
- 三板PCB/原理图/BOM/PNP位号集合一致，PNP坐标/角度/面别与PCB一致，原理图/BOM关键属性未发现冲突；Gerber ZIP CRC检查通过。另发现蓝板7处、绿板2处PCB库Device名称漂移，需在EDA中更新绑定并重导PNP。
- 如需在本机继续使用DeepSeekharness/Codex，请先阅读 [`engineering-audit/DEEPSEEK_HARNESS_BRIEF.md`](engineering-audit/DEEPSEEK_HARNESS_BRIEF.md)；该文件按当前上传快照列出了下一阶段具体执行任务。
- 当前静态检查不能替代JLCEDA Pro DRC/ERC重跑，也不能替代实物上电、满载、温升、浪涌和EMC验证。当前工程尚未达到生产放行条件。

## 交付一览

| 模块 | 位置 | 当前内容 | 验证状态 |
|---|---|---|---|
| 蓝板主控 **PIG-BEAR MAIN Rev C** | [`hardware/blue-main/`](hardware/blue-main/) | 四页原理图（电源/主控/外设/板载模块），**四页均经 eda_schematic_audit 几何/分区审查（5 pass/0 fail/0 warn/1 skip）并修正标题栏/网格问题**；2 层 129.5×96.5 mm PCB；**板载 MPU6050、SHT30、MQ-2、ESP32-DevKitM-1 工位**；4 个 NPTH；Rev C 修正 R_TERM=120Ω、MQ-2分压300k/200k并新增C_MQ1/C_MQ2 100nF滤波、晶振10pF、SHT R 0Ω、**SHT30 nRESET显式NC**、C1 35V聚合物、新增C_ESP3 10µF+C_ESP4 100nF近端去耦；**输入链 VIN_RAW→F_IN=06T2.5A32V→VIN_FUSED→D_REV=SS54→VIN_12V→D_TVS=SMBJ15A（仅12V标称）**；BOM、坐标、Gerber、检查报告 | **88 器件 / 69 网络**；DRC 0、清单 pass；**仍有BOOT1默认下拉、ESP32 5V/USB反灌隔离、L1电流能力、输入源并联、3V3细线/VIN过孔规格等OPEN项**，实板未测 |
| 紫板 **BEAR-Pi Rev C** | [`hardware/purple-bear-pi/`](hardware/purple-bear-pi/) | 双路独立 5V 配电（12V→两路 LM2596S-5.0；2×XT30 + 4P 端子/路）；**开关、5A 保险丝座、SS54 防反接、D_TVS=SMBJ15A（仅12V标称，Vrwm15V/钳位24.4V/600W）**；Rev C 换 **AGA1040330MTB 33µH/5.5A/5.7A** 电感、C1/C2=100µF/35V/80mΩ、C5/C6=220µF/10V/35mΩ 低 ESR 聚合物；**全部功率干线 1.5mm（59.06mil）局部 0.75mm（29.53mil）**，重排全板；**原理图按输入保护/通道A/通道B三条功能带重新分区布局**（schematic audit 0 fail/0 warn）；4×NPTH | 30 器件 / 11 网络；DRC 0、清单 pass、审计 0 警告；**当前F1在SW_MAIN之前；SW_MAIN仍仅3A/250VAC、无DC额定且已停产/无库存，属于放行阻塞项；输入电容纹波余量与Buck布局仍OPEN**，实板未测 |
| 绿板 **GREEN-CTRL Rev C** | [`hardware/green-ctrl/`](hardware/green-ctrl/) | STM32F103C8T6 四路 PWM 控制板 + **四路板载 IRLZ44N 低边功率级、续流二极管、VLOAD 输入与 2P 功率输出端子**；Rev C 新增 **2×TC4427COA（5V BEC，双路1.5A峰值）+2×100nF去耦+4×10kΩ OUT_PWM输入下拉 R_PD1..4**、晶振10pF、**C_VLOAD=100µF/63V 聚合物 MA63V100M10X10/C54321630（30mΩ、3.1A@100kHz）**；**VLOAD总输入F_VLOAD=06T5A32V（BOM供应商电气曲线需核验）+SMBJ24A TVS**；**VLOAD/OUT_DRAIN干线60mil（局部30mil）**；**P1/P2原理图按功能分区重排**（schematic audit 0 fail/0 warn）；5V BEC；4×NPTH | **70 器件 / 37 网络**；DRC 0、清单 pass；**5V下Rds(on)/热/开关损耗、GND/5V载流、逐路/反接/过温保护、硬件使能/UVLO、绿板固件仍未完成**；蓝板50%中位与绿板单向低边零命令语义不兼容，实板未测 |
| 蓝板固件 | [`firmware/`](firmware/) | STM32F103VET6 寄存器级裸机；协议 v1、差速、四路悬挂 PID、互补滤波、安全状态机、CAN 电机帧；Rev C 修正 I²C 单字节读/STOP、USART2 时钟、HSE 回退分频、IWDG /32、CAN 发送队列与停机撤销、MQ-2 有效负载常数、HSI 降级 PWM 20kHz；PWM 时钟参数抽为纯函数并有宿主回归测试 | ARM 目标构建 **0 warnings**（FLASH 13828 B、RAM 1832 B）；宿主 C 测试 **25/25、1351/1351**；**寄存器级未实板验证** |
| 通信协议 | [`protocol/`](protocol/) | PigBear Link Protocol v1 规范、Python 编解码/流式解析、测试向量 | CRC-16 `"123456789"`→`0x29B1`；C 与 Python 6 类帧逐字节对拍通过 |
| 仿真器 | [`sim/`](sim/) | 四轮差速 + 二阶主动悬挂 + 温湿度/气体/电池 + 安全状态机 + TCP 服务 | 纳入 84 项 pytest；真实 TCP 端到端通过 |
| 上位机 | [`host/`](host/) | PyQt5 监控界面：TCP/串口、ARM/模式/速度/悬挂、地图 + A* + DWA、告警、历史曲线、CSV/HTML 报告 | GUI 离屏真实控件测试通过；实机串口未测 |
| ROS 2 脚手架 | [`ros2_ws/`](ros2_ws/) | 导航与遥测桥接节点源码、launch、package 元数据 | **仅语法检查，未 `colcon build`/未运行**（本机无 ROS 2） |
| 文档 | [`docs/`](docs/) | 需求、证据、三块硬件说明、固件/上位机/仿真说明、验证记录、截图 | 验证数字均来自实际运行输出 |

### 界面与 PCB 预览

![PIG-BEAR PyQt5 监控上位机在仿真模式下的真实窗口截图](docs/screenshots/host_dashboard.png)

*上位机真实 PyQt5 窗口（仿真数据）：地图/A*+DWA、遥测、告警、历史曲线；图中 340 ppm 为 demo 场景注入的告警带，不是实测环境值。*

| 蓝板 PCB（已完成布线/铺铜） | 紫板 BEAR-Pi | 绿板 GREEN-CTRL |
|:---:|:---:|:---:|
| ![蓝板 PCB](docs/screenshots/blue_pcb.png) | ![紫板 PCB](docs/screenshots/purple_pcb.png) | ![绿板 PCB](docs/screenshots/green_pcb.png) |

## 当前工程静态审计

在项目根目录运行：

```bash
python tools/rev_c_audit.py
```

报告输出到`engineering-audit/`。续作任务见[`engineering-audit/DEEPSEEK_HARNESS_BRIEF.md`](engineering-audit/DEEPSEEK_HARNESS_BRIEF.md)。

## 快速开始

建议使用 `C:\ProgramData\anaconda3\python.exe`（本机 3.13.5，已安装 PyQt5、numpy、matplotlib、pytest、pyserial、ziglang）。

### 1. 查看硬件

用 **嘉立创 EDA 专业版 4.1.128 或更新版本** 打开以下任一文件（文件夹式工程，需一起保留同目录下的 `sch/`、`pcb/`、`panel/`）：

- [`hardware/blue-main/PIG_BEAR_MAIN/PIG_BEAR_MAIN.eprj3`](hardware/blue-main/PIG_BEAR_MAIN/PIG_BEAR_MAIN.eprj3)
- [`hardware/purple-bear-pi/BEAR_PI/BEAR_PI.eprj3`](hardware/purple-bear-pi/BEAR_PI/BEAR_PI.eprj3)
- [`hardware/green-ctrl/GREEN_CTRL/GREEN_CTRL.eprj3`](hardware/green-ctrl/GREEN_CTRL/GREEN_CTRL.eprj3)

各板 `exports/` 内含 EDA 导出的 BOM、坐标、Gerber 与 `eda_delivery_checklist.md`。**未执行任何 PCB/元件下单操作**；生成生产订单需要用户另行确认。

### 2. 运行仿真 + 上位机

在仓库根目录打开两个终端：

```powershell
# 终端 1：启动仿真机器人 TCP 服务（127.0.0.1:8765，场景正常）
C:\ProgramData\anaconda3\python.exe -m sim.robot_sim --port 8765

# 终端 2：启动 PyQt5 上位机并自动连接
C:\ProgramData\anaconda3\python.exe -m host.pigbear_host --connect --host 127.0.0.1 --port 8765
```

也可以单独运行自动导航演示（仿真器 + A* + DWA 闭环）：

```powershell
C:\ProgramData\anaconda3\python.exe -m sim.demo --timeout 25 --print-every 2.0
```

### 3. 构建与测试固件

```powershell
# 目标构建：生成 firmware/build/pigbear_firmware.{elf,bin,hex,map} 与 size.txt
C:\ProgramData\anaconda3\python.exe firmware\build.py

# 宿主 C 测试 + C/Python 协议字节级对拍
C:\ProgramData\anaconda3\python.exe firmware\tests\run_tests.py
```

### 4. 运行全部软件测试

```powershell
C:\ProgramData\anaconda3\python.exe -m pytest tests -q
```

## 已实测结果（2026-12-29，本机）

| 检查 | 命令 | 实际结果 |
|---|---|---|
| 协议/仿真/导航/上位机/E2E | `python -m pytest tests -q` | 本次容器复跑 **82 passed / 1 skipped**（PyQt5 GUI测试模块因环境缺少PyQt5而跳过）；此前Windows记录84 passed |
| 固件宿主测试 | `python firmware\tests\run_tests.py` | **25/25 用例，1351/1351 断言通过**，退出码 0；含 72MHz/8MHz HSI 回退/16MHz 通用 PWM 时钟配置回归；C↔Python 6 类帧、4 条 CRC 向量与 6 条规范帧 PASS；寄存器级外设未执行 |
| 固件目标构建 | `python firmware\build.py` | 此前Windows记录0 warnings；FLASH 13828 B、静态RAM 1832 B。本次容器无ziglang/ARM工具链，未复跑 |
| A*+DWA TCP闭环 | `python -m sim.demo --timeout 25 --print-every 2.0` | 此前记录到达目标`(4.10,2.30)`，dist=0.144m，elapsed=8.17s，replans=10；属于仿真，不是实车 |
| 蓝板 EDA Rev C | `eda_delivery_checklist` | **归档checklist verdict=pass**；88器件/69网络；ERC 11 pass/0 fail/4 warn/0 skip；DRC 0；PCB审计3V3细线147计数、via-standard 6项；2815段/369过孔；C_MQ1/C_MQ2各100nF并联；C_ESP3 10µF+C_ESP4 100nF；Gerber ZIP 15项、CRC通过；L1电流能力、BOOT1、ESP32 USB反灌和板间接口仍OPEN |
| 紫板 EDA Rev C | `eda_delivery_checklist` | **归档checklist verdict=pass**；30器件/11网络；ERC 7 pass/0 fail/2 warn/5 skip；DRC 0；PCB审计0违规0警告；283段/32过孔；Gerber ZIP 15项、CRC通过；但SW_MAIN无DC额定且停产，输入电容余量/布局未签核 |
| 绿板 EDA Rev C | `eda_delivery_checklist` | **归档checklist verdict=pass**；70器件/37网络；ERC 9 pass/0 fail/4 warn/2 skip；DRC 0；PCB审计有3V3细线warning；817段/105过孔；VLOAD总输入保险丝+SMBJ24A TVS；VLOAD/OUT_DRAIN 60mil干线（30mil颈）；4×R_PD 10k输入下拉；C_VLOAD 63V聚合物；Gerber ZIP 15项、CRC通过；栅极驱动走线偏长、MOSFET来源/热和逐路保护仍未签核 |

本次重新运行的命令与限制见 [`docs/verification.md`](docs/verification.md)；静态BOM/PNP/Gerber审计见[`engineering-audit/rev_c_audit_report.md`](engineering-audit/rev_c_audit_report.md)。

## 硬件引脚/系统约定

- 蓝板固件引脚表与蓝板原理图完全对齐：CAN1 `PB9/PB8`，I²C1 `PB6/PB7`，I²C2 `PB10/PB11`，USART1 `PA9/PA10`，USART2 `PA2/PA3`，SPI1 LCD `PA5/PA7/PA4/PB0/PB1/PB5`，ADC `PA0/PA1`，四路悬挂 PWM `PC6..PC9`（TIM3 全重映射），SWD `PA13/PA14`，USB `PA11/PA12`，按键 `PB12/PB13`，状态灯 `PC13`。详见 [`docs/hardware-blue-main.md`](docs/hardware-blue-main.md) 与 [`firmware/include/board.h`](firmware/include/board.h)。
- 蓝板 Rev C 板载 MPU6050-TH、SHT30-DIS、MQ-2、ESP32-DEVKITM-1；四路`ACT1..4`为**5V/GND/3.3V逻辑PWM输出**。输入链为`VIN_RAW→F_IN=06T2.5A32V→D_REV=SS54→VIN_12V`并有SMBJ15A TVS；J1/J2直接并联，只能二选一。SHT30 nRESET显式NC；MQ-2两颗100nF并联，总电容200nF，τ约24ms。仍需处理L1约1.8A额定/2.05A饱和、BOOT1默认下拉、ESP32自身USB反灌、3V3细线147计数和via-standard6项。
- 绿板 Rev C 新增 `U_GD1/U_GD2` TC4427COA（由 5V BEC 供电，VDD 4.5–18V，输入兼容 3.3V 逻辑），将 `OUT1..4_PWM` 转为 `GATE_DRV1..4` 经 100Ω 驱动 IRLZ44N 栅极，每颗配 100nF 去耦 `C_GD1/C_GD2`，并新增 `R_PD1..4` 10kΩ 对 GND 下拉保证驱动器输入默认低；`VLOAD/OUT_DRAIN` 60mil 干线（局部 30mil 颈）；VLOAD 输入 `F_VLOAD=06T5A32V（当前Xucheng供应商数据需核验）+ D_TVS=SMBJ24A（Vrwm24V，钳位38.9V@15.4A）`；`C_VLOAD` 换为 **100µF/63V 聚合物 MA63V100M10X10/C54321630（10×10mm，ESR30mΩ，纹波3.1A@100kHz）**，耐压高于 TVS 钳位38.9V（仍接近SS54 40V上限）。**5V BEC必须≥4.5V；10k下拉不是硬件使能/UVLO/急停/过流联锁；驱动器到MOS栅极的线长约26–46mm；Tokmas MOSFET的5V RDS(on)/开关损耗/温升、GND/5V载流/热过孔、逐路过流/反接/过温保护、绿板固件仍未完成/实测**；`J_OUT1..4`是输出而非输入；蓝/绿J_UART1电平/脚位不兼容。
- 紫板 Rev C 两路5V相互独立、**禁止并接**；输入链为`J_IN/J_DC→VIN_RAW→F1→SW_MAIN→D_REV→VIN12`，J_IN/J_DC直接并联只能二选一；`SW_MAIN`仅3A/250VAC、无DC额定且停产/无库存，属于生产放行阻塞项。每路CIN额定纹波1.516A，理想3A输出时12V输入纹波约1.479A，余量约2.4%；当前通道B输入电容/旁路电容离U2较远，需重做Buck功率回路布局。

## 缺口与不做假声明

### 已明确没有完成/不能声称的

1. **不是 1:1 复现**：原工程网表/原理图/PCB/BOM/固件缺失，照片只能证明外观与部分接口；本仓库是新的功能设计，引脚、器件和网络由本仓库自己定义并文档化。
2. **全部硬件未上电**：没有实物蓝板/电机/传感器/电缸，不能声称供电、时钟、通信、PWM、CAN、带载、EMC 或任何指标（如响应时间、效率、误差）已达标。
3. **机械 CAD、无人机协同、Qi 无线充电、大电流电缸驱动** 仍不在本次 Rev C 范围；项目书内“四足/四轮”等矛盾按用户确认的“四轮差速 + 主动悬挂、无人机协同暂缓”处理。
4. **紫板/绿板没有独立 MCU 固件**：紫板为纯硬件的电源分配板；绿板仅提供硬件工程，需另移植/编写其固件。
5. **ROS 2 未构建、未运行**：`ros2_ws/` 只是源码脚手架；真实 RPLIDAR/SLAM Toolbox/ROS 部署未验证。
6. **串口链路未实测**：上位机的 `SerialTransport` 只测了不存在端口报错与端点解析；所有 E2E 均走 TCP 仿真。
7. **固件↔仿真存在需在实机前统一的参数差异**：蓝板固件默认轮半径 0.0325 m / 轮距 0.160 m；仿真/上位机默认 0.060 m / 0.32 m，且报警阈值不同（如固件气体 1000 ppm、倾角 30°；仿真气体默认告警带不同）。接入实物前必须统一 `firmware/include/control.h`、`host/pigbear_host/client.py`、`sim/kinematics.py` 的几何/阈值，或通过参数标定。详见 [`docs/host.md`](docs/host.md) 与 [`docs/firmware.md`](docs/firmware.md)。
8. **EDA仍有余留警告+设计OPEN项**：三块板归档checklist均记录DRC 0；蓝板3V3细线审计147计数、via-standard warning 6，绿板有3V3细线warning；蓝/绿/紫ERC仍有warn或skip。更关键的是紫板开关无DC额定且停产、输入电容纹波余量小和功率回路布局需优化；蓝板L1电流能力、BOOT1、ESP32 USB反灌、输入源并联和板间接口未关闭；绿板栅极驱动布线偏长、MOSFET来源参数未核验、逐路保护/固件未完成。因此`verdict=pass`仅是归档EDA checklist结论，不是生产放行。详见[`docs/engineering-audit-2026-12-29.md`](docs/engineering-audit-2026-12-29.md)和[`docs/verification.md`](docs/verification.md)。

### 来源与许可

- 原始项目书（含个人信息）**未** 上传；仓库只保留脱敏技术摘要 [`docs/project-requirements.md`](docs/project-requirements.md)。
- `docs/reference/` 为用户提供的参考图（含他人/品牌元素的照片与截图），仅作需求证据；原权利归原权利人，不在 MIT 许可范围内。
- 其余软件与文档采用 [`LICENSE`](LICENSE) 中的 MIT License；硬件工程可自由用于学习与二次开发，投产前请完成实际工程评审。

## 目录结构

```text
pig-bear-robotz-repro/
├─ hardware/
│  ├─ blue-main/PIG_BEAR_MAIN/       # 嘉立创 EDA Pro 原生主控工程
│  ├─ purple-bear-pi/BEAR_PI/        # BEAR-Pi 双路 5V 配电板
│  └─ green-ctrl/GREEN_CTRL/         # 四路 PWM 控制板
├─ firmware/                         # STM32F103VET6 裸机固件 + 构建 + 宿主测试
├─ host/                             # PyQt5 上位机 + 导航
├─ sim/                              # 四轮差速/主动悬挂/环境/安全/TCP 仿真
├─ protocol/                         # 协议 SPEC、Python 库、测试向量
├─ tests/                            # pytest（协议/仿真/导航/上位机/TCP E2E）
├─ ros2_ws/                          # 未构建的 ROS 2 脚手架
├─ docs/                             # 需求、证据、验证、各模块说明、截图
└─ .github/workflows/ci.yml          # GitHub Actions 配置（本机未跑 CI runner）
```
