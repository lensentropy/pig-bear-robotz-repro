"""Host backend unit tests: odometry, alarms, CSV/HTML reports, endpoints."""

from __future__ import annotations

import csv
import math
from pathlib import Path

import pytest

import pigbear_protocol as proto
from pigbear_host.alarms import active_alarms, describe_capabilities, event_label, mode_label
from pigbear_host.client import RobotClient
from pigbear_host.report import CSV_COLUMNS, build_html_report, export_csv
from pigbear_host.transport import SerialTransport, TcpTransport, TransportError, parse_endpoint


def _telemetry(**kwargs):
    base = dict(timestamp_ms=0, suspension_mm=[60.0] * 4, wheel_rpm=[0, 0, 0, 0], mode=1)
    base.update(kwargs)
    return proto.Telemetry(**base)


# --------------------------------------------------------------------------- #
# Odometry
# --------------------------------------------------------------------------- #

def test_odometry_integrates_wheel_rpm_and_yaw_rate():
    client = RobotClient()
    assert client.connect_tcp("127.0.0.1", 1, timeout=0.05) is False  # nothing listens on port 1
    # Drive the pure telemetry handler directly with synthetic timestamps.
    client._apply_telemetry(_telemetry(timestamp_ms=0, wheel_rpm=[0, 0, 0, 0], yaw_rate_dps=0.0), now=0.0)
    assert client.pose == pytest.approx([0.0, 0.0, 0.0])
    # 80 rpm at r=60 mm -> 0.50265 m/s; yaw rate 57.3 deg/s -> 1.0001 rad/s.
    # Telemetry arrives at 2 Hz here (dt = 0.5 s; the client caps odometry dt at 0.5 s).
    client._apply_telemetry(_telemetry(timestamp_ms=500, wheel_rpm=[80, 80, 80, 80], yaw_rate_dps=57.3), now=0.5)
    v = 80 * 2 * math.pi * 0.060 / 60.0
    w = math.radians(57.3)
    assert client.estimated_speed == pytest.approx(v, rel=1e-9)
    assert client.estimated_angular == pytest.approx(w, rel=1e-9)
    assert client.pose[0] == pytest.approx(v * math.cos(0.25 * w) * 0.5, abs=1e-3)
    assert client.pose[1] == pytest.approx(v * math.sin(0.25 * w) * 0.5, abs=1e-3)
    assert client.pose[2] == pytest.approx(0.5 * w, abs=1e-6)
    # Counter-rotation with negative angular rate and negative rpm.
    client._apply_telemetry(_telemetry(timestamp_ms=1000, wheel_rpm=[-80, -80, -80, -80], yaw_rate_dps=-57.3), now=1.0)
    assert client.estimated_speed < 0 and client.estimated_angular < 0
    assert -math.pi <= client.pose[2] <= math.pi
    assert abs(client.pose[2]) < 1e-3  # +0.5 rad then -0.5 rad returns to heading 0
    # Timestamp reset (robot reboot) is not integrated as a giant backwards jump.
    pose_before = list(client.pose)
    client._apply_telemetry(_telemetry(timestamp_ms=10, wheel_rpm=[80, 80, 80, 80], yaw_rate_dps=0.0), now=1.5)
    assert client.pose == pytest.approx(pose_before)
    # History records use the CSV schema and grow at the configured cadence.
    assert len(client.records) >= 2
    assert set(CSV_COLUMNS).issubset(client.records[-1].keys())
    assert client.records[0]["susp_fl_mm"] == 60.0


def test_client_config_rejects_unsafe_command_interval():
    with pytest.raises(ValueError):
        RobotClient(command_interval_s=0.5)
    with pytest.raises(ValueError):
        RobotClient(command_interval_s=0.6)


# --------------------------------------------------------------------------- #
# Alarms / labels
# --------------------------------------------------------------------------- #

