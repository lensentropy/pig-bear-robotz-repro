# 交付检查报告

- 开始：2026-12-29T06:37:34.636Z
- 结束：2026-12-29T06:37:51.314Z
- 结论：PASS（可以下单，仍需用户确认）
- 原理图页：2e728dd13f8268ed
- PCB：6f744cd1ad60e3e5

| 步骤 | 文档 | 结果 | 说明 |
|---|---|---|---|
| netlist-erc | schematic | PASS | {"pass":9,"fail":0,"warn":4,"skip":2} |
| bom | schematic | PASS | {"rows":24} |
| pcb-audit | pcb | PASS | {"violations":0,"warnings":1,"drc":{"ran":true,"reason":null,"violationCount":0}} |
| gerber | pcb | PASS | {"bytes":134192} |

## 电气检查（eda_netlist_erc）

- [pass] duplicate-designator：every designator is unique
- [warn] unconnected-pin：25 pin(s) are on no net (mark unused pins with eda_set_no_connect or wire them)
- [pass] dangling-net：every net has at least two endpoints
- [pass] ground-net：ground net GND has 52 pins
- [pass] shorted-component：no component has all pins on one net
- [pass] power-rail：2 power net(s) (3V3, 5V) feed 8 IC power pin(s)
- [pass] decoupling：every power rail has a capacitor to GND
- [skip] usb-data-pair：no USB D+/D- net, skipped
- [warn] crystal：2 crystal problem(s)
- [warn] reset：2 reset problem(s)
- [warn] boot：BOOT0 has no pull resistor (floating boot pin)
- [skip] type-c-cc：no CC1/CC2 pins, skipped
- [pass] bom-part-number：every part carries a supplier part number
- [pass] pcb-conversion：every part is marked Convert to PCB
- [pass] footprint：every PCB-bound part has a footprint

## PCB 审计

- 违规：0
- 警告：1
  - (warn) track-width-role：track width 8 mil is below the 16 mil suggested for power net "3V3"

## 制造文件

- Gerber：134192 字节
