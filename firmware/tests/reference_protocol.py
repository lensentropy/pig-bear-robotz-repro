#!/usr/bin/env python3
"""Independent pure-Python reference for PigBear Link Protocol v1.

Written directly from protocol/SPEC.md (not from C code, not from host/), used
by tests/run_tests.py to cross-check the C implementation frame-for-frame.
"""
from __future__ import annotations

import struct

PREAMBLE = b"\xAA\x55"
VERSION = 0x01

HELLO = 0x01
TELEMETRY = 0x02
HEARTBEAT = 0x03
COMMAND = 0x04
ACK = 0x05
EVENT = 0x06


def crc16_ccitt_false(data: bytes) -> int:
    """CRC-16/CCITT-FALSE: poly 0x1021, init 0xFFFF, no reflection, xorout 0."""
    crc = 0xFFFF
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def frame(msg_type: int, seq: int, payload: bytes) -> bytes:
    body = bytes([VERSION, msg_type, seq & 0xFF, len(payload)]) + payload
    crc = crc16_ccitt_false(body)
    return PREAMBLE + body + struct.pack("<H", crc)


def hello_payload(protocol_version: int = 1, robot_class: int = 1,
                  fw=(0, 3, 0), capabilities: int = 0x001F, max_payload: int = 128) -> bytes:
    return struct.pack("<BBBBBHB", protocol_version, robot_class, fw[0], fw[1], fw[2],
                       capabilities, max_payload)


def telemetry_payload(*, timestamp_ms: int, pitch_cdeg: int, roll_cdeg: int, yaw_rate_dcdeg: int,
                      suspension_dmm, battery_mv: int, temperature_cdeg: int, humidity_cpct: int,
                      gas_dppm: int, wheel_rpm, mode: int, fault_flags: int,
                      link_rssi_dbm: int = 0, reserved: int = 0) -> bytes:
    return struct.pack("<Ihhh4HHhHH4hBBbB",
                       timestamp_ms, pitch_cdeg, roll_cdeg, yaw_rate_dcdeg,
                       *suspension_dmm, battery_mv, temperature_cdeg, humidity_cpct,
                       gas_dppm, *wheel_rpm, mode, fault_flags, link_rssi_dbm, reserved)


def heartbeat_payload(uptime_ms: int) -> bytes:
    return struct.pack("<I", uptime_ms)


def command_payload(*, mode_target: int, command_flags: int, linear_mmps: int, angular_mrps: int,
                    pitch_cdeg: int, roll_cdeg: int, suspension_dmm) -> bytes:
    return struct.pack("<BBhhhh4H",
                       mode_target, command_flags, linear_mmps, angular_mrps,
                       pitch_cdeg, roll_cdeg, *suspension_dmm)


def ack_payload(acked_seq: int, status: int, detail: int) -> bytes:
    return struct.pack("<BBB", acked_seq & 0xFF, status & 0xFF, detail & 0xFF)


def event_payload(level: int, code: int, value: int) -> bytes:
    return struct.pack("<BHi", level, code, value)


def reference_frames() -> list[tuple[str, bytes]]:
    """Deterministic frames emitted by the C test binary (--emit-frames) and here."""
    return [
        ("HELLO", frame(HELLO, 0, hello_payload())),
        ("HEARTBEAT", frame(HEARTBEAT, 1, heartbeat_payload(300))),
        ("TELEMETRY", frame(TELEMETRY, 2, telemetry_payload(
            timestamp_ms=1000, pitch_cdeg=-125, roll_cdeg=250, yaw_rate_dcdeg=-50,
            suspension_dmm=(600, 650, 700, 750), battery_mv=11800, temperature_cdeg=2550,
            humidity_cpct=5560, gas_dppm=1234, wheel_rpm=(147, -147, 148, -148),
            mode=2, fault_flags=0x21, link_rssi_dbm=-60, reserved=0))),
        ("COMMAND", frame(COMMAND, 3, command_payload(
            mode_target=1, command_flags=0x01, linear_mmps=500, angular_mrps=-250,
            pitch_cdeg=-125, roll_cdeg=10, suspension_dmm=(600, 800, 1000, 1200)))),
        ("ACK", frame(ACK, 4, ack_payload(3, 2, 0))),
        ("EVENT", frame(EVENT, 5, event_payload(2, 0x0004, -5000))),
    ]


if __name__ == "__main__":
    assert crc16_ccitt_false(b"123456789") == 0x29B1
    for name, raw in reference_frames():
        print(f"{name:<10} len={len(raw):3d}  {raw.hex(' ').upper()}")