def test_active_alarms_order_dedupe_and_sources():
    t = proto.Telemetry(
        timestamp_ms=1000,
        pitch_deg=9.0,
        roll_deg=0.0,
        suspension_mm=[60.0] * 4,
        battery_mv=10400,
        temperature_c=75.0,
        humidity_pct=96.0,
        gas_ppm=350.0,
        wheel_rpm=[0, 0, 0, 0],
        mode=3,
        fault_flags=int(proto.FaultFlag.OVERTEMP),
    )
    alarms = active_alarms(t)
    sources = [a.source for a in alarms]
    # Over-temperature is reported once (latched fault bit), not duplicated as a measurement alarm.
    assert "temperature" not in sources and "fault_bit2" in sources
    assert "estop" in sources and "gas" in sources and "battery" in sources and "humidity" in sources
    assert "tilt" in sources
    by_source = {a.source: a for a in alarms}
    assert by_source["gas"].severity == "warning"
    assert by_source["battery"].severity == "error"
    assert by_source["humidity"].severity == "error"
    assert by_source["estop"].severity == "error"
    severities = [a.severity for a in alarms]
    assert severities == sorted(severities, key=lambda s: {"error": 0, "warning": 1, "info": 2}[s])
    # Healthy telemetry yields no alarms.
    healthy = proto.Telemetry(temperature_c=25.0, humidity_pct=50.0, gas_ppm=10.0, battery_mv=12400, mode=1,
                              suspension_mm=[60.0] * 4, wheel_rpm=[0, 0, 0, 0])
    assert active_alarms(healthy) == []


def test_label_helpers():
    assert "超温" in event_label(0x0001)
    assert "未知事件" in event_label(0x9999)
    assert "MANUAL" in mode_label(1)
    assert "未知模式" in mode_label(9)
    assert "CAN" in describe_capabilities(0x1F)
    assert describe_capabilities(0) == "无"


# --------------------------------------------------------------------------- #
# Reports
# --------------------------------------------------------------------------- #

def _sample_records(n=12):
    recs = []
    for i in range(n):
        recs.append(
            {
                "wall_time": f"2026-12-28T12:00:{i:02d}.000",
                "host_monotonic_s": float(i) * 0.2,
                "timestamp_ms": i * 200,
                "mode": 1,
                "mode_name": "MANUAL 手动",
                "armed": 1,
                "x_m": i * 0.1,
                "y_m": 0.02 * i,
                "yaw_rad": 0.01 * i,
                "yaw_deg": 0.573 * i,
                "pitch_deg": 1.0 + 0.1 * i,
                "roll_deg": -0.5,
                "yaw_rate_dps": 0.0,
                "susp_fl_mm": 60.0 + i,
                "susp_fr_mm": 60.0,
                "susp_rl_mm": 59.0,
                "susp_rr_mm": 61.0,
                "battery_mv": 12400 - i,
                "battery_v": (12400 - i) / 1000.0,
                "temperature_c": 25.0 + 0.2 * i,
                "humidity_pct": 50.0,
                "gas_ppm": 20.0 + 5.0 * i,
                "rpm_fl": 80,
                "rpm_fr": 80,
                "rpm_rl": 80,
                "rpm_rr": 80,
                "fault_flags": 0,
                "est_v_mps": 0.5,
                "est_w_rps": 0.0,
                "cmd_v_mps": 0.5,
                "cmd_w_rps": 0.0,
                "nav_status": "idle",
            }
        )
    return recs


