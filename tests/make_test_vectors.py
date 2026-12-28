"""Generate protocol/test_vectors.json from the reference Python implementation.

Run from the repository root::

    python tests/make_test_vectors.py
"""

from __future__ import annotations

import json
import struct
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
for _p in (str(REPO), str(REPO / "protocol")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pigbear_protocol as proto  # noqa: E402


def _payload_frame(version: int, msg_type: int, seq: int, payload: bytes) -> bytes:
    """Build a frame with an arbitrary VERSION byte (for negative vectors)."""
    body = bytes((version, msg_type, seq, len(payload))) + payload
    crc = proto.crc16_ccitt_false(body)
    return proto.PREAMBLE + body + struct.pack("<H", crc)


def _frame_entry(message: proto.Message, seq: int) -> dict:
    payload = message.encode_payload()
    frame = proto.encode_message(message, seq)
    decoded = proto.decode_message(frame)
    # Round-trip must be stable for the vector values.
    assert proto.encode_message(decoded, seq) == frame, f"round-trip mismatch for {type(message).__name__}"
    return {
        "type": int(type(message).TYPE),
        "type_name": type(message).__name__.upper(),
        "seq": seq,
        "payload_len": len(payload),
        "payload_hex": payload.hex(),
        "frame_hex": frame.hex(),
        "fields": proto.message_to_dict(message),
    }


def build_vectors() -> dict:
    # ---- CRC vectors -----------------------------------------------------
    crc_inputs = [b"", b"123456789", b"A", bytes(range(16))]
    crc_vectors = []
    for data in crc_inputs:
        value = proto.crc16_ccitt_false(data)
        crc_vectors.append(
            {
                "input_ascii": data.decode("ascii") if all(32 <= b < 127 for b in data) else "",
                "input_hex": data.hex(),
                "crc": f"0x{value:04X}",
                "crc_int": value,
            }
        )
    assert proto.crc16_ccitt_false(b"123456789") == 0x29B1

    # ---- canonical complete frames --------------------------------------
    hello = proto.Hello(
        protocol_version=1,
        robot_class=1,
        fw_major=0,
        fw_minor=3,
        fw_patch=0,
        capabilities=0x001F,
        max_payload=128,
    )
    heartbeat = proto.Heartbeat(uptime_ms=123456)
    telemetry = proto.Telemetry(
        timestamp_ms=123456,
        pitch_deg=-1.25,
        roll_deg=0.5,
        yaw_rate_dps=12.3,
        suspension_mm=[60.0, 60.1, 59.8, 60.2],
        battery_mv=12400,
        temperature_c=25.5,
        humidity_pct=55.6,
        gas_ppm=12.3,
        wheel_rpm=[10, -10, 10, -10],
        mode=1,
        fault_flags=0,
        link_rssi_dbm=0,
        reserved=0,
    )
    command = proto.Command(
        mode_target=1,
        command_flags=1,
        linear_mps=0.5,
        angular_rps=-0.25,
        pitch_target_deg=2.0,
        roll_target_deg=-1.5,
        suspension_target_mm=[60.0, 65.0, 55.0, 60.0],
    )
    ack = proto.Ack(acked_seq=7, status=0, detail=0)
    event = proto.Event(level=2, code=0x0001, value=8500)

    frames = {
        "hello": _frame_entry(hello, 0),
        "heartbeat": _frame_entry(heartbeat, 1),
        "telemetry": _frame_entry(telemetry, 2),
        "command": _frame_entry(command, 7),
        "ack": _frame_entry(ack, 3),
        "event": _frame_entry(event, 4),
    }

    # Scale sanity values required by SPEC section 3 appear in payload bytes:
    telemetry_payload = bytes.fromhex(frames["telemetry"]["payload_hex"])
    assert telemetry_payload[20:22] == bytes.fromhex("F609"), "25.50 C must encode as F6 09"
    assert telemetry_payload[4:6] == bytes.fromhex("83FF"), "-1.25 deg must encode as 83 FF"
    command_payload = bytes.fromhex(frames["command"]["payload_hex"])
    assert command_payload[2:4] == bytes.fromhex("F401"), "0.500 m/s must encode as F4 01"

    good_hb = bytes.fromhex(frames["heartbeat"]["frame_hex"])
    good_tel = bytes.fromhex(frames["telemetry"]["frame_hex"])
    good_hello = bytes.fromhex(frames["hello"]["frame_hex"])

    # ---- negative frames (for decode_frame) -----------------------------
    bad_crc = bytearray(good_tel)
    bad_crc[-1] ^= 0x01
    bad_crc = bytes(bad_crc)

    bad_version = _payload_frame(version=2, msg_type=int(proto.MsgType.HEARTBEAT), seq=9, payload=heartbeat.encode_payload())
    bad_type = _payload_frame(version=1, msg_type=0x7F, seq=9, payload=b"")
    # LEN=200 in header, 10 payload bytes -> LEN > MAX_PAYLOAD
    too_long_payload = bytes(range(10))
    body = bytes((1, int(proto.MsgType.TELEMETRY), 9, 200)) + too_long_payload
    bad_length_large = proto.PREAMBLE + body + struct.pack("<H", proto.crc16_ccitt_false(body))
    # HELLO with LEN=7 instead of 8
    mismatch_payload = hello.encode_payload()[:7]
    bad_length_mismatch = _payload_frame(1, int(proto.MsgType.HELLO), 9, mismatch_payload)
    bad_preamble = b"\xAB" + good_hb[1:]
    truncated = good_tel[:20]

    negative_frames = [
        {
            "name": "bad_crc",
            "description": "TELEMETRY frame with the low CRC byte flipped (XOR 0x01)",
            "frame_hex": bad_crc.hex(),
            "expected_error": "bad_crc",
        },
        {
            "name": "bad_version",
            "description": "CRC-valid frame whose VERSION byte is 0x02 instead of 0x01",
            "frame_hex": bad_version.hex(),
            "expected_error": "bad_version",
        },
        {
            "name": "bad_type",
            "description": "CRC-valid frame with unknown TYPE 0x7F",
            "frame_hex": bad_type.hex(),
            "expected_error": "bad_type",
        },
        {
            "name": "bad_length_too_large",
            "description": "TELEMETRY header declares LEN=200 (> MAX_PAYLOAD 128)",
            "frame_hex": bad_length_large.hex(),
            "expected_error": "bad_length",
        },
        {
            "name": "bad_length_mismatch",
            "description": "HELLO payload is 7 bytes but HELLO requires LEN=8",
            "frame_hex": bad_length_mismatch.hex(),
            "expected_error": "bad_length",
        },
        {
            "name": "bad_preamble",
            "description": "First preamble byte changed from 0xAA to 0xAB",
            "frame_hex": bad_preamble.hex(),
            "expected_error": "bad_preamble",
        },
        {
            "name": "truncated",
            "description": "TELEMETRY frame cut after 20 bytes",
            "frame_hex": truncated.hex(),
            "expected_error": "bad_length",
        },
    ]

    # ---- stream parser cases --------------------------------------------
    stream_cases = []

    # 1) garbage before a frame that is split in the middle
    garbage = bytes.fromhex("DEADBEEF")
    cut = len(good_tel) // 2
    stream_cases.append(
        {
            "name": "garbage_then_split_frame",
            "description": "4 garbage bytes (no AA 55) precede a TELEMETRY frame split across two chunks; recovered",
            "chunks_hex": [(garbage + good_tel[:cut]).hex(), good_tel[cut:].hex()],
            "expected_frames_hex": [good_tel.hex()],
            "expected_stats": {
                "frames_ok": 1,
                "bad_crc": 0,
                "bad_version": 0,
                "bad_type": 0,
                "bad_length": 0,
                "garbage_bytes": 4,
                "dropped_bytes": 0,
            },
        }
    )

    # 2) three sticky frames fed one byte at a time
    sticky = good_hello + good_hb + good_tel
    stream_cases.append(
        {
            "name": "byte_by_byte_sticky_frames",
            "description": "HELLO + HEARTBEAT + TELEMETRY glued together, fed one byte per call",
            "chunks_hex": [f"{b:02x}" for b in sticky],
            "expected_frames_hex": [good_hello.hex(), good_hb.hex(), good_tel.hex()],
            "expected_stats": {
                "frames_ok": 3,
                "bad_crc": 0,
                "bad_version": 0,
                "bad_type": 0,
                "bad_length": 0,
                "garbage_bytes": 0,
                "dropped_bytes": 0,
            },
        }
    )

    # 3) corrupt frame between two good frames
    good_cmd = bytes.fromhex(frames["command"]["frame_hex"])
    corrupt_tel = bytearray(good_tel)
    corrupt_tel[-1] ^= 0x01
    corrupt_tel = bytes(corrupt_tel)
    assert proto.PREAMBLE not in corrupt_tel[1:], "test vector assumption: no nested preamble in corrupt frame"
    assert proto.PREAMBLE not in good_hb[1:] and proto.PREAMBLE not in good_cmd[1:]
    mixed = good_hb + corrupt_tel + good_cmd
    stream_cases.append(
        {
            "name": "corrupt_frame_between_good_frames",
            "description": "HEARTBEAT + TELEMETRY(bad CRC) + COMMAND in one write; bad frame rejected, both good frames recovered",
            "chunks_hex": [mixed[:len(good_hb) + 10].hex(), mixed[len(good_hb) + 10:].hex()],
            "expected_frames_hex": [good_hb.hex(), good_cmd.hex()],
            "expected_stats": {
                "frames_ok": 2,
                "bad_crc": 1,
                "bad_version": 0,
                "bad_type": 0,
                "bad_length": 0,
                "garbage_bytes": len(corrupt_tel) - 1,
                "dropped_bytes": 1,
            },
        }
    )

    # 4) bad version / bad type / bad length frames then a good one
    for b in (bad_version, bad_type, bad_length_mismatch):
        assert proto.PREAMBLE not in b[1:], "test vector assumption: no nested preamble inside bad frame"
    mixed_bad = bad_version + bad_type + bad_length_mismatch + good_hb
    stream_cases.append(
        {
            "name": "bad_header_fields_then_good",
            "description": "bad VERSION + unknown TYPE + wrong LEN (all CRC-valid) followed by a good HEARTBEAT",
            "chunks_hex": [mixed_bad.hex()],
            "expected_frames_hex": [good_hb.hex()],
            "expected_stats": {
                "frames_ok": 1,
                "bad_crc": 0,
                "bad_version": 1,
                "bad_type": 1,
                "bad_length": 1,
                "garbage_bytes": (len(bad_version) - 1) + (len(bad_type) - 1) + (len(bad_length_mismatch) - 1),
                "dropped_bytes": 3,
            },
        }
    )

    # 5) nested / garbage pseudo preamble
    nested = b"\x00\xAA\x55\x99\x99" + good_tel
    stream_cases.append(
        {
            "name": "nested_pseudo_preamble_resync",
            "description": "garbage 00 AA 55 99 99 before a good TELEMETRY; parser resynchronises on the real AA 55",
            "chunks_hex": [nested[:9].hex(), nested[9:].hex()],
            "expected_frames_hex": [good_tel.hex()],
            "expected_stats": {
                "frames_ok": 1,
                "bad_crc": 0,
                "bad_version": 1,
                "bad_type": 0,
                "bad_length": 0,
                "garbage_bytes": 4,
                "dropped_bytes": 1,
            },
        }
    )

    # 6) truncated / bogus candidate followed by a real frame and padding
    fake_header = bytes((0xAA, 0x55, 0x01, int(proto.MsgType.TELEMETRY), 0x00, 38))
    padding = b"\x00" * 40
    resync_data = fake_header + good_hb + padding
    stream_cases.append(
        {
            "name": "false_header_then_real_frame_resync",
            "description": "truncated fake TELEMETRY header + real HEARTBEAT + 40 zero bytes; first candidate fails CRC, real frame recovered",
            "chunks_hex": [resync_data[:12].hex(), resync_data[12:].hex()],
            "expected_frames_hex": [good_hb.hex()],
            "expected_stats": {
                "frames_ok": 1,
                "bad_crc": 1,
                "bad_version": 0,
                "bad_type": 0,
                "bad_length": 0,
                "garbage_bytes": 5 + 40,
                "dropped_bytes": 1,
            },
        }
    )

    vectors = {
        "format": "pigbear-test-vectors-v1",
        "protocol": "PigBear Link Protocol v1",
        "generated_by": "tests/make_test_vectors.py using protocol/pigbear_protocol.py",
        "endianness": "little",
        "frame_layout": "AA 55 | VERSION(1) | TYPE(1) | SEQ(1) | LEN(1) | PAYLOAD(LEN) | CRC16(2 little, CCITT-FALSE over VERSION..PAYLOAD)",
        "limits": {"max_payload": 128, "protocol_version": 1, "command_timeout_ms": 500},
        "crc16": {
            "algorithm": "CRC-16/CCITT-FALSE",
            "poly": "0x1021",
            "init": "0xFFFF",
            "refin": False,
            "refout": False,
            "xorout": "0x0000",
            "check_ascii": "123456789",
            "check_ascii_hex": b"123456789".hex(),
            "check": "0x29B1",
            "check_int": 0x29B1,
            "vectors": crc_vectors,
        },
        "frames": frames,
        "frame_hex": {name: entry["frame_hex"] for name, entry in frames.items()},
        "negative_frames": negative_frames,
        "stream_cases": stream_cases,
    }
    return vectors


def main() -> int:
    vectors = build_vectors()
    out = REPO / "protocol" / "test_vectors.json"
    out.write_text(json.dumps(vectors, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {out} ({out.stat().st_size} bytes)")
    for name, entry in vectors["frames"].items():
        print(f"{name:10s} seq={entry['seq']:3d} frame={entry['frame_hex'].upper()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
