# Rev D 验证记录（2026-12-29）

## 1. 最终文件静态发布审计

命令（仓库根目录）：

```powershell
C:\ProgramData\anaconda3\python.exe tools\rev_d_audit.py
```

实际返回码0，**34/34项通过**；报告[`../engineering-audit/rev_d_audit_report.md`](../engineering-audit/rev_d_audit_report.md)、完整机器数据[`../engineering-audit/rev_d_audit_full.json`](../engineering-audit/rev_d_audit_full.json)。脚本作用域是最终落盘工程，不沿用历史Rev C结果：

| 检查项 | 蓝板 | 绿板 | 紫板 |
|---|---|---|---|
| 活动PCB/原理图/BOM/PNP器件数 | 88/88/88/88 | 70/70/70/70 | 30/30/30/30 |
| 位号集合 | 一致 | 一致 | 一致 |
| PNP位置/角度/面别逐位号比对 | 0差异；最大ΔXY约7.1e-15mm | 0差异；约7.1e-15mm | 0差异；约7.1e-15mm |
| 原理图`Device`与PCB活动`DeviceName.uuid` | 全部一致 | 全部一致 | 全部一致 |
| 活动器件名相对内嵌库MPN/供应商 | 0漂移 | 0漂移 | 0漂移 |
| 内嵌DEVICE、PCB、BOM的MPN/供应商/Value/封装 | 0冲突 | 0冲突 | 0冲突 |
| PNP Device列等于活动PCB绑定 | 全部一致 | 全部一致 | 全部一致 |
| Rev D标识（有效丝印+全部原理图Version） | PASS | PASS | PASS |
| Gerber ZIP CRC、15项层/钻孔、板框尺寸 | PASS | PASS | PASS |
| 原生交付清单重跑 | pass，DRC0 | pass，DRC0 | pass，DRC0 |

静态脚本独立解析原生活动器件绑定及其内嵌DEVICE元数据；不把EDA保留的旧库历史副本误当活动器件，也不通过修改CSV掩盖漂移。最终导出的BOM/PNP/Gerber SHA-256、逐项规格断言、ERC告警的PAD_NET反证与残余风险均写入上述报告/JSON。

## 2. JLCEDA专业版原生重验与导出

环境：嘉立创EDA专业版 **4.1.128.eafc08c8**，官方CLI/MCP `HALF_OFFLINE`连接。仅通过官方接口修改并保存三个工程；未调用下单/付款接口。最终每板重新运行`eda_delivery_checklist({pcbDrc:true})`并写回各板`exports/eda_delivery_checklist.md`，均`verdict=pass`、`failedSteps=[]`、`skippedSteps=[]`。

| 板卡 | 原生ERC pass/fail/warn/skip | PCB审计几何警告 | 原生DRC违规 | 最终走线/有效过孔 | 原生清单报告 |
|---|---|---|---|---|---:|---|
| 蓝板 | 11/0/4/0 | 3V3 6mil计数147；via-standard计数6 | 0 | 2815/369 | [`exports/eda_delivery_checklist.md`](../hardware/blue-main/exports/eda_delivery_checklist.md) |
| 绿板 | 9/0/4/2 | 3V3 8mil计数119 | 0 | 817/105 | [`exports/eda_delivery_checklist.md`](../hardware/green-ctrl/exports/eda_delivery_checklist.md) |
| 紫板 | 7/0/2/5 | 0 | 0 | 283/32 | [`exports/eda_delivery_checklist.md`](../hardware/purple-bear-pi/exports/eda_delivery_checklist.md) |

**告警不是清零的结果**：原始报告保留全部warn/skip，静态报告第4节依据最终PAD_NET逐项说明。蓝板`boot/reset/type-c-cc`反例是规则误报（实际已有R_BOOT1 10kΩ、R_NRST/C_NRST/SW_RST、R_CC1/2 5.1kΩ）；绿板`crystal/reset/boot`同理（实际已有C_Y1/C_Y2 10pF、R_RST/C_RST/SW_RST、R_BOOT）；紫板`power-rail`只是规则不识别`VIN12/5V_A/5V_B`自定义命名。未用IO、无USB/晶振等skip为提示，不是fail，也不是实板验证。

最终Gerber/BOM/PNP由原生API从最终PCB重新生成并通过`SYS_FileSystem.saveFileToFileSystem`落盘；绿板D_F封装及紫板CIN封装改变后已`rebuildAllCopperRegions()`重建并重新做DRC/导出。最终画布PNG位于`docs/screenshots/{blue,green,purple}_pcb_revD.png`，已目视复核整板轮廓、布局与Rev D标识。导出字节数见审计JSON/报告哈希表；不把EDA清单内自报Gerber字节数与独立导出文件的字节数混写。

## 3. 软件与固件回归（本机实际运行）

| 检查 | 命令 | 结果 | 日志 |
|---|---|---|---|
| Python测试/编译 | `python -m pytest tests -q`；`python -m compileall -q ...` | **84 passed in 32.88s**，退出码0；compileall退出码0 | [`rev_d_pytest.log`](../engineering-audit/rev_d_pytest.log) |
| 固件宿主测试 | `python firmware/tests/run_tests.py` | **25/25用例、1351/1351检查、0失败**，退出码0；C/Python协议向量对拍通过 | [`rev_d_firmware_host_tests.log`](../engineering-audit/rev_d_firmware_host_tests.log) |
| ARM目标构建 | `python firmware/build.py` | 退出码0；zig cc / clang22.1.8，**0 compiler warnings**；ELF machine ARM；`.text`13,408B；FLASH13,828/524,288B；静态RAM1,832/65,536B | [`rev_d_firmware_build.log`](../engineering-audit/rev_d_firmware_build.log) |

构建后只回退测试/构建工具重写的时间戳文件，未改固件源码或生成物内容。固件/协议本轮未改；以上仅宿主、编译、静态仿真层结果，寄存器外设/真实传感器/CAN电机/主动悬挂未实板验证。

## 4. 未做/不可声称

- 无三板上电bring-up、5V/3V3稳态/瞬态/纹波/效率、LM2596/电感/二极管/电容/ MOSFET温升实测；纸面额定比较不是热/可靠性签核。
- 无ESP32 USB反灌、双输入源切换、反接/过流/短路/过温/保险丝分断/TVS浪涌/EMC/ESD/EMI实测。
- 无蓝绿板间UART/PWM实际联调；现有接口/语义不兼容风险未关闭；无验证过的接插线束。
- 未重做绿板栅极驱动布局、紫板Buck布局、蓝/紫/绿输入源OR-ing或开关替换；紫板SW_MAIN无DC额定仍是BLOCKER。
- 未`colcon build`或运行ROS 2，未连接真实串口/雷达/电机；此前软件仿真记录不能写成实车数据。
- 历史Rev C容器审计的82 passed/1 skipped及旧文件输入证据见`engineering-audit/rev_c_*`和旧日志，不代表当前Windows Rev D重跑结果。

**放行口径：当前为“原生EDA工具通过、静态文件验证通过、关键规格/热/浪涌/实板未签核”的Rev D打样候选。**
