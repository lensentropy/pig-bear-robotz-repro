# 绿板 GREEN-CTRL Rev D（板载四路低边功率输出级；含 Rev C 历史沿革）

> **Rev D当前口径（2026-12-29）**：原生工程、最终BOM/PNP/Gerber及丝印/标题栏均已更新为Rev D。详见[`rev-d-release-review.md`](rev-d-release-review.md)与[`engineering-audit/rev_d_audit_report.md`](../engineering-audit/rev_d_audit_report.md)。本页下方是Rev C设计沿革；其中旧绑定、SS54 40V续流管、旧导出字节数及“最终状态”字样均为当时版本，以本页末尾Rev D章节和最终导出文件为准。

## Rev D 原生修订摘要（2026-12-29）

- **晶振负载电容绑定修复**：`C_Y1/C_Y2`在原理图与PCB的活动库引用均更新为`CGA0603C0G100F500JT`（10pF/C41361114）。最终焊盘网络证明`U1.5/U1.6`经`Y1`与两颗负载电容接至GND；原生ERC的`crystal`告警为规则误报，保留原始warn而不盲加器件。
- **续流二极管升级**：`D_F1..D_F4`由无制造商/数据手册元数据的通用SS54/C9900023219（40V）换为`XUMAO(旭茂微) SS56 / C22448061`，目录额定反向60V、平均整流5A、Vf 750mV@5A、非重复浪涌200A，原装SMA约4.2mm长改为4.3mm版本并重新导入和重建铺铜。保留K→`VLOAD`、A→`OUT_DRAINn`。相对SMBJ24A目录钳位38.9V的名义电压差从1.1V变为21.1V，属于**额定电压裕量改善**；SMA热降额、Vf损耗、实际TVS浪涌/线束过冲仍未验证。
- **版本与原生结果**：活动丝印`STM32F103C8T6 / REV D`、P1/P2标题栏`Rev D`；最终checklist pass，ERC 9/0/4/2、PCB审计1个告警（3V3 8mil×119）、DRC 0；70器件/37网络、817段走线/105有效过孔/2 GND铺铜，几何计数保持。新截图[`green_pcb_revD.png`](screenshots/green_pcb_revD.png)。
- **仍OPEN**：Tokmas IRLZ44NPBF的5V Rds(on)/Qg/SOA与来源可追溯性、F_VLOAD供应商DC分断/I²t、逐路保护/硬件使能/UVLO/急停、独立固件、栅极驱动布线偏长与振铃/热；蓝绿接口电压/脚位/PWM语义不兼容。此前整体重排失败已回滚，本轮未重复。

## 定位
Rev B 在 Rev A 四路 PWM 控制板基础上，按用户确认的“外接功能板载化”新增 **四路板载低边 MOSFET 功率输出级**，同时重排布局布线、补机械安装孔。**Rev C 修正了晶振负载电容与母线电容耐压/选型问题，新增两颗 TC4427COA 双路栅极驱动器（含 2×100nF 去耦）把 3.3V 逻辑 PWM 转换为 5V 栅极驱动，把 VLOAD/OUT_DRAIN 功率干线加粗到 60 mil（局部 30 mil 细颈），并给 VLOAD 输入增加 5A/32V 保险丝 F_VLOAD 与 SMBJ24A TVS D_TVS**；逐路保护、热设计、GND/5V 载流、绿板固件仍有 OPEN 项，见 [`design-review-rev-c.md`](design-review-rev-c.md)。它仍是独立重实现，不是原绿色渲染图的 1:1 复刻。

## 电路与 Rev B 新增
### 原有控制部分（保留）
- `U1` STM32F103C8T6（48P），NDK NX3225GD 8MHz HSE（库 CL=8pF）+ **2×10pF±1% 50V C0G**（Rev C 由 20pF 修正，C41361114），NRST RC+按键，BOOT0 10k 下拉，SWD 4P；3.3V LDO `U2` AMS1117-3.3（输入为 5V BEC/稳压源）；`J_DC` DC-005 / `J_TERM` 2P 为 5V 逻辑供电输入（无防反接/过压保护）。
- 四路逻辑 PWM：TIM3 默认映射 `PA6/PA7/PB0/PB1` → `OUT1_PWM..OUT4_PWM`；原 `J_OUT1..4` 3P（5V/GND/PWM）保留为逻辑测试/扩展口。
- `J_RC` 3P（5V/GND/PA8 输入捕获预留）；`J_I2C1` 4P + 4.7k 上拉（PB6/PB7）；`J_UART1` 4P（PA9/PA10）；`SW_KEY1/2` PB12/PB13＋10k 上拉；`LED_STAT` PC13；`J_AUX` 2P 5V 输出。

