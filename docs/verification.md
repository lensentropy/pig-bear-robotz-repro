# 验证记录（Rev C 设计审查修正版，2026-12-29）

> 原则：数值必须来自实际执行记录；**目标构建/宿主测试/软件在环/EDA 检查**不等于**实板通过**。本文件记录 Rev C（在 Rev B 全板载版基础上修正设计审查发现的错误，见 [`design-review-rev-c.md`](design-review-rev-c.md)）。Rev C 仍不是量产签核，未在真实硬件运行。

## 1. Python 软件栈（协议、仿真、导航、上位机、TCP 端到端）

环境：`C:\ProgramData\anaconda3\python.exe` 3.13.5；PyQt5、numpy、matplotlib、pytest、pyserial、ziglang 已安装。

```powershell
cd C:\Users\Administrator\Documents\deepseek-harness\default-workspace\pig-bear-robotz-repro
C:\ProgramData\anaconda3\python.exe -m pytest tests -q
```

Rev C 后复跑实测输出：`84 passed in 29.67s`（0 failed / 0 skipped；Rev B 时 35.05s，2026-12-28 时 30.35s）。测试分布：

| 文件 | 用例 | 覆盖 |
|---|---:|---|
| `tests/test_protocol.py` | 26 | CRC、编码、解码、流式解析、分片/粘包/坏帧重同步、测试向量 |
| `tests/test_sim.py` | 21 | 差速/悬挂/环境/安全状态机、500 ms 看门狗、ESTOP、故障/告警、场景 |
| `tests/test_navigation.py` | 20 | A* 栅格避障、路径有效性、DWA 安全速度、碰撞检查、闭环 |
| `tests/test_host_core.py` | 9 | 航位推算、告警、CSV/HTML 报告、端点解析、串口缺失报错 |
| `tests/test_e2e.py` | 6 | 真实 TCP 子进程/线程服务：握手、ARM、驱动、AUTO、ESTOP、断链、过温、气体 |
| `tests/test_gui.py` | 2 | 真实 PyQt5 MainWindow 离屏连接线程仿真，点击控件、导出、截图 |

> Rev C 改动集中在固件和硬件工程；Python 软件未改，复跑全部通过。pytest 会重写 `docs/screenshots/host_dashboard.png`。

### 真实 TCP 闭环演示（软件未改，沿用 2026-12-28 lead 复跑）

```powershell
C:\ProgramData\anaconda3\python.exe -m sim.demo --timeout 25 --print-every 2.0
```

实际末尾输出：

```text
[demo] result: REACHED goal=(4.10,2.30) dist=0.144m elapsed=8.17s samples=33 nav_status=reached replans=10 fault_flags=0x00
```

（真实 TCP 线程/进程调度使耗时与距离有小幅波动；另一轮为 `dist=0.133m elapsed=8.37s`，结论一致。）

## 2. STM32 固件目标构建

```powershell
C:\ProgramData\anaconda3\python.exe firmware\build.py
```

Rev C 后实际结果（2026-12-29）：

- 工具链：pip `ziglang 0.17.1`（`zig cc` / `clang version 22.1.8`），目标 `thumb-freestanding-eabi -mcpu=cortex-m3 -Os -nostdlib`。
- 10 个目标 C 源文件（含启动文件）编译、链接；**compiler warnings = 0**；入口 `Reset_Handler = 0x08000159`（ELF machine 40 = ARM）。
- 体积（[`firmware/build/size.txt`](../firmware/build/size.txt)，2026-12-29 12:20:38 复跑）：`.isr_vector` 304 B、`.text` 13408 B、`.ARM.exidx` 64 B → FLASH 镜像 **13828 / 524288 B（2.64%）**；`.data` 16 B、`.bss` 1812 B（size.txt 报 RAM .bss 1816 含 4B heap 对齐）→ 静态 RAM **1832 / 65536 B（2.80%）**，另保留 4 KiB 栈。较 Rev B（FLASH 12796 B、静态 RAM 1616 B）增加来自 I2C 单字节读/失败清理、CAN 软件发送队列、PWM 运行时参数与更大固件逻辑；本轮另外把 PWM 时钟计算抽成 `board_pwm_config()` 纯函数便于宿主回归（+140 B FLASH）。
- **这是 ARM 目标 ELF/BIN/HEX 构建结果，不是实板亮机、时序或外设验证。**

## 3. 固件宿主 C 测试与跨语言协议对拍

```powershell
C:\ProgramData\anaconda3\python.exe firmware\tests\run_tests.py
```

