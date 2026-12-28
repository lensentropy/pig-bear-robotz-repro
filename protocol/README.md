# PigBear Link Protocol v1 — Python 参考实现

本目录包含协议规格与独立参考实现：

| 文件 | 作用 |
|---|---|
| [SPEC.md](SPEC.md) | 协议规格（字节布局、字段缩放、安全规则），**只读基准，实现不修改它** |
| `pigbear_protocol.py` | 纯标准库参考实现：CRC、全部 6 种消息编解码、流式解析器 |
| `test_vectors.json` | 由参考实现生成并复核的黄金向量（CRC / 完整帧 / 坏帧 / 流式恢复） |

> 这是本仓库独立重实现所定义的接口，不是从缺失原工程固件反推的协议。上位机（`host/`）、仿真器（`sim/`）与固件（`firmware/src/protocol.c`）以本实现和 `test_vectors.json` 为共同对拍基准。

## 1. 快速使用

```python
import sys
sys.path.insert(0, "protocol")          # 或 PYTHONPATH=protocol
import pigbear_protocol as proto

# 编码一条 COMMAND（四轮悬挂目标 FL/FR/RL/RR，mm）
cmd = proto.Command(
    mode_target=int(proto.Mode.MANUAL),
    command_flags=int(proto.CommandFlags.ARM),
    linear_mps=0.50,
    angular_rps=0.0,
    suspension_target_mm=[60.0, 60.0, 60.0, 60.0],
)
frame = proto.encode_message(cmd, seq=7)        # 完整帧 bytes: AA 55 ... CRC16

# 解析收到的字节流（任意分片 / 粘包 / 垃圾前导 / 坏帧自动重同步）
parser = proto.StreamParser()
for chunk in [raw1, raw2, raw3]:
    for f in parser.feed(chunk):
        print("seq", f.seq, "type", proto.MsgType(f.msg_type))
        message = f.decode()                     # Hello/Telemetry/Heartbeat/Command/Ack/Event
        if isinstance(message, proto.Telemetry):
            print(message.temperature_c, message.gas_ppm, message.suspension_mm)

print(parser.stats.as_dict())                   # frames_ok / bad_crc / bad_version / bad_type / bad_length ...
```

CRC 校验：`proto.crc16_ccitt_false(b"123456789") == 0x29B1`。

## 2. 帧格式与常量

```
AA 55 | VERSION(1) | TYPE(1) | SEQ(1) | LEN(1) | PAYLOAD(LEN) | CRC16(2, little-endian)
        \---------------- CRC-16/CCITT-FALSE 覆盖 VERSION..PAYLOAD 共 4+LEN 字节 ----------------/
```

- 多字节整数全部 **小端序**，有符号数为二进制补码；`LEN ≤ 128`，整帧最长 `6 + 128 + 2 = 136` 字节。
- CRC-16/CCITT-FALSE：poly `0x1021`，init `0xFFFF`，refin/refout=false，xorout `0x0000`，不覆盖 `AA 55`。
- 已知消息类型长度固定；未知 TYPE、错误 VERSION、长度不符、坏 CRC 一律丢弃并重同步。

| 常量 | 值 | 说明 |
|---|---:|---|
| `PREAMBLE` | `b"\xAA\x55"` | 前导两字节 |
| `PROTOCOL_VERSION` | `1` | VERSION 字段 |
| `MAX_PAYLOAD` | `128` | 最大负载 |
| `DEFAULT_TCP_PORT` | `8765` | 仿真器 / 上位机默认 TCP 端口 |
| `DEFAULT_BAUDRATE` | `115200` | 串口 8N1 默认波特率 |
| `LIMIT_LINEAR_MPS` / `LIMIT_ANGULAR_RPS` | `1.5` / `2.0` | 速度限幅（固件 / 仿真器强制） |
| `LIMIT_SUSPENSION_MIN_MM` / `MAX_MM` | `20.0` / `120.0` | 悬挂目标限幅（mm） |
| `COMMAND_TIMEOUT_S` | `0.5` | 链路口令超时（500 ms 看门狗） |

### 消息与负载

