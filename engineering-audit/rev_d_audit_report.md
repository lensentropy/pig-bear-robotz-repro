# Rev D 三板静态发布审计（2026-12-29）

> 对象：本仓库最终 `Rev D` 原生工程与其重导出文件。静态脚本独立解析活动PCB/原理图器件绑定、内嵌DEVICE元数据、最终ERC/DRC交付报告、导出BOM/坐标和Gerber ZIP；不替代数据手册/热/浪涌/EMC/实板测试。

## 1. 构建与文件一致性

| 板卡 | 活动PCB/原理图/BOM/PNP器件 | 位号集合 | PNP坐标/角度/面别 | 有效绑定/属性冲突 | 活动器件名漂移 | Rev D标识 | Gerber ZIP | 原生checklist |
|---|---:|---|---|---:|---:|---|---|---|
| blue | 88/88/88/88 | 一致 | 一致（最大ΔXY 7.11e-15mm） | 0 | 0 | PASS | 15项/CRC PASS/板框PASS | PASS，DRC=0 |
| green | 70/70/70/70 | 一致 | 一致（最大ΔXY 7.11e-15mm） | 0 | 0 | PASS | 15项/CRC PASS/板框PASS | PASS，DRC=0 |
| purple | 30/30/30/30 | 一致 | 一致（最大ΔXY 7.11e-15mm） | 0 | 0 | PASS | 15项/CRC PASS/板框PASS | PASS，DRC=0 |

三板的位号集合均为88/70/30，BOM数量求和为88/70/30；PNP所有位号的位置、角度、正反面与最终PCB一致。比对的是活动`DeviceName.uuid`/`Device`绑定及其内嵌DEVICE元数据；重绑后文件内保留的旧库历史副本不参与活动绑定。

## 2. 本轮实质变更（逐项断言）

- **REV-D-LIB-REBIND**：蓝板7个、绿板2个漂移器件已通过 Schematic Source.replace 重新绑定到原生库器件，并由PCB importChanges同步；9个器件的有效 Device UUID、器件名、封装、MPN/供应商/Value 与BOM/PNP三方一致。
- **GREEN-SS54-TO-SS56**：绿板D_F1..D_F4由目录缺制造商/数据手册的SS54(40V)换为XUMAO SS56 C22448061；嵌入库属性为60V/5A、Vf 750mV@5A、浪涌200A。拓扑仍为K→VLOAD、A→OUT_DRAINn。
- **PURPLE-CIN-UPGRADE**：紫板C1/C2换为DMBJ 100uF/35V、ESR 80mΩ@100kHz、纹波1.87A@100kHz；与原1.516A相比，按纸面3A/12V估算1.479A的额定余量由约2.4%升至约26.4%。
- **REVISION-CONTROL**：三板PCB有效丝印与全部7个原理图图页标题栏Version均由旧的REV B/V1.0更新为Rev D；Gerber/BOM/PNP与交付清单从最终原生工程重导出。

| 板卡 | 位号 | 活动库器件名 | MPN / 供应商编号 | 断言 |
|---|---|---|---|---|
| blue | C1 | `RYHV35V100UF6*7` | `RYHV35V100UF6*7` / `C48970600` | PASS |
| blue | C8 | `CGA0603C0G100F500JT` | `CGA0603C0G100F500JT` / `C41361114` | PASS |
| blue | C9 | `CGA0603C0G100F500JT` | `CGA0603C0G100F500JT` / `C41361114` | PASS |
| blue | R_MQ2_1 | `0603WAF3003T5E` | `0603WAF3003T5E` / `C23024` | PASS |
| blue | R_MQ2_2 | `0603WAF2003T5E` | `0603WAF2003T5E` / `C25811` | PASS |
| blue | R_SHT_R | `0603WAF0000T5E` | `0603WAF0000T5E` / `C21189` | PASS |
| blue | R_TERM | `0603WAF1200T5E` | `0603WAF1200T5E` / `C22787` | PASS |
| green | C_Y1 | `CGA0603C0G100F500JT` | `CGA0603C0G100F500JT` / `C41361114` | PASS |
| green | C_Y2 | `CGA0603C0G100F500JT` | `CGA0603C0G100F500JT` / `C41361114` | PASS |
| green | D_F1 | `SS56_C22448061` | `SS56` / `C22448061` | PASS |
| green | D_F2 | `SS56_C22448061` | `SS56` / `C22448061` | PASS |
| green | D_F3 | `SS56_C22448061` | `SS56` / `C22448061` | PASS |
| green | D_F4 | `SS56_C22448061` | `SS56` / `C22448061` | PASS |
| purple | C1 | `JBLM2101M035C077RTM 100UF 35V` | `JBLM2101M035C077RTM 100UF 35V` / `C19270709` | PASS |
| purple | C2 | `JBLM2101M035C077RTM 100UF 35V` | `JBLM2101M035C077RTM 100UF 35V` / `C19270709` | PASS |

