# 交付检查报告

- 开始：2026-12-28T14:05:28.733Z
- 结束：2026-12-28T14:05:36.535Z
- 结论：PASS（可以下单，仍需用户确认）
- 原理图页：4563bb2d0ab10bdc
- PCB：3e6588c8d8e93cf7

| 步骤 | 文档 | 结果 | 说明 |
|---|---|---|---|
| netlist-erc | schematic | PASS | {"pass":11,"fail":0,"warn":4,"skip":0} |
| bom | schematic | PASS | {"rows":34} |
| pcb-audit | pcb | PASS | {"violations":0,"warnings":2,"drc":{"ran":true,"reason":null,"violationCount":0}} |
| gerber | pcb | PASS | {"bytes":249852} |

## 电气检查（eda_netlist_erc）

- [pass] duplicate-designator：every designator is unique
- [warn] unconnected-pin：41 pin(s) are on no net (mark unused pins with eda_set_no_connect or wire them)
- [pass] dangling-net：every net has at least two endpoints
- [pass] ground-net：ground net GND has 68 pins
- [pass] shorted-component：no component has all pins on one net
- [pass] power-rail：2 power net(s) (5V, 3V3) feed 10 IC power pin(s)
- [pass] decoupling：every power rail has a capacitor to GND
- [pass] usb-data-pair：D+ (USB_DP,USB_CONN_DP) and D- (USB_DM,USB_CONN_DM) both exist
- [pass] crystal：1 crystal(s) have two nets, load caps and an MCU connection
- [warn] reset：2 reset problem(s)
- [warn] boot：BOOT1 has no pull resistor (floating boot pin)
- [warn] type-c-cc：2 CC pin(s) lack a 5.1k pull-down
- [pass] bom-part-number：every part carries a supplier part number
- [pass] pcb-conversion：every part is marked Convert to PCB
- [pass] footprint：every PCB-bound part has a footprint

## PCB 审计

- 违规：0
- 警告：2
  - (warn) track-width-role：track width 12 mil is below the 16 mil suggested for power net "3V3"
  - (warn) mounting-hole：No non-plated mounting hole on a board wider than 1200 mil: add 3.2 mm holes in the corners.

## 制造文件

- Gerber：249852 字节