### Rev B 新增板载功率级（22 个器件）
- 4× `Q1..Q4` **IRLZ44NPBF**（TO-220，N 沟道逻辑电平 MOSFET，低边开关）；S→GND，D→`OUT_DRAIN1..4`。
- 4× 栅极串联电阻 `R_G1..4` 100Ω：Rev C 后为 `GATE_DRVn`→`GATEn`（原 `OUTn_PWM→GATEn` 改为由驱动器输出驱动）；4× 栅极下拉 `R_GS1..4` 10k：`GATEn`→GND。
- 4× 续流二极管 `D_F1..4` SS54：A→`OUT_DRAINn`，K→`VLOAD`（感性负载续流；5A/40V 标称，脉冲/热需校核）。
- 4× 2P 功率输出端子 `J_POUT1..4`（KF301-2P）：Pin1=`VLOAD`，Pin2=`OUT_DRAINn`；负载接在 VLOAD 与对应 OUT_DRAIN 之间。
- `J_VLOAD` 2P 独立负载电源输入（Pin1=`VLOAD`，Pin2=GND）；`C_VLOAD` 经 ChatGPT 复核升级为 **100µF/63V 聚合物 MA63V100M10X10 / C54321630**（10×10mm SMD，ESR **30mΩ@100kHz**，纹波 **3.1A@100kHz**，库参数；原为 100µF/35V RYHV35V100UF6*7/C48970600）。PCB 将其放在约 (950,-1700) mil，重新绑定新封装并整板重布；63V 耐压高于 SMBJ24A 钳位 38.9V，为 24V 母线瞬态留出电压余量，但仍需实板浪涌/热/寿命确认。
- 拓扑是**四路单向低边 PWM 开关**，不是 H 桥；不能直接双向驱动直流电机，适用于电磁阀、加热器、LED、单向泵/风扇等。

### Rev C 新增栅极驱动级（4 个器件）
- `U_GD1/U_GD2` 为 **TC4427COA**（Microchip，SOIC-8，双路 1.5A 拉/灌，VDD 4.5V–18V，输入高阈值 2.4V/低 0.8V），由板载 **5V BEC** 供电（VDD 接 5V、GND 接 GND），不是由 VLOAD 直接供电。
- `U_GD1`：pin2 `INA`←`OUT1_PWM`，pin4 `INB`←`OUT2_PWM`；pin7 `OUTA`→`GATE_DRV1`，pin5 `OUTB`→`GATE_DRV2`。
- `U_GD2`：pin2 `INA`←`OUT3_PWM`，pin4 `INB`←`OUT4_PWM`；pin7 `OUTA`→`GATE_DRV3`，pin5 `OUTB`→`GATE_DRV4`。
- `C_GD1/C_GD2` 为每颗驱动器 VDD–GND 的 **100nF 0603 陶瓷去耦**（C30926）；`NC` pin1/pin8 在原理图显式 No-Connect。
- **默认下拉（ChatGPT 复核后新增）**：`R_PD1..R_PD4` 为四路 **10kΩ 0603（C25804）**，分别接在 `OUT1..4_PWM` 与 GND 之间，确保 MCU 复位/未烧录/断线时 TC4427 的 INA/INB 不会悬空而误开通。它们只提供默认低电平，**不等于完整硬件使能/欠压/急停/过流锁存**；仍 HIGH 时 MCU 或外部干扰仍可驱动输出，也需要在驱动器输入端增加硬件使能门控与电源监控，当前未实现。
- 作用：MCU 的 3.3V PWM 只驱动 TC4427 逻辑输入（高速小电容），栅极由约 5V 的驱动器输出经 100Ω 充放电；相较原 3.3V 直接经 100Ω 驱动 IRLZ44N，栅压提升到 IRLZ44N 常见的 5V 驱动条件并具有 1.5A 峰值。
- 仍须确认：5V BEC 必须始终 ≥TC4427 最低 4.5V（BEC 跌落时驱动器会欠压）；IRLZ44NPBF 在 BOM 中的供应商为 Tokmas（C5292074），尚未取得可追溯到该供应商/批次的完整制造商数据手册；不能直接套用 Infineon 原厂同名器件的Rds(on)参数。**5V下的Rds(on)、Qg/Qgd、SOA、开关损耗和温升均未签核**。

