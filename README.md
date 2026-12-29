# PIG-BEAR 巡检机器人复现工程（Rev D 打样候选版）

> **定位：基于证据的独立重实现，不是原工程的 1:1 逐线克隆。** 输入为项目申请书脱敏摘要与参考图片，没有原厂 EDA 源文件、固件或实物。需求边界见 [`docs/project-requirements.md`](docs/project-requirements.md)，图文证据见 [`docs/evidence-matrix.md`](docs/evidence-matrix.md)。
>
> **当前层次：原生 EDA 修订与文件级验证通过的打样候选，尚未达到量产/硬件安全签核。** 在用户提供的 Rev C 审计包基线上，Rev D 已用嘉立创 EDA 专业版 4.1.128 原生接口修复器件库绑定漂移、升级两项有明确目录参数的电源器件、同步重导三板生产资料并重跑原生 ERC/DRC。未做上电、满载、纹波、热、浪涌、反接或 EMC 实物测试。

主报告：[`docs/rev-d-release-review.md`](docs/rev-d-release-review.md) · 静态验证：[`engineering-audit/rev_d_audit_report.md`](engineering-audit/rev_d_audit_report.md) · 测试记录：[`docs/verification.md`](docs/verification.md)

## Rev D 改了什么

| 板卡 | 原生修订 | 重导出 |
|---|---|---|
| 蓝板 PIG-BEAR MAIN | 重新绑定 C1、C8、C9、R_MQ2_1、R_MQ2_2、R_SHT_R、R_TERM 共 7 个器件的原生原理图/PCB库引用；PCB有效丝印由旧 `REV B` 改为 `REV D`；4 个原理图图页 Version 改为 `Rev D` | 88 器件 / 69 网络；BOM、PNP、Gerber 重新生成；交付清单 `pass`、原生 DRC=0 |
| 绿板 GREEN-CTRL | 重新绑定 C_Y1、C_Y2 两颗晶振负载电容；D_F1..D_F4 续流二极管由无可追溯制造商资料的 SS54（40V）升级为 XUMAO SS56 / C22448061（目录 60V、5A、Vf 750mV@5A、浪涌200A）；更新丝印与 2 个图页 Version；重建顶/底 GND 铺铜 | 70 器件 / 37 网络；817 段走线/105 个有效过孔保持；BOM、PNP、Gerber 重新生成；交付清单 `pass`、原生 DRC=0 |
| 紫板 BEAR-Pi | C1、C2 输入电容由 KNSCHA 1.516A@100kHz 升级为 DMBJ JBLM2101M035C077RTM 100UF 35V / C19270709（目录 ESR 80mΩ、纹波 1.87A@100kHz）；更新丝印与图页 Version；重建铺铜 | 30 器件 / 11 网络；283 段走线/32 个有效过孔保持；BOM、PNP、Gerber 重新生成；交付清单 `pass`、原生 DRC=0 |

三份 PNP 的位号、坐标、角度、正反面与最终原生 PCB 一致（逐位号最大 XY 差约 `7.1e-15 mm`）；三份 BOM 数量求和为 88/70/30，与最终 PCB/原理图/PNP位号集合一致。最终 Rev D 静态审计 **34/34 项通过**。

### 必须纠正的旧审计判断

- **蓝板 BOOT1 并非悬空**：最终原生 PAD_NET 与 EDA 网表均显示 `R_BOOT1=10kΩ` 跨接 `BOOT1–GND`，且 `U3.37=BOOT1`。旧 ERC 的 `boot` 告警是规则误报，本轮没有重复加下拉。
- 同理，`NRST` 已有 `R_NRST=10kΩ` 上拉、`C_NRST=100nF` 和 `SW_RST`；Type-C `CC1/CC2` 已有 `R_CC1/R_CC2=5.1kΩ` 下拉；绿板 `Y1` 已有 `C_Y1/C_Y2=10pF` 与 MCU 引脚连接，复位/BOOT0 也有对应网络。原生 ERC 仍有启发式 warn/skip，最终交付清单保留原样；基于最终焊盘网络的逐项证据见静态审计报告第4节。
- 重绑定修复的是**原生库引用**，不是改 CSV 掩盖问题。EDA 文件内保留的旧库文档副本不参与有效绑定；审计逐一核对活动 `DeviceName.uuid`、内嵌 DEVICE 元数据、BOM 与 PNP Device 列。