- Rev C 后复跑：**25/25 test cases passed，1351/1351 checks passed，0 failed**，退出码 0；新增 `test_pwm_clock_config_table` 核对 72MHz（arr1199/neutral600/span480/psc2）、8MHz HSI 降级（arr399/neutral200/span160/psc0）与 16MHz 通用时钟（arr799/neutral400/span320）均为 20kHz 且保持 10%–90% 比较边界；`BOARD_MQ2_RL_OHM` 有效负载断言仍保留。
- 覆盖：CRC 向量、HELLO/HEARTBEAT/TELEMETRY/COMMAND/ACK/EVENT 帧、坏帧、任意字节分片、粘包、垃圾前导重同步、启动默认态、未 ARM 限制、速度/角速度/高度限幅、ESTOP 优先、500 ms 链路超时与恢复、环境/倾角故障、看门狗、悬挂反馈无效保护、互补滤波、四路 PID 饱和/抗饱和/闭环收敛、遥测换算、传感器换算、CAN 电机帧构造、板级引脚表、MQ-2 实际分压负载换算。
- C 编码器与 `firmware/tests/reference_protocol.py`、`protocol/test_vectors.json` 的 6 类规范帧逐字节一致；4 条 CRC 向量与 canonical HELLO 对拍通过。
- **重要限制**：宿主测试虽然编译 `drivers.c`，但不会执行 `REG32` 寄存器读写，也不调用 I2C/UART/CAN/USART2/ADC/PWM 的真实外设代码；寄存器级修复只由目标编译和代码审查背书，未硬件验证。
- 运行日志：`firmware/build/host/test_run_output.txt`（构建产物目录不随 Git 强推）。

## 4. 嘉立创 EDA 专业版 Rev C 验证

工具：JLCEDA Pro 4.1.128（官方 CLI + dsh-eda-mcp）。三块板均在最终 Rev C 工程上执行 `pcb_Drc.check(true,false,true)` 与 `eda_delivery_checklist`（`pcbDrc=true`），报告写入各板 `exports/eda_delivery_checklist.md`：

| 板 | 器件/网络 | 板框 / 机械孔 | DRC 违规 | 交付清单 | 走线/过孔/铺铜 | 最小线宽 | ERC | Gerber 报告字节 | 最终报告 |
|---|---:|---|---:|---|---|---:|---|---:|---|
| 蓝板 PIG-BEAR MAIN Rev C | 88 / 69 | 5100×3800 mil（129.5×96.5 mm），2 层，4×φ3.2 mm NPTH | **0** | **pass**（0 failed / 0 skipped） | 2815 段、369 过孔、2 个 GND 铺铜 | 6 mil | 11 pass / 0 fail / 4 warn / 0 skip | 288,728 | [`blue-main/exports/eda_delivery_checklist.md`](../hardware/blue-main/exports/eda_delivery_checklist.md) |
| 紫板 BEAR-Pi Rev C | 30 / 11 | 4400×3600 mil（111.8×91.4 mm），2 层，4×φ3.2 mm NPTH | **0** | **pass**（0 failed / 0 skipped） | 283 段、32 过孔、2 个 GND 铺铜 | 8 mil（功率干线 59.06 mil） | 7 pass / 0 fail / 2 warn / 5 skip | 109,519 | [`purple-bear-pi/exports/eda_delivery_checklist.md`](../hardware/purple-bear-pi/exports/eda_delivery_checklist.md) |
| 绿板 GREEN-CTRL Rev C | 70 / 37 | 3150×4000 mil（80.0×101.6 mm），2 层，4×φ3.2 mm NPTH | **0** | **pass**（0 failed / 0 skipped） | 817 段、105 过孔、2 个 GND 铺铜 | 6 mil（功率干线 60 mil） | 9 pass / 0 fail / 4 warn / 2 skip | 134,260 | [`green-ctrl/exports/eda_delivery_checklist.md`](../hardware/green-ctrl/exports/eda_delivery_checklist.md) |

### 4.1 Rev C 物料/网表修正与逐板说明

**蓝板（88 器件 / 69 网络；BOM 45 个物料行，合计 88 个位号）**
- Rev C 已确认修正：
  - `R_TERM` 由 Rev B 的 **12Ω**（`0603WAF120JT5E`/C22791）改为 **120Ω ±1% 0603**（`0603WAF1200T5E`/C22787）；网表连接仍为 `CANH–R_TERM–CANL`。这是 Rev B 交付中的真实硬错误，已从原理图属性、PCB 器件属性、BOM/PNP/Gerber 全链更新。
  - `R_MQ2_1/R_MQ2_2` 由 30kΩ/20kΩ 改为 **300kΩ/200kΩ**（`0603WAF3003T5E`/C23024、`0603WAF2003T5E`/C25811），分压比保持 0.4/×2.5；传感器实际负载 = 10kΩ ‖ (300kΩ+200kΩ) = **9803.9216Ω**；固件 `BOARD_MQ2_RL_OHM` 从 10000 改为 9803.9216f，避免按 10k 高估 Rs/ppm。
  - 晶振负载 `C8/C9` 由 20pF 改为 **10pF ±1% 50V C0G 0603**（`CGA0603C0G100F500JT`/C41361114），匹配 NDK NX3225GD 8MHz 晶振库参数 **CL=8pF**（另计约 2–3pF 引线/焊盘寄生后 CL≈7–8pF）。
  - `R_SHT_R` 由 10kΩ 改为 **0Ω ±1% 0603**（`0603WAF0000T5E`/C21189），使 SHT30 的 R(pin7) 按数据手册接 VSS（0Ω 近似直连）；`U_SHT.6 nRESET` 仍直连 3V3，见残余项。
  - `C1` 输入母线电容由 100µF/25V 通用电解改为 **100µF/35V 聚合物** `RYHV35V100UF6*7`/C48970600，保持同一 6.3×6.6mm SMD 封装字符串，提高 12V/24V 场景耐压余量；库条目未给 ESR/100kHz 纹波，不能据此宣称满载滤波已验证。