## 3. 原生 EDA 复跑快照

| 板卡 | 原生checklist | ERC pass/fail/warn/skip | PCB audit warning | 原生DRC违规 | 走线段/过孔 |
|---|---|---|---:|---:|---:|
| blue | PASS | 11/0/4/0 | 2 | 0 | 2815/369 |
| green | PASS | 9/0/4/2 | 1 | 0 | 817/105 |
| purple | PASS | 7/0/2/5 | 0 | 0 | 283/32 |

以上为JLCEDA Pro 4.1.128本机对最终源文件重跑并落盘的报告，不是历史快照。原生交付清单全部`verdict=pass`；其中的告警/跳过仍保留在原始报告，逐项处置见下节，绝不以`PASS`替代规格/热/安规签核。

## 4. ERC启发式告警复核（不盲目重复加件）

### blue
- **boot(BOOT1 floating) — 启发式误报（由最终原生PAD_NET反证）**：{"U3.37": "BOOT1", "R_BOOT1": {"2": "GND", "1": "BOOT1"}, "R_BOOT1.Value": "10kΩ"}
- **reset(NRST no RC/pull) — 启发式误报（由最终原生PAD_NET反证）**：{"U3.14": "NRST", "R_NRST": {"2": "NRST", "1": "3V3"}, "C_NRST": {"2": "GND", "1": "NRST"}, "SW_RST": {"1": "NRST", "2": "GND"}, "C_NRST.Value": "100nF"}
- **type-c-cc(CC1/CC2 no 5.1k pulldown) — 启发式误报（由最终原生PAD_NET反证）**：{"J_USB.A5": "USB_CC1", "J_USB.B5": "USB_CC2", "R_CC1": {"2": "GND", "1": "USB_CC1"}, "R_CC2": {"2": "GND", "1": "USB_CC2"}, "R_CC1.Value": "5.1kΩ", "R_CC2.Value": "5.1kΩ"}
- **unconnected-pin(72) — 提示项（非失败）**：未用MCU/连接器脚存在；原生ERC未报fail，但不代表实物测试。不得把未用/预留脚当作已用。

### green
- **crystal(no load capacitors) — 启发式误报（由最终原生PAD_NET反证）**：{"U1.5": "OSC_IN", "U1.6": "OSC_OUT", "Y1": {"1": "OSC_IN", "2": "OSC_OUT"}, "C_Y1": {"2": "GND", "1": "OSC_IN"}, "C_Y2": {"2": "GND", "1": "OSC_OUT"}, "C_Y1.Value": "10pF", "C_Y2.Value": "10pF"}
- **reset(NRST no RC/pull) — 启发式误报（由最终原生PAD_NET反证）**：{"U1.7": "NRST", "R_RST": {"2": "NRST", "1": "3V3"}, "C_RST": {"2": "GND", "1": "NRST"}, "SW_RST": {"1": "NRST", "2": "GND"}}
- **boot(BOOT0 no pull) — 启发式误报（由最终原生PAD_NET反证）**：{"U1.44": "BOOT0", "R_BOOT": {"2": "GND", "1": "BOOT0"}}
- **unconnected-pin(25) / skipped USB,type-c-cc — 提示项（非失败）**：含两片TC4427的NC脚及未用MCU/接口脚；两测试项对无USB/Type-C设计通常跳过，不等于失败。

### purple
- **power-rail(no canonical net name recognized) — 启发式误报（由最终原生PAD_NET反证）**：{"U1.1": "VIN12", "U1.4": "5V_A", "U2.1": "VIN12", "U2.4": "5V_B", "C1": {"2": "GND", "1": "VIN12"}, "C5": {"1": "5V_A", "2": "GND"}}
- **unconnected-pin(10) / skipped USB,crystal,reset,boot,type-c-cc — 提示项（非失败）**：J_IN的两个大电流脚未用、J_DC脚2/3同为GND；输出分配板无USB/晶振/BOOT网络，跳过不构成失败。

## 5. 重导出文件哈希（SHA-256）