### 还不能声称解决的风险

- **紫板放行阻塞仍在**：`SW_MAIN=KCD11-2P-W` 仍无 DC 额定且停产/无库存；没有输入范围和负载规格，不能把 AC 额定换算为 DC 或擅自换成额定不足的开关。J_IN/J_DC 仍直接并联，只能二选一。两路 Buck 布局未重排。
- **紫板输入电容为额定值改善，不是热签核**：按纸面3A/12V估算 `I_CIN,rms≈1.479A`，1.87A 目录额定的名义余量约26.4%（原1.516A约2.4%）；但新料高度由7.0mm增至7.7mm、封装LS由7.2改为7.0mm，且尚未验证高温/寿命/偏压/实际频率降额与温升。
- **蓝板供电/互连风险仍在**：L1仍为约1.8A额定/2.05A饱和的XRNR8040-33uH/M，不能按LM2596的3A芯片标称签核整板3A；J1/J2输入只能二选一；ESP32模块5V直连主板5V，未加power mux，禁止同时接模块USB与主板电源；蓝/绿J_UART1电压与TX/RX脚位不兼容；蓝J_ACT与绿J_OUT都是输出，且50%中位双向语义与单向低边0%关断不兼容。
- **绿板功率级仍未签核**：D_F换为60V后，相对SMBJ24A目录钳位38.9V的电压裕量由1.1V提高到21.1V，但TVS实际浪涌、SMA封装温升/续流损耗、Tokmas IRLZ44NPBF的5V Rds(on)/Qg/SOA、F_VLOAD供应商分断能力、栅极驱动26–46mm走线的振铃/开关损耗、逐路保护与独立固件仍未关闭。整板重排试验此前DRC失败并已回滚，本轮未重做。
- 蓝板PCB审计仍提示3V3 6mil计数147、via-standard计数6；绿板仍提示3V3 8mil计数119。原生DRC 0不等于电源载流/压降/温升合格，也不能为了消告警盲改线宽。
- 全部软件测试与实板无关；通信、固件、主动悬挂及上位机仅宿主/仿真验证。

## 实测结果（2026-12-29，本机）

| 检查 | 实际结果 |
|---|---|
| `python tools/rev_d_audit.py` | 34/34通过；活动绑定漂移/属性冲突0；三板位号/PNP位置/Rev D标识/Gerber CRC与板框全部通过 |
| `python -m pytest tests -q` | **84 passed**，退出码0（本机Windows/PyQt5环境，32.88s） |
| `python firmware/tests/run_tests.py` | **25/25用例、1351/1351断言通过**，退出码0 |
| `python firmware/build.py` | zig cc / clang 22.1.8，**0 compiler warnings**；ARM ELF `.text` 13,408B；FLASH 13,828/524,288B；静态RAM 1,832/65,536B |
| JLCEDA蓝板 | 原生交付清单 `pass`：ERC 11/0/4/0；PCB审计告警2；DRC违规0；88器件/69网络 |
| JLCEDA绿板 | 原生交付清单 `pass`：ERC 9/0/4/2；PCB审计告警1；DRC违规0；70器件/37网络 |
| JLCEDA紫板 | 原生交付清单 `pass`：ERC 7/0/2/5；PCB审计告警0；DRC违规0；30器件/11网络 |

