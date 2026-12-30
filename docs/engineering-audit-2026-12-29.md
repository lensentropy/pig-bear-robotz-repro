# Rev C 三板静态审计报告（2026-12-29，历史快照）

> **历史文件**：以下为Rev D修改前的输入快照审计，不复述当前状态。Rev D结果、修正后的启发式告警解释与剩余风险见[`rev-d-release-review.md`](rev-d-release-review.md)、[`engineering-audit/rev_d_audit_report.md`](../engineering-audit/rev_d_audit_report.md)。其中旧报告称BOOT1缺下拉系规则推断，最终原生网络证实R_BOOT1=10kΩ存在；旧PCB库名称漂移7+2项已在Rev D原生重绑关闭。

> 本报告基于上传 ZIP 中的 EasyEDA Pro 原生 PCB 文件、BOM、CPL/PNP、Gerber ZIP 和已有 EDA checklist。它不替代 JLCEDA Pro 原生 DRC/ERC 重跑、原理图 GUI 目视检查、实板 bring-up、热/浪涌/EMC 测试。

## 1. 文件与生产数据一致性

| 板卡 | PCB 器件数 | BOM 位号数 | PNP 位号数 | 位号集合 | PNP坐标/角度/面别 | 原理图/BOM属性冲突 | PCB库器件名漂移 | Gerber ZIP | 板框尺寸 | DRC（已有 checklist） |
|---|---:|---:|---:|---|---|---|---|---:|
| blue | 88 | 88 | 88 | 一致 | 一致（最大ΔXY 7.11e-15mm） | 0 | 7 | 15 项 / CRC PASS | 129.54 × 96.52 mm | 0 |
| green | 70 | 70 | 70 | 一致 | 一致（最大ΔXY 7.11e-15mm） | 0 | 2 | 15 项 / CRC PASS | 80.01 × 101.60 mm | 0 |
| purple | 30 | 30 | 30 | 一致 | 一致（最大ΔXY 7.11e-15mm） | 0 | 0 | 15 项 / CRC PASS | 111.76 × 91.44 mm | 0 |

三块板当前归档快照的 PCB/原理图/BOM/PNP 位号集合均一致；原理图与BOM的Manufacturer Part、Supplier Part、Value未发现冲突。PCB库器件名与原理图MPN另有元数据漂移，不能据此认定实装BOM错误，但应在EDA中更新器件绑定并重新导出PNP。

### PCB库器件名与原理图MPN漂移
- **blue**：C1: `RST100UF25V004` vs `RYHV35V100UF6*7`（Value=100uF）; C8: `C0603C200J5GAC7867` vs `CGA0603C0G100F500JT`（Value=10pF）; C9: `C0603C200J5GAC7867` vs `CGA0603C0G100F500JT`（Value=10pF）; R_MQ2_1: `0603WAF3002T5E` vs `0603WAF3003T5E`（Value=300kΩ）; R_MQ2_2: `0603WAF2002T5E` vs `0603WAF2003T5E`（Value=200kΩ）; R_SHT_R: `0603WAF1002T5E` vs `0603WAF0000T5E`（Value=0Ω）; R_TERM: `0603WAF120JT5E` vs `0603WAF1200T5E`（Value=120Ω）
- **green**：C_Y1: `C0603C200J5GAC7867` vs `CGA0603C0G100F500JT`（Value=10pF）; C_Y2: `C0603C200J5GAC7867` vs `CGA0603C0G100F500JT`（Value=10pF）
- **purple**：未发现该类漂移。

## 2. 关键网表核验

### 蓝板
- J1 pin2 / J2 pin1：VIN_RAW / VIN_RAW。两输入连接器并联到同一原始输入网。
- F_IN：{'2': 'VIN_RAW', '1': 'VIN_FUSED'}；D_REV：{'1': 'VIN_12V', '2': 'VIN_FUSED'}；D_TVS：{'2': 'GND', '1': 'VIN_12V'}。
- U_SHT：{'9': 'GND', '5': '3V3', '6': '', '7': 'SHT_R', '8': 'GND', '4': 'I2C2_SCL', '3': '', '2': 'GND', '1': 'I2C2_SDA'}；pin6 当前未分配网络（NC）。
- C_MQ1/C_MQ2：{'2': 'GND', '1': 'MQ2_ADC'} / {'2': 'GND', '1': 'MQ2_ADC'}。
- J_UART1：{'1': '5V', '2': 'GND', '3': 'UART1_TX', '4': 'UART1_RX'}。

