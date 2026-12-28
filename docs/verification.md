# 验证记录（Rev A，2026-12-28）

> 原则：数值必须来自实际执行记录；**目标构建/宿主测试/软件在环**不等于**实板通过**。本文件只汇总 lead 在本机复核过的结果与 EDA 工具实际输出。

## 1. Python 软件栈（协议、仿真、导航、上位机、TCP 端到端）

环境：`C:\ProgramData\anaconda3\python.exe` 3.13.5；PyQt5、numpy、matplotlib、pytest、pyserial、ziglang 已安装。

```powershell
cd C:\Users\Administrator\Documents\deepseek-harness\default-workspace\pig-bear-robotz-repro
C:\ProgramData\anaconda3\python.exe -m pytest tests -q
```

实测输出：`84 passed in 30.35s`（0 failed / 0 skipped；此前实现工程师的另一轮运行 28.78 s，亦 84 passed）。测试分布：

| 文件 | 用例 | 覆盖 |
|---|---:|---|
| `tests/test_protocol.py` | 26 | CRC、编码、解码、流式解析、分片/粘包/坏帧重同步、测试向量 |
| `tests/test_sim.py` | 21 | 差速/悬挂/环境/安全状态机、500 ms 看门狗、ESTOP、故障/告警、场景 |
| `tests/test_navigation.py` | 20 | A* 栅格避障、路径有效性、DWA 安全速度、碰撞检查、闭环 |
| `tests/test_host_core.py` | 9 | 航位推算、告警、CSV/HTML 报告、端点解析、串口缺失报错 |
| `tests/test_e2e.py` | 6 | 真实 TCP 子进程/线程服务：握手、ARM、驱动、AUTO、ESTOP、断链、过温、气体 |
| `tests/test_gui.py` | 2 | 真实 PyQt5 MainWindow 离屏连接线程仿真，点击控件、导出、截图 |

### 真实 TCP 闭环演示（lead 复跑）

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
- 体积（[`firmware/build/size.txt`](../firmware/build/size.txt)）：
  - `.isr_vector` 304 B，`.text` 12388 B，`.ARM.exidx` 64 B → FLASH 镜像 **12796 / 524288 B（2.44%）**
  - `.data` 4 B，`.bss` 1612 B → 静态 RAM **1616 / 65536 B（2.47%）**，另保留 4 KiB 栈
- 这是 ARM 目标 ELF/BIN/HEX 构建结果，不是实板亮机或时序测试。

## 3. 固件宿主 C 测试与跨语言协议对拍

```powershell
C:\ProgramData\anaconda3\python.exe firmware\tests\run_tests.py
```

- 结果：**24/24 test cases passed，1342/1342 checks passed，0 failed**，退出码 0。
- 覆盖：CRC 向量、HELLO/HEARTBEAT/TELEMETRY/COMMAND/ACK/EVENT 帧、坏帧、任意字节分片、粘包、垃圾前导重同步、启动默认态、未 ARM 限制、速度/角速度/高度限幅、ESTOP 优先、500 ms 链路超时与恢复、环境/倾角故障、看门狗、悬挂反馈无效保护、互补滤波、四路 PID 饱和/抗饱和/闭环收敛、遥测换算、传感器换算、CAN 电机帧、板级引脚表。
- C 编码器与 `firmware/tests/reference_protocol.py`、`protocol/test_vectors.json` 的 6 类规范帧逐字节一致。
- 运行日志保存在 `firmware/build/host/test_run_output.txt`（由 `run_tests.py` 生成，构建产物目录不随源码强推）。

## 4. 嘉立创 EDA 专业版本机验证

工具：JLCEDA Pro 4.1.128（官方 CLI + dsh-eda-mcp），以 `eda_delivery_checklist` 与直接 `pcb_Drc.check(true,false,true)` 复核。