| 板卡 | 文件 | 字节 | SHA-256 |
|---|---|---:|---|
| blue | [`PIGBEAR_MAIN_BOM.csv`](../hardware/blue-main/exports/PIGBEAR_MAIN_BOM.csv) | 7682 | `b2d4a0bde10692bfd6c202cc5ce825d2e15164657b937e2d733d65cea52444e9` |
| blue | [`PIGBEAR_MAIN_PNP.csv`](../hardware/blue-main/exports/PIGBEAR_MAIN_PNP.csv) | 36414 | `597ee765593b9802f0e57fed4d7b77963bcbce89f161a1793f844189fba0907a` |
| blue | [`PIGBEAR_MAIN_GERBER.zip`](../hardware/blue-main/exports/PIGBEAR_MAIN_GERBER.zip) | 288781 | `7ee72121bf7d81f3a719e4a137b89b021ae9a5c122ab3ec750343ccadec394e7` |
| blue | [`eda_delivery_checklist.md`](../hardware/blue-main/exports/eda_delivery_checklist.md) | 2060 | `549f76c19e27e8d65363debbd98af647cbb4be2ba1094ebf282c4eb7e919c5b0` |
| green | [`GREEN_CTRL_BOM.csv`](../hardware/green-ctrl/exports/GREEN_CTRL_BOM.csv) | 4496 | `dfc3405deaa0cc513962d359c8c10cc3fb1bd0dbcadb5633884dbbba3449deac` |
| green | [`GREEN_CTRL_PNP.csv`](../hardware/green-ctrl/exports/GREEN_CTRL_PNP.csv) | 29332 | `0ed33e7c862045eb63c4e83c4ae6bac1021823af85f75bae0ad61fcf91f899ca` |
| green | [`GREEN_CTRL_GERBER.zip`](../hardware/green-ctrl/exports/GREEN_CTRL_GERBER.zip) | 134841 | `71a3bf3407b3d9fa291058e9cf5fffe1308b9afaa573be7698a299c1b5b3ad34` |
| green | [`eda_delivery_checklist.md`](../hardware/green-ctrl/exports/eda_delivery_checklist.md) | 1656 | `2551eb1aec874f341b7771d86f7a9fc65fafa4a3b056b740719a730a49cb5fb3` |
| purple | [`BEAR_PI_BOM.csv`](../hardware/purple-bear-pi/exports/BEAR_PI_BOM.csv) | 2810 | `d98f9b13abaac629fe91d600d0e722bff3483aced33d7493953db7ed0e83651c` |
| purple | [`BEAR_PI_PNP.csv`](../hardware/purple-bear-pi/exports/BEAR_PI_PNP.csv) | 12662 | `9ee4c0976195722339a160f246673353b2a9139ef650fda9a724446171978348` |
| purple | [`BEAR_PI_GERBER.zip`](../hardware/purple-bear-pi/exports/BEAR_PI_GERBER.zip) | 109478 | `bc6beb12274b87d12cec689768c20ba0eeaba17442f10a09c6232cf80e64b7c8` |
| purple | [`eda_delivery_checklist.md`](../hardware/purple-bear-pi/exports/eda_delivery_checklist.md) | 1511 | `f5a0332f45c65cba7a647d5ef62174cc58103423dfb2d9f3265dce37868d664a` |

## 6. 仍开放的风险（非静态DRC能关闭）

