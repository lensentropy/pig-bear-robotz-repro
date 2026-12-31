# 交给本机 DeepSeekharness / Codex 的 Rev C 续作任务

你正在用户本机的 `pig-bear-robotz-repro` 项目环境中工作。请先完整阅读：

1. `docs/engineering-audit-2026-12-29.md`
2. `docs/rev-c-design-calculations.md`
3. `docs/design-review-rev-c.md`
4. `docs/hardware-blue-main.md`
5. `docs/hardware-green-ctrl.md`
6. `docs/hardware-purple-bear-pi.md`
7. `engineering-audit/rev_c_audit_full.json`

用户希望你接续此前约30轮工程工作，不要从零重建，也不要只输出计划。

## 0. 先恢复真实Git/EDA状态

- 输出当前工作目录、`git status --short --branch`、`git rev-parse HEAD`、`git remote -v`、`git log -5 --oneline --decorate`。
- 本次上传ZIP不含`.git`。如果你当前工作目录也没有`.git`，不要伪造HEAD、remote或push；应切换到用户原有Git工作树。
- 不要reset、clean、force-push或覆盖用户未提交修改。
- 先备份原生工程与输出文件，保留可回滚点。
- 使用JLCEDA Pro 4.1.128（或用户本机实际兼容版本）打开工程。确认工具版本和工程能正常打开后再修改。

## 1. 先修复EDA库器件绑定漂移

原理图与BOM属性一致，但PCB库Device名称存在漂移。需要在EDA中重新绑定到正确的实际器件/封装，确认封装与焊盘编号后重新同步PCB并重导PNP：

### 蓝板
- C1：PCB Device `RST100UF25V004`，原理图/BOM MPN `RYHV35V100UF6*7`（35V物料）。
- C8/C9：PCB Device `C0603C200J5GAC7867`（20pF系列），原理图/BOM MPN `CGA0603C0G100F500JT`（10pF）。
- R_MQ2_1：PCB Device `0603WAF3002T5E`，原理图/BOM MPN `0603WAF3003T5E`（300kΩ）。
- R_MQ2_2：PCB Device `0603WAF2002T5E`，原理图/BOM MPN `0603WAF2003T5E`（200kΩ）。
- R_SHT_R：PCB Device `0603WAF1002T5E`，原理图/BOM MPN `0603WAF0000T5E`（0Ω）。
- R_TERM：PCB Device `0603WAF120JT5E`，原理图/BOM MPN `0603WAF1200T5E`（120Ω）。

### 绿板
- C_Y1/C_Y2：PCB Device `C0603C200J5GAC7867`（20pF系列），原理图/BOM MPN `CGA0603C0G100F500JT`（10pF）。

不要仅修改CSV的Device列来掩盖源工程漂移；必须更新原生EDA绑定并重新导出BOM/PNP。

## 2. 蓝板优先事项

1. **L1电流能力**：当前L1为33µH `XRNR8040-33uH/M`，目录额定约1.8A、饱和约2.05A、DCR约97mΩ。LM2596S-5.0的3A芯片额定不代表整板3A输出。先从项目/用户规格建立5V负载预算（ESP32、MQ-2加热器、LCD、MCU/传感器、J_ACT外设）。若目标接近3A，评估33µH、更高Irms/Isat的电感，例如XR1050-330M候选（约4A/6A，11.5×10.1mm），但它不是当前8×8mm封装的drop-in替换，必须重新布局、布线和DRC。
2. **BOOT1默认态**：核对STM32F103VET6 BOOT1/PB2，添加或确认明确的下拉，确保BOOT0拉高时启动模式确定。
3. **ESP32 USB反灌**：ESP32-DevKitM-1的5V脚直接接主板5V。若允许模块自身USB和主板5V同时接入，设计真正的power mux/理想二极管/power-path；若不允许，使用硬件互斥并在板上清晰标识。去耦电容不能解决反灌。
4. **输入源**：J1 XT60与J2 DC座都接VIN_RAW。若允许两路供电同时连接，设计源OR-ing；否则明确标识只能二选一。
5. **3V3走线/过孔**：按真实电流、压降、铜厚和板厂能力处理147计数细线与via-standard 6项，不要为消warning盲目加宽。
6. **MQ-2 RC**：C_MQ1与C_MQ2各100nF并联，总200nF；Rth约120kΩ，τ约24ms、5τ约120ms。核实固件ADC采样时序与实际建立时间。

## 3. 绿板优先事项

