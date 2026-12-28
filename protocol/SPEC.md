# PigBear Link Protocol v1

本协议用于 **PIG-BEAR STM32F103VET6 主控板** 与上位机/ESP32 透传链路之间的二进制遥测与控制通信。串口（115200 8N1）与 TCP 均承载同一字节流，帧之间允许任意空闲字节，不依赖换行分隔。

> 这是本仓库独立重实现所定义的接口，不是从缺失的原工程固件中反推出来的协议。

## 1. 帧格式

多字节整数一律为 **小端序（little-endian）**；有符号数使用二进制补码。最大负载长度 `128` 字节。

| 字节偏移 | 长度 | 字段 | 说明 |
|---:|---:|---|---|
| 0 | 1 | PREAMBLE0 | 固定 `0xAA` |
| 1 | 1 | PREAMBLE1 | 固定 `0x55` |
| 2 | 1 | VERSION | 固定 `0x01` |
| 3 | 1 | TYPE | 消息类型，见下表 |
| 4 | 1 | SEQ | 发送方递增序号 0..255，回绕 |
| 5 | 1 | LEN | 负载字节数，0..128 |
| 6 | LEN | PAYLOAD | 负载，长度 LEN |
| 6+LEN | 2 | CRC16 | CRC-16/CCITT-FALSE，小端；覆盖 VERSION..PAYLOAD 的 `4+LEN` 字节（**不含**前导 `AA 55`） |

CRC-16/CCITT-FALSE 参数：多项式 `0x1021`，初值 `0xFFFF`，输入不反转，输出不反转，最终异或 `0x0000`。标准校验向量：ASCII `"123456789"` 的 CRC 为 `0x29B1`。

接收方遇到非法前导或校验失败时，从下一字节重新寻找 `0xAA 0x55`；`LEN > 128`、`VERSION != 1`、未知 TYPE 或长度不符均应丢弃并重新同步。解析器必须能处理任意切片（一次只收到 1 字节、多个帧粘连或帧中夹杂噪声）。

## 2. 消息类型与负载

所有结构中的保留字段发送方置 0，接收方忽略。

### 0x01 HELLO — 长度 8

| 偏移 | 类型 | 字段 | 说明 |
|---:|---|---|---|
| 0 | u8 | protocol_version | `1` |
| 1 | u8 | robot_class | `1` = 四轮差速 + 主动悬挂 |
| 2 | u8 | fw_major | 固件主版本 |
| 3 | u8 | fw_minor | 固件次版本 |
| 4 | u8 | fw_patch | 固件补丁版本 |
| 5 | u16 | capabilities | bit0 CAN 电机总线，bit1 IMU，bit2 环境传感，bit3 悬挂 PWM，bit4 WiFi/ESP32 链路 |
| 7 | u8 | max_payload | 本端接收上限，本协议为 `128` |

### 0x02 TELEMETRY — 长度 38

| 偏移 | 类型 | 字段 | 单位/缩放 |
|---:|---|---|---|
| 0 | u32 | timestamp_ms | 机器人开机毫秒 |
| 4 | i16 | pitch | 0.01° |
| 6 | i16 | roll | 0.01° |
| 8 | i16 | yaw_rate | 0.1°/s |
| 10 | u16[4] | suspension | 4 个悬挂高度，0.1 mm，顺序 FL/FR/RL/RR |
| 18 | u16 | battery_mv | mV |
| 20 | i16 | temperature | 0.01 °C |
| 22 | u16 | humidity | 0.01 %RH（`5560` = 55.60%） |
| 24 | u16 | gas_ppm | 0.1 ppm |
| 26 | i16[4] | wheel_rpm | 四轮转速，1 rpm，顺序 FL/FR/RL/RR |
| 34 | u8 | mode | 0 IDLE，1 MANUAL，2 AUTO，3 ESTOP |
| 35 | u8 | fault_flags | bit0 IMU，bit1 电机过流，bit2 过温，bit3 气体超限，bit4 链路口令超时，bit5 倾角超限，bit6 看门狗，bit7 悬挂故障 |
| 36 | i8 | link_rssi_dbm | 链接信号强度；未测得用 0 |
| 37 | u8 | reserved | 0 |