### 绿板
- J_DC / J_TERM：{'1': '5V', '3': 'GND', '2': 'GND'} / {'1': '5V', '2': 'GND'}。
- J_UART1：{'1': '3V3', '2': 'GND', '3': 'UART1_TX', '4': 'UART1_RX'}。
- J_VLOAD / F_VLOAD / D_TVS / C_VLOAD：{'1': 'VLOAD_RAW', '2': 'GND'} / {'2': 'VLOAD', '1': 'VLOAD_RAW'} / {'2': 'GND', '1': 'VLOAD'} / {'1': 'VLOAD', '2': 'GND'}。
- R_PD1..4：[{'2': 'GND', '1': 'OUT1_PWM'}, {'2': 'GND', '1': 'OUT2_PWM'}, {'2': 'GND', '1': 'OUT3_PWM'}, {'2': 'GND', '1': 'OUT4_PWM'}]。

### 紫板
- F1 / SW_MAIN / D_REV / D_TVS：{'1': 'VIN_RAW', '2': 'VIN_FUSED'} / {'1': 'VIN_FUSED', '2': 'VIN_SW'} / {'1': 'VIN12', '2': 'VIN_SW'} / {'2': 'GND', '1': 'VIN12'}。
- J_IN / J_DC：{'4': '', '3': '', '1': 'GND', '2': 'VIN_RAW'} / {'1': 'VIN_RAW', '3': 'GND', '2': 'GND'}。

## 3. EDA 检查快照

| 板卡 | ERC pass/fail/warn/skip | PCB audit warning | DRC violation |
|---|---|---:|---:|
| blue | 11/0/4/0 | 2 | 0 |
| green | 9/0/4/2 | 1 | 0 |
| purple | 7/0/2/5 | 0 | 0 |

以上是归档 checklist 的历史快照，不是本次在当前环境重新运行的 EDA DRC/ERC。当前环境未安装/连接 JLCEDA Pro 4.1.128 CLI。

## 4. 风险与修订建议