- **HIGH · BLUE-DUAL-INPUT**：蓝板J1（XT60）与J2（DC座）仍直接并联到VIN_RAW，未实现源OR-ing；未获可靠性规格前必须二选一供电。
- **HIGH · BLUE-ESP32-USB-BACKFEED**：ESP32模块5V脚仍直连主板5V，未实现power mux/理想二极管或断开跳线；禁止同时连接模块自身USB与主板5V供电。
- **HIGH · BLUE-5V-INDUCTOR**：L1仍为目录额定约1.8A/饱和约2.05A的XRNR8040-33uH/M；LM2596 3A芯片标称不等于整板可连续输出3A。需实际5V负载预算与温升测试，若目标更高须重选并重布。
- **HIGH · BLUE-GREEN-UART-PIN1**：蓝板J_UART1 pin1=5V、绿板=3V3；直通线会误接电源，必须禁止或将接口统一。
- **HIGH · BLUE-GREEN-UART-TX**：两板J_UART1均TX在pin3/RX在pin4，直通变为TX对TX；只能使用经验证的交叉且不接pin1的专用线，或改板。
- **HIGH · BLUE-GREEN-PWM-SEMANTICS**：J_ACT与J_OUT都是PWM输出，不能逐针互连；蓝板固件50%中位/双向语义与绿板0%关断的单向低边功率级不兼容，系统联调前须统一接口、使能/急停与故障锁存。
- **MEDIUM · GREEN-GATE-ROUTE-1**：GATE_DRV1栅极驱动走线总长约45.8mm；驱动器仍偏远，需实板检查栅极振铃、5V BEC跌落、开关损耗及温升；先前整板重组试验因DRC失败已回滚，本轮未重复。
- **MEDIUM · GREEN-GATE-ROUTE-2**：GATE_DRV2栅极驱动走线总长约39.1mm；驱动器仍偏远，需实板检查栅极振铃、5V BEC跌落、开关损耗及温升；先前整板重组试验因DRC失败已回滚，本轮未重复。
- **MEDIUM · GREEN-GATE-ROUTE-3**：GATE_DRV3栅极驱动走线总长约34.0mm；驱动器仍偏远，需实板检查栅极振铃、5V BEC跌落、开关损耗及温升；先前整板重组试验因DRC失败已回滚，本轮未重复。
- **MEDIUM · GREEN-GATE-ROUTE-4**：GATE_DRV4栅极驱动走线总长约26.0mm；驱动器仍偏远，需实板检查栅极振铃、5V BEC跌落、开关损耗及温升；先前整板重组试验因DRC失败已回滚，本轮未重复。
- **HIGH · GREEN-MOSFET-SOURCE**：Q1..Q4仍为Tokmas供应的IRLZ44NPBF（C5292074）；现有资料不能直接套用Infineon原厂5V Rds(on)、Qg、SOA保证值，须取得可追溯数据手册或替代认可器件并实测热/开关。
- **HIGH · GREEN-FUSE-SOURCE**：F_VLOAD=C55863132的目录未给出完整DC分断/I²t/时间-电流曲线；升级续流二极管不解决保险丝来源与逐路保护缺口，5A总保险丝不能替代四路独立过流/短路/过温保护。
- **MEDIUM · GREEN-TVS-SURGE-RESIDUAL**：D_F已升至60V/5A，相对SMBJ24A目录钳位38.9V的额定电压差由SS54的1.1V增至21.1V；但TVS实际浪涌、线束寄生过冲、二极管SMA封装热降额及保险丝配合仍待实板验证，不签核热/浪涌。
- **BLOCKER · PURPLE-SWITCH-DC-RATING**：SW_MAIN仍为无DC额定、停产/无库存的KCD11-2P-W；没有用户输入范围/持续与浪涌电流规格，不能把AC额定换算为DC或擅自选额定不足的替代开关。该阻塞保持OPEN。
- **HIGH · PURPLE-DUAL-INPUT**：J_IN(XT60)与J_DC仍直接并联VIN_RAW，无OR-ing/反灌隔离；必须二选一供电。
- **HIGH · PURPLE-BUCK-LOOP-LAYOUT**：两路LM2596功率级未重排；中心距仍为C2–U2约28.8mm、C4–U2约30.0mm、L1–U1约26.5mm。中心距仅筛查量，不等同铜箔环路长度，但通道B输入高频环路偏长需重布和实测。
- **MEDIUM · PURPLE-CIN-DERATING-RESIDUAL**：C1/C2改用目录纹波1.87A@100kHz后，纸面3A/12V估算1.479A的余量约26.4%（原1.516A时约2.4%）；未做125℃/寿命/偏压/实际150kHz降额及温升，且高度由7.0mm增至7.7mm、封装LS由7.2mm变为7.0mm，装配与热仍需实测确认。
- **MEDIUM · POWER-RAIL-DESIGN-REVIEW**：原生PCB审计无违规但蓝板仍告警3V3 6mil×147、via-standard×6；绿板3V3 8mil×119。DRC 0与几何警告均不构成载流/压降/温升签核；需按真实负载、铜厚和板厂能力复核，不能为清警告盲改。
- **INFO · NO-HARDWARE-SIGN-OFF**：当前交付为原生EDA重验通过的Rev D打样候选；无上电、满载、纹波、热、浪涌、反接、EMC或实板通信数据，不得称为已签核量产/硬件安全验证通过。

## 7. 放行口径与限制

- 本轮达到：原生工程实质修复 + 原生ERC/DRC/交付清单重跑 + 最终制造资料重导出 + 静态一致性复核；尚非热/浪涌/EMC或实板验证，也不是量产签核。
- 用户未提供的关键规格（蓝板5V持续/峰值负载、绿板各路VLOAD/电流/PWM语义/急停与保护要求、紫板输入范围及两路负载、是否允许多源同时接入、环境/铜厚/结构限高等）不得由本脚本臆造。
- 未调用任何嘉立创下单/付款接口；未推送远程仓库。
