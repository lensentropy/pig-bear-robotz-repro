from __future__ import annotations

import csv
import json
import os
import shutil
import socket
import tempfile
import threading
import time
import uuid
from pathlib import Path

import pytest

import pigbear_protocol as proto
from pigbear_host.recorder import (
    FRAMES_FILENAME,
    RAW_FILENAME,
    STATS_FILENAME,
    TELEMETRY_FILENAME,
    TelemetryRecorder,
    main as recorder_main,
    parse_raw_bytes,
    record_tcp,
    reparse_raw_file,
    reparse_summary,
)
from sim.server import RobotServer

@pytest.fixture
def work_dir():
    root = Path(tempfile.gettempdir()) / f"pigbear_recorder_test_{os.getpid()}_{uuid.uuid4().hex}"
    root.mkdir()
    try:
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)

def _telemetry(**overrides) -> proto.Telemetry:
    values = dict(
        timestamp_ms=1000,
        pitch_deg=-1.25,
        roll_deg=0.0,
        yaw_rate_dps=1.5,
        suspension_mm=[60.0, 60.0, 60.0, 60.0],
        battery_mv=12000,
        temperature_c=25.0,
        humidity_pct=50.0,
        gas_ppm=10.0,
        wheel_rpm=[0, 0, 0, 0],
        mode=0,
        fault_flags=0,
        link_rssi_dbm=-40,
        reserved=0,
    )
    values.update(overrides)
    return proto.Telemetry(**values)