def test_export_csv_headers_rows_and_utf8_bom(tmp_path: Path):
    recs = _sample_records(5)
    out = export_csv(recs, tmp_path / "sub" / "history.csv")
    raw = out.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")  # UTF-8 BOM for Excel
    with out.open("r", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 5
    assert list(rows[0].keys()) == CSV_COLUMNS
    assert float(rows[-1]["x_m"]) == pytest.approx(0.4)
    assert rows[-1]["mode_name"] == "MANUAL 手动"
    # Empty history still writes the header.
    empty = export_csv([], tmp_path / "empty.csv")
    assert empty.read_text(encoding="utf-8-sig").strip().split(",") == CSV_COLUMNS


def test_build_html_report_is_self_contained_and_escaped(tmp_path: Path):
    recs = _sample_records(10)
    events = [
        {"wall_time": "2026-12-28T12:00:01", "level": "warning", "source": "robot", "code": 2,
         "value": 3000, "label": "<script>alert(1)</script> 气体", "detail": "测试 <b>转义</b>"},
        {"wall_time": "2026-12-28T12:00:02", "level": "error", "source": "host", "code": None,
         "value": None, "label": "命令被拒绝", "detail": "ACK FAULT"},
    ]
    info = {"transport": "tcp://127.0.0.1:8765", "firmware": "v0.3.0", "frames_rx": 123, "commands_sent": 45,
            "status": "connected", "goal": "(4.10, 2.30) m", "nav_status": "track"}
    out = tmp_path / "report.html"
    html = build_html_report(recs, events=events, client_info=info, path=out, generated_at="2026-12-28 12:00:03")
    assert out.exists() and out.read_text(encoding="utf-8") == html
    assert html.startswith("<!DOCTYPE html>")
    assert "PIG-BEAR 巡检报告" in html
    assert "2026-12-28 12:00:03" in html and "tcp://127.0.0.1:8765" in html
    assert "<svg" in html and html.count("<svg") >= 4  # four inline history charts
    assert "polyline" in html
    # All dynamic text is escaped; no raw injected script tag survives.
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "&lt;b&gt;转义&lt;/b&gt;" in html
    # Key numbers from the last sample are present (max temp 26.8 C, max gas 65.0 ppm, min battery 12391 mV).
    assert "26.80 °C" in html
    assert "65.0 ppm" in html
    assert "12391" in html
    assert "事件与告警记录（2 条）" in html
    # External resources would break offline inspection: none are referenced.
    assert "http://" not in html and "https://" not in html and "<link" not in html
    # Empty data report is still valid and says so.
    empty_html = build_html_report([], events=[], client_info={})
    assert "暂无采样数据" in empty_html and "本次会话没有事件记录" in empty_html


# --------------------------------------------------------------------------- #
# Endpoint parsing / serial error handling
# --------------------------------------------------------------------------- #

def test_parse_endpoint_tcp_serial_and_errors():
    t = parse_endpoint("tcp://127.0.0.1:8765")
    assert isinstance(t, TcpTransport) and t.host == "127.0.0.1" and t.port == 8765
    t2 = parse_endpoint("tcp://localhost")
    assert isinstance(t2, TcpTransport) and t2.port == 8765
    s = parse_endpoint("serial://COM3?baud=9600")
    assert isinstance(s, SerialTransport) and s.port == "COM3" and s.baudrate == 9600
    s2 = parse_endpoint("serial:///dev/ttyUSB0?baud=57600")
    assert s2.port == "/dev/ttyUSB0" and s2.baudrate == 57600
    s3 = parse_endpoint("COM7")
    assert isinstance(s3, SerialTransport) and s3.port == "COM7" and s3.baudrate == 115200
    with pytest.raises(TransportError):
        parse_endpoint("")
    with pytest.raises(TransportError):
        parse_endpoint("tcp://127.0.0.1:notaport")


def test_serial_transport_missing_port_raises_transport_error():
    # Real pyserial open attempt on a non-existent port (no hardware/loopback is
    # available in this environment): must raise a clean TransportError.
    transport = SerialTransport("COM254", baudrate=115200)
    with pytest.raises(TransportError):
        transport.open()
    assert transport.is_open is False
    with pytest.raises(TransportError):
        transport.read(16)
    with pytest.raises(TransportError):
        transport.write(b"\x00")
    transport.close()  # idempotent


def test_client_connect_to_closed_port_reports_error_without_raising():
    client = RobotClient()
    assert client.connect_tcp("127.0.0.1", 1, timeout=0.1) is False
    assert client.connected is False and client.status == "disconnected"
    assert client.last_error
    assert any(e.level == "error" and "连接失败" in e.label for e in client.events)
    # Tick/disconnect on a disconnected client are harmless.
    client.tick()
    client.send_command_now()
    client.emergency_stop()
    client.disarm()
    client.disconnect()
    assert client.connected is False