| TYPE | 名称 | 负载长度 | Python 类 | 字段（物理单位） |
|---:|---|---:|---|---|
| `0x01` | HELLO | 8 | `Hello` | `protocol_version, robot_class, fw_major, fw_minor, fw_patch, capabilities, max_payload` |
| `0x02` | TELEMETRY | 38 | `Telemetry` | `timestamp_ms, pitch_deg, roll_deg, yaw_rate_dps, suspension_mm[4], battery_mv, temperature_c, humidity_pct, gas_ppm, wheel_rpm[4], mode, fault_flags, link_rssi_dbm, reserved` |
| `0x03` | HEARTBEAT | 4 | `Heartbeat` | `uptime_ms` |
| `0x04` | COMMAND | 18 | `Command` | `mode_target, command_flags, linear_mps, angular_rps, pitch_target_deg, roll_target_deg, suspension_target_mm[4]` |
| `0x05` | ACK | 3 | `Ack` | `acked_seq, status, detail` |
| `0x06` | EVENT | 7 | `Event` | `level, code, value` |

四个悬挂 / 四个轮速的顺序恒为 **FL, FR, RL, RR**（`WHEEL_ORDER`）。

### 物理缩放（编码 `物理值 → 整数`，解码反之）

| 字段 | 单位 | LSB | 编码常量 |
|---|---|---:|---|
| `pitch_deg`, `roll_deg`, `pitch_target_deg`, `roll_target_deg` | ° | 0.01 | `PITCH_DEG_PER_LSB = 0.01` |
| `yaw_rate_dps` | °/s | 0.1 | `YAW_RATE_DPS_PER_LSB = 0.1` |
| `suspension_mm`, `suspension_target_mm` | mm | 0.1 | `SUSPENSION_MM_PER_LSB = 0.1` |
| `battery_mv` | mV | 1 | — |
| `temperature_c` | °C | 0.01 | `TEMPERATURE_C_PER_LSB = 0.01` |
| `humidity_pct` | %RH | 0.01 | `HUMIDITY_PCT_PER_LSB = 0.01` |
| `gas_ppm` | ppm | 0.1 | `GAS_PPM_PER_LSB = 0.1` |
| `wheel_rpm` | rpm | 1 | — |
| `linear_mps` | m/s | 0.001 | `LINEAR_MPS_PER_LSB = 0.001` |
| `angular_rps` | rad/s | 0.001 | `ANGULAR_RPS_PER_LSB = 0.001` |

规格示例已写入测试向量：`25.50 °C → F6 09`、`-1.25° → 83 FF`、`0.500 m/s → F4 01`。
编码时对物理值乘缩放系数并四舍五入（`round`）到整数；超出存储类型范围（如温度超出 `±327.67 °C`、`linear_mps` 超出 `±32.767 m/s`）抛出 `ValueError`。**安全限幅由机器人（固件 / 仿真器）执行**，协议编解码层只做存储范围检查。

### 枚举 / 标志位

```python
class MsgType(IntEnum):    HELLO=1; TELEMETRY=2; HEARTBEAT=3; COMMAND=4; ACK=5; EVENT=6
class Mode(IntEnum):       IDLE=0; MANUAL=1; AUTO=2; ESTOP=3
class CommandFlags(IntFlag):
    ARM = 1 << 0; CLEAR_FAULTS = 1 << 1; CLEAR_ESTOP = 1 << 2
class FaultFlag(IntFlag):
    IMU = 1 << 0; MOTOR_OVERCURRENT = 1 << 1; OVERTEMP = 1 << 2; GAS = 1 << 3
    LINK_TIMEOUT = 1 << 4; TILT = 1 << 5; WATCHDOG = 1 << 6; SUSPENSION = 1 << 7
class EventCode(IntEnum):
    OVERTEMP=1; GAS=2; TILT=3; LINK_TIMEOUT=4; ESTOP=5; MOTOR_OVERCURRENT=6; BATTERY_LOW=7
class EventLevel(IntEnum):  INFO=0; WARNING=1; ERROR=2
class AckStatus(IntEnum):   OK=0; BUSY=1; ESTOP_ACTIVE=2; INVALID=3; FAULT=4
class Capability(IntFlag):
    CAN_MOTOR_BUS=1; IMU=2; ENVIRONMENT=4; SUSPENSION_PWM=8; WIFI_ESP32_LINK=16
```

仿真器 / 固件使用的 ACK `detail` 约定：
- `OK`：`0`；
- `ESTOP_ACTIVE`：`0`；
- `INVALID`：`1` = `mode_target` 非法；`2` = MANUAL/AUTO 未带 `arm` 位；
- `FAULT`：`detail = fault_flags`（8 位故障字；若仅电池欠压这一无对应故障位的阻断条件成立则为 `0`）。

### 安全语义（仿真器与固件一致实现）