def _csv_rows(path: Path):
    with open(path, "r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))

def _build_synthetic_stream():
    hello = proto.encode_message(proto.Hello(), 254)
    hb255 = proto.encode_message(proto.Heartbeat(uptime_ms=200), 255)
    tel0 = proto.encode_message(_telemetry(timestamp_ms=1000), 0)
    hb1 = proto.encode_message(proto.Heartbeat(uptime_ms=300), 1)
    tel1 = proto.encode_message(
        _telemetry(
            timestamp_ms=1050,
            pitch_deg=0.5,
            roll_deg=-0.25,
            yaw_rate_dps=-2.0,
            suspension_mm=[61.0, 62.0, 63.0, 64.0],
            battery_mv=11000,
            temperature_c=60.0,
            humidity_pct=90.0,
            gas_ppm=350.0,
            wheel_rpm=[10, 20, 30, 40],
            mode=1,
            link_rssi_dbm=-50,
        ),
        2,
    )
    corrupt = bytearray(proto.encode_message(_telemetry(timestamp_ms=1075, temperature_c=50.0), 3))
    corrupt[-1] ^= 0x5A  # bad CRC; seq 3 never appears as a valid frame
    tel2 = proto.encode_message(
        _telemetry(
            timestamp_ms=1100,
            pitch_deg=12.5,
            roll_deg=0.0,
            yaw_rate_dps=0.0,
            suspension_mm=[60.0, 60.0, 60.0, 60.0],
            battery_mv=10400,
            temperature_c=72.0,
            humidity_pct=96.0,
            gas_ppm=650.0,
            wheel_rpm=[0, 0, 0, 0],
            mode=3,
            fault_flags=1,
            link_rssi_dbm=-60,
        ),
        4,
    )
    event = proto.encode_message(proto.Event(level=2, code=0x0001, value=7200), 5)
    hb6 = proto.encode_message(proto.Heartbeat(uptime_ms=400), 6)
    tel3 = proto.encode_message(_telemetry(timestamp_ms=1150), 7)

    noise_prefix = b"\x00\x01\xAA\x00\x55junk"
    noise_mid = b"\xDE\xAD\xAA\x55\x02\x06\x00bad"
    stream = (
        noise_prefix
        + hello
        + hb255
        + tel0
        + hb1
        + tel1
        + bytes(corrupt)
        + noise_mid
        + tel2
        + event
        + hb6
        + tel3
    )
    frames = {
        "hello": hello,
        "hb255": hb255,
        "tel0": tel0,
        "tel1": tel1,
        "corrupt": bytes(corrupt),
        "tel2": tel2,
        "event": event,
        "tel3": tel3,
    }
    frames["noise_prefix"] = noise_prefix
    frames["noise_mid"] = noise_mid
    return stream, frames

def test_synthetic_resync_timestamps_archive_csv_and_stats(work_dir):
    stream, frames = _build_synthetic_stream()
    out = work_dir / "synthetic"
    recorder = TelemetryRecorder(out)
    recorder.start(mono_time=100.0)

    records = []

    cut1 = len(frames["noise_prefix"]) + 10
    cut2 = cut1 + (len(frames["hello"]) - 10) + len(frames["hb255"]) + len(frames["tel0"]) + 6
    cut3 = stream.find(frames["corrupt"]) + len(frames["corrupt"]) + len(frames["noise_mid"]) + 10
    cuts = [0, cut1, cut2, cut3, len(stream)]
    pos = 0
    for index, end in enumerate(cuts[1:]):
        chunk = stream[pos:end]
        pos = end
        records.extend(
            recorder.feed(chunk, recv_mono=100.0 + index * 0.125, wall_time=1700000000.0 + index * 0.125)
        )
    assert pos == len(stream)
    stats = recorder.finish(mono_time=101.0, status="completed")

    raw_path = out / RAW_FILENAME
    assert raw_path.read_bytes() == stream
    offline_frames, offline_stats = reparse_raw_file(raw_path)
    assert [(f.msg_type, f.seq, f.raw, f.payload) for f in offline_frames] == [
        (r.msg_type, r.seq, r.frame.raw, r.frame.payload) for r in records
    ]
    assert offline_stats.frames_ok == stats["parser"]["frames_ok"] == len(records)
    assert offline_stats.bad_crc == stats["parser"]["bad_crc"] == 1
    assert offline_stats.garbage_bytes > 0
    assert parse_raw_bytes(stream)[1].bad_crc == 1

    tel_rows = _csv_rows(out / TELEMETRY_FILENAME)
    assert len(tel_rows) == 4
    assert [int(r["seq"]) for r in tel_rows] == [0, 2, 4, 7]
    assert [int(r["robot_timestamp_ms"]) for r in tel_rows] == [1000, 1050, 1100, 1150]
    assert float(tel_rows[0]["recv_offset_s"]) < float(tel_rows[-1]["recv_offset_s"])
    assert all(r["received_at"] for r in tel_rows)
    assert all(float(r["recv_monotonic_s"]) >= 100.0 for r in tel_rows)
    assert int(tel_rows[0]["raw_offset"]) == stream.find(frames["tel0"])
    assert int(tel_rows[2]["raw_offset"]) == stream.find(frames["tel2"])

    assert float(tel_rows[0]["recv_offset_s"]) == pytest.approx(0.125)
    assert float(tel_rows[1]["recv_offset_s"]) == pytest.approx(0.25)
    assert float(tel_rows[-1]["recv_offset_s"]) == pytest.approx(0.375)
    assert tel_rows[2]["fault_flags"] == "1"
    assert "error:temperature" in tel_rows[2]["alarm_sources"]

    frame_rows = _csv_rows(out / FRAMES_FILENAME)
    assert len(frame_rows) == stats["capture"]["frames_valid"] == len(records)
    assert {r["msg_name"] for r in frame_rows} == {"HELLO", "HEARTBEAT", "TELEMETRY", "EVENT"}

    seq = stats["sequence"]
    assert seq["missing_frames"] == 1
    assert seq["duplicates"] == 0
    assert seq["resets"] == 0
    assert seq["loss_events"][0]["missing_seq"] == [3]

    assert (
        stats["messages"]["TELEMETRY"]["sequence"]["missing_frames"]
        + stats["messages"]["HEARTBEAT"]["sequence"]["missing_frames"]
        == 1
    )
    assert stats["messages"]["TELEMETRY"]["count"] == 4
    assert stats["messages"]["HEARTBEAT"]["count"] == 3
    assert stats["messages"]["HELLO"]["count"] == 1
    assert stats["messages"]["EVENT"]["count"] == 1

    assert stats["messages"]["TELEMETRY"]["rate_hz"] == pytest.approx(12.0)
    assert stats["parser"]["bad_crc"] == 1
    assert stats["parser"]["bad_version"] == 1  # AA 55 followed by bad version in noise_mid
    assert stats["parser"]["bad_type"] == 0
    assert stats["parser"]["bad_length"] == 0
    assert stats["capture"]["raw_bytes"] == len(stream)
    assert stats["read_only"] == {
        "is_read_only": True,
        "bytes_sent": 0,
        "tcp_writes": 0,
        "control_commands_sent": 0,
    }
    assert stats["capture"]["duration_s"] == pytest.approx(1.0)

    amp = stats["telemetry"]["amplitude"]
    assert amp["temperature_c"]["min"] == 25.0
    assert amp["temperature_c"]["max"] == 72.0
    assert amp["temperature_c"]["mean"] == 45.5
    assert amp["temperature_c"]["range"] == 47.0
    assert amp["temperature_c"]["count"] == 4
    assert amp["gas_ppm"]["max"] == 650.0
    assert amp["battery_mv"]["min"] == 10400.0
    assert amp["pitch_deg"]["min"] == -1.25 and amp["pitch_deg"]["max"] == 12.5
    assert stats["telemetry"]["mode_counts"] == {"ESTOP": 1, "IDLE": 2, "MANUAL": 1}

    alarms = stats["alarms"]
    assert alarms["telemetry_fault_flags"]["ever_set_bits"] == [0]
    assert alarms["telemetry_fault_flags"]["samples_by_bit"] == {"0": 1}
    assert alarms["events"]["total"] == 1
    assert alarms["events"]["by_code"][0]["code"] == 1
    assert alarms["events"]["by_code"][0]["count"] == 1
    assert alarms["events"]["by_level"] == {"error": 1}
    assert alarms["derived"]["samples_evaluated"] == 4
    assert alarms["derived"]["samples_with_alarms"] == 2
    assert alarms["derived"]["warning_samples"] == 1
    assert alarms["derived"]["error_samples"] == 1
    by_alarm = {(a["severity"], a["source"]): a["count"] for a in alarms["derived"]["by_alarm"]}
    assert by_alarm[("warning", "temperature")] == 1
    assert by_alarm[("error", "temperature")] == 1
    assert by_alarm[("error", "gas")] == 1
    assert by_alarm[("error", "estop")] == 1

    on_disk = json.loads((out / STATS_FILENAME).read_text(encoding="utf-8"))
    assert on_disk["schema"] == "pigbear-recorder-stats-v1"
    assert on_disk["sequence"]["missing_frames"] == 1
    assert on_disk["telemetry"]["count"] == 4

def test_sequence_distinguishes_message_types_duplicates_and_independent_counters(work_dir):
    out = work_dir / "seq"
    recorder = TelemetryRecorder(out)

    frames = [
        proto.encode_message(_telemetry(timestamp_ms=1), 0),
        proto.encode_message(_telemetry(timestamp_ms=2), 1),
        proto.encode_message(proto.Heartbeat(uptime_ms=10), 0),
        proto.encode_message(proto.Heartbeat(uptime_ms=20), 1),
        proto.encode_message(_telemetry(timestamp_ms=3), 2),
        proto.encode_message(_telemetry(timestamp_ms=3), 2),
        proto.encode_message(_telemetry(timestamp_ms=4), 5),
    ]
    recorder.feed(b"".join(frames), recv_mono=50.0, wall_time=1700000100.0)
    stats = recorder.finish(mono_time=51.0)

    seq = stats["sequence"]
    assert seq["missing_frames"] == 2
    assert seq["duplicates"] == 1
    assert seq["resets"] == 0
    assert seq["loss_events"][0]["missing_seq"] == [3, 4]
    assert stats["messages"]["TELEMETRY"]["sequence"]["missing_frames"] == 2
    assert stats["messages"]["HEARTBEAT"]["sequence"]["missing_frames"] == 0
    assert stats["messages"]["TELEMETRY"]["sequence"]["duplicates"] == 1
    assert stats["messages"]["TELEMETRY"]["count"] == 5
    assert stats["telemetry"]["count"] == 5

def _start_scripted_server(script):
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    port = int(listener.getsockname()[1])
    received = bytearray()
    result = {}

    def run():
        try:
            listener.settimeout(3.0)
            conn, _ = listener.accept()
            try:
                if script:
                    conn.sendall(script)
                conn.settimeout(1.0)
                while True:
                    try:
                        data = conn.recv(4096)
                    except socket.timeout:
                        break
                    if not data:
                        break
                    received.extend(data)
            finally:
                conn.close()
        except Exception as exc:  # pragma: no cover - surfaced below
            result["error"] = repr(exc)
        finally:
            listener.close()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return port, thread, received, result

def test_tcp_is_strictly_read_only_and_timeout_works(work_dir):
    tel0 = proto.encode_message(_telemetry(timestamp_ms=10, temperature_c=30.0), 0)
    tel1 = proto.encode_message(_telemetry(timestamp_ms=20, temperature_c=31.0), 1)
    script = b"\xAA\x00noise" + tel0 + tel1

    port, thread, received, result = _start_scripted_server(script)
    out = work_dir / "readonly"
    stats = record_tcp("127.0.0.1", port, out, seconds=0.25, timeout=2.0, connect_timeout=1.0)
    thread.join(timeout=3.0)
    assert not thread.is_alive()
    assert "error" not in result
    assert bytes(received) == b"", "recorder must never write to the TCP socket"
    assert stats["status"] == "seconds_elapsed"
    assert stats["telemetry"]["count"] == 2
    assert stats["sequence"]["missing_frames"] == 0
    assert stats["read_only"]["bytes_sent"] == 0
    assert (out / RAW_FILENAME).read_bytes() == script
    assert len(_csv_rows(out / TELEMETRY_FILENAME)) == 2

    offline, parser_stats = reparse_raw_file(out / RAW_FILENAME)
    assert [f.seq for f in offline] == [0, 1]
    assert parser_stats.frames_ok == 2
    assert parser_stats.garbage_bytes > 0
    summary = reparse_summary(out / RAW_FILENAME)
    assert summary["frames_valid"] == 2 and summary["telemetry_count"] == 2

    port2, thread2, received2, result2 = _start_scripted_server(b"")
    out2 = work_dir / "timeout"
    started = time.monotonic()
    stats2 = record_tcp("127.0.0.1", port2, out2, seconds=None, timeout=0.3, connect_timeout=1.0)
    elapsed = time.monotonic() - started
    thread2.join(timeout=3.0)
    assert not thread2.is_alive()
    assert "error" not in result2
    assert bytes(received2) == b""
    assert stats2["status"] == "timeout"
    assert elapsed < 1.5
    assert stats2["telemetry"]["count"] == 0
    assert stats2["sequence"]["missing_frames"] == 0
    assert (out2 / RAW_FILENAME).read_bytes() == b""
    assert (out2 / STATS_FILENAME).is_file()
    assert len(_csv_rows(out2 / TELEMETRY_FILENAME)) == 0

def test_tcp_recording_against_sim_server_is_read_only_and_reparseable(work_dir):
    out = work_dir / "sim_tcp"
    with RobotServer(host="127.0.0.1", port=0, scenario="normal", seed=42) as server:
        stats = record_tcp("127.0.0.1", server.port, out, seconds=0.5, timeout=3.0)

        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline and server.stats["clients_disconnected"] < 1:
            time.sleep(0.01)
        assert server.stats["commands"] == 0
        assert server.stats["frames_rx"] == 0

    assert stats["status"] == "seconds_elapsed"
    assert stats["read_only"]["bytes_sent"] == 0
    assert stats["read_only"]["control_commands_sent"] == 0
    assert stats["source"]["host"] == "127.0.0.1"
    assert stats["source"]["mode"] == "tcp"
    assert stats["messages"]["HELLO"]["count"] == 1
    assert stats["messages"]["TELEMETRY"]["count"] >= 5
    assert stats["messages"]["HEARTBEAT"]["count"] >= 2
    assert stats["telemetry"]["count"] == stats["messages"]["TELEMETRY"]["count"]
    assert stats["sequence"]["missing_frames"] == 0
    assert stats["sequence"]["duplicates"] == 0
    assert stats["sequence"]["resets"] == 0
    assert stats["parser"]["errors"] == 0
    tel_hz = stats["messages"]["TELEMETRY"]["rate_hz"]
    assert tel_hz is not None and 10.0 <= tel_hz <= 30.0
    assert stats["messages"]["HEARTBEAT"]["rate_hz"] is not None
    assert 2.0 <= stats["messages"]["HEARTBEAT"]["rate_hz"] <= 9.0
    assert stats["hello"]["firmware"] == "0.3.0"
    assert stats["telemetry"]["amplitude"]["temperature_c"]["count"] == stats["telemetry"]["count"]

    raw_path = out / RAW_FILENAME
    assert raw_path.stat().st_size == stats["capture"]["raw_bytes"] > 0
    rows = _csv_rows(out / TELEMETRY_FILENAME)
    assert len(rows) == stats["telemetry"]["count"]
    offsets = [float(r["recv_offset_s"]) for r in rows]
    assert offsets == sorted(offsets)
    assert all(0.0 <= off <= 1.0 for off in offsets)
    frame_rows = _csv_rows(out / FRAMES_FILENAME)
    assert len(frame_rows) == stats["capture"]["frames_valid"]
    offline, parser_stats = reparse_raw_file(raw_path)
    assert parser_stats.frames_ok == len(offline) == stats["capture"]["frames_valid"]
    assert parser_stats.bad_crc == 0 and parser_stats.garbage_bytes == 0
    online_records = [(f.msg_type, f.seq) for f in offline]
    assert online_records[0] == (int(proto.MsgType.HELLO), 0)
    assert any(t == int(proto.MsgType.TELEMETRY) for t, _s in online_records)
    on_disk = json.loads((out / STATS_FILENAME).read_text(encoding="utf-8"))
    assert on_disk["read_only"]["bytes_sent"] == 0

def test_cli_sim_capture_and_offline_replay(work_dir, capsys):
    out = work_dir / "cli"
    rc = recorder_main(
        [
            "--sim",
            "--scenario",
            "normal",
            "--seed",
            "42",
            "--seconds",
            "0.35",
            "--timeout",
            "5",
            "--out",
            str(out),
        ]
    )
    assert rc == 0
    printed = capsys.readouterr().out
    assert "[recorder] status=seconds_elapsed" in printed
    assert "bytes_sent=0" in printed
    for name in (RAW_FILENAME, TELEMETRY_FILENAME, FRAMES_FILENAME, STATS_FILENAME):
        assert (out / name).is_file()
    stats = json.loads((out / STATS_FILENAME).read_text(encoding="utf-8"))
    assert stats["status"] == "seconds_elapsed"
    assert stats["source"]["sim"] is True and stats["source"]["scenario"] == "normal"
    assert stats["telemetry"]["count"] >= 3
    assert stats["sequence"]["missing_frames"] == 0

    rc_replay = recorder_main(["--replay", str(out / RAW_FILENAME)])
    assert rc_replay == 0
    replay = json.loads(capsys.readouterr().out)
    assert replay["frames_valid"] == stats["capture"]["frames_valid"]
    assert replay["telemetry_count"] == stats["telemetry"]["count"]
    assert replay["parser"]["errors"] == 0
    assert replay["parser"]["pending_bytes"] == 0

def test_sequence_restarts_long_gaps_and_wrapped_loss(work_dir):
    def estimate(label, seqs):
        rec = TelemetryRecorder(work_dir / label)
        data = b"".join(proto.encode_message(proto.Hello(), 0) if i is None
                        else proto.encode_message(_telemetry(timestamp_ms=1), i) for i in seqs)
        rec.feed(data, recv_mono=1.0, wall_time=1700000100.0)
        return rec.finish(mono_time=2.0)["sequence"]
    restart = estimate("restart", [200, None, 0, 1])
    assert restart["resets"] == 1 and restart["missing_frames"] == 0
    assert estimate("forward", [5, 145])["missing_frames"] == 139
    assert estimate("wrap", [0, 2, *range(3, 256), 0, 2])["missing_frames"] == 2