- 未改变的功能/引脚：U3 STM32F103VET6、四路 PWM PC6..PC9、CAN1 PB9/PB8、I²C1 PB6/PB7、I²C2 PB10/PB11、USART1 PA9/PA10、USART2 PA2/PA3、LCD、USB-C、按键/灯、SWD、扩展口；U_IMU(MPU6050-TH)、U_SHT(SHT30-DIS-B2.5KS)、MQ2(裸 MQ-2)、U_ESP32(ESP32-DEVKITM-1) 工位和 4×NPTH 布局保持 Rev B 物理实现。
- ERC 仍为 11 pass / 0 fail / 4 warn / 0 skip（warn：71 个未用 pin 的 NC 计数、reset 脚本误报、BOOT1 下拉未被识别、Type-C CC 5.1k 未被识别）；PCB 审计 violations 0、warnings 1（`3V3` 140 段 6 mil 低于建议 16 mil，非硬违规）。
- **原理图分区整理**：四页审计结果——`P1` 电源、`P5` 传感器/无线原布局本就 5 pass/0 fail/0 warn；`P3` 外设接口将压标题栏的 `J_ACT3/J_ACT4` 移到左下 2×2 执行器区并重建 6 条网络短引线；`P4` 主控核心将大型 `U3` 上移至 (500,530)、五个 off-grid 器件对齐网格并重建 86 条短引线。四页 `eda_schematic_audit` 均 **5 pass/0 fail/0 warn/1 skip**；网表核对关键引脚保持 82 器件/67 网络；交付清单复跑 pass（ERC11/0/4/0、PCB DRC0/审计警告不变），PCB/BOM/Gerber 未改写。
- **Rev C 新增蓝板输入 TVS**：在 P1 `VIN_12V`–GND 之间新增 `D_TVS = SMBJ15A`（C357961，SMB，单向：Vrwm15V、VBR(min)16.7V、钳位24.4V@24.59A、600W@10/1000µs），仅适用于 12V 标称输入；阴极接 `VIN_12V`、阳极接 GND。PCB 将其放在输入侧上方约 (-1750,1650) mil，避开 J1 机械脚并重新用 KEEP 布线接至 VIN_12V/GND；全工程增至 **83 器件 / 67 网络**，2762 段/360 过孔/2个GND铺铜，DRC 0、交付清单 pass（ERC 11/0/4/0；3V3 审计计数 140 不变）；Gerber 报告 278,562 B、zip 278,551 B、BOM 41 行/83 位号。**没有增加保险丝/防反接/TVS之外的保护，也不能替代限流电源**；TVS 浪涌能量/热降额未实测。
- **Rev C 新增蓝板输入保险丝**：`J1` Pin2 与 `J2` Pin1 改接新网 `VIN_RAW`，经 **`F_IN = 06T2.5A32V`**（C529801，0603 贴片保险丝，R0603 焊盘字符串，**2.5A/32V**，分断 50A）后至 `VIN_FUSED`/`VIN_12V`。原保险丝步骤曾为84器件/68网络；后续串入 D_REV=SS54 后见下文最终状态。
- **Rev C 新增蓝板防反接二极管**：输入链完整变为 `J1 pin2/J2 pin1 → VIN_RAW → F_IN=06T2.5A32V（2.5A/32V）→ VIN_FUSED → D_REV=SS54（5A/40V SMA，阳极VIN_FUSED、阴极VIN_12V）→ VIN_12V → D_TVS=SMBJ15A / C1 / C2 / U1 / R_VBAT1`；D_REV 串在保险丝与后级之间，反接时阻断。最终 **85 器件 / 69 网络**，**2784 段/366 过孔/2铺铜**，DRC 0、交付清单 pass（ERC 11/0/4/0）；Gerber 报告 284,826 B、zip 284,809 B、BOM 43行/85位号。过孔整理：6 个新建 VIN 非标过孔中，3个已改标准0.30/0.61mm（5a3a VIN_RAW、a847 VIN_12V、f6ab VIN_FUSED）；另外3个放大仍与走线/铺铜冲突，保留0.30/0.51mm（23ba VIN_12V、5eeb VIN_RAW、1588 VIN_FUSED）。PCB 审计 warnings：3V3细线计数 **138** + via-standard **3**。**SS54 正向压降/温升（12V输入1A级约0.4W级）与保险丝/TVS配合、浪涌降额未实测；防反接不能替代限流**。
- **SHT30 nRESET 改为显式 NC（ChatGPT 复核后修正）**：按 ChatGPT 建议直接取消 `U_SHT.6 nRESET→3V3`：P5 原理图删除 pin6 的3V3引线并把 pin6 显式设为 No-Connect；`U_SHT.5 VDD` 仍接3V3，`U_SHT.7 R` 仍经 `R_SHT_R=0Ω` 到 GND，pin8/EPAD仍GND。PCB 删除原 pin6 支路4段（6bb556/233858/5dfe6700/083f1685），并把相邻3V3竖线 fda3be28 由24mil缩为12mil以通过 pin6 NC 间距；DRC 0、交付清单 pass，3V3细线审计计数随之为138。最终网表 `U_SHT.6` 网络为空且 noConnect=true；**效果仍需实板确认**（依赖芯片 nRESET 内部上拉/默认释放）。
- **MQ-2 ADC 源阻抗/采样缓冲（ChatGPT 复核后增强）**：MQ-2 分压等效源阻抗约120kΩ，ChatGPT 指出即使239.5周期采样也需考虑ADC输入漏电/采样建立误差，建议PA0对地滤波电容或低偏置缓冲器。P5 新增 `C_MQ2=100nF/50V X7R 0603`（C30926，0603B104K500NT）并同时放置原有 `C_MQ1=100nF/50V X7R`（C14663，CC0603KRX7R9BB104），两电容均跨接 `MQ2_ADC`–GND；PCB将两者放在分压节点附近 (800,-1480)/(800,-1600) mil，并用KEEP布线连接到MQ2_ADC/GND、重建铺铜。最终 **86器件/69网络、2785段/367过孔/2铺铜**，DRC0、清单pass、ERC11/0/4/0；Gerber报告285,920 B、zip285,920 B、BOM44行/86位号；PCB审计warnings：3V3细线138计数 + via-standard 4（新增1个新过孔692939）；**电容只缓解采样电荷注入/提供RC滤波，不能消除高阻分压的漏电/温漂/建立时间误差，ADC精度与100nF+120kΩ的建立时间（约12ms时间常数，启动约60ms）仍需实板/固件确认**。
- **ESP32 5V近端去耦（ChatGPT复核后新增，供电互斥仍未做）**：ChatGPT指出原 `C_ESP1(10µF/0805,C2980800)`、`C_ESP2(100nF/0603,C30926)` 位于 y≈1480mil，距 pin16（约(2000,-50) mil）约1500mil，不能算近端去耦。本轮在 P1 新增 **`C_ESP3=CL21A106KAYNNNE 10µF/0805（C2980800）`** 与 **`C_ESP4=0603B104K500NT 100nF/0603（C30926）`**，均跨 `5V`–GND；PCB将 C_ESP3 放约(1900,-400) mil、C_ESP4 放约(2100,-310) mil，KEEP布线连接并重建铺铜；原C_ESP1/2保留。最终 **88器件/69网络、2815段/369过孔/2铺铜**，DRC0、清单pass、ERC11/0/4/0；Gerber报告288,728 B、zip288,719 B、BOM45行/88位号；P1原理图审计5 pass/0 fail/0 warn/1 skip（21器件）。为清间距，两条既有5V/GND走线（e6237/e7822）与三条新GND走线局部缩为12mil；PCB warnings：3V3细线 **147** 计数 + via-standard **6**（新增2个新过孔）。**增加了近端5V去耦，但ESP32 5V/USB供电互斥/真正隔离、UART隔离、去耦电源路径电感仍未解决；仍不能同时给USB与主板5V**。