1. 上电 / 复位默认 `IDLE` 且未使能；未 `ARM` 时无论收到什么速度或高度目标都不动。
2. `arm` 位是电平触发：已使能期间**每一条** COMMAND 都必须携带 `arm`；缺少即退回 `IDLE` 并撤销使能。MANUAL/AUTO 缺 `arm` 回 `INVALID(2)`。
3. `mode_target = ESTOP(3)` 优先级最高：锁存急停、零速、发 EVENT `0x0005`；解除急停后仍为 `IDLE` 且未使能，必须重新 ARM。`clear_estop` 可与 ARM 位同帧（ESTOP 目标仍然优先）。
4. 任意 CRC 合法的 COMMAND 都会刷新 500 ms 链路定时器；已使能状态下超过 500 ms 未收到 COMMAND：目标速度清零、撤销使能、回 `IDLE`、锁存故障位 4、发 EVENT `0x0004`（`value` 为超时毫秒数）。再次使能需 `clear_faults + arm`。
5. 超温 / 气体 / 倾角 / 电池欠压 / 注入故障等会锁存故障位并立即撤销使能；`clear_faults` 清除锁存，但**仍然存在的物理超限条件会在同一轮立即重新锁存**并再次阻止 ARM。
6. 线速度 clamp ±1.5 m/s、角速度 ±2.0 rad/s、悬挂 20–120 mm、俯仰/横滚目标 ±15° 都由机器人侧执行。
7. 收到合法 EVENT 帧的 `value` 为触发时刻的原始缩放值：超温 `0.01 °C`、气体 `0.1 ppm`、倾角 `0.01°`、超时 `ms`、电机过流 `mA`、电池欠压 `mV`、急停 `0`。

## 3. API 参考

### 帧级函数

| 函数 | 说明 |
|---|---|
| `crc16_ccitt_false(data) -> int` / `crc16` | 计算 CRC-16/CCITT-FALSE |
| `encode_frame(msg_type, seq, payload) -> bytes` | 低层组帧；只检查 `seq/type ∈ 0..255`、`len(payload) ≤ 128`，允许构造非法 type / 错误长度用于负向测试 |
| `encode_message(message, seq) -> bytes` | 将 dataclass 消息编码为完整帧 |
| `decode_frame(raw) -> Frame` | 校验前导 / 版本 / 类型 / 长度 / CRC，返回 `Frame(msg_type, seq, payload, raw)` |
| `decode_payload(msg_type, payload) -> Message` | 仅解码负载（校验类型与长度） |
| `decode_message(raw) -> Message` | `decode_frame(raw).decode()` |
| `Frame.decode()` | 负载解码为对应 dataclass |
| `message_to_dict(message) -> dict` | 转普通 dict（测试向量 / JSON 用） |

异常（均继承 `proto.ProtocolError(ValueError)`，类属性 `code` 用于向量断言）：

| 异常 | `.code` | 触发条件 |
|---|---|---|
| `BadPreambleError` | `bad_preamble` | 前两字节不是 `AA 55` 或帧过短 |
| `UnsupportedVersionError` | `bad_version` | `VERSION != 1` |
| `UnknownMessageTypeError` | `bad_type` | 未知 TYPE |
| `FrameLengthError` | `bad_length` | 帧太短/截断、`LEN > 128`、`LEN` 与类型固定长度不符、整帧长度与头部不符 |
| `CrcError` | `bad_crc` | CRC 不匹配 |

### 消息 dataclass

每个类都有默认值、`TYPE` / `PAYLOAD_SIZE` 类属性、`encode_payload()` 和 `decode_payload(payload)` 类方法。字段名采用工程单位（`_deg` / `_mm` / `_mps` / `_rps` / `_ppm` / `_mv` / `_c` / `_pct`），解码后已乘回 LSB 物理单位（`Telemetry.suspension_mm` 为 4 个 `float`，`wheel_rpm` 为 4 个 `int`）。`Command` 另有只读属性 `arm`、`clear_faults`、`clear_estop`。

### StreamParser

