# PIG-BEAR 巡检机器人复现工程（Rev B 全板载版）

> **定位：基于证据的独立重实现，不是原工程的 1:1 逐线克隆。**
>
> 输入只有一份学生创新训练项目申请书和 9 张参考图片，没有原始嘉立创 EDA 工程、网表、BOM、固件或实物。项目书脱敏摘要见 [`docs/project-requirements.md`](docs/project-requirements.md)，每条图片证据如何落到设计见 [`docs/evidence-matrix.md`](docs/evidence-matrix.md)。
>
> 当前层次：**工程跑通 + 软件在环/仿真验证**。真实硬件、真实电机/传感器、实板性能与 ROS 2 实机联调均未验证；详见 [`docs/verification.md`](docs/verification.md)。

## 交付一览

| 模块 | 位置 | 当前内容 | 验证状态 |
|---|---|---|---|
| 蓝板主控 **PIG-BEAR MAIN Rev B** | [`hardware/blue-main/`](hardware/blue-main/) | 四页原理图（电源/主控/外设/板载模块）；2 层 129.5×96.5 mm PCB；**板载 MPU6050、SHT30、MQ-2、ESP32-DevKitM-1 工位**；4 个 NPTH 安装孔；BOM、坐标、Gerber、检查报告 | 82 器件 / 67 网络；实板未测；最终 EDA 结果见 [`docs/verification.md`](docs/verification.md) |
| 紫板 **BEAR-Pi Rev B** | [`hardware/purple-bear-pi/`](hardware/purple-bear-pi/) | 双路独立 5V 电源分配板（12V→两路 LM2596S-5.0；2×XT30 + 4P 端子/路）；新增**电源开关、5A 保险丝座（含保险丝）、SS54 防反接**；4×NPTH；原生 EDA 工程与生产资料 | 29 器件 / 11 网络；实板未测；最终 EDA 结果见 [`docs/verification.md`](docs/verification.md) |
| 绿板 **GREEN-CTRL Rev B** | [`hardware/green-ctrl/`](hardware/green-ctrl/) | STM32F103C8T6 四路 PWM 控制板 + **四路板载 IRLZ44N 低边功率级、续流二极管、VLOAD 输入与 2P 功率输出端子**；5V BEC 输入；4×NPTH；原生 EDA 工程与生产资料 | 60 器件 / 32 网络；实板未测；最终 EDA 结果见 [`docs/verification.md`](docs/verification.md) |
| 蓝板固件 | [`firmware/`](firmware/) | STM32F103VET6 寄存器级裸机工程：协议 v1、差速运动学、四路悬挂 PID、互补滤波、安全状态机、CAN 电机帧；可交叉构建 ELF/BIN/HEX | 目标构建 0 warning；宿主 C 测试 **24/24 用例、1342/1342 断言**；实板未测 |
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
| 协议/仿真/导航/上位机/E2E | `python -m pytest tests -q` | **84 passed**，0 failed / 0 skipped（Rev B 后复跑耗时 35.05 s） |
| 固件宿主测试 | `python firmware\tests\run_tests.py` | **24/24 用例，1342/1342 断言通过**，退出码 0；C↔Python 6 类帧、4 条 CRC 向量与 6 条规范帧 PASS |
| 固件目标构建 | `python firmware\build.py` | 0 warnings；FLASH 镜像 **12796 / 524288 B（2.44%）**，静态 RAM **1616 / 65536 B（2.47%）** |
| A*+DWA 真实 TCP 闭环 | `python -m sim.demo --timeout 25 --print-every 2.0` | 到达目标 `(4.10,2.30)`，`dist=0.144 m`，`elapsed=8.17 s`，`replans=10`，`fault_flags=0x00` |
| 蓝板 EDA Rev B | `eda_delivery_checklist` | **verdict=pass**；82 器件/67 网络；ERC 0 fail；DRC 0；Gerber zip 276,939 B（15 条目） |
| 紫板 EDA Rev B | `eda_delivery_checklist` | **verdict=pass**；29 器件/11 网络；ERC 0 fail；DRC 0；PCB 审计 0 警告；Gerber zip 107,911 B（15 条目） |
| 绿板 EDA Rev B | `eda_delivery_checklist` | **verdict=pass**；60 器件/32 网络；ERC 0 fail；DRC 0；Gerber zip 123,042 B（15 条目） |

精确命令、原始输出位置和逐项限制见 [`docs/verification.md`](docs/verification.md)。

## 硬件引脚/系统约定