### Rev C 新增 VLOAD 输入保护（2 个器件）
- `J_VLOAD` Pin1 改为 `VLOAD_RAW`，经 `F_VLOAD=06T5A32V`（BOM供应商Xucheng Elec，LCSC C55863132，0603封装）后成为 `VLOAD`；Pin2=GND。当前供应商商品条目未完整列出额定电流、DC分断和I²t曲线；同MPN在Hongda目录存在5A/32V/50A规格，但在核对实际供应商/批次数据手册前，不将该参数直接视为当前料件保证值。
- `D_TVS` = **SMBJ24A**（C356754，单向TVS，SMB封装：Vrwm 24V、VBR(min) 26.7V、目录钳位38.9V@15.4A、600W@10/1000µs）跨接在 `VLOAD`（阴极pin1）与GND（阳极pin2），对母线瞬态/浪涌提供钳位。
- 边界：F_VLOAD 是 **VLOAD 总输入 5A 保险丝**，不是每路独立限流；不能防止反接/过温；TVS 钳位 38.9V 低于 C_VLOAD **63V**、SS54 40V 与 MOSFET 55V（原厂同名器件参考值，当前Tokmas来源仍需确认） 中最低者仍有 SS54 40V 余量偏紧，需实板浪涌/热校核（原35V电容已由63V件替换）；5A保险丝的时间-电流曲线、I²t、启动浪涌、环境温度降额和与线束/开关/电源的协调仍需验证，若需每路限流/短路保护必须增加独立保护器件或限流电源。

## 工程数据
- 原生工程：`hardware/green-ctrl/GREEN_CTRL/GREEN_CTRL.eprj3`（嘉立创 EDA Pro 4.1.128）。
- 原理图 `Schematic1` 两页：`P1` 控制/接口（原 38 器件），`P2` 功率级/驱动/保护（Rev B 22 器件 + Rev C 4 个驱动/去耦器件 + 2 个 VLOAD 保护器件 + 4 个栅极输入下拉）；共 **70 器件、37 网络**（新增网络 `GATE_DRV1..4` 与 `VLOAD_RAW`）。
- **P2 原理图分区与布局（Rev C 后续整理）**：28 个器件按 4 个并联功率通道 + 右侧公共 VLOAD 保护/栅极驱动区排列——通道列 x=90/250/410/570mil，自上而下依次 `Qn`（y=720）、`R_Gn`（610）、`R_GSn`（530）、`D_Fn`（420）、`J_POUTn`（320）；右侧公共区上方为 `J_VLOAD`(760,730)、`F_VLOAD`(900,730)、`C_VLOAD`(1060,730)、`D_TVS`(1060,610)，中部为 `U_GD1`(780,500)+`C_GD1`(950,500) 与 `U_GD2`(780,360)+`C_GD2`(950,360)。68 条带网络名短引线按原网表重建，逐引脚网表核对关键通道/驱动/保护连接不变（全工程仍 66 器件/37 网络，P2 无重复连接或悬空旧线）。`eda_schematic_audit` 结果 **5 pass / 0 fail / 0 warn / 1 skip**：图框内、不压标题栏、无符号重叠、全部 10-unit 网格通过；修复了原 `J_POUT3/J_POUT4/F_VLOAD/D_TVS` 压标题栏问题；label-overlap 因无 label anchors 跳过，最终标签外观需在 EDA GUI 目视复核。
- **P1 原理图分区与布局（Rev C 后续整理）**：38 个控制/接口器件按功能重排——顶部 y=740 为 5V 输入与稳压（`J_DC/J_TERM → C5 → U2 → C6/C7 → LED_PWR/R_PWR`）；中上部为 MCU 核心（`U1` 居中，左侧 `C_Y1/Y1/C_Y2` 晶振网络，左中 `R_RST/C_RST/SW_RST/R_BOOT` 复位/BOOT，右侧 `C_DEC1..5` 去耦与 `LED_STAT/R_LED`）；左中下部为按键（`SW_KEY1/R_KEY1/SW_KEY2/R_KEY2`）；中下部为 I2C 上拉（`R_I2C1_SCL/SDA`）；底部 y=330 一行为接口连接器（`J_OUT1..4 → J_UART1 → J_I2C1 → J_SWD → J_RC → J_AUX`）。115 条带网络名短引线按原网表重建并逐引脚核对（关键 U1/Y1/U2/接口引脚全部一致，全工程仍 66 器件/37 网络）。`eda_schematic_audit` 结果 **5 pass / 0 fail / 0 warn / 1 skip**：图框内、不压标题栏、无符号重叠、全部 10-unit 网格通过；修复了原 `R_KEY1/R_KEY2/SW_KEY2/J_I2C1/J_OUT3/J_OUT4/J_AUX` 压标题栏与 6 个连接器 off-grid 问题；label-overlap 因无 label anchors 跳过，最终标签外观需在 EDA GUI 目视复核。
- PCB：`PCB1.epcb2`，3150×4000 mil（80.0×101.6 mm），圆角 120 mil，2 层；4 个 φ3.2 mm NPTH 安装孔；布局：上部为原控制/接口，底部功率级，栅极电阻紧邻 MOSFET，输出端子靠板边。
- 导出：`exports/GREEN_CTRL_BOM.csv`、`GREEN_CTRL_PNP.csv`、`GREEN_CTRL_GERBER.zip`、`eda_delivery_checklist.md`；截图 `docs/screenshots/green_pcb.png`。

