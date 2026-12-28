"""Protocol layer tests: CRC, all message codecs, vectors and stream resynchronisation."""

from __future__ import annotations

import json
import random
import struct
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
if str(REPO / "protocol") not in sys.path:
    sys.path.insert(0, str(REPO / "protocol"))

import pigbear_protocol as proto  # noqa: E402


VECTORS_PATH = REPO / "protocol" / "test_vectors.json"


@pytest.fixture(scope="module")
def vectors():
    with VECTORS_PATH.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def _bitwise_crc(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


# --------------------------------------------------------------------------- #
# CRC
# --------------------------------------------------------------------------- #

def test_crc_standard_check_vector():
    assert proto.crc16_ccitt_false(b"123456789") == 0x29B1
    assert proto.crc16(b"123456789") == 0x29B1


def test_crc_matches_bitwise_reference():
    rng = random.Random(1234)
    samples = [b"", b"\x00", b"\xff", b"A", b"123456789", bytes(range(256))]
    samples += [bytes(rng.randrange(256) for _ in range(rng.randrange(1, 160))) for _ in range(40)]
    for data in samples:
        assert proto.crc16_ccitt_false(data) == _bitwise_crc(data), data.hex()


def test_crc_vectors_in_file(vectors):
    crc = vectors["crc16"]
    assert crc["algorithm"] == "CRC-16/CCITT-FALSE"
    assert crc["poly"] == "0x1021"
    assert crc["init"] == "0xFFFF"
    assert crc["refin"] is False and crc["refout"] is False
    assert crc["xorout"] == "0x0000"
    assert crc["check_ascii"] == "123456789"
    assert crc["check"] == "0x29B1" and crc["check_int"] == 0x29B1
    for entry in crc["vectors"]:
        data = bytes.fromhex(entry["input_hex"])
        value = proto.crc16_ccitt_false(data)
        assert value == entry["crc_int"] == int(entry["crc"], 16)
    assert any(v["input_ascii"] == "123456789" and v["crc_int"] == 0x29B1 for v in crc["vectors"])


# --------------------------------------------------------------------------- #
# Canonical frames / vectors
# --------------------------------------------------------------------------- #

def test_vectors_canonical_frames(vectors):
    frames = vectors["frames"]
    for name in ("hello", "heartbeat", "telemetry", "command"):
        assert name in frames, f"missing canonical {name} frame"
        entry = frames[name]
        raw = bytes.fromhex(entry["frame_hex"])
        frame = proto.decode_frame(raw)
        assert frame.raw == raw
        assert frame.msg_type == entry["type"] == int(proto.MsgType[name.upper()])
        assert frame.seq == entry["seq"]
        assert frame.payload.hex() == entry["payload_hex"]
        assert len(frame.payload) == entry["payload_len"]
        # Re-encoding the decoded message must reproduce the exact same bytes.
        message = frame.decode()
        assert proto.encode_message(message, frame.seq) == raw
        fields = proto.message_to_dict(message)
        for key, expected in entry["fields"].items():
            assert fields[key] == expected, (name, key, fields[key], expected)
        assert len(raw) == 6 + entry["payload_len"] + 2
        assert raw[:2] == bytes.fromhex("aa55")
        crc_recv = raw[-2] | (raw[-1] << 8)
        assert crc_recv == proto.crc16_ccitt_false(raw[2:-2])


def test_vectors_ack_event_and_flat_map(vectors):
    for name in ("ack", "event"):
        entry = vectors["frames"][name]
        raw = bytes.fromhex(entry["frame_hex"])
        message = proto.decode_message(raw)
        assert proto.message_to_dict(message) == entry["fields"]
        assert proto.encode_message(message, entry["seq"]) == raw
        assert vectors["frame_hex"][name] == entry["frame_hex"]


def test_spec_scale_examples(vectors):
    telemetry = bytes.fromhex(vectors["frames"]["telemetry"]["payload_hex"])
    assert telemetry[20:22] == bytes.fromhex("F609")     # 25.50 C
    assert telemetry[4:6] == bytes.fromhex("83FF")       # -1.25 deg pitch
    command = bytes.fromhex(vectors["frames"]["command"]["payload_hex"])
    assert command[2:4] == bytes.fromhex("F401")         # 0.500 m/s
    # And through the encode path:
    t = proto.Telemetry(temperature_c=25.50, pitch_deg=-1.25)
    payload = t.encode_payload()
    assert payload[20:22] == b"\xF6\x09"
    assert payload[4:6] == b"\x83\xFF"
    c = proto.Command(linear_mps=0.500)
    assert c.encode_payload()[2:4] == b"\xF4\x01"


@pytest.mark.parametrize(
    "name",
    ["bad_crc", "bad_version", "bad_type", "bad_length_too_large", "bad_length_mismatch", "bad_preamble", "truncated"],
)
def test_negative_vectors(vectors, name):
    entry = next(e for e in vectors["negative_frames"] if e["name"] == name)
    raw = bytes.fromhex(entry["frame_hex"])
    with pytest.raises(proto.ProtocolError) as excinfo:
        proto.decode_frame(raw)
    assert excinfo.value.code == entry["expected_error"]
    with pytest.raises(proto.ProtocolError):
        proto.decode_message(raw)


def test_header_layout(vectors):
    raw = bytes.fromhex(vectors["frame_hex"]["command"])
    assert raw[0] == 0xAA and raw[1] == 0x55 and raw[2] == 0x01
    assert raw[3] == 0x04 and raw[4] == 7 and raw[5] == 18 and len(raw) == 26


# --------------------------------------------------------------------------- #
# Message round trips / ranges
# --------------------------------------------------------------------------- #

def test_roundtrip_all_messages():
    messages = [
        (proto.Hello(protocol_version=1, robot_class=1, fw_major=2, fw_minor=7, fw_patch=9, capabilities=0x1234, max_payload=128), 255),
        (proto.Telemetry(timestamp_ms=0xFFFFFFFF, pitch_deg=-327.68, roll_deg=327.67, yaw_rate_dps=-1234.5,
                         suspension_mm=[0.0, 6553.5, 20.0, 120.0], battery_mv=65535, temperature_c=-327.68,
                         humidity_pct=655.35, gas_ppm=6553.5, wheel_rpm=[-32768, 32767, -1, 1],
                         mode=3, fault_flags=0xFF, link_rssi_dbm=-128, reserved=0), 0),
        (proto.Heartbeat(uptime_ms=0xFFFFFFFF), 42),
        (proto.Command(mode_target=2, command_flags=0x07, linear_mps=-1.5, angular_rps=2.0, pitch_target_deg=-15.0,
                       roll_target_deg=12.34, suspension_target_mm=[20.0, 120.0, 20.0, 120.0]), 128),
        (proto.Ack(acked_seq=255, status=4, detail=255), 3),
        (proto.Event(level=2, code=0x0007, value=-2147483648), 4),
    ]
    for message, seq in messages:
        raw = proto.encode_message(message, seq)
        frame = proto.decode_frame(raw)
        assert frame.seq == seq and frame.msg_type == message.TYPE
        decoded = frame.decode()
        assert decoded == message, (message, decoded)
        assert proto.encode_message(decoded, seq) == raw


def test_hello_capabilities_and_max_payload_roundtrip():
    hello = proto.Hello(fw_major=1, fw_minor=2, fw_patch=3, capabilities=int(proto.Capability.CAN_MOTOR_BUS | proto.Capability.WIFI_ESP32_LINK))
    decoded = proto.decode_message(proto.encode_message(hello, 0))
    assert isinstance(decoded, proto.Hello)
    assert decoded.capabilities == 0x11
    assert decoded.max_payload == 128
    assert decoded.protocol_version == 1


def test_telemetry_negative_fields_roundtrip():
    message = proto.Telemetry(
        timestamp_ms=123456789,
        pitch_deg=-1.25,
        roll_deg=0.5,
        yaw_rate_dps=-12.3,
        suspension_mm=[60.0, 60.1, 59.8, 60.2],
        battery_mv=12400,
        temperature_c=-5.5,
        humidity_pct=55.6,
        gas_ppm=12.3,
        wheel_rpm=[10, -10, 10, -10],
        mode=1,
        fault_flags=0x2A,
        link_rssi_dbm=-64,
    )
    decoded = proto.decode_message(proto.encode_message(message, 9))
    assert decoded == message


def test_encode_validation_errors():
    with pytest.raises(ValueError):
        proto.encode_frame(int(proto.MsgType.HEARTBEAT), 256, b"\x00\x00\x00\x00")
    with pytest.raises(ValueError):
        proto.encode_frame(int(proto.MsgType.HEARTBEAT), -1, b"\x00\x00\x00\x00")
    with pytest.raises(ValueError):
        proto.encode_frame(int(proto.MsgType.TELEMETRY), 0, b"\x00" * 129)
    with pytest.raises(ValueError):
        proto.encode_frame(300, 0, b"")
    with pytest.raises(TypeError):
        proto.encode_message("not a message", 0)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        proto.encode_message(proto.Heartbeat(uptime_ms=-1), 0)
    with pytest.raises(ValueError):
        proto.encode_message(proto.Heartbeat(uptime_ms=2**32), 0)
    with pytest.raises(ValueError):
        proto.encode_message(proto.Telemetry(temperature_c=400.0), 0)  # beyond i16 0.01 deg C
    with pytest.raises(ValueError):
        proto.encode_message(proto.Command(linear_mps=40.0), 0)  # beyond i16 0.001 m/s
    with pytest.raises(ValueError):
        proto.encode_message(proto.Command(suspension_target_mm=[60.0, 60.0, 60.0]), 0)
    with pytest.raises(ValueError):
        proto.encode_message(proto.Telemetry(suspension_mm=[60.0, 60.0, -1.0, 60.0]), 0)
    with pytest.raises(ValueError):
        proto.encode_message(proto.Hello(fw_major=300), 0)


def test_decode_payload_and_frame_errors():
    payload = proto.Heartbeat(uptime_ms=99).encode_payload()
    assert proto.decode_payload(int(proto.MsgType.HEARTBEAT), payload) == proto.Heartbeat(99)
    with pytest.raises(proto.UnknownMessageTypeError):
        proto.decode_payload(0x7F, b"")
    with pytest.raises(proto.FrameLengthError):
        proto.decode_payload(int(proto.MsgType.HEARTBEAT), b"\x00" * 3)
    raw = proto.encode_message(proto.Heartbeat(1), 5)
    assert (pb := proto.decode_frame(raw))
    assert len(pb) == len(raw)
    assert pb.type_enum == proto.MsgType.HEARTBEAT
    with pytest.raises(proto.BadPreambleError):
        proto.decode_frame(b"\x00" + raw[1:])
    with pytest.raises(proto.FrameLengthError):
        proto.decode_frame(raw + b"\x00")


# --------------------------------------------------------------------------- #
# Stream parser
# --------------------------------------------------------------------------- #

def test_stream_vectors_from_file(vectors):
    for case in vectors["stream_cases"]:
        parser = proto.StreamParser()
        frames = []
        for chunk_hex in case["chunks_hex"]:
            frames.extend(parser.feed(bytes.fromhex(chunk_hex)))
        got = [f.raw.hex() for f in frames]
        assert got == case["expected_frames_hex"], case["name"]
        stats = parser.stats.as_dict()
        for key, expected in case["expected_stats"].items():
            assert stats[key] == expected, (case["name"], key, stats[key], expected)
        assert parser.pending_bytes == b"", case["name"]


def test_stream_every_split_point_and_garbage(vectors):
    hello = bytes.fromhex(vectors["frame_hex"]["hello"])
    hb = bytes.fromhex(vectors["frame_hex"]["heartbeat"])
    tel = bytes.fromhex(vectors["frame_hex"]["telemetry"])
    cmd = bytes.fromhex(vectors["frame_hex"]["command"])
    bad_crc = bytes.fromhex(next(e for e in vectors["negative_frames"] if e["name"] == "bad_crc")["frame_hex"])
    stream = b"\x00\x11\x22" + hello + b"\xfe" + hb + bad_crc + tel + b"\xaa" + cmd + b"garbage"
    expected = [hello, hb, tel, cmd]
    for split in range(len(stream) + 1):
        parser = proto.StreamParser()
        frames = parser.feed(stream[:split]) + parser.feed(stream[split:])
        assert [f.raw for f in frames] == expected, f"split={split}"
        assert parser.stats.bad_crc == 1, f"split={split}"
        assert parser.pending_bytes == b""


def test_stream_single_byte_feed_with_noise(vectors):
    hello = bytes.fromhex(vectors["frame_hex"]["hello"])
    tel = bytes.fromhex(vectors["frame_hex"]["telemetry"])
    noise = bytes([0x00, 0xAA, 0x99, 0xAA, 0x55, 0x01, 0x7F, 0x12])
    data = noise + hello + b"\xAA" + tel + bytes([0xAA])
    parser = proto.StreamParser()
    frames = []
    for b in data:
        frames.extend(parser.feed(bytes([b])))
    assert [f.raw for f in frames] == [hello, tel]
    assert parser.stats.frames_ok == 2
    assert parser.pending_bytes == b"\xaa"  # trailing potential preamble is retained


def test_stream_partial_header_and_payload_buffering(vectors):
    tel = bytes.fromhex(vectors["frame_hex"]["telemetry"])
    parser = proto.StreamParser()
    assert parser.feed(b"\xAA") == []
    assert parser.pending_bytes == b"\xAA"
    assert parser.feed(b"\x55\x01\x02") == []
    assert parser.feed(tel[4:20]) == []
    assert parser.pending_bytes == tel[:20]
    frames = parser.feed(tel[20:])
    assert len(frames) == 1 and frames[0].raw == tel
    assert parser.pending_bytes == b""


def test_stream_resync_after_bad_frames_keeps_stats(vectors):
    bad_version = bytes.fromhex(next(e for e in vectors["negative_frames"] if e["name"] == "bad_version")["frame_hex"])
    bad_type = bytes.fromhex(next(e for e in vectors["negative_frames"] if e["name"] == "bad_type")["frame_hex"])
    bad_len = bytes.fromhex(next(e for e in vectors["negative_frames"] if e["name"] == "bad_length_too_large")["frame_hex"])
    good = bytes.fromhex(vectors["frame_hex"]["heartbeat"])
    parser = proto.StreamParser()
    frames = parser.feed(bad_version + bad_type + bad_len + good)
    assert [f.raw for f in frames] == [good]
    assert parser.stats.bad_version == 1
    assert parser.stats.bad_type == 1
    assert parser.stats.bad_length == 1
    assert parser.stats.bad_crc == 0
    assert parser.stats.frames_ok == 1
    assert parser.stats.errors == 3
    assert parser.pending_bytes == b""


def test_stream_random_chunking_matches_single_feed(vectors):
    good = [bytes.fromhex(vectors["frame_hex"][n]) for n in ("hello", "heartbeat", "telemetry", "command", "ack", "event")]
    bad = bytes.fromhex(next(e for e in vectors["negative_frames"] if e["name"] == "bad_crc")["frame_hex"])
    stream = b"\x12\x34" + good[0] + good[1] + bad + good[2] + good[3] + b"\xaa" + good[4] + good[5]
    rng = random.Random(2024)
    for _ in range(25):
        parser = proto.StreamParser()
        frames = []
        i = 0
        while i < len(stream):
            n = rng.randrange(1, 13)
            frames.extend(parser.feed(stream[i:i + n]))
            i += n
        assert [f.raw for f in frames] == good
        assert parser.stats.bad_crc == 1
        assert parser.pending_bytes == b""


def test_stream_reset_and_bad_input():
    parser = proto.StreamParser()
    parser.feed(b"\xAA\x55\x01")
    parser.reset()
    assert parser.pending_bytes == b""
    with pytest.raises(TypeError):
        parser.feed("not bytes")  # type: ignore[arg-type]
