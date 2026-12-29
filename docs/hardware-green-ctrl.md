# 绿板 GREEN-CTRL Rev C（板载四路低边功率输出级）

## 定位
Rev B 在 Rev A 四路 PWM 控制板基础上，按用户确认的“外接功能板载化”新增 **四路板载低边 MOSFET 功率输出级**，同时重排布局布线、补机械安装孔。**Rev C 修正了晶振负载电容与母线电容耐压/选型问题**，同时明确标出尚未解决的栅极驱动/功率布线/保护缺口，见 [`design-review-rev-c.md`](design-review-rev-c.md)。它仍是独立重实现，不是原绿色渲染图的 1:1 复刻。

## 电路与 Rev B 新增
### 原有控制部分（保留）
- `U1` STM32F103C8T6（48P），NDK NX3225GD 8MHz HSE（库 CL=8pF）+ **2×10pF±1% 50V C0G**（Rev C 由 20pF 修正，C41361114），NRST RC+按键，BOOT0 10k 下拉，SWD 4P；3.3V LDO `U2` AMS1117-3.3（输入为 5V BEC/稳压源）；`J_DC` DC-005 / `J_TERM` 2P 为 5V 逻辑供电输入（无防反接/过压保护）。
- 四路逻辑 PWM：TIM3 默认映射 `PA6/PA7/PB0/PB1` → `OUT1_PWM..OUT4_PWM`；原 `J_OUT1..4` 3P（5V/GND/PWM）保留为逻辑测试/扩展口。
- `J_RC` 3P（5V/GND/PA8 输入捕获预留）；`J_I2C1` 4P + 4.7k 上拉（PB6/PB7）；`J_UART1` 4P（PA9/PA10）；`SW_KEY1/2` PB12/PB13＋10k 上拉；`LED_STAT` PC13；`J_AUX` 2P 5V 输出。

### Rev B 新增板载功率级（22 个器件）
- 4× `Q1..Q4` **IRLZ44NPBF**（TO-220，N 沟道逻辑电平 MOSFET，低边开关）；S→GND，D→`OUT_DRAIN1..4`。
- 4× 栅极串联电阻 `R_G1..4` 100Ω：`OUTn_PWM`→`GATEn`；4× 栅极下拉 `R_GS1..4` 10k：`GATEn`→GND。
- 4× 续流二极管 `D_F1..4` SS54：A→`OUT_DRAINn`，K→`VLOAD`（感性负载续流；5A/40V 标称，脉冲/热需校核）。
- 4× 2P 功率输出端子 `J_POUT1..4`（KF301-2P）：Pin1=`VLOAD`，Pin2=`OUT_DRAINn`；负载接在 VLOAD 与对应 OUT_DRAIN 之间。
- `J_VLOAD` 2P 独立负载电源输入（Pin1=`VLOAD`，Pin2=GND）；`C_VLOAD` 为 **100µF/35V 聚合物** `RYHV35V100UF6*7`/C48970600（Rev C 由 100µF/25V 通用件替换，同封装；库未给 ESR/100kHz 纹波参数）。
- 拓扑是**四路单向低边 PWM 开关**，不是 H 桥；不能直接双向驱动直流电机，适用于电磁阀、加热器、LED、单向泵/风扇等。

## 工程数据
- 原生工程：`hardware/green-ctrl/GREEN_CTRL/GREEN_CTRL.eprj3`（嘉立创 EDA Pro 4.1.128）。
- 原理图 `Schematic1` 两页：`P1` 控制/接口（原 38 器件），`P2` 功率级（新增 22 器件）；共 **60 器件、32 网络**。
- PCB：`PCB1.epcb2`，3150×4000 mil（80.0×101.6 mm），圆角 120 mil，2 层；4 个 φ3.2 mm NPTH 安装孔；布局：上部为原控制/接口，底部功率级，栅极电阻紧邻 MOSFET，输出端子靠板边。
- 导出：`exports/GREEN_CTRL_BOM.csv`、`GREEN_CTRL_PNP.csv`、`GREEN_CTRL_GERBER.zip`、`eda_delivery_checklist.md`；截图 `docs/screenshots/green_pcb.png`。

## 布局/布线优化与限制
- 用户许可的 ULTRA_FAST 布线初稿；规则 width 8/24 mil、clearance 8 mil、holeToHole 12 mil、via 24/12 mil；`PWR` 类（GND/5V/3V3/VLOAD）24 mil/neck 8，`SIG` 类 8 mil/neck 6；双面 GND 铺铜；最终 667 段走线、80 过孔、最小线宽 6 mil、DRC 0。
- 最终 DRC/ERC/清单以 `docs/verification.md` 与 `exports/eda_delivery_checklist.md` 为准。
- **Rev C 明确 OPEN——栅极驱动未解决**：库器件 `Q1..Q4` 为 Tokmas IRLZ44NPBF（C5292074，库参数 18mΩ@Vgs=10V,Id=25A，Vgs(th)=2.5V@250µA）；现有电路仍为 `MCU 3.3V PWM→100Ω→GATE`，没有 5V/10V 栅极驱动器。2.5V 只是阈值，不是导通电阻保证；3.3V 栅压下开关速度/导通损耗/温升均未达设计验证。正确改版需加 5V/10V 栅极驱动（例如两颗 TC4427 由 5V BEC 供电）或换用 2.5V 保证导通的低阈值 MOSFET，并重做热/开关损耗计算；**本版未改板，不能按满载电流使用**。
- **Rev C 明确 OPEN——功率走线/保护**：`VLOAD/OUT_DRAIN/J_POUT` 仍是自动布线约 24 mil 路径为主，未按数安培重做加宽/铺铜/热过孔；无逐路保险丝/过流/短路/反接/过温保护，VLOAD 无输入 TVS/保险丝。VLOAD 标称建议 ≤24V（C_VLOAD 35V/SS54 40V/MOSFET 60V 有余量，但端子/铜箔/热未验证）；每个通道允许电流必须按 MOS 温升、铜宽、端子降额实测。
- 未提供绿板独立固件；蓝板 J_ACT 与绿板 J_OUT 都是输出，直接对接会输出对驱；蓝/绿 J_UART1 的 5V/3V3 脚位也不同，不能直插同向排线。主动悬挂板间控制链未闭合；未做实物/热/EMC/时序验证。
- 旧 Rev A 保存在 Git 历史中。