| 板 | 器件/网络 | DRC 违规 | 交付清单 | 走线/过孔/铺铜 | 最终报告 |
|---|---|---:|---|---|---|
| 蓝板 PIG-BEAR MAIN | 72 / 66 | **0** | **pass**（0 failed / 0 skipped） | 2456 段、334 过孔、2 个 GND 铺铜；最小线宽 6 mil；ERC 11 pass / 0 fail / 4 warn | [`hardware/blue-main/exports/eda_delivery_checklist.md`](../hardware/blue-main/exports/eda_delivery_checklist.md) |
| 紫板 BEAR-Pi | 26 / 8 | **0** | **pass**（0 failed / 0 skipped） | 228 段、27 过孔、2 个 GND 铺铜；最小线宽 8 mil；ERC 7 pass / 0 fail / 2 warn / 5 skip | [`hardware/purple-bear-pi/exports/eda_delivery_checklist.md`](../hardware/purple-bear-pi/exports/eda_delivery_checklist.md) |
| 绿板 GREEN-CTRL | 38 / 23 | **0** | **pass**（0 failed / 0 skipped） | 520 段、68 过孔、2 个 GND 铺铜；最小线宽 8 mil；ERC 9 pass / 0 fail / 4 warn / 2 skip | [`hardware/green-ctrl/exports/eda_delivery_checklist.md`](../hardware/green-ctrl/exports/eda_delivery_checklist.md) |

### 解释与残余警告

- 蓝板第 4 列计数来自最终 `eda_design_audit`（2456 tracks / 334 vias / 2 pours / 66 nets / 72 components）；最终 DRC 用 `pcb_Drc.check(true,false,true)` 复核为空数组。
- 蓝板交付清单的 4 条 ERC warn：
  1. 未连接引脚计数 41：这些引脚已在源原理图设置 No-Connect，但外部冒烟脚本仍按空网络计数；源 netlist 对应 pin net 为空、不属于任何有效网络；
  2. NRST 复位 RC 未被脚本识别：netlist 实际含 `NRST→C_NRST→GND` 与 `3V3→R_NRST→NRST`；
  3. BOOT1 下拉未被脚本识别：netlist 实际含 `BOOT1→R_BOOT1→GND`；
  4. Type-C CC 5.1k 未被脚本识别：netlist 实际含 `USB_CC1→R_CC1→GND`、`USB_CC2→R_CC2→GND`。
  因此 ERC **0 fail**，上述为有源文件/网表证据的启发式误报或 No-Connect 计数。
- 蓝板剩余审计警告：`3V3` 有 158 段 12 mil 走线低于 16 mil 建议（不是硬违规；6 mil 硬门限通过）；无安装孔。
- 紫板剩余警告：无 NPTH 安装孔；ERC 2 warn 对应未使用外设引脚/无源检查项（工具报告列明）；5 skip 为不适用的 USB/CAN/USB-C 类检查。
- 绿板剩余警告：`3V3` 有 27 段 8 mil 低于 16 mil 建议；无 NPTH 安装孔（同样未加）。已通过手工加宽 15 段 5 mil 细颈并重建铺铜把最小线宽从 5 mil 提到 8 mil，DRC 0。
- 极速自动布线许可：用户 2026-12-28 明确允许“自动布线初稿 + 人工复核”。三块板均按此执行，结果已人工加宽/删多余缝合过孔/重建铺铜后复核。自动布线原始过程记录在本次会话：蓝板共跑 2 次（首轮成功、二轮加宽/铺铜、随后人工把 185 段 5 mil 加宽到 6 mil、删除 2 个靠近 USB 屏蔽孔的冗余 GND 过孔）；紫板跑 2 次；绿板跑 2 次（之后人工加宽 15 段）。最终以导出的 EDA 工程与报告为准。

## 5. 已产出的生产资料