- **HIGH · BLUE-DUAL-INPUT**：蓝板J1（XT60）与J2（DC座）直接并联到VIN_RAW，没有输入源OR-ing或反向电流隔离；必须二选一供电。
- **HIGH · PURPLE-DUAL-INPUT**：紫板J_IN（XT60）与J_DC直接并联到VIN_RAW，没有输入源OR-ing或反向电流隔离；必须二选一供电。
- **HIGH · BLUE-GREEN-UART-PIN1**：蓝板J_UART1 pin1为5V，绿板J_UART1 pin1为3V3；直通线会把5V接入3V3。两板之间不得直连pin1。
- **HIGH · BLUE-GREEN-UART-TX**：蓝板和绿板J_UART1都把TX放在pin3、RX放在pin4；直通线会形成TX对TX、RX对RX。应使用经核验的交叉线，或修改其中一块板的连接器脚位。
- **HIGH · BLUE-GREEN-PWM-HEADER**：蓝板J_ACT和绿板J_OUT均为MCU驱动的PWM输出，且都引出5V/GND；它们不是输入/输出配对接口，不得逐针直连。
- **HIGH · BLUE-ESP32-USB-BACKFEED**：ESP32-DevKitM-1的5V引脚直接接蓝板5V轨；通过模块自身USB口供电可能向主板5V轨及LM2596输出反灌。在实现power mux/理想二极管/明确断开跳线前，禁止同时连接模块USB和主板5V。
- **HIGH · BLUE-5V-INDUCTOR**：蓝板L1为33µH XRNR8040-33uH/M，目录额定电流约1.8A、饱和电流约2.05A、DCR约97mΩ；LM2596芯片3A标称不能代表整板3A连续输出。应先建立5V负载预算，若需3A应更换更高电流电感并修改封装/布局。
- **MEDIUM · BLUE-BOOT1**：STM32F103VET6的BOOT1没有明确外部默认下拉，归档EDA checklist也提示BOOT1 pull问题；建议增加或确认下拉，避免BOOT0被拉高时启动模式不确定。
- **INFO · BLUE-MQ2-RC**：C_MQ1和C_MQ2均为100nF并联在MQ2_ADC与GND之间，总标称电容200nF；300kΩ/200kΩ分压等效电阻120kΩ，因此τ约24ms、5τ约120ms，而不是12ms/60ms。
- **MEDIUM · GREEN-GATE-ROUTE-1**：GATE_DRV1在8mil线上到栅极电阻前的总布线约45.8mm；驱动器与MOSFET布局较分散，应缩短栅极/回流环路并用示波器检查振铃。
- **MEDIUM · GREEN-GATE-ROUTE-2**：GATE_DRV2在8mil线上到栅极电阻前的总布线约39.1mm；驱动器与MOSFET布局较分散，应缩短栅极/回流环路并用示波器检查振铃。
- **MEDIUM · GREEN-GATE-ROUTE-3**：GATE_DRV3在8mil线上到栅极电阻前的总布线约34.0mm；驱动器与MOSFET布局较分散，应缩短栅极/回流环路并用示波器检查振铃。
- **MEDIUM · GREEN-GATE-ROUTE-4**：GATE_DRV4在8mil线上到栅极电阻前的总布线约26.0mm；驱动器与MOSFET布局较分散，应缩短栅极/回流环路并用示波器检查振铃。
- **MEDIUM · GREEN-DUAL-5V-INPUT**：绿板J_DC和J_TERM都连接同一5V轨，是替代供电入口；未设计电源OR-ing，不应同时连接独立5V电源。
- **HIGH · GREEN-MOSFET-SOURCE**：绿板Q1..Q4的BOM供应商为Tokmas，料号IRLZ44NPBF；当前未取得可追溯到该供应商/批次的完整数据手册，不能直接套用Infineon同名器件的5V栅压RDS(on)、Qg和SOA参数。
- **HIGH · GREEN-FUSE-SOURCE**：绿板F_VLOAD为总输入保险丝，BOM供应商Xucheng Elec的C55863132条目未完整列出DC分断/I²t/时间-电流曲线；同MPN的其他供应商数据需先核实实际料件来源和批次。
- **HIGH · GREEN-TVS-DIODE-MARGIN**：绿板SMBJ24A目录钳位约38.9V@15.4A，而SS54反向额定40V，名义差值仅1.1V；应核算实际浪涌电流、寄生过冲和续流二极管反向应力。
- **INFO · PURPLE-INPUT-ORDER**：当前PCB网表确认F1位于SW_MAIN之前：VIN_RAW → F1 → VIN_FUSED → SW_MAIN → VIN_SW → D_REV → VIN12。
- **HIGH · PURPLE-CIN-MARGIN**：紫板每路100µF/35V输入电容额定纹波1.516A@100kHz；理想3A Buck在12V输入时估算约1.479A（余量2.4%），10V时约1.500A（余量1.1%）。建议提升纹波额定/并联电容并重新核算温升。
- **BLOCKER · PURPLE-SWITCH-DC-RATING**：当前KCD11-2P-W目录仅标注3A/250VAC，未给出DC电压/电流额定值；AC额定不能当作DC额定。应更换为有明确DC额定的开关，或取得适用于目标负载的制造商DC规格。
- **INFO · PURPLE-LAYOUT-C1-U1**：C1与U1的器件中心距约13.1mm；这是布局筛查指标，不等于实际铜箔回路长度。应复核LM2596输入/续流二极管/SW节点/电感/输出电容高di/dt回路并紧凑重布。
- **MEDIUM · PURPLE-LAYOUT-C2-U2**：C2与U2的器件中心距约28.8mm；这是布局筛查指标，不等于实际铜箔回路长度。应复核LM2596输入/续流二极管/SW节点/电感/输出电容高di/dt回路并紧凑重布。
- **INFO · PURPLE-LAYOUT-C3-U1**：C3与U1的器件中心距约12.1mm；这是布局筛查指标，不等于实际铜箔回路长度。应复核LM2596输入/续流二极管/SW节点/电感/输出电容高di/dt回路并紧凑重布。
- **MEDIUM · PURPLE-LAYOUT-C4-U2**：C4与U2的器件中心距约30.0mm；这是布局筛查指标，不等于实际铜箔回路长度。应复核LM2596输入/续流二极管/SW节点/电感/输出电容高di/dt回路并紧凑重布。
- **INFO · PURPLE-LAYOUT-D1-U1**：D1与U1的器件中心距约14.5mm；这是布局筛查指标，不等于实际铜箔回路长度。应复核LM2596输入/续流二极管/SW节点/电感/输出电容高di/dt回路并紧凑重布。
- **MEDIUM · PURPLE-LAYOUT-D2-U2**：D2与U2的器件中心距约20.3mm；这是布局筛查指标，不等于实际铜箔回路长度。应复核LM2596输入/续流二极管/SW节点/电感/输出电容高di/dt回路并紧凑重布。
- **MEDIUM · PURPLE-LAYOUT-L1-U1**：L1与U1的器件中心距约26.5mm；这是布局筛查指标，不等于实际铜箔回路长度。应复核LM2596输入/续流二极管/SW节点/电感/输出电容高di/dt回路并紧凑重布。
- **MEDIUM · PURPLE-LAYOUT-L2-U2**：L2与U2的器件中心距约19.6mm；这是布局筛查指标，不等于实际铜箔回路长度。应复核LM2596输入/续流二极管/SW节点/电感/输出电容高di/dt回路并紧凑重布。
- **INFO · PURPLE-LAYOUT-C5-U1**：C5与U1的器件中心距约17.1mm；这是布局筛查指标，不等于实际铜箔回路长度。应复核LM2596输入/续流二极管/SW节点/电感/输出电容高di/dt回路并紧凑重布。
- **INFO · PURPLE-LAYOUT-C6-U2**：C6与U2的器件中心距约17.9mm；这是布局筛查指标，不等于实际铜箔回路长度。应复核LM2596输入/续流二极管/SW节点/电感/输出电容高di/dt回路并紧凑重布。
- **MEDIUM · BLUE-EDA-LIBRARY-DRIFT**：PCB库器件名与原理图MPN存在元数据漂移（BOM与原理图MPN/Value本身一致）：C1: RST100UF25V004 → RYHV35V100UF6*7, C8: C0603C200J5GAC7867 → CGA0603C0G100F500JT, C9: C0603C200J5GAC7867 → CGA0603C0G100F500JT, R_MQ2_1: 0603WAF3002T5E → 0603WAF3003T5E, R_MQ2_2: 0603WAF2002T5E → 0603WAF2003T5E, R_SHT_R: 0603WAF1002T5E → 0603WAF0000T5E, R_TERM: 0603WAF120JT5E → 0603WAF1200T5E。应在EDA中更新器件绑定并重新导出PNP，避免旧Device名误导装配。
- **MEDIUM · GREEN-EDA-LIBRARY-DRIFT**：PCB库器件名与原理图MPN存在元数据漂移（BOM与原理图MPN/Value本身一致）：C_Y1: C0603C200J5GAC7867 → CGA0603C0G100F500JT, C_Y2: C0603C200J5GAC7867 → CGA0603C0G100F500JT。应在EDA中更新器件绑定并重新导出PNP，避免旧Device名误导装配。

## 5. 本次审计限制

- 上传 ZIP 不含 `.git/`，无法验证历史 commit、分支、remote 或执行 push。
- 当前容器未安装 JLCEDA Pro / dsh-eda-mcp，无法修改/保存原生 `.epcb2/.esch2`、重跑 DRC/ERC 或重新导出 Gerber。
- 本次仅做原生文件元数据/焊盘网络映射、BOM/PNP/ZIP 结构静态核验；未接实物、未上电、未做负载/温升/浪涌/EMC 测试。
- Gerber 文件在 ZIP 中可通过 CRC 和层/钻孔存在性检查，但这不证明每个 Gerber 与当前 PCB 原生文件同一 revision。需要在 EDA 中从最终 PCB 重新导出并比对时间戳/哈希。