## 布局/布线优化与限制
- 用户许可的 ULTRA_FAST 全板布线（Rev C 加入驱动、VLOAD 保护、输入下拉、63V C_VLOAD 并加粗功率干线后重布）；规则 clearance 8 mil、holeToHole 12 mil、via 24/12 mil；`PWR_HI` 类（VLOAD_RAW、VLOAD、OUT_DRAIN1..4）**60 mil/neck 16**；`PWR_LO` 类（GND/5V/3V3）24 mil/neck 8；`SIG` 类 8 mil/neck 6；双面 GND 铺铜；最终 **817 段走线、105 过孔、2 个 GND 铺铜、DRC 0**。线宽分布：**60mil×69、30mil×12、24mil×356、12mil×22、8mil×351、6mil×7**。`VLOAD_RAW` 为 4 段 60mil + 2 段 30mil（J_VLOAD→F_VLOAD）；`VLOAD` 为 28 段 60mil + 5 段 30mil；OUT_DRAIN1/2/3/4 分别以 60mil 干线（9/9/8/10 段，局部 1–3 段 30mil 细颈）连接 Q 漏极、续流二极管和 J_POUT；这相比 Rev B 的 24mil 是实质加宽，但仍未做热过孔/铺铜载流计算与满载温升实测。`R_PD1..4` 放在 x=500/620/740/860、y=-1500 mil；`C_VLOAD`(10×10mm) 放于约(950,-1700)mil；`F_VLOAD`（0603）约 x=1200,y=-1450 mil、`D_TVS`（SMB）约 x=1380,y=-1600 mil；`U_GD1/2` 与 `C_GD1/C_GD2` 放在右侧留白区（x≈650/1000 mil, y≈-1250/-1000 mil）。
- 最终 DRC/ERC/清单以 `docs/verification.md` 与 `exports/eda_delivery_checklist.md` 为准。
- **Rev C 已修正——栅极驱动**：已加入 `U_GD1/U_GD2` TC4427COA + `C_GD1/C_GD2` 100nF，原 `R_G1..4` 输入改由 `GATE_DRV1..4` 驱动；原理图/PCB/BOM/坐标/Gerber 已更新，ERC/DRC/交付清单通过。仍需实板确认 5V BEC 跌落、驱动上升/下降沿、栅极振铃和 Q1..Q4 的 5V 导通电阻/温升；驱动器的存在不等于满载热设计已完成。
- **Rev C 部分改善但仍 OPEN——功率走线/保护**：VLOAD/OUT_DRAIN 主干已改用 60mil/30mil neck；VLOAD 输入已有 5A/32V 保险丝 F_VLOAD、SMBJ24A TVS D_TVS，C_VLOAD 升级 **100µF/63V 聚合物（30mΩ、3.1A@100kHz）**。但 GND/5V/3V3 仍主体 24mil，未做完整电源完整性/热过孔/铺铜载流设计；F_VLOAD 是总输入保险丝，无 **逐路** 保险丝/过流/短路/反接/过温保护，VLOAD 无防反接；TVS 钳位 38.9V 现低于 C_VLOAD 63V 耐压，但仍接近 SS54 40V 上限且需实板浪涌/热降额验证。VLOAD持续工作电压必须低于TVS的24V反向工作电压并留有裕量；24V标称电源还需考虑容差是否超过24V。SS54 40V与TVS 38.9V钳位之间名义仅1.1V余量，端子/铜箔/热均未验证；每个通道允许电流必须按 MOS 温升、铜宽、端子降额实测，不能仅凭加粗+保险丝/TVS+DRC 0 宣称满载。
- **PWM/控制语义不一致（ChatGPT 复核重点）**：蓝板固件把悬挂 PWM 初始化为 **50% 中位、零命令也是 50%**（用于双向 H 桥/舵机语义），而绿板是 **四路单向低边开关**；若直接把蓝板 OUT1..4 接到绿板 OUT1..4/功率级，所谓“零命令/停止”会变成约 50% 占空比输出。即使解决输出对驱，也不能直接对接；必须重做板间接口/绿板控制语义（停止时 CCR=0 且硬件禁能），双向悬挂需 H 桥/专用驱动，不能靠单向低边级实现。
- **驱动器靠近 MOS 的重排试验（未采纳，已回退）**：按 ChatGPT 建议尝试把 `U_GD1/C_GD1` 从约(650,-1250)/(650,-1000)mil 移到 Q1/Q2 之间约(-950,-1250)/(-950,-1140)mil，把 `U_GD2/C_GD2` 移到 Q3/Q4 之间约(-150,-1250)/(-150,-1140)mil，然后整板 REMOVE 重布；自动布线后直接 DRC **41 项**（5V/GND 与 C_GD 焊盘间距、GATE_DRV 与 D_F VLOAD 焊盘、OUT_PWM 与 R_G 焊盘等 SMD Pad to Track 冲突），未达 DRC 0 门槛。该试验已通过 `git restore` **完整回退**，提交的绿板布局仍为驱动器位于右侧留白区、70器件/37网络/817段/105过孔/DRC0；后续需手工布局并锁定功率区/逐条核间距后再重排，不能直接照此坐标改板。
- 未提供绿板独立固件；蓝板 J_ACT 与绿板 J_OUT 都是输出，直接对接会输出对驱；蓝/绿 J_UART1 的 5V/3V3 脚位也不同，不能直插同向排线。主动悬挂板间控制链未闭合；未做实物/热/EMC/时序验证。
- 旧 Rev A 保存在 Git 历史中。