**紫板（30 器件 / 11 网络；BOM 16 个物料行，合计 30 个位号）**
- Rev C 后续改板将功率链关键物料升级并重新绑定新封装：`L1/L2` 换 **AGA1040330MTB**（33µH，额定5.5A、饱和5.7A、DCR78mΩ，C54570617，11.6×10.1mm）；`C1/C2` 换 **KNM2100UF35V149EC0055**（100µF/35V，ESR80mΩ@100kHz，纹波1.516A@100kHz，C2982822）；`C5/C6` 换 **KNM2220UF10V149EC0050**（220µF/10V，ESR35mΩ，纹波2.65A@100kHz，C2982820）；新增 **D_TVS=SMBJ15A**（C357961，Vrwm15V、VBR(min)16.7V、钳位24.4V@24.59A、600W@10/1000µs），阴极VIN12、阳极GND。**按 ChatGPT 复核调整输入保护顺序**：现为 `J_IN/J_DC → VIN_RAW → F1(5A保险丝) → VIN_FUSED → SW_MAIN → VIN_SW → D_REV(SS54) → VIN12 → D_TVS/两路LM2596`，保险丝已移至开关之前；但 `SW_MAIN` 仍是库额定 3A/250VAC、无 DC 额定，不能由此推导同意直流电流或把5A保险丝作为开关保护。全板重布：**283段、32过孔、2个GND铺铜**，线宽 **59.06mil×198、29.53mil×79、8mil×6**（功率网1.5mm干线/0.75mm颈），DRC0、交付清单pass、**PCB审计0违规0警告**、ERC7/0/2/5；Gerber报告109,519 B、zip109,519 B、BOM16行/30位号。
- **原理图分区整理**：P1 的 30 个器件按顶部输入保护区、中部通道A、下部通道B 三条水平功能带重排（输入从左向右；通道按 U→L→D→C→指示/端子流向；连接器置于右侧），73 条带网络名的短引线重建并保持原网表（30器件/11网络）；`eda_schematic_audit` **5 pass/0 fail/0 warn/1 skip**（图框/标题栏/符号重叠/10格全通过；label-overlap无anchors跳过）。仅改原理图排布，PCB/BOM/Gerber 文件未变（重新跑交付清单仍 pass、ERC 7/0/2/5、PCB审计0警告）。
- **载流/保护口径更新**：电感/输入输出电容/功率干线层面已不再受原 1.8A/2.05A 或 24mil 瓶颈限制，并新增 12V 输入 TVS D_TVS，DCDC 功率链具备支撑 LM2596 3A/路标称的素材；但仍未做效率/纹波/温升/饱和/实际浪涌实测，不能把“换件+加粗+TVS+DRC 0”当作满载验证。**输入保护协调仍 OPEN**：`SW_MAIN` KCD11-2P-W 库额定 **3A/250VAC、无 DC 额定**，且位于 5A 保险丝之前，5A 保险丝不能保护该开关；整机总输入仍应按开关 3A 保守额定限制（12V 输入约 ≤2.8A 总输入，按效率降额），要按 5A DC 使用需换 DC 额定开关/继电器并重排保护，或改 3A 保险丝。`D_TVS` 仅适用于 12V 标称（Vrwm15V），不能防反接（D_REV 负责阻断）、不能替代逐路过流/短路保护；`D_REV` SS54（SMA 5A/40V）在 1–3A 的热、无逐路过流/短路保护/热过孔设计均未完成/未实测；详见设计审查 §2.3。
- ERC 7 pass / 0 fail / 2 warn / 5 skip（warn：10 个显式 NC pin 计数、`power-rail` 脚本不识别 `5V_A/5V_B` 命名；skip 为无 USB/晶振/复位/BOOT/Type-C）；不改变原双路 5V 与输入保护链拓扑。
- **仍未解决**：输入/输出电容高频纹波、SS54 防反接温升、满载 24mil 功率走线载流、总 5A 与开关 3A 的协调、每路独立过流保护均未实测/未重做，不能当满载 3A 电源签核。

