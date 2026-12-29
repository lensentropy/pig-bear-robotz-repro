# 交付检查报告

- 开始：2026-12-29T04:16:19.773Z
- 结束：2026-12-29T04:16:28.742Z
- 结论：PASS（可以下单，仍需用户确认）
- 原理图页：4563bb2d0ab10bdc
- PCB：3e6588c8d8e93cf7

| 步骤 | 文档 | 结果 | 说明 |
|---|---|---|---|
| netlist-erc | schematic | PASS | {"pass":11,"fail":0,"warn":4,"skip":0} |
| bom | schematic | PASS | {"rows":43} |
| pcb-audit | pcb | PASS | {"violations":0,"warnings":2,"drc":{"ran":true,"reason":null,"violationCount":0}} |
| gerber | pcb | PASS | {"bytes":284958} |

## 电气检查（eda_netlist_erc）

- [pass] duplicate-designator：every designator is unique
- [warn] unconnected-pin：71 pin(s) are on no net (mark unused pins with eda_set_no_connect or wire them)
- [pass] dangling-net：every net has at least two endpoints
- [pass] ground-net：ground net GND has 84 pins
- [pass] shorted-component：no component has all pins on one net
- [pass] power-rail：2 power net(s) (5V, 3V3) feed 11 IC power pin(s)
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
  - (warn) track-width-role：track width 6 mil is below the 16 mil suggested for power net "3V3"
  - (warn) via-standard：via hole 0.30 mm is below the 0.3 mm free-prototyping lower bound; confirm the capability on the order page; via 0.30/0.51 mm is not one of the standard sizes (0.2/0.4, 0.3/0.6, 0.4/0.8 mm); power/ground net "VIN_12V" uses a 0.30 mm hole; 0.3/0.6 mm is recommended for current-carrying vias

## 制造文件

- Gerber：284958 字节