## 2026-12-29 原生网表与布局复核（当前最终状态）

- `J_DC` 与 `J_TERM` 均直接接到5V逻辑电源网，属于替代供电入口；未设计电源OR-ing，不能同时连接两个独立5V电源。`J_AUX` 是同一5V轨的输出。
- `J_UART1` pin1=3V3、pin3=UART1_TX、pin4=UART1_RX；蓝板对应pin1=5V、pin3=TX、pin4=RX，直通线会把5V接到3V3且TX对TX。需采用不接pin1、TX/RX交叉的专用线，或统一两板连接器脚位。
- `J_OUT1..4` 每个都是5V/GND/PWM输出；蓝板 `J_ACT1..4` 也为输出，不能直接对接。绿板功率级是四路单向低边PWM，不是H桥。
- 由当前PCB源文件的GATE_DRV网追踪段长计算，驱动器输出到栅极串联电阻前的总布线长度约为：GATE_DRV1 45.8mm、GATE_DRV2 39.1mm、GATE_DRV3 34.0mm、GATE_DRV4 26.0mm，均为8mil信号线。驱动器与MOSFET中心距约25–46mm。应把驱动器及其旁路电容靠近对应MOSFET，缩短栅极/回流环路，并以示波器检查VGS/VDS振铃。
- `F_VLOAD` 是VLOAD总输入保险丝，不是逐路保护。BOM供应商标为Xucheng Elec，商品页对C55863132未完整列出额定/分断/I²t；同MPN在Hongda目录有5A/32V/50A条目，但不能在未核对实际来源前直接移植该数据。
- `C_VLOAD` 为100µF/63V、ESR30mΩ、纹波3.1A@100kHz；`D_TVS=SMBJ24A`的目录钳位值38.9V@15.4A。该电容耐压有余量，但TVS动态钳位、线束寄生过冲、SS54 40V续流二极管反向应力和MOSFET实际额定仍需验证。
- 绿板当前无独立固件、硬件使能/UVLO/急停联锁及逐路过流/短路/过温保护；`R_PD1..4`仅提供PWM输入默认低电平。

### EDA库器件绑定复核（2026-12-29）

原理图与BOM均将`C_Y1/C_Y2`定义为10pF，MPN为`CGA0603C0G100F500JT`，但PCB库器件名仍为`C0603C200J5GAC7867`（20pF系列名称）。BOM/原理图属性一致，属于PCB库Device元数据漂移；需在EDA中更新器件绑定并重新导出PNP，避免Device列继续显示20pF旧名称。
