"""PigBear Link Protocol v1 -- reference Python implementation (pure stdlib).

Wire format (all multi-byte integers little-endian)::

    AA 55 | VERSION(1) | TYPE(1) | SEQ(1) | LEN(1) | PAYLOAD(LEN) | CRC16(2, little)
             \\---------------- CRC-16/CCITT-FALSE coverage ----------------/
             (VERSION, TYPE, SEQ, LEN and PAYLOAD; the AA 55 preamble is excluded)

CRC-16/CCITT-FALSE parameters: poly=0x1021, init=0xFFFF, refin=false,
refout=false, xorout=0x0000.  ``crc16_ccitt_false(b"123456789") == 0x29B1``.

This module is the interface reference for both the sim/ host side and the C
firmware (``firmware/src/protocol.c``).  It intentionally depends only on the
Python standard library so it can be imported by tests, simulators and GUIs
without pulling in GUI or numerics packages.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field, fields
from enum import IntEnum, IntFlag
from typing import Any, ClassVar, Dict, Iterable, List, Optional, Tuple, Type, Union

# --------------------------------------------------------------------------- #
# Protocol constants
# --------------------------------------------------------------------------- #

PREAMBLE = b"\xAA\x55"
PREAMBLE0 = 0xAA
PREAMBLE1 = 0x55
PROTOCOL_VERSION = 1
MAX_PAYLOAD = 128
HEADER_SIZE = 6  # AA 55 VERSION TYPE SEQ LEN
CRC_SIZE = 2
MIN_FRAME_SIZE = HEADER_SIZE + CRC_SIZE
MAX_FRAME_SIZE = HEADER_SIZE + MAX_PAYLOAD + CRC_SIZE
DEFAULT_TCP_PORT = 8765
DEFAULT_BAUDRATE = 115200

ROBOT_CLASS_DIFF_4W_ACTIVE_SUSPENSION = 1

# CRC-16/CCITT-FALSE parameters
CRC_POLY = 0x1021
CRC_INIT = 0xFFFF
CRC_XOROUT = 0x0000

# Physical scaling: one LSB in physical units.
PITCH_DEG_PER_LSB = 0.01          # i16, 0.01 deg
ROLL_DEG_PER_LSB = 0.01           # i16, 0.01 deg
YAW_RATE_DPS_PER_LSB = 0.1        # i16, 0.1 deg/s
SUSPENSION_MM_PER_LSB = 0.1       # u16, 0.1 mm
TEMPERATURE_C_PER_LSB = 0.01      # i16, 0.01 deg C
HUMIDITY_PCT_PER_LSB = 0.01       # u16, 0.01 %RH
GAS_PPM_PER_LSB = 0.1             # u16, 0.1 ppm
LINEAR_MPS_PER_LSB = 0.001        # i16, 0.001 m/s
ANGULAR_RPS_PER_LSB = 0.001       # i16, 0.001 rad/s

# Inverse scaling (physical value -> LSB count), offered for callers that build
# frames by hand.  Message classes below already apply these.
PITCH_LSB_PER_DEG = 100
ROLL_LSB_PER_DEG = 100
YAW_RATE_LSB_PER_DPS = 10
SUSPENSION_LSB_PER_MM = 10
TEMPERATURE_LSB_PER_C = 100
HUMIDITY_LSB_PER_PCT = 100
GAS_LSB_PER_PPM = 10
LINEAR_LSB_PER_MPS = 1000
ANGULAR_LSB_PER_RPS = 1000

# Safety limits declared by SPEC.md (enforced by firmware / simulator).
LIMIT_LINEAR_MPS = 1.5
LIMIT_ANGULAR_RPS = 2.0
LIMIT_SUSPENSION_MIN_MM = 20.0
LIMIT_SUSPENSION_MAX_MM = 120.0
COMMAND_TIMEOUT_S = 0.5

WHEEL_ORDER = ("FL", "FR", "RL", "RR")


# --------------------------------------------------------------------------- #
# Enumerations / flags
# --------------------------------------------------------------------------- #

class MsgType(IntEnum):
    HELLO = 0x01
    TELEMETRY = 0x02
    HEARTBEAT = 0x03
    COMMAND = 0x04
    ACK = 0x05
    EVENT = 0x06


class Mode(IntEnum):
    IDLE = 0
    MANUAL = 1
    AUTO = 2
    ESTOP = 3


class CommandFlags(IntFlag):
    ARM = 1 << 0
    CLEAR_FAULTS = 1 << 1
    CLEAR_ESTOP = 1 << 2


class FaultFlag(IntFlag):
    IMU = 1 << 0
    MOTOR_OVERCURRENT = 1 << 1
    OVERTEMP = 1 << 2
    GAS = 1 << 3
    LINK_TIMEOUT = 1 << 4
    TILT = 1 << 5
    WATCHDOG = 1 << 6
    SUSPENSION = 1 << 7


class EventCode(IntEnum):
    OVERTEMP = 0x0001
    GAS = 0x0002
    TILT = 0x0003
    LINK_TIMEOUT = 0x0004
    ESTOP = 0x0005
    MOTOR_OVERCURRENT = 0x0006
    BATTERY_LOW = 0x0007


class EventLevel(IntEnum):
    INFO = 0
    WARNING = 1
    ERROR = 2


class AckStatus(IntEnum):
    OK = 0
    BUSY = 1
    ESTOP_ACTIVE = 2
    INVALID = 3
    FAULT = 4


class Capability(IntFlag):
    CAN_MOTOR_BUS = 1 << 0
    IMU = 1 << 1
    ENVIRONMENT = 1 << 2
    SUSPENSION_PWM = 1 << 3
    WIFI_ESP32_LINK = 1 << 4


# ACK detail codes used by the reference simulator (status-dependent).
ACK_DETAIL_OK = 0
ACK_DETAIL_INVALID_MODE = 1
ACK_DETAIL_MODE_REQUIRES_ARM = 2
ACK_DETAIL_ESTOP_CLEARED = 1


# --------------------------------------------------------------------------- #
# Exceptions
# --------------------------------------------------------------------------- #

class ProtocolError(ValueError):
    """Base class for all protocol validation errors."""

    code: ClassVar[str] = "protocol_error"


class BadPreambleError(ProtocolError):
    code = "bad_preamble"


class UnsupportedVersionError(ProtocolError):
    code = "bad_version"


class UnknownMessageTypeError(ProtocolError):
    code = "bad_type"


class FrameLengthError(ProtocolError):
    """Wrong frame size, LEN > 128, truncated frame or payload-length mismatch."""

    code = "bad_length"


class CrcError(ProtocolError):
    code = "bad_crc"


# --------------------------------------------------------------------------- #
# CRC-16/CCITT-FALSE
# --------------------------------------------------------------------------- #

def _build_crc_table() -> Tuple[int, ...]:
    table: List[int] = []
    for byte in range(256):
        crc = byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ CRC_POLY) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
        table.append(crc)
    return tuple(table)


_CRC_TABLE = _build_crc_table()


def crc16_ccitt_false(data: Iterable[int]) -> int:
    """Return CRC-16/CCITT-FALSE of *data* (bytes / bytearray / iterable ints)."""
    crc = CRC_INIT
    table = _CRC_TABLE
    for byte in bytes(data):
        crc = ((crc << 8) & 0xFFFF) ^ table[((crc >> 8) ^ byte) & 0xFF]
    return crc ^ CRC_XOROUT


crc16 = crc16_ccitt_false  # short alias


# --------------------------------------------------------------------------- #
# Quantisation helpers
# --------------------------------------------------------------------------- #

def _round_int(value: float, scale: float, lo: int, hi: int, field_name: str) -> int:
    """Scale a physical value, round to nearest integer and range-check it."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{field_name} must be a number, got {type(value).__name__}")
    scaled = float(value) * scale
    if scaled != scaled or scaled in (float("inf"), float("-inf")):
        raise ValueError(f"{field_name} must be finite, got {value!r}")
    quantised = int(round(scaled))
    if quantised < lo or quantised > hi:
        raise ValueError(
            f"{field_name}={value!r} out of representable range "
            f"[{lo / scale:g}, {hi / scale:g}]"
        )
    return quantised


