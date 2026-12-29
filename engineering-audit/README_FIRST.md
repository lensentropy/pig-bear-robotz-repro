# Rev C 静态审计与续作包（历史输入快照）

> **当前结果请看 [`rev_d_audit_report.md`](rev_d_audit_report.md)**。本目录中本文件、`rev_c_*`、`CHANGELOG_2026-12-29.md`、`DEEPSEEK_HARNESS_BRIEF.md`及原始`pytest.log`/`firmware_host_tests.log`是上传审计基线的历史证据，不必再按其“尚未完成原生修改/DRC”等旧状态执行。Rev D完成记录在 [`../docs/rev-d-release-review.md`](../docs/rev-d-release-review.md)，新一轮本机实际日志为`rev_d_pytest.log`、`rev_d_firmware_host_tests.log`、`rev_d_firmware_build.log`。

本目录记录对本次上传的 `pig-bear-robotz-repro-main.zip` 所做的独立复核。

## 已完成

- 解析三块板的EasyEDA Pro原生PCB文件、全部原理图页、BOM、PNP和Gerber ZIP。
- 核对PCB/原理图/BOM/PNP位号集合：三块板全部一致。
- 逐位号核对PNP中点坐标、角度和正反面：三块板全部一致，最大坐标差约7.1e-15mm。
- 核对原理图与BOM的MPN、供应商料号、Value：未发现属性冲突。
- 发现PCB库Device名称漂移：蓝板7处、绿板2处；详见 `rev_c_audit_report.md`。
- 检查Gerber ZIP CRC、主要层文件和PTH/NPTH钻孔文件。
- 对蓝板MQ-2 RC、蓝板5V电感、绿板栅极布线、紫板Buck输入纹波/布局和开关额定进行复核。
- 修复固件宿主测试脚本：优先使用zig cc，缺少Zig时回退系统cc/gcc/clang。
- 当前环境重新运行pytest与固件宿主测试。

## 当前测试

- pytest：82 passed，1 skipped（PyQt5 GUI测试因当前容器缺少PyQt5而跳过）。
- 固件宿主测试：25/25用例、1,351/1,351检查通过。
- Python compileall：通过。
- 三板Gerber ZIP CRC：通过。

## 尚未完成

- 未在JLCEDA Pro中修改或保存原生PCB/原理图。
- 未重跑原生DRC/ERC。
- 未从最终PCB重新导出Gerber/BOM/PNP。
- 未重跑ARM目标固件构建（当前容器没有ziglang/arm-none-eabi工具链）。
- 未进行实板上电、满载、热、浪涌、反接或EMC测试。
- 上传ZIP不含`.git`，无法在本会话验证HEAD、remote或push GitHub。

因此当前工程是“静态审计候选版”，不是已签核的生产版。

## 文件

- `rev_c_audit_report.md`：人类可读的静态审计报告。
- `rev_c_audit_full.json`：原生器件/网络/轨迹/文件SHA256的机器可读报告。
- `DEEPSEEK_HARNESS_BRIEF.md`：可直接交给本机DeepSeekharness/Codex的下一阶段执行说明。
- `pytest.log`、`firmware_host_tests.log`：本次复跑日志。
- `source_manifest.json`：输入ZIP和关键工程文件的SHA256。
