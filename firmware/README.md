# PIG-BEAR firmware (STM32F103VET6)

完整说明、引脚表、实测输出与"已实现 / 未在实板验证"清单见
[`../docs/firmware.md`](../docs/firmware.md)。

状态：**目标构建通过 + 宿主测试通过（25/25 用例、1351/1351 断言）；真实硬件未上电、未实测。**

```powershell
# from pig-bear-robotz-repro/
C:\ProgramData\anaconda3\python.exe firmware\build.py          # -> firmware/build/pigbear_firmware.{elf,bin,hex,map}, size.txt
C:\ProgramData\anaconda3\python.exe firmware\tests\run_tests.py # host C tests + Python reference cross-check
```

目录：

- `include/`, `src/` — 协议、控制/安全、传感器、电机 CAN、寄存器级驱动、启动、main
- `ldscripts/STM32F103VET6.ld` — 512K Flash / 64K RAM 链接脚本
- `build.py` — zig cc + ld.lld 目标构建与尺寸报告
- `tests/` — `test_firmware.c`、`reference_protocol.py`、`run_tests.py`
- `build/` — 构建产物与测试日志