def _as_quad(values: Iterable[float], field_name: str) -> List[float]:
    items = list(values)
    if len(items) != 4:
        raise ValueError(f"{field_name} must contain exactly 4 values, got {len(items)}")
    return items


def _u8(value: int, name: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 0xFF:
        raise ValueError(f"{name} must be an int in 0..255, got {value!r}")
    return value


# --------------------------------------------------------------------------- #
# Messages
# --------------------------------------------------------------------------- #

@dataclass
class Hello:
    """0x01 HELLO -- fixed 8-byte payload."""

    protocol_version: int = PROTOCOL_VERSION
    robot_class: int = ROBOT_CLASS_DIFF_4W_ACTIVE_SUSPENSION
    fw_major: int = 0
    fw_minor: int = 3
    fw_patch: int = 0
    capabilities: int = int(
        Capability.CAN_MOTOR_BUS
        | Capability.IMU
        | Capability.ENVIRONMENT
        | Capability.SUSPENSION_PWM
        | Capability.WIFI_ESP32_LINK
    )
    max_payload: int = MAX_PAYLOAD

    TYPE: ClassVar[int] = int(MsgType.HELLO)
    PAYLOAD_SIZE: ClassVar[int] = 8

    def encode_payload(self) -> bytes:
        for name in ("protocol_version", "robot_class", "fw_major", "fw_minor", "fw_patch", "max_payload"):
            _u8(getattr(self, name), name)
        caps = _round_int(self.capabilities, 1.0, 0, 0xFFFF, "capabilities")
        return struct.pack(
            "<BBBBBH" + "B",
            self.protocol_version,
            self.robot_class,
            self.fw_major,
            self.fw_minor,
            self.fw_patch,
            caps,
            self.max_payload,
        )

    @classmethod
    def decode_payload(cls, payload: bytes) -> "Hello":
        _require_size(cls, payload)
        pv, rc, maj, mnr, pat, caps, mp = struct.unpack("<BBBBBH" + "B", payload)
        return cls(pv, rc, maj, mnr, pat, caps, mp)


@dataclass
class Telemetry:
    """0x02 TELEMETRY -- fixed 38-byte payload (scaled physical units)."""

    timestamp_ms: int = 0
    pitch_deg: float = 0.0
    roll_deg: float = 0.0
    yaw_rate_dps: float = 0.0
    suspension_mm: List[float] = field(default_factory=lambda: [60.0, 60.0, 60.0, 60.0])
    battery_mv: int = 12000
    temperature_c: float = 25.0
    humidity_pct: float = 50.0
    gas_ppm: float = 0.0
    wheel_rpm: List[int] = field(default_factory=lambda: [0, 0, 0, 0])
    mode: int = int(Mode.IDLE)
    fault_flags: int = 0
    link_rssi_dbm: int = 0
    reserved: int = 0

    TYPE: ClassVar[int] = int(MsgType.TELEMETRY)
    PAYLOAD_SIZE: ClassVar[int] = 38

    def encode_payload(self) -> bytes:
        susp = _as_quad(self.suspension_mm, "suspension_mm")
        rpms = _as_quad(self.wheel_rpm, "wheel_rpm")
        q_susp = [_round_int(v, 10.0, 0, 0xFFFF, f"suspension_mm[{i}]") for i, v in enumerate(susp)]
        q_rpm = [_round_int(v, 1.0, -0x8000, 0x7FFF, f"wheel_rpm[{i}]") for i, v in enumerate(rpms)]
        q_temp = _round_int(self.temperature_c, 100.0, -0x8000, 0x7FFF, "temperature_c")
        q_pitch = _round_int(self.pitch_deg, 100.0, -0x8000, 0x7FFF, "pitch_deg")
        q_roll = _round_int(self.roll_deg, 100.0, -0x8000, 0x7FFF, "roll_deg")
        q_yaw = _round_int(self.yaw_rate_dps, 10.0, -0x8000, 0x7FFF, "yaw_rate_dps")
        q_batt = _round_int(self.battery_mv, 1.0, 0, 0xFFFF, "battery_mv")
        q_hum = _round_int(self.humidity_pct, 100.0, 0, 0xFFFF, "humidity_pct")
        q_gas = _round_int(self.gas_ppm, 10.0, 0, 0xFFFF, "gas_ppm")
        ts = _round_int(self.timestamp_ms, 1.0, 0, 0xFFFFFFFF, "timestamp_ms")
        return struct.pack(
            "<Ihhh4HHhHH4hBBbB",
            ts,
            q_pitch,
            q_roll,
            q_yaw,
            *q_susp,
            q_batt,
            q_temp,
            q_hum,
            q_gas,
            *q_rpm,
            _u8(int(self.mode), "mode"),
            _u8(int(self.fault_flags), "fault_flags"),
            _round_int(self.link_rssi_dbm, 1.0, -128, 127, "link_rssi_dbm"),
            _u8(int(self.reserved), "reserved"),
        )

    @classmethod
    def decode_payload(cls, payload: bytes) -> "Telemetry":
        _require_size(cls, payload)
        values = struct.unpack("<Ihhh4HHhHH4hBBbB", payload)
        return cls(
            timestamp_ms=values[0],
            pitch_deg=round(values[1] * PITCH_DEG_PER_LSB, 2),
            roll_deg=round(values[2] * ROLL_DEG_PER_LSB, 2),
            yaw_rate_dps=round(values[3] * YAW_RATE_DPS_PER_LSB, 1),
            suspension_mm=[round(v * SUSPENSION_MM_PER_LSB, 1) for v in values[4:8]],
            battery_mv=values[8],
            temperature_c=round(values[9] * TEMPERATURE_C_PER_LSB, 2),
            humidity_pct=round(values[10] * HUMIDITY_PCT_PER_LSB, 2),
            gas_ppm=round(values[11] * GAS_PPM_PER_LSB, 1),
            wheel_rpm=[values[12], values[13], values[14], values[15]],
            mode=values[16],
            fault_flags=values[17],
            link_rssi_dbm=values[18],
            reserved=values[19],
        )


@dataclass
class Heartbeat:
    """0x03 HEARTBEAT -- fixed 4-byte payload."""

    uptime_ms: int = 0

    TYPE: ClassVar[int] = int(MsgType.HEARTBEAT)
    PAYLOAD_SIZE: ClassVar[int] = 4

    def encode_payload(self) -> bytes:
        return struct.pack("<I", _round_int(self.uptime_ms, 1.0, 0, 0xFFFFFFFF, "uptime_ms"))

    @classmethod
    def decode_payload(cls, payload: bytes) -> "Heartbeat":
        _require_size(cls, payload)
        return cls(uptime_ms=struct.unpack("<I", payload)[0])


@dataclass
class Command:
    """0x04 COMMAND -- fixed 18-byte payload (scaled physical units)."""

    mode_target: int = int(Mode.IDLE)
    command_flags: int = 0
    linear_mps: float = 0.0
    angular_rps: float = 0.0
    pitch_target_deg: float = 0.0
    roll_target_deg: float = 0.0
    suspension_target_mm: List[float] = field(default_factory=lambda: [60.0, 60.0, 60.0, 60.0])

    TYPE: ClassVar[int] = int(MsgType.COMMAND)
    PAYLOAD_SIZE: ClassVar[int] = 18

    # convenience flag helpers -------------------------------------------------
    @property
    def arm(self) -> bool:
        return bool(int(self.command_flags) & int(CommandFlags.ARM))

    @property
    def clear_faults(self) -> bool:
        return bool(int(self.command_flags) & int(CommandFlags.CLEAR_FAULTS))

    @property
    def clear_estop(self) -> bool:
        return bool(int(self.command_flags) & int(CommandFlags.CLEAR_ESTOP))

    def encode_payload(self) -> bytes:
        susp = _as_quad(self.suspension_target_mm, "suspension_target_mm")
        q_susp = [_round_int(v, 10.0, 0, 0xFFFF, f"suspension_target_mm[{i}]") for i, v in enumerate(susp)]
        return struct.pack(
            "<BBhhhh4H",
            _u8(int(self.mode_target), "mode_target"),
            _u8(int(self.command_flags), "command_flags"),
            _round_int(self.linear_mps, 1000.0, -0x8000, 0x7FFF, "linear_mps"),
            _round_int(self.angular_rps, 1000.0, -0x8000, 0x7FFF, "angular_rps"),
            _round_int(self.pitch_target_deg, 100.0, -0x8000, 0x7FFF, "pitch_target_deg"),
            _round_int(self.roll_target_deg, 100.0, -0x8000, 0x7FFF, "roll_target_deg"),
            *q_susp,
        )

    @classmethod
    def decode_payload(cls, payload: bytes) -> "Command":
        _require_size(cls, payload)
        values = struct.unpack("<BBhhhh4H", payload)
        return cls(
            mode_target=values[0],
            command_flags=values[1],
            linear_mps=round(values[2] * LINEAR_MPS_PER_LSB, 3),
            angular_rps=round(values[3] * ANGULAR_RPS_PER_LSB, 3),
            pitch_target_deg=round(values[4] * PITCH_DEG_PER_LSB, 2),
            roll_target_deg=round(values[5] * ROLL_DEG_PER_LSB, 2),
            suspension_target_mm=[round(v * SUSPENSION_MM_PER_LSB, 1) for v in values[6:10]],
        )


@dataclass
class Ack:
    """0x05 ACK -- fixed 3-byte payload."""

    acked_seq: int = 0
    status: int = 0
    detail: int = 0

    TYPE: ClassVar[int] = int(MsgType.ACK)
    PAYLOAD_SIZE: ClassVar[int] = 3

    def encode_payload(self) -> bytes:
        return struct.pack("<BBB", _u8(self.acked_seq, "acked_seq"), _u8(self.status, "status"), _u8(self.detail, "detail"))

    @classmethod
    def decode_payload(cls, payload: bytes) -> "Ack":
        _require_size(cls, payload)
        a, s, d = struct.unpack("<BBB", payload)
        return cls(acked_seq=a, status=s, detail=d)


@dataclass
class Event:
    """0x06 EVENT -- fixed 7-byte payload."""

    level: int = int(EventLevel.INFO)
    code: int = 0
    value: int = 0

    TYPE: ClassVar[int] = int(MsgType.EVENT)
    PAYLOAD_SIZE: ClassVar[int] = 7

    def encode_payload(self) -> bytes:
        return struct.pack(
            "<BHi",
            _u8(self.level, "level"),
            _round_int(self.code, 1.0, 0, 0xFFFF, "code"),
            _round_int(self.value, 1.0, -0x80000000, 0x7FFFFFFF, "value"),
        )

    @classmethod
    def decode_payload(cls, payload: bytes) -> "Event":
        _require_size(cls, payload)
        level, code, value = struct.unpack("<BHi", payload)
        return cls(level=level, code=code, value=value)


Message = Union[Hello, Telemetry, Heartbeat, Command, Ack, Event]

MESSAGE_CLASSES: Dict[int, Type[Message]] = {
    int(MsgType.HELLO): Hello,
    int(MsgType.TELEMETRY): Telemetry,
    int(MsgType.HEARTBEAT): Heartbeat,
    int(MsgType.COMMAND): Command,
    int(MsgType.ACK): Ack,
    int(MsgType.EVENT): Event,
}
_CLASS_TO_TYPE: Dict[Type[Message], int] = {cls: t for t, cls in MESSAGE_CLASSES.items()}


def _require_size(cls: Type[Message], payload: bytes) -> None:
    if len(payload) != cls.PAYLOAD_SIZE:
        raise FrameLengthError(
            f"{cls.__name__} payload must be {cls.PAYLOAD_SIZE} bytes, got {len(payload)}"
        )


def _require_payload_bytes(payload: bytes) -> bytes:
    if not isinstance(payload, (bytes, bytearray, memoryview)):
        raise TypeError("payload must be bytes-like")
    return bytes(payload)


# --------------------------------------------------------------------------- #
# Frame encoding / decoding
# --------------------------------------------------------------------------- #

@dataclass(frozen=True)
class Frame:
    """One validated wire frame."""

    msg_type: int
    seq: int
    payload: bytes
    raw: bytes = field(default=b"", compare=False, repr=False)

    @property
    def type_enum(self) -> Optional[MsgType]:
        try:
            return MsgType(self.msg_type)
        except ValueError:
            return None

    def decode(self) -> Message:
        """Decode this frame's payload into its dataclass message."""
        return decode_payload(self.msg_type, self.payload)

    def __len__(self) -> int:
        return len(self.raw) if self.raw else HEADER_SIZE + len(self.payload) + CRC_SIZE


def encode_frame(msg_type: int, seq: int, payload: bytes) -> bytes:
    """Build a wire frame from raw parts.

    This is the low-level builder: it checks only the representable header
    ranges and MAX_PAYLOAD, so tests can deliberately build malformed frames
    (bad type / wrong payload length) for negative vectors.
    """
    payload = _require_payload_bytes(payload)
    if not isinstance(msg_type, int) or not 0 <= msg_type <= 0xFF:
        raise ValueError(f"msg_type must be in 0..255, got {msg_type!r}")
    if not isinstance(seq, int) or not 0 <= seq <= 0xFF:
        raise ValueError(f"seq must be in 0..255, got {seq!r}")
    if len(payload) > MAX_PAYLOAD:
        raise ValueError(f"payload is {len(payload)} bytes, maximum is {MAX_PAYLOAD}")
    body = bytes((PROTOCOL_VERSION, msg_type, seq, len(payload))) + payload
    crc = crc16_ccitt_false(body)
    return PREAMBLE + body + struct.pack("<H", crc)


def encode_message(message: Message, seq: int) -> bytes:
    """Encode a message dataclass into a complete wire frame with *seq*."""
    msg_type = _CLASS_TO_TYPE.get(type(message))
    if msg_type is None:
        raise TypeError(f"unsupported message type: {type(message).__name__}")
    payload = message.encode_payload()
    if len(payload) != type(message).PAYLOAD_SIZE:
        raise FrameLengthError(
            f"{type(message).__name__} produced {len(payload)} payload bytes, expected {type(message).PAYLOAD_SIZE}"
        )
    return encode_frame(msg_type, seq, payload)


def decode_frame(raw: bytes) -> Frame:
    """Validate one complete frame and return it, raising a ProtocolError subclass."""
    raw = bytes(raw)
    if len(raw) < 2 or raw[0] != PREAMBLE0 or raw[1] != PREAMBLE1:
        raise BadPreambleError("frame does not start with AA 55")
    if len(raw) < MIN_FRAME_SIZE:
        raise FrameLengthError(f"frame too short: {len(raw)} bytes")
    version = raw[2]
    if version != PROTOCOL_VERSION:
        raise UnsupportedVersionError(f"unsupported protocol version 0x{version:02X}")
    msg_type = raw[3]
    if msg_type not in MESSAGE_CLASSES:
        raise UnknownMessageTypeError(f"unknown message type 0x{msg_type:02X}")
    length = raw[5]
    if length > MAX_PAYLOAD:
        raise FrameLengthError(f"LEN={length} exceeds MAX_PAYLOAD={MAX_PAYLOAD}")
    expected_len = MESSAGE_CLASSES[msg_type].PAYLOAD_SIZE
    if length != expected_len:
        raise FrameLengthError(
            f"LEN={length} does not match {MESSAGE_CLASSES[msg_type].__name__} payload size {expected_len}"
        )
    total = HEADER_SIZE + length + CRC_SIZE
    if len(raw) != total:
        raise FrameLengthError(f"frame is {len(raw)} bytes, header declares {total}")
    crc_recv = raw[-2] | (raw[-1] << 8)
    crc_calc = crc16_ccitt_false(raw[2 : HEADER_SIZE + length])
    if crc_recv != crc_calc:
        raise CrcError(f"CRC mismatch: frame=0x{crc_recv:04X}, calculated=0x{crc_calc:04X}")
    return Frame(msg_type=msg_type, seq=raw[4], payload=raw[HEADER_SIZE : HEADER_SIZE + length], raw=raw)


def decode_payload(msg_type: int, payload: bytes) -> Message:
    """Decode a payload given its message type (validates type and length)."""
    payload = _require_payload_bytes(payload)
    if msg_type not in MESSAGE_CLASSES:
        raise UnknownMessageTypeError(f"unknown message type 0x{msg_type:02X}")
    cls = MESSAGE_CLASSES[msg_type]
    if len(payload) != cls.PAYLOAD_SIZE:
        raise FrameLengthError(
            f"{cls.__name__} payload must be {cls.PAYLOAD_SIZE} bytes, got {len(payload)}"
        )
    return cls.decode_payload(payload)


def decode_message(raw: bytes) -> Message:
    """Validate a complete frame and return the decoded message dataclass."""
    return decode_frame(raw).decode()


def message_to_dict(message: Message) -> Dict[str, Any]:
    """Plain-dict view (lists instead of tuples); useful for JSON/test vectors."""
    out: Dict[str, Any] = {}
    for f in fields(message):
        value = getattr(message, f.name)
        if isinstance(value, (list, tuple)):
            out[f.name] = list(value)
        else:
            out[f.name] = value
    out["type"] = _CLASS_TO_TYPE.get(type(message))
    return out


# --------------------------------------------------------------------------- #
# Stream parser
# --------------------------------------------------------------------------- #

@dataclass
class ParserStats:
    bytes_fed: int = 0
    frames_ok: int = 0
    bad_crc: int = 0
    bad_version: int = 0
    bad_type: int = 0
    bad_length: int = 0
    garbage_bytes: int = 0
    dropped_bytes: int = 0

    @property
    def errors(self) -> int:
        return self.bad_crc + self.bad_version + self.bad_type + self.bad_length

    def as_dict(self, include_bytes: bool = True) -> Dict[str, int]:
        data = {
            "frames_ok": self.frames_ok,
            "bad_crc": self.bad_crc,
            "bad_version": self.bad_version,
            "bad_type": self.bad_type,
            "bad_length": self.bad_length,
            "garbage_bytes": self.garbage_bytes,
        }
        if include_bytes:
            data["bytes_fed"] = self.bytes_fed
            data["dropped_bytes"] = self.dropped_bytes
        return data


class StreamParser:
    """Incremental parser for an arbitrary byte stream carrying PigBear frames.

    * accepts any slicing (single bytes, sticky frames, frames split mid-header
      or mid-payload);
    * skips leading / interleaved garbage and re-synchronises on the next
      ``AA 55`` after any error, dropping only one byte per failed candidate so
      a real frame nested inside the rejected bytes is not lost;
    * counts every rejection reason in :attr:`stats`.

    After an invalid candidate the parser always resumes scanning from the
    byte after the candidate's first ``0xAA``.  An incomplete trailing frame is
    buffered until the remaining bytes arrive (or another candidate is tried
    once enough bytes exist to fail CRC validation).
    """

    def __init__(self) -> None:
        self._buf = bytearray()
        self.stats = ParserStats()

    @property
    def pending_bytes(self) -> bytes:
        """Bytes currently buffered as a possibly-incomplete frame."""
        return bytes(self._buf)

    def reset(self) -> None:
        self._buf.clear()

    def feed(self, data: bytes) -> List[Frame]:
        if isinstance(data, (bytearray, memoryview)):
            data = bytes(data)
        if not isinstance(data, bytes):
            raise TypeError("StreamParser.feed expects bytes-like input")
        self.stats.bytes_fed += len(data)
        buf = self._buf
        buf.extend(data)
        out: List[Frame] = []

        while True:
            idx = buf.find(PREAMBLE)
            if idx < 0:
                keep = 1 if buf and buf[-1] == PREAMBLE0 else 0
                drop = len(buf) - keep
                if drop > 0:
                    self.stats.garbage_bytes += drop
                    del buf[:drop]
                break
            if idx > 0:
                self.stats.garbage_bytes += idx
                del buf[:idx]

            # buf now starts with AA 55
            if len(buf) < HEADER_SIZE:
                break
            version = buf[2]
            msg_type = buf[3]
            length = buf[5]

            if version != PROTOCOL_VERSION:
                self.stats.bad_version += 1
                self.stats.dropped_bytes += 1
                del buf[:1]
                continue
            if msg_type not in MESSAGE_CLASSES:
                self.stats.bad_type += 1
                self.stats.dropped_bytes += 1
                del buf[:1]
                continue
            expected_len = MESSAGE_CLASSES[msg_type].PAYLOAD_SIZE
            if length > MAX_PAYLOAD or length != expected_len:
                self.stats.bad_length += 1
                self.stats.dropped_bytes += 1
                del buf[:1]
                continue

            total = HEADER_SIZE + length + CRC_SIZE
            if len(buf) < total:
                break  # wait for more bytes

            body = bytes(buf[2 : HEADER_SIZE + length])
            crc_recv = buf[HEADER_SIZE + length] | (buf[HEADER_SIZE + length + 1] << 8)
            if crc_recv != crc16_ccitt_false(body):
                self.stats.bad_crc += 1
                self.stats.dropped_bytes += 1
                del buf[:1]
                continue

            raw = bytes(buf[:total])
            seq = buf[4]
            payload = bytes(buf[HEADER_SIZE : HEADER_SIZE + length])
            del buf[:total]
            self.stats.frames_ok += 1
            out.append(Frame(msg_type=msg_type, seq=seq, payload=payload, raw=raw))

        return out


__all__ = [
    "PREAMBLE",
    "PREAMBLE0",
    "PREAMBLE1",
    "PROTOCOL_VERSION",
    "MAX_PAYLOAD",
    "HEADER_SIZE",
    "CRC_SIZE",
    "MIN_FRAME_SIZE",
    "MAX_FRAME_SIZE",
    "DEFAULT_TCP_PORT",
    "DEFAULT_BAUDRATE",
    "ROBOT_CLASS_DIFF_4W_ACTIVE_SUSPENSION",
    "CRC_POLY",
    "CRC_INIT",
    "CRC_XOROUT",
    "PITCH_DEG_PER_LSB",
    "ROLL_DEG_PER_LSB",
    "YAW_RATE_DPS_PER_LSB",
    "SUSPENSION_MM_PER_LSB",
    "TEMPERATURE_C_PER_LSB",
    "HUMIDITY_PCT_PER_LSB",
    "GAS_PPM_PER_LSB",
    "LINEAR_MPS_PER_LSB",
    "ANGULAR_RPS_PER_LSB",
    "LIMIT_LINEAR_MPS",
    "LIMIT_ANGULAR_RPS",
    "LIMIT_SUSPENSION_MIN_MM",
    "LIMIT_SUSPENSION_MAX_MM",
    "COMMAND_TIMEOUT_S",
    "MsgType",
    "Mode",
    "CommandFlags",
    "FaultFlag",
    "EventCode",
    "EventLevel",
    "AckStatus",
    "Capability",
    "ACK_DETAIL_OK",
    "ACK_DETAIL_INVALID_MODE",
    "ACK_DETAIL_MODE_REQUIRES_ARM",
    "ACK_DETAIL_ESTOP_CLEARED",
    "ProtocolError",
    "BadPreambleError",
    "UnsupportedVersionError",
    "UnknownMessageTypeError",
    "FrameLengthError",
    "CrcError",
    "crc16_ccitt_false",
    "crc16",
    "Hello",
    "Telemetry",
    "Heartbeat",
    "Command",
    "Ack",
    "Event",
    "Message",
    "MESSAGE_CLASSES",
    "Frame",
    "encode_frame",
    "encode_message",
    "decode_frame",
    "decode_payload",
    "decode_message",
    "message_to_dict",
    "ParserStats",
    "StreamParser",
]