**绿板（70 器件 / 37 网络；BOM 24 个物料行，合计 70 个位号）**
- Rev C 将晶振负载 `C_Y1/C_Y2` 由 20pF 改为 **10pF ±1% 50V C0G 0603**（`CGA0603C0G100F500JT`/C41361114），匹配 8pF CL 晶振；`C_VLOAD` 经 ChatGPT 复核由 100µF/35V 进一步升级为 **100µF/63V 聚合物 MA63V100M10X10 / C54321630**（10×10mm SMD，ESR 30mΩ@100kHz，纹波3.1A@100kHz），现耐压高于 SMBJ24A 钳位38.9V；PCB 位置移至约(950,-1700)mil并重新绑定封装。
- **Rev C 已修正栅极驱动**：加入 `U_GD1/U_GD2` **TC4427COA**（C636890，SOIC-8，双路 1.5A 源/灌，VDD 4.5–18V，输入阈值高 2.4V/低 0.8V）由 5V BEC 供电；`U_GD1` 的 INA/INB 接 `OUT1_PWM/OUT2_PWM`，OUTA/OUTB 驱动 `GATE_DRV1/GATE_DRV2`；`U_GD2` 对应 OUT3/OUT4→GATE_DRV3/4；`R_G1..4` 输入由原 OUTn_PWM 改接 `GATE_DRV1..4`。每颗 VDD–GND 加 **100nF 0603 去耦** `C_GD1/C_GD2`（C30926），NC pin1/pin8 显式 No-Connect；加入驱动后为 64 器件/36 网络，随后 VLOAD 保护改版增至 66 器件/37 网络（见下文）。
- Rev C 另新增 VLOAD 输入保护：`J_VLOAD` Pin1 改为 `VLOAD_RAW`，经 **`F_VLOAD`=06T5A32V（C55863132，0603，5A/32V，分断 50A@32VDC）** 后到 `VLOAD`；`D_TVS`=**SMBJ24A**（C356754，SMB，单向，Vrwm24V、VBR(min)26.7V、钳位38.9V@15.4A、600W@10/1000µs）阴极接 VLOAD、阳极接 GND。总输入保险丝不是逐路保护；C_VLOAD升级63V后高于TVS钳位38.9V，但仍接近SS54 40V耐压，浪涌/降额仍需实板确认。
- 重新全板 ULTRA_FAST 布线并加粗功率干线，最新含 R_PD1..4 与63V C_VLOAD：**817 段、105 过孔、2 个 GND 铺铜**；线宽分布 **60mil×69、30mil×12、24mil×356、12mil×22、8mil×351、6mil×7**（最小 6mil）。`VLOAD_RAW` 为 4×60mil+2×30mil；`VLOAD` 为 28×60mil+5×30mil；`OUT_DRAIN1/2/3/4` 分别以 60mil 干线 9/9/8/10 段加 1–3 段 30mil 细颈连接 Q 漏极、续流二极管与 J_POUT；GND/5V/3V3 主体 24mil（GND 有少量 8/12mil 颈）。DRC 0、交付清单 pass；ERC 9 pass / 0 fail / 4 warn / 2 skip；PCB 审计 violations 0、warnings 1（`3V3` 细线审计计数 119，非硬违规）；Gerber 报告 134,260 B。
- **P2 原理图分区整理 + 输入下拉 + 63V母线电容**：28 个器件重排为 4 个并列功率通道列 + 右侧公共 VLOAD 保护/驱动区；按 ChatGPT 复核新增 `R_PD1..4`（10kΩ/C25804）默认下拉，并把 `C_VLOAD` 换为 **MA63V100M10X10/C54321630（100µF/63V 聚合物、ESR30mΩ、纹波3.1A@100kHz、10×10mm）**；现共 **70 器件/37 网络**；几何审计仍5 pass/0 fail/0 warn/1 skip。全板重布：817段/105过孔/2铺铜，DRC0、交付清单pass（ERC9/0/4/2）；3V3细线审计计数119；Gerber报告134,260 B、zip134,252 B、BOM24行/70位号。**只解决驱动器输入悬空与电容耐压余量，不等于硬件使能/欠压/急停/过流联锁完成。**
- **P1 原理图分区整理**：38 个控制/接口器件按顶部 5V 输入/稳压、中上 MCU/晶振/复位/去耦、左中按键、中下 I2C 上拉、底部一排接口连接器重排；115 条带网络名短引线重建并核对 U1/Y1/U2/接口关键引脚，全工程保持 66 器件/37 网络；`eda_schematic_audit` **5 pass/0 fail/0 warn/1 skip**（图框/标题栏/无符号重叠/10格全通过；修复原7个器件压标题栏和6个连接器off-grid；label-overlap无anchors跳过）；交付清单复跑仍 pass（ERC9/0/4/2、PCB DRC0、3V3审计计数125），PCB/BOM/Gerber未改写。
- **仍未解决（不能以 pass 掩盖）**：TC4427 只保证把栅极驱动到约 5V/1.5A 峰值，Q1..Q4 为 Tokmas IRLZ44N（库参数 18mΩ@10V/25A，阈值 2.5V@250µA），5V 下 Rds(on)/开关损耗/温升仍未由实板确认；5V BEC 必须 ≥4.5V。功率干线已加粗、VLOAD 已有总输入保险丝/TVS，但 GND/5V 载流、热过孔/铺铜热设计、满载温升未验证；无逐路过流/短路/反接/过温保护，无绿板固件。详见审查记录 §1、§2.2。