本机实际日志：[pytest](engineering-audit/rev_d_pytest.log)、[固件宿主](engineering-audit/rev_d_firmware_host_tests.log)、[ARM构建](engineering-audit/rev_d_firmware_build.log)、[静态审计JSON](engineering-audit/rev_d_audit_full.json)。未实车/实板运行；历史仿真截图仍来自仿真模式。

## 交付物与预览

- 蓝板：[原生工程](hardware/blue-main/PIG_BEAR_MAIN/PIG_BEAR_MAIN.eprj3) · [交付清单](hardware/blue-main/exports/eda_delivery_checklist.md) · [新版PCB截图](docs/screenshots/blue_pcb_revD.png)
- 绿板：[原生工程](hardware/green-ctrl/GREEN_CTRL/GREEN_CTRL.eprj3) · [交付清单](hardware/green-ctrl/exports/eda_delivery_checklist.md) · [新版PCB截图](docs/screenshots/green_pcb_revD.png)
- 紫板：[原生工程](hardware/purple-bear-pi/BEAR_PI/BEAR_PI.eprj3) · [交付清单](hardware/purple-bear-pi/exports/eda_delivery_checklist.md) · [新版PCB截图](docs/screenshots/purple_pcb_revD.png)

![Rev D蓝板PCB](docs/screenshots/blue_pcb_revD.png)

*蓝板 Rev D 在JLCEDA 4.1.128中的最终画布；图中局部图形是EDA的2D显示，不代表实物签核。绿/紫板截图见对应文件。*

各板 `exports/` 含最终原生EDA重新导出的BOM（UTF-16LE、TAB分隔）、PNP坐标、Gerber ZIP和交付清单。**未调用任何下单/付款接口。** 打开原生工程时须保留同目录的 `sch/`、`pcb/`、`panel/`、`*.eprj3`，建议嘉立创EDA专业版 ≥4.1.128。

## 快速开始

```powershell
# 静态发布审计（最终文件一致性、绑定、Gerber、哈希）
C:\ProgramData\anaconda3\python.exe tools\rev_d_audit.py

# 全部Python软件测试
C:\ProgramData\anaconda3\python.exe -m pytest tests -q

# 固件宿主测试 / ARM目标构建
C:\ProgramData\anaconda3\python.exe firmware\tests\run_tests.py
C:\ProgramData\anaconda3\python.exe firmware\build.py
```

仿真与上位机演示：

```powershell
# 终端1：正常场景仿真 TCP 服务（127.0.0.1:8765）
C:\ProgramData\anaconda3\python.exe -m sim.robot_sim --port 8765
# 终端2：PyQt5上位机自动连接
C:\ProgramData\anaconda3\python.exe -m host.pigbear_host --connect --host 127.0.0.1 --port 8765
```

## 目录与历史

- `hardware/`：三板嘉立创EDA原生工程与重导出资料；版本标识均为Rev D。
- `tools/rev_d_audit.py`：最终树发布审计；`tools/rev_c_audit.py`、`engineering-audit/rev_c_*`、`engineering-audit/*2026-12-29`日志、`docs/design-review-rev-c.md`、`docs/engineering-audit-2026-12-29.md`为输入审计快照的历史记录，不再代表当前状态。
- `firmware/`、`protocol/`、`sim/`、`host/`、`ros2_ws/`：蓝板固件、协议、仿真、上位机与ROS 2脚手架；ROS 2仍未colcon构建/运行，绿/紫板无独立固件。
- 未完成边界：非1:1复现、无机械CAD/无人机协同/Qi充电；ROS 2、真实串口、CAN电机、传感器标定与主动悬挂实物验证均未完成。固件/仿真默认轮径轮距和报警阈值差异仍在，实机接入前须统一，详见 [`docs/firmware.md`](docs/firmware.md)、[`docs/host.md`](docs/host.md)。
- 参考图仅作需求证据，不在MIT许可内；其余代码与文档见 [`LICENSE`](LICENSE)。投产前须完成实际工程、物料来源、热/浪涌/EMC与安规评审。