### 0x03 HEARTBEAT — 长度 4

| 偏移 | 类型 | 字段 |
|---:|---|---|
| 0 | u32 | uptime_ms |

机器人以 5 Hz 发送；上位机以 5 Hz 发送 HEARTBEAT 作为链路保活。超过 500 ms 没有收到合法 COMMAND 时，机器人必须把目标速度清零并退出 MANUAL/AUTO；恢复控制前必须重新收到带 arm 位的 COMMAND。

### 0x04 COMMAND — 长度 18

| 偏移 | 类型 | 字段 | 说明 |
|---:|---|---|---|
| 0 | u8 | mode_target | 0 IDLE，1 MANUAL，2 AUTO，3 ESTOP |
| 1 | u8 | command_flags | bit0 arm 使能，bit1 clear_faults 清可恢复故障，bit2 clear_estop 解除急停 |
| 2 | i16 | linear_mps | 线速度，0.001 m/s |
| 4 | i16 | angular_rps | 角速度，0.001 rad/s |
| 6 | i16 | pitch_target | 俯仰目标，0.01° |
| 8 | i16 | roll_target | 横滚目标，0.01° |
| 10 | u16[4] | suspension_target | 四个悬挂目标高度，0.1 mm，顺序 FL/FR/RL/RR |

安全规则：`ESTOP` 优先级最高；任何非零速度或高度目标必须伴随 `arm`。限幅由固件/仿真器执行：线速度不超过 ±1.500 m/s，角速度不超过 ±2.000 rad/s，悬挂高度限制在 20.0..120.0 mm。上电默认 IDLE 且未使能。

### 0x05 ACK — 长度 3

| 偏移 | 类型 | 字段 | 说明 |
|---:|---|---|---|
| 0 | u8 | acked_seq | 被应答的 COMMAND 序号 |
| 1 | u8 | status | 0 OK，1 BUSY，2 ESTOP_ACTIVE，3 INVALID，4 FAULT |
| 2 | u8 | detail | 状态相关的补充码，无则 0 |

### 0x06 EVENT — 长度 7

| 偏移 | 类型 | 字段 | 说明 |
|---:|---|---|---|
| 0 | u8 | level | 0 info，1 warning，2 error |
| 1 | u16 | code | 事件码：`0x0001` 超温，`0x0002` 气体超限，`0x0003` 倾角超限，`0x0004` 链路超时，`0x0005` 急停，`0x0006` 电机过流，`0x0007` 电池欠压 |
| 3 | i32 | value | 触发值（按事件定义：0.01 °C、0.1 ppm、0.01 °、ms、0、mA、mV） |

## 3. 数值换算与示例

- `temperature = 25.50 °C` → `i16(2550)` = `F6 09`
- `pitch = -1.25°` → `i16(-125)` = `83 FF`
- `linear_mps = 0.500 m/s` → `i16(500)` = `F4 01`

## 4. 传输与安全

- TCP 默认端口 `8765`，仅用于本机/实验室演示；串口默认 `115200 8N1`。
- 字节流层必须支持分片、粘包、CRC 丢弃和重同步。
- 未知版本/未知类型忽略，不影响后续合法帧。
- 断链不得导致机器人继续执行最后的运动指令。
- 所有 ARM 控制均应在固件/仿真器内再次检查急停、倾角、超温与悬挂限位，不信任上位机单方面状态。

## 5. 测试向量约定

`protocol/test_vectors.json`（由协议实现生成并复核）应至少包含：
1. CRC-16 的 `"123456789" → 0x29B1`；
2. HELLO、HEARTBEAT 和一条 TELEMETRY 的完整帧十六进制；
3. 损坏 CRC 的帧被拒绝；
4. 帧前有垃圾字节、且在帧中间被拆成两段时仍可恢复。

C 端（`firmware/src/protocol.c`）和 Python 端（`protocol/pigbear_protocol.py`）必须产生完全相同的 HELLO/TELEMETRY 帧字节（同 SEQ/同负载）。
