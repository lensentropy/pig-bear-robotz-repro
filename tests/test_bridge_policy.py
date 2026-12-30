from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import List, Tuple

import pytest

REPO = Path(__file__).resolve().parents[1]
if str(REPO / "protocol") not in sys.path:
    sys.path.insert(0, str(REPO / "protocol"))
import pigbear_protocol as proto  # noqa: E402

ESP = REPO / "embedded" / "esp32"
CORE_H = ESP / "include" / "bridge_core.h"
MAIN_CPP = ESP / "src" / "main.cpp"
EXAMPLE_H = ESP / "include" / "bridge_config.example.h"

MSG_HELLO, MSG_TELEMETRY, MSG_HEARTBEAT = 0x01, 0x02, 0x03
MSG_COMMAND, MSG_ACK, MSG_EVENT = 0x04, 0x05, 0x06
EXPECTED_LEN = {
    MSG_HELLO: 8, MSG_TELEMETRY: 38, MSG_HEARTBEAT: 4,
    MSG_COMMAND: 18, MSG_ACK: 3, MSG_EVENT: 7,
}
MAX_FRAME = 6 + 128 + 2
TX_CAP = 2048
MODE_TELEMETRY_ONLY, MODE_ALLOW_CONTROL = 0, 1

def crc16(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc

class Gate:
    def __init__(self, mode: int):
        self.mode = mode
        self.buf = bytearray()
        self.frames_forwarded = 0
        self.commands_blocked = 0
        self.resets = 0

    def reset(self) -> None:
        self.buf.clear()
        self.resets += 1

    def feed(self, data: bytes) -> bytes:
        out = bytearray()
        for byte in data:
            if len(self.buf) >= MAX_FRAME:
                del self.buf[0]
            self.buf.append(byte)
            while self.buf:
                if self.buf[0] != 0xAA:
                    out.append(self.buf.pop(0))
                    continue
                if len(self.buf) < 2:
                    break
                if self.buf[1] != 0x55:
                    out.append(self.buf.pop(0))
                    continue
                if len(self.buf) < 6:
                    break
                ver, mtype, plen = self.buf[2], self.buf[3], self.buf[5]
                if ver != 1 or EXPECTED_LEN.get(mtype) != plen:
                    out.append(self.buf.pop(0))
                    continue
                total = 6 + plen + 2
                if len(self.buf) < total:
                    break
                wire = self.buf[6 + plen] | (self.buf[7 + plen] << 8)
                if crc16(bytes(self.buf[2:6 + plen])) != wire:
                    out.append(self.buf.pop(0))
                    continue
                if mtype == MSG_COMMAND and self.mode == MODE_TELEMETRY_ONLY:
                    self.commands_blocked += 1
                    self.buf.clear()
                    break
                out.extend(self.buf[:total])
                del self.buf[:total]
                self.frames_forwarded += 1
        return bytes(out)

class TxRing:
    def __init__(self):
        self.buf = bytearray()
        self.dropped_bytes = 0

    def clear(self) -> None:
        self.buf.clear()

    def push(self, data: bytes) -> int:
        room = TX_CAP - len(self.buf)
        accepted = min(room, len(data))
        self.buf.extend(data[:accepted])
        self.dropped_bytes += len(data) - accepted
        return accepted

    def peek(self) -> bytes:
        return bytes(self.buf)

    def consume(self, n: int) -> None:
        del self.buf[:n]

class Session:
    def __init__(self, gate_mode: int):
        self.active = False
        self.epoch = 0
        self.gate = Gate(gate_mode)
        self.tx = TxRing()

    def begin_client(self) -> bool:
        if self.active:
            return False
        self.active = True
        self.epoch += 1
        self.gate.reset()
        self.tx.clear()
        return True

    def end_client(self) -> None:
        if not self.active:
            return
        self.active = False
        self.epoch += 1
        self.gate.reset()
        self.tx.clear()

def heartbeat(seq: int = 1, uptime: int = 1234) -> bytes:
    return proto.encode_frame(MSG_HEARTBEAT, seq, proto.Heartbeat(uptime).encode_payload())

def command_arm(seq: int = 7, linear: float = 0.5) -> bytes:
    cmd = proto.Command(mode_target=proto.Mode.MANUAL, command_flags=proto.CommandFlags.ARM,
                        linear_mps=linear)
    return proto.encode_frame(MSG_COMMAND, seq, cmd.encode_payload())

def telemetry(seq: int = 2) -> bytes:
    return proto.encode_frame(MSG_TELEMETRY, seq, proto.Telemetry().encode_payload())

def hello(seq: int = 0) -> bytes:
    return proto.encode_frame(MSG_HELLO, seq, proto.Hello().encode_payload())

def decoded_types(stream: bytes) -> List[int]:
    parser = proto.StreamParser()
    return [int(frame.msg_type) for frame in parser.feed(stream)]

def test_core_constants_match_spec_and_protocol():
    core = CORE_H.read_text(encoding="utf-8")
    assert "#define PB_MSG_COMMAND 0x04u" in core
    assert "#define PB_PROTOCOL_VERSION 0x01u" in core
    assert "#define PB_MAX_PAYLOAD 128u" in core
    pairs = re.findall(r"case PB_MSG_(\w+):\s+return (\d+);", core)
    names = {"HELLO": MSG_HELLO, "TELEMETRY": MSG_TELEMETRY, "HEARTBEAT": MSG_HEARTBEAT,
             "COMMAND": MSG_COMMAND, "ACK": MSG_ACK, "EVENT": MSG_EVENT}
    assert {names[n]: int(v) for n, v in pairs} == EXPECTED_LEN
    assert "0x1021u" in core and "0xFFFFu" in core
    assert crc16(b"123456789") == 0x29B1

def test_firmware_uart_matches_bridge_config():
    board_h = (REPO / "firmware" / "include" / "board.h").read_text(encoding="utf-8")
    assert re.search(r"#define BOARD_USART1_BAUD\s+115200u", board_h)
    assert re.search(r"#define BOARD_PIN_USART1_TX\s+9u", board_h)
    assert re.search(r"#define BOARD_PIN_USART1_RX\s+10u", board_h)
    example = EXAMPLE_H.read_text(encoding="utf-8")
    assert "#define PIGBEAR_UART_BAUD 115200" in example
    assert "#define PIGBEAR_TCP_PORT 8765" in example
    main_cpp = MAIN_CPP.read_text(encoding="utf-8")
    assert "Serial1" in main_cpp and "SERIAL_8N1" in main_cpp
    assert "PIGBEAR_UART1_RX_PIN" in main_cpp and "PIGBEAR_UART1_TX_PIN" in main_cpp
    spec = (REPO / "protocol" / "SPEC.md").read_text(encoding="utf-8")
    assert "115200 8N1" in spec and "8765" in spec

def test_default_config_is_safe_and_credential_free():
    example = EXAMPLE_H.read_text(encoding="utf-8")
    assert re.search(r"^#define PIGBEAR_ALLOW_CONTROL 0$", example, re.M)
    active_boards = re.findall(r"^#define\s+(PIGBEAR_BOARD_(?:BLUE|GREEN))\b", example, re.M)
    assert len(active_boards) == 1 and active_boards[0] == "PIGBEAR_BOARD_BLUE"
    ssid = re.search(r'#define PIGBEAR_WIFI_SSID "([^"]*)"', example).group(1)
    pw = re.search(r'#define PIGBEAR_WIFI_PASS "([^"]*)"', example).group(1)
    assert ssid == "CHANGE_ME" and pw == "CHANGE_ME"
    ignored = (ESP / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "include/bridge_config.h" in [line.strip() for line in ignored]
    main_cpp = MAIN_CPP.read_text(encoding="utf-8")
    assert re.search(r'#\s+include "bridge_config\.h"', main_cpp)
    assert "Missing include/bridge_config.h" in main_cpp

def test_compile_time_board_mutex_control_flag_and_lab_warning():
    main_cpp = MAIN_CPP.read_text(encoding="utf-8")
    assert "defined(PIGBEAR_BOARD_BLUE) && defined(PIGBEAR_BOARD_GREEN)" in main_cpp
    assert "mutually exclusive" in main_cpp
    assert "#  error" in main_cpp
    assert re.search(r"#ifndef PIGBEAR_ALLOW_CONTROL\s*\n#\s+define PIGBEAR_ALLOW_CONTROL 0", main_cpp)
    assert re.search(r"#if PIGBEAR_ALLOW_CONTROL != 0\s*\n#\s+warning", main_cpp)
    warning = re.search(r"#\s+warning \"([^\"]+)\"", main_cpp).group(1)
    assert "UNENCRYPTED" in warning and "LABORATORY" in warning.upper()
    assert "never auto-arm" in warning
    assert "PB_GATE_TELEMETRY_ONLY" in main_cpp and "PB_GATE_ALLOW_CONTROL" in main_cpp

    for forbidden in ("encode_frame", "PB_MSG_COMMAND", "CommandFlags", "ARM =", "0x04u"):
        assert forbidden not in main_cpp

    assert "pb_bridge_begin_client" in main_cpp
    assert "pb_bridge_end_client" in main_cpp
    assert "incoming.stop()" in main_cpp
    assert "serviceWifi" in main_cpp and "WL_CONNECTED" in main_cpp
    assert "pb_txbuf_consume" in main_cpp and "tcpClient.write(ptr, n)" in main_cpp

def test_telemetry_only_drops_arm_command_and_forwards_other_frames():
    gate = Gate(MODE_TELEMETRY_ONLY)
    cmd = command_arm()
    stream = hello() + heartbeat() + cmd + telemetry()
    out = gate.feed(stream)
    assert cmd not in out
    assert out == hello() + heartbeat() + telemetry()
    assert gate.commands_blocked == 1
    assert gate.frames_forwarded == 3

    assert MSG_COMMAND not in decoded_types(out)

def test_gate_handles_byte_by_byte_chunks_and_noise_resync():
    gate = Gate(MODE_TELEMETRY_ONLY)
    cmd = command_arm(seq=9)
    stream = b"\x00\xAA\x11" + heartbeat(seq=4) + b"\xAA\x55junk" + cmd + b"\x55" + telemetry()
    out = bytearray()
    for i in range(0, len(stream), 1):
        out.extend(gate.feed(stream[i:i + 1]))
    assert cmd not in bytes(out)
    assert heartbeat(seq=4) in bytes(out)
    assert telemetry() in bytes(out)
    assert MSG_COMMAND not in decoded_types(bytes(out))
    assert gate.commands_blocked == 1

def test_allow_control_forwards_command_byte_identical_without_arm_injection():
    gate = Gate(MODE_ALLOW_CONTROL)
    cmd = command_arm(seq=11, linear=0.25)
    assert cmd[7] & int(proto.CommandFlags.ARM)  # fixture really carries arm bit
    out = gate.feed(b"\x00" + cmd + heartbeat())
    assert cmd in out
    assert decoded_types(out) == [MSG_COMMAND, MSG_HEARTBEAT]

    assert out.count(cmd) == 1
    assert len(out) == 1 + len(cmd) + len(heartbeat())
    assert bytes(out[1:1 + len(cmd)]) == cmd
    assert gate.commands_blocked == 0

def test_corrupt_command_and_oversize_are_rejected_by_firmware_parser():
    gate = Gate(MODE_TELEMETRY_ONLY)
    good = command_arm()
    bad_crc = bytearray(good)
    bad_crc[-1] ^= 0xFF
    oversize = bytes([0xAA, 0x55, 0x01, 0x04, 0x00, 0x81]) + b"\x00" * 10
    out = gate.feed(bytes(bad_crc) + oversize + telemetry())
    assert telemetry() in out
    assert MSG_COMMAND not in decoded_types(out)
    assert gate.commands_blocked == 0  # invalid frames are never counted as commands

def test_split_command_discarded_only_after_complete_valid_frame():
    gate = Gate(MODE_TELEMETRY_ONLY)
    cmd = command_arm()
    first = gate.feed(cmd[:-1])
    assert first == b""  # cannot decide until CRC arrives
    second = gate.feed(cmd[-1:])
    assert second == b""
    assert gate.commands_blocked == 1
    assert gate.buf == bytearray()

def test_single_client_and_disconnect_clears_pending_without_replay():
    s = Session(MODE_TELEMETRY_ONLY)
    assert s.begin_client() is True
    assert s.begin_client() is False
    assert s.epoch == 1

    cmd = command_arm()
    assert s.gate.feed(cmd[:-2]) == b""
    s.tx.push(telemetry() + b"\xAA\x55\x01")
    s.end_client()
    assert not s.active
    assert s.tx.peek() == b""
    assert s.gate.buf == bytearray()

    assert s.begin_client() is True
    assert s.epoch == 3
    assert s.tx.peek() == b""
    tail = s.gate.feed(cmd[-2:])

    assert len(tail) == 2 and MSG_COMMAND not in decoded_types(tail)
    assert s.gate.commands_blocked == 0

    assert s.gate.feed(command_arm(seq=12) + heartbeat()) == heartbeat()

def test_tx_ring_partial_writes_backpressure_and_wraparound():
    s = Session(MODE_TELEMETRY_ONLY)
    s.begin_client()
    for i in range(50):
        data = bytes([i % 256, (i * 7) % 256]) + telemetry()
        sent = s.tx.push(data)
        assert sent <= len(data)

        for _ in range(0, sent, 7):
            pending = s.tx.peek()
            chunk = pending[:7]
            assert chunk == data[_:_ + len(chunk)]
            s.tx.consume(len(chunk))

        assert len(s.tx.peek()) <= TX_CAP

    s.tx.clear()
    s.tx.push(b"\x00" * (TX_CAP - 3))
    assert s.tx.push(b"abcdef") == 3
    assert s.tx.dropped_bytes == 3
    assert len(s.tx.peek()) == TX_CAP

def test_disconnect_tx_clear_does_not_replay_to_next_client():
    s = Session(MODE_TELEMETRY_ONLY)
    s.begin_client()
    s.tx.push(telemetry() * 2)
    assert len(s.tx.peek()) > 0
    s.end_client()
    s.begin_client()
    assert s.tx.peek() == b""

    s.tx.push(heartbeat(seq=5))
    assert s.tx.peek() == heartbeat(seq=5)