### 4.2 仍未关闭的设计项（摘要）

完整证据见 [`design-review-rev-c.md`](design-review-rev-c.md)。必须在任何“完整/无错漏”声明前关闭或由用户明确接受：
1. 绿板已加 TC4427COA 5V 栅极驱动、输入10k下拉、VLOAD/OUT_DRAIN 60mil 干线、VLOAD总输入5A保险丝+SMBJ24A TVS；但5V栅压下Rds(on)/开关损耗/温升、GND/5V载流、逐路/反接/过温保护、硬件使能/UVLO/急停联锁、绿板固件仍未完成；蓝板PWM 50%中位与绿板单向低边零命令语义不兼容，不能直接联调；
2. 紫板已换 5.5A/5.7A 电感、低 ESR 电容、功率干线 1.5mm（局部0.75mm）并新增 VIN12 TVS SMBJ15A（仅12V标称）；输入保护顺序已调整为 `VIN_RAW→F1(5A保险丝)→VIN_FUSED→SW_MAIN→VIN_SW→D_REV→VIN12`；但开关仍仅库额定3A/250VAC、无DC额定，不能据此签DC载流；SS54热、无逐路过流/短路保护、热过孔/铺铜载流与实板纹波/温升/浪涌未证；
3. 蓝板 3V3 细线/输入无保护、SHT30 nRESET 直连、ESP32 供电互斥与引脚实物核对、ESP32 无固件、MPU6050-TH 依赖具体模块；
4. 蓝/绿 J_UART1 电平/脚位不兼容，蓝 J_ACT 与绿 J_OUT 均为输出，绿板无固件，板间 active-suspension 控制链未闭合；
5. 固件改动未经实板运行（包括后续把 HSI 降级 PWM 重配为 8MHz/ARR399=20kHz、50%中位=200）；所有板无实物 bring-up、热/EMC/纹波/带载测试；未下单。