- 蓝板固件引脚表与蓝板原理图完全对齐：CAN1 `PB9/PB8`，I²C1 `PB6/PB7`，I²C2 `PB10/PB11`，USART1 `PA9/PA10`，USART2 `PA2/PA3`，SPI1 LCD `PA5/PA7/PA4/PB0/PB1/PB5`，ADC `PA0/PA1`，四路悬挂 PWM `PC6..PC9`（TIM3 全重映射），SWD `PA13/PA14`，USB `PA11/PA12`，按键 `PB12/PB13`，状态灯 `PC13`。详见 [`docs/hardware-blue-main.md`](docs/hardware-blue-main.md) 与 [`firmware/include/board.h`](firmware/include/board.h)。
- 蓝板 Rev B 已把 MPU6050-TH、SHT30-DIS、MQ-2、ESP32-DEVKITM-1 工位直接做在板上；原 `J_I2C1/J_I2C2/J_MQ2/J_UART1` 保留为测试/扩展口。四路 `ACT1..4` 仍是 **5V/GND/3.3V 逻辑 PWM** 输出，不是功率输出。
- 绿板 Rev B 新增四路板载 IRLZ44N 低边功率输出级，由 3.3V 逻辑 PWM 经 100Ω 栅极电阻驱动，输出端子 `J_POUT1..4` 接 VLOAD/OUT_DRAIN；原 `J_OUT1..4` 保留为逻辑测试口。`VLOAD` 建议 ≤24V，只能驱动单向低边负载，3.3V 栅压限制满载电流能力（见硬件文档）。
- 紫板 Rev B 两路 5V 通道相互独立，**禁止并接输出**；输入经 `SW_MAIN → F1（5A 保险丝座）→ D_REV（SS54 防反接）→ VIN12`，总输入限流 5A 且存在防反接二极管压降。

## 缺口与不做假声明

### 已明确没有完成/不能声称的

1. **不是 1:1 复现**：原工程网表/原理图/PCB/BOM/固件缺失，照片只能证明外观与部分接口；本仓库是新的功能设计，引脚、器件和网络由本仓库自己定义并文档化。
2. **全部硬件未上电**：没有实物蓝板/电机/传感器/电缸，不能声称供电、时钟、通信、PWM、CAN、带载、EMC 或任何指标（如响应时间、效率、误差）已达标。
3. **机械 CAD、无人机协同、Qi 无线充电、大电流电缸驱动** 不在 Rev B 范围；项目书内“四足/四轮”等矛盾按用户确认的“四轮差速 + 主动悬挂、无人机协同暂缓”处理。
4. **紫板/绿板没有独立 MCU 固件**：紫板为纯硬件的电源分配板；绿板仅提供硬件工程，需另移植/编写其固件。
5. **ROS 2 未构建、未运行**：`ros2_ws/` 只是源码脚手架；真实 RPLIDAR/SLAM Toolbox/ROS 部署未验证。
6. **串口链路未实测**：上位机的 `SerialTransport` 只测了不存在端口报错与端点解析；所有 E2E 均走 TCP 仿真。
7. **固件↔仿真存在需在实机前统一的参数差异**：蓝板固件默认轮半径 0.0325 m / 轮距 0.160 m；仿真/上位机默认 0.060 m / 0.32 m，且报警阈值不同（如固件气体 1000 ppm、倾角 30°；仿真气体默认告警带不同）。接入实物前必须统一 `firmware/include/control.h`、`host/pigbear_host/client.py`、`sim/kinematics.py` 的几何/阈值，或通过参数标定。详见 [`docs/host.md`](docs/host.md) 与 [`docs/firmware.md`](docs/firmware.md)。
8. **EDA 仍有余留警告**：三块板现已各有 4 个 φ3.2 mm 非金属安装孔、DRC 0、交付清单 pass；蓝板 `3V3` 还有 140 段 6 mil 细颈/分支低于工具建议的 16 mil，绿板 `3V3` 有 29 段 8 mil（均非硬违规，硬门限 6 mil 通过）；蓝/绿板 ERC 仍有启发式 warn（未用引脚已显式 NC、相关 RC/晶振/上拉/CC 5.1k 实际存在，但脚本误报），紫板 PCB 审计 0 警告。详见 [`docs/verification.md`](docs/verification.md) 和三个 `exports/eda_delivery_checklist.md`。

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
├─ tests/                            # 84 项 pytest（协议/仿真/导航/上位机/TCP E2E）
├─ ros2_ws/                          # 未构建的 ROS 2 脚手架
├─ docs/                             # 需求、证据、验证、各模块说明、截图
└─ .github/workflows/ci.yml          # GitHub Actions 配置（本机未跑 CI runner）
```