| 板 | BOM | 坐标 | Gerber zip | 校验/备注 |
|---|---|---|---|---|
| 蓝板 | `PIGBEAR_MAIN_BOM.csv`（UTF-16LE TSV，34 个物料行） | `PIGBEAR_MAIN_PNP.csv` | `PIGBEAR_MAIN_GERBER.zip`（15 条目，249,852 B） | 目录 `hardware/blue-main/exports/` |
| 紫板 | `BEAR_PI_BOM.csv`（UTF-16LE TSV，12 个物料行） | `BEAR_PI_PNP.csv` | `BEAR_PI_GERBER.zip`（14 条目，90,078 B） | 目录 `hardware/purple-bear-pi/exports/` |
| 绿板 | `GREEN_CTRL_BOM.csv`（UTF-16LE TSV，17 个物料行） | `GREEN_CTRL_PNP.csv` | `GREEN_CTRL_GERBER.zip`（14 条目，100,949 B） | 目录 `hardware/green-ctrl/exports/` |

> Gerber zip 包括顶层/底层铜、丝印、阻焊、锡膏、板框、钻孔等；属于工程初稿资料，不构成生产签核。未调用下单 API。

## 6. 三态账本

### 已完成（有产物 + 可复跑检查）

- 三块自制板的嘉立创原生 eprj3 工程、网表、PCB、铺铜与导出资料；
- 蓝板 STM32F103VET6 固件源码、目标 ELF/BIN/HEX 构建、宿主 24/24 用例；
- 协议 v1 规范、Python 实现、测试向量、C 实现与跨语言对拍；
- 仿真器、A*/DWA 导航、PyQt5 上位机、84 项 pytest 与真实 TCP E2E；
- 需求/证据/硬件/固件/上位机/仿真/验证文档与截图。

### 部分完成 / 必须披露

- 蓝/绿/紫板均未做实物 bring-up、装配、热/EMC/电源纹波测试；上板 MCU 器件、封装与库器件号来自本机嘉立创库，未核对库存/价格/生命周期；
- EDA 三块板均有未安装孔或电源宽度角色警告（非门槛 fail）；
- 上位机串口传输未接实机；ROS 2 仅源码脚手架未构建；
- 固件与仿真/上位机的轮半径/轮距与报警阈值默认不一致，需在实机前统一或标定（固件半径 0.0325 m、轮距 0.160 m；仿真心跳/航位推算默认 0.060 m、0.32 m；详见各模块文档）。

### 阻塞与解锁

| 阻塞 | 原因 | 解锁步骤 |
|---|---|---|
| 1:1 原版复现 | 原 EDA 工程、完整网表、BOM、固件缺失 | 取得原始 eprj/eprj3、原理图/PCB、固件或实物后逐项 diff；本仓库只可作为独立重建 |
| 实板验证 | 无蓝/绿/紫样机与外设 | 打样/手焊 → 上电限流 bring-up → SWD 烧录 `firmware/build/pigbear_firmware.elf` → 逐项验证时钟/串口/I²C/ADC/PWM/CAN → 接入 ESP32/上位机后闭环 |
| ROS 2 实机 | 本机无 ROS 2、无 RPLIDAR/底盘接口 | 在安装 ROS 2 的目标机 `colcon build`，把 `ros2_ws` 节点与真实底盘/雷达接通；目前仅 `py_compile` |
| 机械/无人机/无线充电 | 无 CAD 输入与实物，且非 Rev A 范围 | 由机械/电源专业同学补齐机械模型、Qi 模块选型与安全设计；本仓库仅留电气/软件接口 |

## 7. 原始运行证据位置

- 固件：`firmware/build/size.txt`、`firmware/build/host/test_run_output.txt`、`firmware/build/pigbear_firmware.{elf,bin,hex,map}`（二进制不进 Git，按 `firmware/build.py` 可重建）
- EDA：每板 `exports/eda_delivery_checklist.md` 与 BOM/PNP/Gerber；工程源在各板 eprj3 文件夹
- 上位机截图：`docs/screenshots/host_dashboard.png`（由 `tests/test_gui.py` 真实 `QWidget.grab().save()` 生成）
- 各板 PCB 截图：`docs/screenshots/blue_pcb.png`、`purple_pcb.png`、`green_pcb.png`
- 协议向量：`protocol/test_vectors.json`