## 5. 已产出的生产资料

| 板 | BOM（UTF-16LE TSV） | 坐标（Pick&Place） | Gerber zip | 校验 |
|---|---|---|---|---|
| 蓝板 | `PIGBEAR_MAIN_BOM.csv`（**45 物料行 / 88 位号**） | `PIGBEAR_MAIN_PNP.csv` | `PIGBEAR_MAIN_GERBER.zip`（15 条目，288,719 B） | zipfile `testzip=None`；目录 `hardware/blue-main/exports/` |
| 紫板 | `BEAR_PI_BOM.csv`（**16 物料行 / 30 位号**） | `BEAR_PI_PNP.csv` | `BEAR_PI_GERBER.zip`（15 条目，109,519 B） | zipfile `testzip=None`；目录 `hardware/purple-bear-pi/exports/` |
| 绿板 | `GREEN_CTRL_BOM.csv`（**24 物料行 / 70 位号**） | `GREEN_CTRL_PNP.csv` | `GREEN_CTRL_GERBER.zip`（15 条目，134,252 B） | zipfile `testzip=None`；目录 `hardware/green-ctrl/exports/` |

> BOM 已核对关键新物料：蓝 `R_TERM=120Ω/C22787`、`R_MQ2_1=300kΩ/C23024`、`R_MQ2_2=200kΩ/C25811`、`C8/C9=10pF/C41361114`、`R_SHT_R=0Ω/C21189`、`C1=100uF 35V/C48970600`；绿 `C_Y1/C_Y2=10pF/C41361114`、`C_VLOAD=100uF 63V/C54321630`、`R_PD1..4=10k/C25804`、`U_GD1/U_GD2=TC4427COA/C636890`、`C_GD1/C_GD2=100nF/C30926`、`F_VLOAD=06T5A32V/C55863132`、`D_TVS=SMBJ24A/C356754`；紫 `C1/C2=100uF 35V/C2982822`、`C5/C6=220uF 10V/C2982820`、`L1/L2=33uH 5.5A/C54570617`、`D_TVS=SMBJ15A/C357961`。Gerber/BOM 由 EDA API 重导出；未执行任何下单操作。EDA 报告自带“PASS（可以下单，仍需用户确认）”，但本文件 §4.2 的开放设计缺陷意味着**当前不建议按满额指标下单，尤其绿板/紫板大电流应用**。

## 6. 三态账本

### 已完成（有产物 + 可复跑检查）

- Rev C 已修正的 14 类问题（详见设计审查 §1 及补充修订）：R_TERM 12Ω→120Ω；MQ-2 分压与固件有效负载匹配；蓝/绿晶振负载 20pF→10pF 匹配 8pF CL；SHT R 脚改 0Ω 接地；蓝/绿输入/母线电容升级 35V 聚合物同封装；固件 I2C 单字节读+失败 STOP；USART2 用 PCLK1；HSE/PLL 回退分频并重配 HSI 降级 PWM 20kHz；IWDG /32；CAN 软件发送队列+失联/停机撤销旧帧；绿板新增 TC4427COA 5V 栅极驱动及去耦；紫板换用 5.5A/5.7A 电感及低 ESR 输入/输出电容并全板重布；绿板 VLOAD 加总输入 5A/32V 保险丝与 SMBJ24A TVS、VLOAD/OUT_DRAIN 加粗到 60mil；紫板全部功率干线加粗到 1.5mm/0.75mm并加 VIN12 SMBJ15A TVS；
- 蓝板 88 位号、绿板 70 位号、紫板 30 位号全部落位并进入当前 BOM/PNP；三板最终 DRC 0、交付清单 pass；
- 目标固件 0 warnings，宿主测试 25/25、1351/1351；Python 84 passed；三套原生工程、BOM/PNP/Gerber、验证/审查文档与截图。

