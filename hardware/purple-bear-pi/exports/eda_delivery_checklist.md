# 交付检查报告

- 开始：2026-12-28T14:06:21.377Z
- 结束：2026-12-28T14:06:29.693Z
- 结论：PASS（可以下单，仍需用户确认）
- 原理图页：b5676ec052418fad
- PCB：14e24a9423661c1a

| 步骤 | 文档 | 结果 | 说明 |
|---|---|---|---|
| netlist-erc | schematic | PASS | {"pass":7,"fail":0,"warn":2,"skip":5} |
| bom | schematic | PASS | {"rows":12} |
| pcb-audit | pcb | PASS | {"violations":0,"warnings":1,"drc":{"ran":true,"reason":null,"violationCount":0}} |
| gerber | pcb | PASS | {"bytes":90078} |

## 电气检查（eda_netlist_erc）

- [pass] duplicate-designator：every designator is unique
- [warn] unconnected-pin：10 pin(s) are on no net (mark unused pins with eda_set_no_connect or wire them)
- [pass] dangling-net：every net has at least two endpoints
- [pass] ground-net：ground net GND has 29 pins
- [pass] shorted-component：no component has all pins on one net
- [warn] power-rail：no power net recognised (3V3/5V/VCC/VDD/VBAT)
- [skip] usb-data-pair：no USB D+/D- net, skipped
- [skip] crystal：no crystal found, skipped (an RC oscillator design is fine)
- [skip] reset：no reset net, skipped
- [skip] boot：no BOOT0 net, skipped
- [skip] type-c-cc：no CC1/CC2 pins, skipped
- [pass] bom-part-number：every part carries a supplier part number
- [pass] pcb-conversion：every part is marked Convert to PCB
- [pass] footprint：every PCB-bound part has a footprint

## PCB 审计

- 违规：0
- 警告：1
  - (warn) mounting-hole：No non-plated mounting hole on a board wider than 1200 mil: add 3.2 mm holes in the corners.

## 制造文件

- Gerber：90078 字节
