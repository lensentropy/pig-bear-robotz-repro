# 绿板 GREEN-CTRL Rev B（板载四路低边功率输出级）

## 定位
Rev B 在 Rev A 四路 PWM 控制板基础上，按用户确认的“外接功能板载化”新增 **四路板载低边 MOSFET 功率输出级**，同时重排布局布线、补机械安装孔。它仍是独立重实现，不是原绿色渲染图的 1:1 复刻。

## 电路与 Rev B 新增
### 原有控制部分（保留）
- `U1` STM32F103C8T6（48P），8MHz HSE + 2×20pF，NRST RC+按键，BOOT0 10k 下拉，SWD 4P；3.3V LDO `U2` AMS1117-3.3（输入为 5V BEC/稳压源）；`J_DC` DC-005 / `J_TERM` 2P 为 5V 逻辑供电输入。
- 四路逻辑 PWM：TIM3 默认映射 `PA6/PA7/PB0/PB1` → `OUT1_PWM..OUT4_PWM`；原 `J_OUT1..4` 3P（5V/GND/PWM）保留为逻辑测试/扩展口。
- `J_RC` 3P（5V/GND/PA8 输入捕获预留）；`J_I2C1` 4P + 4.7k 上拉（PB6/PB7）；`J_UART1` 4P（PA9/PA10）；`SW_KEY1/2` PB12/PB13＋10k 上拉；`LED_STAT` PC13；`J_AUX` 2P 5V 输出。

### Rev B 新增板载功率级（22 个器件）
- 4× `Q1..Q4` **IRLZ44NPBF**（TO-220，N 沟道逻辑电平 MOSFET，低边开关）；S→GND，D→`OUT_DRAIN1..4`。
- 4× 栅极串联电阻 `R_G1..4` 100Ω：`OUTn_PWM`→`GATEn`；4× 栅极下拉 `R_GS1..4` 10k：`GATEn`→GND。
- 4× 续流二极管 `D_F1..4` SS54：A→`OUT_DRAINn`，K→`VLOAD`（感性负载续流）。
- 4× 2P 功率输出端子 `J_POUT1..4`（KF301-2P）：Pin1=`VLOAD`，Pin2=`OUT_DRAINn`；负载接在 VLOAD 与对应 OUT_DRAIN 之间。
- `J_VLOAD` 2P 独立负载电源输入（Pin1=`VLOAD`，Pin2=GND）；`C_VLOAD` 100µF/25V 母线电容。
- 拓扑是**四路单向低边 PWM 开关**，不是 H 桥；不能直接双向驱动直流电机，适用于电磁阀、加热器、LED、单向泵/风扇等。

## 工程数据
- 原生工程：`hardware/green-ctrl/GREEN_CTRL/GREEN_CTRL.eprj3`（嘉立创 EDA Pro 4.1.128）。
- 原理图 `Schematic1` 两页：`P1` 控制/接口（原 38 器件），`P2` 功率级（新增 22 器件）；共 **60 器件、32 网络**。
- PCB：`PCB1.epcb2`，3150×4000 mil（80.0×101.6 mm），圆角 120 mil，2 层；4 个 φ3.2 mm NPTH 安装孔；布局：上部为原控制/接口，底部功率级，栅极电阻紧邻 MOSFET，输出端子靠板边。
- 导出：`exports/GREEN_CTRL_BOM.csv`、`GREEN_CTRL_PNP.csv`、`GREEN_CTRL_GERBER.zip`、`eda_delivery_checklist.md`；截图 `docs/screenshots/green_pcb.png`。

## 布局/布线优化与限制
- 用户许可的 ULTRA_FAST 布线初稿；规则 width 8/24 mil、clearance 8 mil、holeToHole 12 mil、via 24/12 mil；`PWR` 类（GND/5V/3V3/VLOAD）24 mil/neck 8，`SIG` 类 8 mil/neck 6；双面 GND 铺铜；最终 667 段走线、80 过孔、最小线宽 6 mil、DRC 0。
- 最终 DRC/ERC/清单以 `docs/verification.md` 与 `exports/eda_delivery_checklist.md` 为准。
- **重要限制**：MCU 为 3.3V 逻辑，IRLZ44N 虽为逻辑电平 MOSFET，但数据手册的 Rds(on) 指标通常在 Vgs=4.5–5V 给出；3.3V 栅压下仅适合中小电流/低频 PWM 验证，不能声称满载电流能力。大电流应用需加 5V/10V 栅极驱动器或换用 2.5V 额定 MOSFET 并重新核算热设计。VLOAD 建议 ≤24V（受 C_VLOAD 25V 限制）；SS54 续流二极管 5A/40V；每个通道实际电流需按 MOSFET 温升、铜宽、端子额定降额。
- 未提供绿板独立固件（控制逻辑仍在蓝板固件或由用户自定义）；无过流/短路/反接保护；未做实物/热/EMC/时序验证。
- 旧 Rev A 保存在 Git 历史中。
