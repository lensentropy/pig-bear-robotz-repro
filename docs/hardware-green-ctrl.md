# 绿板 GREEN-CTRL Rev C（板载四路低边功率输出级）

## 定位
Rev B 在 Rev A 四路 PWM 控制板基础上，按用户确认的“外接功能板载化”新增 **四路板载低边 MOSFET 功率输出级**，同时重排布局布线、补机械安装孔。**Rev C 修正了晶振负载电容与母线电容耐压/选型问题，新增两颗 TC4427COA 双路栅极驱动器（含 2×100nF 去耦）把 3.3V 逻辑 PWM 转换为 5V 栅极驱动，并把 VLOAD/OUT_DRAIN 功率干线加粗到 60 mil（局部 30 mil 细颈）**；保护、热设计、GND/5V 载流、绿板固件仍有 OPEN 项，见 [`design-review-rev-c.md`](design-review-rev-c.md)。它仍是独立重实现，不是原绿色渲染图的 1:1 复刻。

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
- `J_VLOAD` 2P 独立负载电源输入（Pin1=`VLOAD`，Pin2=GND）；`C_VLOAD` 为 **100µF/35V 聚合物** `RYHV35V100UF6*7`/C48970600（Rev C 由 100µF/25V 通用件替换，同封装；库未给 ESR/100kHz 纹波参数）。
- 拓扑是**四路单向低边 PWM 开关**，不是 H 桥；不能直接双向驱动直流电机，适用于电磁阀、加热器、LED、单向泵/风扇等。

### Rev C 新增栅极驱动级（4 个器件）
- `U_GD1/U_GD2` 为 **TC4427COA**（Microchip，SOIC-8，双路 1.5A 拉/灌，VDD 4.5V–18V，输入高阈值 2.4V/低 0.8V），由板载 **5V BEC** 供电（VDD 接 5V、GND 接 GND），不是由 VLOAD 直接供电。
- `U_GD1`：pin2 `INA`←`OUT1_PWM`，pin4 `INB`←`OUT2_PWM`；pin7 `OUTA`→`GATE_DRV1`，pin5 `OUTB`→`GATE_DRV2`。
- `U_GD2`：pin2 `INA`←`OUT3_PWM`，pin4 `INB`←`OUT4_PWM`；pin7 `OUTA`→`GATE_DRV3`，pin5 `OUTB`→`GATE_DRV4`。
- `C_GD1/C_GD2` 为每颗驱动器 VDD–GND 的 **100nF 0603 陶瓷去耦**（C30926）；`NC` pin1/pin8 在原理图显式 No-Connect。
- 作用：MCU 的 3.3V PWM 只驱动 TC4427 逻辑输入（高速小电容），栅极由约 5V 的驱动器输出经 100Ω 充放电；相较原 3.3V 直接经 100Ω 驱动 IRLZ44N，栅压提升到 IRLZ44N 常见的 5V 驱动条件并具有 1.5A 峰值。
- 仍须确认：5V BEC 必须始终 ≥TC4427 最低 4.5V（BEC 跌落时驱动器会欠压）；IRLZ44N 在本库为 Tokmas 型号（18mΩ@10V,25A，阈值 2.5V@250µA），**5V 下的 Rds(on)、开关损耗和温升仍需按数据手册/实板波形与热测试确认**。

## 工程数据
- 原生工程：`hardware/green-ctrl/GREEN_CTRL/GREEN_CTRL.eprj3`（嘉立创 EDA Pro 4.1.128）。
- 原理图 `Schematic1` 两页：`P1` 控制/接口（原 38 器件），`P2` 功率级/驱动（Rev B 22 器件 + Rev C 4 个驱动/去耦器件）；共 **64 器件、36 网络**（新增网络 `GATE_DRV1..4`）。
- PCB：`PCB1.epcb2`，3150×4000 mil（80.0×101.6 mm），圆角 120 mil，2 层；4 个 φ3.2 mm NPTH 安装孔；布局：上部为原控制/接口，底部功率级，栅极电阻紧邻 MOSFET，输出端子靠板边。
- 导出：`exports/GREEN_CTRL_BOM.csv`、`GREEN_CTRL_PNP.csv`、`GREEN_CTRL_GERBER.zip`、`eda_delivery_checklist.md`；截图 `docs/screenshots/green_pcb.png`。

## 布局/布线优化与限制
- 用户许可的 ULTRA_FAST 全板布线（Rev C 加入驱动并加粗功率干线后重布）；规则 clearance 8 mil、holeToHole 12 mil、via 24/12 mil；`PWR_HI` 类（VLOAD、OUT_DRAIN1..4）**60 mil/neck 16**；`PWR_LO` 类（GND/5V/3V3）24 mil/neck 8；`SIG` 类 8 mil/neck 6；双面 GND 铺铜；最终 **781 段走线、101 过孔、2 个 GND 铺铜、DRC 0**。线宽分布：**60mil×62、30mil×10、24mil×337、12mil×22、8mil×345、6mil×5**。VLOAD 共 26 段 60mil + 2 段 30mil，OUT_DRAIN1/2/3/4 分别以 60mil 干线（9/9/8/10 段，局部 1–3 段 30mil 细颈）连接 Q 漏极、续流二极管和 J_POUT；这相比 Rev B 的 24mil 是实质加宽，但仍未做热过孔/铺铜载流计算与满载温升实测。`U_GD1/2` 与 `C_GD1/2` 放在原板右侧留白区（x≈650/1000 mil, y≈-1250/-1000 mil）。
- 最终 DRC/ERC/清单以 `docs/verification.md` 与 `exports/eda_delivery_checklist.md` 为准。
- **Rev C 已修正——栅极驱动**：已加入 `U_GD1/U_GD2` TC4427COA + `C_GD1/C_GD2` 100nF，原 `R_G1..4` 输入改由 `GATE_DRV1..4` 驱动；原理图/PCB/BOM/坐标/Gerber 已更新，ERC/DRC/交付清单通过。仍需实板确认 5V BEC 跌落、驱动上升/下降沿、栅极振铃和 Q1..Q4 的 5V 导通电阻/温升；驱动器的存在不等于满载热设计已完成。
- **Rev C 部分改善但仍 OPEN——功率走线/保护**：VLOAD/OUT_DRAIN 主干已改用 60mil/30mil neck（见上），覆盖率/载流温升仍需按最终电流与 PCB 铜厚热仿真或实测确认；GND/5V/3V3 仍主要为 24mil（GND 另有少量 8/12mil 颈部），未做完整电源完整性/热过孔/铺铜载流设计。无逐路保险丝/过流/短路/反接/过温保护，VLOAD 无输入 TVS/保险丝。VLOAD 标称建议 ≤24V（C_VLOAD 35V/SS54 40V/MOSFET 60V 有余量，但端子/铜箔/热未验证）；每个通道允许电流必须按 MOS 温升、铜宽、端子降额实测，不能仅凭加粗后的 DRC 0 宣称满载。
- 未提供绿板独立固件；蓝板 J_ACT 与绿板 J_OUT 都是输出，直接对接会输出对驱；蓝/绿 J_UART1 的 5V/3V3 脚位也不同，不能直插同向排线。主动悬挂板间控制链未闭合；未做实物/热/EMC/时序验证。
- 旧 Rev A 保存在 Git 历史中。