### 部分完成 / 必须披露

- 三块板仅做工程/EDA 验证，**未打样、未上电、未实机 bring-up**；
- 设计审查 §2 的 OPEN 项（绿板 5V 栅压下的热/开关损耗、功率布线/保护/绿板固件、紫板开关额定/5A保险丝协调、功率走线/保护/纹波实测、蓝板输入保护/SHT nRESET/ESP32 互斥与固件、板间接口等）仍在；
- 固件寄存器级改动未在硬件执行；宿主测试不覆盖外设寄存器；
- ERC 启发式 warning（蓝 4、绿 4、紫 2）；蓝/绿 PCB 审计仍有 3V3 细线 warning（当前蓝 147、绿 119 计数），蓝另有 via-standard 6 个，均非 DRC 硬违规但不等于电源完整性/制造签核。

### 阻塞与解锁

| 阻塞 | 原因 | 解锁步骤 |
|---|---|---|
| 完整复现/签核 | 原工程/网表/BOM缺失，本仓库是独立重建；且 §2 仍有已知 OPEN 设计项 | 取得原始设计做 diff；逐项关闭设计审查 §2；完成实板 bring-up、带载/热/纹波/防护/接口兼容测试 |
| 绿板满载功率验证 | 已加 TC4427COA 5V 驱动+R_PD1..4 10k输入下拉、VLOAD/OUT_DRAIN 60mil干线、VLOAD总输入5A/32V保险丝+SMBJ24A TVS、C_VLOAD升级100µF/63V聚合物（DRC0）；但驱动器仍距Q1/Q3约45.72/34.29mm，自动重排试验出现41项DRC已回退；5V下Rds(on)/热/开关损耗未证；GND/5V载流/热过孔未做；硬件使能/UVLO/急停/故障锁存、逐路/反接/过温保护无；无绿板固件，蓝绿PWM语义不兼容 | 手工重排驱动器和去耦靠近MOS并锁定功率区；按目标电流做热过孔/铺铜/端子/逐路保护；校核F_VLOAD涌流/容差与TVS 38.9V对SS54 40V/MOS 60V/C63V应力；实测5V栅压波形/温升/开关损耗；补绿板固件/板间专用协议（停止=CCR0+硬件禁能） |
| 紫板满载 3A/路 | 已升级5.5A/5.7A电感、低ESR电容、功率干线1.5mm/0.75mm、SMBJ15A TVS（DRC0、审计0警告），输入保险丝已移至开关前；但SW_MAIN仍3A/250VAC无DC额定、热过孔/铺铜载流未做、无逐路保护、纹波/温升/短路/浪涌未实测；纸面估算C1/C2在12→5V/3A理想RMS纹波1.48A接近其1.516A额定，DCR铜损0.702W/只（不含磁芯损耗） | 换有明确DC额定的开关/继电器/电子开关并按总输入电流目标核定保护配合；评估C1/C2并联/更高纹波额定、改进热过孔/铺铜、补逐路过流/短路保护，实测纹波/温升/效率/保护动作 |
| ESP32 无线/板间协同 | 仅硬件工位，无 ESP32/绿板固件；J_UART1 电平脚位不兼容 | 核对到货模块引脚与 5V/USB 互斥；补二极管/跳线；统一板间连接器定义；编写/烧录 ESP32 与绿板固件并联调 |
| ROS 2 实机/机械/无人机/Qi | 无 ROS 2 环境、无实机/机械输入，Qi/无人机不在范围 | 另行立项补齐，不在本硬件 Rev C 假称完成 |

## 7. 原始运行证据位置

- 固件：`firmware/build/size.txt`、`firmware/build/host/test_run_output.txt`、`firmware/build/pigbear_firmware.{elf,bin,hex,map}`（二进制不进 Git，按 `firmware/build.py` 可重建）
- 设计审查：`docs/design-review-rev-c.md`（已修正错误证据 + 未关闭项）
- EDA：每板 `exports/eda_delivery_checklist.md` 与 BOM/PNP/Gerber；工程源在各板 eprj3 文件夹
- 上位机截图：`docs/screenshots/host_dashboard.png`（由 `tests/test_gui.py` 真实 `QWidget.grab().save()` 生成）
- 各板 PCB 截图：`docs/screenshots/blue_pcb.png`、`purple_pcb.png`、`green_pcb.png`；其中 **green_pcb.png 已在绿板输入下拉/63V C_VLOAD 重布后刷新**。蓝板、紫板经历输入保护/过孔/走线修改，旧截图可能仍为较早布局；最终铜布线以各自 EDA 工程与 Gerber 为准，最终截图需从 EDA 重新导出复核。
- 协议向量：`protocol/test_vectors.json`
