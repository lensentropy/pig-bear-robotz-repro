# Rev C 验证记录（2026-12-29）

## 1. 本次上传快照的可复现检查

| 检查项 | 结果 | 说明 |
|---|---|---|
| Python pytest | 82 passed / 1 skipped | 跳过的是PyQt5 GUI测试模块；当前容器未安装PyQt5。此前Windows记录84 passed，属于不同环境。 |
| 固件宿主测试 | 25/25 passed | 使用本次新增的系统C编译器回退运行。 |
| 固件断言/检查数 | 1,351/1,351 passed | 0 failed。 |
| PCB/BOM位号集合 | 3板全部一致 | 88/88、70/70、30/30。 |
| PCB/PNP位号集合 | 3板全部一致 | 88/88、70/70、30/30。 |
| PNP坐标/角度/面别 | 3板全部一致 | 逐位号对比PCB原生坐标，最大X/Y差约7.1e-15mm；角度和T/B面别也一致。 |
| BOM属性一致性 | 0冲突 | 原理图与BOM的MPN、Supplier Part、Value未发现冲突；但PCB库Device名称另有7处蓝板、2处绿板元数据漂移，详见静态审计报告。 |
| Gerber ZIP | 3板CRC通过 | 每板15项；主要铜层、阻焊、丝印、板框及PTH/NPTH钻孔存在。 |

静态审计脚本：`tools/rev_c_audit.py`。报告：`engineering-audit/rev_c_audit_report.md`，完整机器报告：`engineering-audit/rev_c_audit_full.json`。

## 2. 随上传工程提供的EDA检查快照

| 板卡 | DRC violation | PCB audit | ERC pass/fail/warn/skip |
|---|---:|---|---|
| 蓝板 | 0 | 3V3细线审计147；via-standard warning 6 | 11/0/4/0 |
| 绿板 | 0 | 3V3细线warning | 9/0/4/2 |
| 紫板 | 0 | 0违规/0警告 | 7/0/2/5 |

这些数据来自各板 `exports/eda_delivery_checklist.md`，是归档快照，不是本次在当前容器中重新运行的JLCEDA Pro DRC/ERC。所有warning/skip都需要在EDA GUI中逐项解释；不能仅以DRC=0判定硬件设计完整。

## 3. ARM目标固件构建

此前工作记录报告：ARM目标构建0 warnings，`.text` 13,408B，FLASH 13,828/524,288B，静态RAM 1,832/65,536B。该记录未随本次ZIP提供可复核的构建产物/完整日志。

本次容器没有ziglang或arm-none-eabi工具链，无法重跑ARM目标构建。请在本机DeepSeekharness/Codex工作环境中使用仓库原有工具链重跑，并保存完整编译命令、版本、map文件和size报告。

## 4. 物理验证状态

以下项目均未在本次工程包中找到实测记录：

- 三块板打样、焊接和上电bring-up；
- 5V/3V3稳态负载、纹波、瞬态和效率；
- 紫板两路同时满载与LM2596/电感/SS34温升；
- 绿板四路负载电流、堵转、短路、MOSFET温升和栅极波形；
- 蓝板ESP32 USB反灌、输入源切换和5V负载测试；
- 保险丝、TVS、防反接二极管的浪涌/故障能量协调；
- 板间UART/PWM协议、复位/急停和失效安全行为；
- EMC/ESD/浪涌测试。

不得将静态审计结果表述为实物安全验证或量产签核。