1. **栅极驱动布局**：当前GATE_DRV1..4总布线约45.8/39.1/34.0/26.0mm，均为8mil；驱动器与MOSFET中心距约25–46mm。把TC4427和旁路电容靠近MOSFET，缩短栅极/回流环路；检查栅极电阻、栅源下拉、VGS/VDS振铃和开关损耗。
2. **MOSFET来源**：当前BOM为Tokmas IRLZ44NPBF，不能直接套用Infineon同名器件参数。取得可追溯数据手册/批次；如不能，改用有可靠数据手册的物料，并按实际VGS=5V核算RDS(on)、Qg、SOA和热。
3. **VLOAD保护**：F_VLOAD为总输入保险丝，不是逐路保护。核实Xucheng C55863132的真实料件数据；若改用Hongda同MPN，更新BOM供应商号和原理图/PCB绑定，核实5A/32V、分断/I²t。
4. **TVS/续流二极管**：SMBJ24A目录钳位38.9V，SS54 VRRM 40V，名义仅1.1V差值。结合实际浪涌电流和布局寄生重新核算，必要时换更高VRRM续流器件或降低钳位。
5. **电源入口**：J_DC与J_TERM均接5V，属于替代入口；不能同时连接独立5V电源。
6. 定义每路负载电压、持续/峰值/堵转电流、PWM频率、失效安全、急停要求，再设计逐路过流/短路/过温保护、硬件使能/UVLO和固件协议。不要把低边单向输出描述为H桥。

## 4. 紫板优先事项

1. **替换SW_MAIN**：KCD11-2P-W目录只标3A/250VAC，没有DC额定，且当前标注停产/无库存。必须选择有明确DC电压/电流、浪涌/电感负载和寿命曲线的可采购器件；不得把AC额定换算成DC额定。
2. **保护协调**：当前网表顺序为VIN_RAW→F1→SW_MAIN→SS54→VIN12。根据真实输入范围/负载重新协调F1、开关、SS54、SMBJ15A、线束和连接器。
3. **CIN余量**：每路100µF/35V输入电容额定纹波1.516A；3A/路假设下12V输入纹波约1.479A（2.4%余量），10V约1.500A（1.1%余量）。按确认的输入范围和负载选更高纹波等级/并联电容。
4. **Buck布局**：当前C2–U2约28.8mm、C4–U2约30mm中心距。重布两路LM2596输入电容、VIN/GND、续流二极管、SW节点、电感和输出电容的高di/dt回路。
5. AGA1040330MTB按DCR90mΩ核算；12V→5V、3A、33µH、150kHz时单只室温铜损约0.813W。实板测温并考虑DCR温升/磁芯损耗。
6. J_IN与J_DC并联到VIN_RAW，必须二选一或加输入OR-ing。

## 5. 系统接口

- 蓝板J_UART1 pin1=5V、pin3=TX、pin4=RX；绿板J_UART1 pin1=3V3、pin3=TX、pin4=RX。不能直通连接。若采用专用交叉线，应明确不连接pin1并交叉TX/RX；或统一两板硬件脚位。
- 蓝板J_ACT1..4与绿板J_OUT1..4都是输出，不能直接连接。
- 蓝板50%中位/双向语义与绿板单向低边0%关闭语义不兼容。统一命令范围、停止/急停、超时、上电默认态和故障锁存。

## 6. 重新验证与生产输出

- 运行 `python -m pytest tests -q`。
- 运行 `python firmware/tests/run_tests.py`。
- 使用本机Zig工具链运行 `python firmware/build.py`，保存完整日志、ELF/BIN/map/size。
- 在JLCEDA Pro重跑所有板的DRC/ERC，逐项关闭或解释warning/skip；做原理图/PCB GUI目视检查。
- 从最终源PCB重新导出Gerber、Excellon PTH/NPTH、BOM、PNP、装配图、板层/铜厚/表面处理说明。
- 运行 `python tools/rev_c_audit.py`，确认PCB/原理图/BOM/PNP一致、无库Device漂移、Gerber ZIP CRC通过。
- 先提交分支 `codex/rev-c-fab-release`，审查diff和测试后再按用户仓库流程合并。禁止force-push。
- 实物打样后做上电、满载、纹波、热、反接、浪涌、保护动作、UART/PWM和EMC验证。

## 7. 需要用户确认的规格（若仓库没有明确值）

请先从现有文档/邮件/工程文件中查找；只有确实缺失时再向用户询问：

- 蓝板5V最大持续/峰值电流；J_ACT是否给舵机/外设供电；是否允许ESP32自身USB与主板5V同时接入。
- 三板输入电压min/nom/max；紫板两路5V各自持续/峰值电流及是否同时满载。
- 绿板VLOAD电压范围、四路各自持续/启动/堵转电流、PWM频率、单向/双向、急停/故障恢复要求。
- 环境温度、铜厚、层数、板厚、板厂最小线宽/间距/过孔能力。
- 蓝绿板是否计划通过UART直连；若是，指定谁为TX/RX主从和是否需要隔离。

## 最终状态要求

不要只写“DRC通过”。最终报告必须列出真实HEAD/分支、实际修改文件、每板DRC/ERC完整结果、warning/skip处置、BOM/PNP/Gerber哈希、测试结果和未关闭风险。没有实物测试时，只能称“静态验证通过的打样候选版”，不能声称硬件安全验证或量产签核通过。