- `feed(data: bytes) -> list[Frame]`：增量喂入任意切片；返回本次完成的合法帧。
- 内部维护缓冲：无前导时丢弃垃圾（仅保留末尾可能属于下一帧的 `0xAA`）；候选帧头 / 负载不完整时等待后续字节。
- 任一候选帧校验失败（版本 / 类型 / 长度 / CRC）时**只丢弃该候选首字节**并从下一字节重新寻找 `AA 55`；因此候选内部嵌套的真实帧不会丢失。
- `pending_bytes`：当前缓冲的未完成字节；`reset()` 清空；`stats` 为 `ParserStats`：
  - `bytes_fed`, `frames_ok`, `bad_crc`, `bad_version`, `bad_type`, `bad_length`, `dropped_bytes`, `garbage_bytes`, `errors`（后四类错误之和）。
  - `stats.as_dict()` 可直接用于日志 / 测试。

## 4. 测试向量（`test_vectors.json`）

由 `tests/make_test_vectors.py` 生成（从仓库根运行 `python tests/make_test_vectors.py` 可在实现变更后重生成并打印完整帧）。JSON 结构：

```jsonc
{
  "format": "pigbear-test-vectors-v1",
  "crc16": {
    "algorithm": "CRC-16/CCITT-FALSE", "poly": "0x1021", "init": "0xFFFF", "xorout": "0x0000",
    "check_ascii": "123456789", "check": "0x29B1", "check_int": 10673,
    "vectors": [ {"input_ascii": "...", "input_hex": "...", "crc": "0x....", "crc_int": 0} ]
  },
  "frames": {                       // 完整帧 + 字段
    "hello"|"heartbeat"|"telemetry"|"command"|"ack"|"event": {
      "type": 1, "type_name": "HELLO", "seq": 0, "payload_len": 8,
      "payload_hex": "...", "frame_hex": "...", "fields": { /* 物理单位字段 + type */ }
    }
  },
  "frame_hex": { "hello": "...", ... },     // 便捷扁平映射
  "negative_frames": [                       // 用 decode_frame 应抛对应 .code
    {"name": "bad_crc"|"bad_version"|"bad_type"|"bad_length_too_large"|"bad_length_mismatch"|"bad_preamble"|"truncated",
     "description": "...", "frame_hex": "...", "expected_error": "bad_crc"|...}
  ],
  "stream_cases": [                          // 分片喂入 StreamParser 的期望
    {"name": "...", "description": "...", "chunks_hex": ["...", "..."],
     "expected_frames_hex": ["..."],
     "expected_stats": {"frames_ok": 1, "bad_crc": 0, "bad_version": 0, "bad_type": 0,
                        "bad_length": 0, "garbage_bytes": 4, "dropped_bytes": 0}}
  ]
}
```

规范帧（与固件 `firmware/tests/test_firmware.c` 的 `test_host_canonical_vectors` 逐字节对拍）：

| 名称 | SEQ | 完整帧 hex |
|---|---:|---|
| HELLO（fw 0.3.0, caps 0x001F, max_payload 128） | 0 | `AA550101000801010003001F00808099` |
| HEARTBEAT（uptime_ms=123456） | 1 | `AA550103010440E2010035F1` |
| TELEMETRY（见 JSON fields） | 2 | `AA550102022640E2010083FF32007B005802590256025A027030F609B8157B000A00F6FF0A00F6FF0100000038CD` |
| COMMAND（MANUAL+ARM, 0.5 m/s, -0.25 rad/s, pitch 2°, roll -1.5°, susp 60/65/55/60） | 7 | `AA55010407120101F40106FFC8006AFF58028A022602580212F5` |
| ACK（acked_seq=7, OK） | 3 | `AA550105030307000030FA` |
| EVENT（level 2 error, code 1, value 8500） | 4 | `AA550106040702010034210000A356` |

流式恢复向量覆盖 6 个场景：垃圾前导 + 帧中间分片、逐字节粘包 3 帧、坏 CRC 帧夹在两好帧之间、坏版本 + 未知类型 + 错长度后恢复、伪前导 `AA 55` 重同步、截断假帧头之后的真实帧恢复。

负向向量：2 个 CRC 翻转帧、CRC 合法但 VERSION=2、未知 TYPE=0x7F、`LEN=200`、HELLO `LEN=7`、首字节非 `0xAA`、截断帧。

## 5. 测试

```powershell
cd pig-bear-robotz-repro
C:\ProgramData\anaconda3\python.exe -m pytest tests/test_protocol.py -q
```

协议层测试覆盖 CRC（含独立按位参考实现对拍）、标准向量、全部消息往返与极值、缩放示例、编码校验异常、负向帧、流式解析所有切分点 / 随机切片 / 逐字节 / 重同步统计。整个仓库的测试结果见 [docs/simulation.md](../docs/simulation.md) 与 [docs/host.md](../docs/host.md)。
