# 绿板 GREEN-CTRL 四路 PWM 控制器（独立重实现）

## 定位与证据

参考图 `docs/reference/03_green_render.jpg` 显示一块绿色小型控制板：中央 QFP 主控、4 个三针/大电流类输出、2 个绿色端子、DC 座/USB/按键等。原图无可用丝印/网表；本工程将其独立重建为 **5V 供电、四路逻辑级 PWM 输出控制器**，不复刻未知功率级。

## 电路

- 主控：`U1` STM32F103C8T6（LQFP48，64 KiB Flash / 20 KiB SRAM），8 MHz 无源晶振 `Y1` + 2×20 pF，NRST RC+复位按键，BOOT0 10 kΩ 下拉，SWD 4P。
- 电源：`J_DC` DC-005 或 `J_TERM` 2P 端子输入 **5V BEC/稳压电源**；`U2` AMS1117-3.3 产生 3V3；10 µF + 100 nF 去耦；`LED_PWR` 5V 指示。输入无防反接/过压保护。
- 输出：`J_OUT1..4` 3-pin（Pin1=5V，Pin2=GND，Pin3=PWM）。PWM 来自 TIM3 默认引脚：PA6/PA7/PB0/PB1（OUT1..4）；仅输出 3.3V 逻辑 PWM，不驱动大电流负载。
- 输入/外设：`J_RC` 3-pin（5V/GND/PA8，TIM1_CH1 输入捕获预留）；`J_I2C1` 4P（3V3/GND/PB6/PB7）+ 4.7 kΩ 上拉；`J_UART1` 4P（3V3/GND/PA9/PA10）；`J_AUX` 2P 5V 辅助输出；`SW_KEY1/2` 接 PB12/PB13，10 kΩ 上拉、按下接地；`LED_STAT` 接 PC13（低有效）。

## 工程数据

| 项目 | 值 |
|---|---|
| 原生工程 | `hardware/green-ctrl/GREEN_CTRL/`（嘉立创 EDA Pro 4.1.128 eprj3） |
| 原理图 / PCB | `Schematic1` / `P1`；`PCB1` |
| 板框 | 3150×2360 mil（80.0×59.9 mm），圆角 100 mil，2 层 |
| 器件 / 网络 | 38 / 23 |
| 布线 | ULTRA_FAST 极速引擎初稿（用户许可）；规则 width=8、clearance=8、holeToHole=12 mil；电源类 24 mil；双面 GND 铺铜 |
| 导出 | `hardware/green-ctrl/exports/GREEN_CTRL_BOM.csv`、`GREEN_CTRL_PNP.csv`、`GREEN_CTRL_GERBER.zip`、`eda_delivery_checklist.md` |

## 已跑检查

- EDA 网表：38 器件、23 网络，无单端网络；4 路 PWM 各自独立到 `J_OUT1..4`。
- EDA DRC（`pcb_Drc.check(true,false,true)`）：**0 违规**。
- 自动布线后审计发现 15 段 5 mil 细颈线（不足仓库 6 mil 最小线宽）。已手工将这些线段加宽到 8 mil，重建全部 GND 铺铜，随后 DRC 复查为 0。最终最小线宽 **8 mil**，共 520 段；过孔 68 个（0.61/0.30 mm）。
- 丝印已加入 `GREEN 4CH PWM`、主控型号/版本与输入/输出说明。
- `eda_delivery_checklist`：**verdict=pass**，0 failedSteps，0 skippedSteps；网表 ERC 0 fail（9 pass / 4 warn / 2 skip），PCB 审计只余“3V3 有 27 段 8 mil 低于 16 mil 建议”的角色警告，DRC=0；Gerber 导出成功（100,949 字节）。
- 完成截图：`docs/screenshots/green_pcb.png`。

## 限制与未验证

- 参考图为 3D 渲染，无法确认原板主控型号、功率驱动/隔离、输入范围及每个连接器的真实定义；本工程是新的功能设计，**不是 1:1 原板复刻**。
- 输出为 3.3V 逻辑 PWM；若需要驱动电调/电缸/大电流负载，必须外接匹配的电平转换、隔离或功率驱动级。
- 无输入保护、无电流采样/过流硬件保护；固件未为本板单独提供（仓库固件针对蓝板；绿板可作为 PWM 执行器扩展，需另写/移植固件）。
- 未进行实板供电、PWM 频率/占空比、时序与热测试。
