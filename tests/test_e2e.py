"""Real TCP end-to-end tests: simulator subprocess / threaded server + raw protocol and host backend."""

from __future__ import annotations

import csv
import math
import time
from pathlib import Path

import pytest

import pigbear_protocol as proto
from pigbear_host.client import RobotClient
from pigbear_host.navigation import DEFAULT_GOAL, NavigationController, default_demo_map, trajectory_is_safe
from sim.robot_sim import RobotConfig
from sim.scenarios import Injection, Scenario
from sim.server import RobotServer

from nethelp import RawRobotLink, SimProcess, wait_until

ARM = int(proto.CommandFlags.ARM)
CLEAR_FAULTS = int(proto.CommandFlags.CLEAR_FAULTS)
ZERO_SUSP = [0.0, 0.0, 0.0, 0.0]


def drive_client(client: RobotClient, seconds: float, step: float = 0.02) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        client.tick()
        time.sleep(step)
    client.tick()


# --------------------------------------------------------------------------- #
# 1. Raw protocol over a real simulator subprocess (CLI entry point)
# --------------------------------------------------------------------------- #

def test_e2e_subprocess_raw_protocol_handshake_drive_and_stop():
    with SimProcess("normal", seed=42) as sim:
        link = RawRobotLink("127.0.0.1", sim.port)
        try:
            hello_frame = link.wait_for(lambda f: f.msg_type == int(proto.MsgType.HELLO), timeout=3.0)
            hello = hello_frame.decode()
            assert isinstance(hello, proto.Hello)
            assert hello.protocol_version == 1 and hello.robot_class == 1
            assert (hello.fw_major, hello.fw_minor, hello.fw_patch) == (0, 3, 0)
            assert hello.capabilities == 0x1F and hello.max_payload == 128
            assert hello_frame.seq == 0

            # Two HEARTBEATs ~200 ms apart with advancing uptime.
            deadline = time.monotonic() + 2.5
            while time.monotonic() < deadline:
                if len([f for f in link.frames if f.msg_type == int(proto.MsgType.HEARTBEAT)]) >= 2:
                    break
                link.pump(0.05)
            beats = [f.decode() for f in link.frames if f.msg_type == int(proto.MsgType.HEARTBEAT)]
            assert len(beats) >= 2
            assert isinstance(beats[0], proto.Heartbeat)
            assert beats[1].uptime_ms > beats[0].uptime_ms
            assert 100 <= beats[1].uptime_ms - beats[0].uptime_ms <= 400

            # TELEMETRY starts in IDLE with zero wheel speed and a valid timestamp.
            tel0 = link.wait_for(lambda f: f.msg_type == int(proto.MsgType.TELEMETRY), timeout=2.0).decode()
            assert isinstance(tel0, proto.Telemetry)
            assert tel0.mode == int(proto.Mode.IDLE)
            assert tel0.wheel_rpm == [0, 0, 0, 0]
            assert tel0.fault_flags == 0
            assert tel0.suspension_mm == pytest.approx([60.0] * 4, abs=0.1)

            # Send MANUAL + ARM @ 0.5 m/s at 10 Hz for ~1.4 s.
            seq = link.send_command(1, ARM, 0.5)
            ack = link.wait_for(
                lambda f: f.msg_type == int(proto.MsgType.ACK) and f.decode().acked_seq == seq, timeout=1.5
            ).decode()
            assert isinstance(ack, proto.Ack) and ack.status == 0 and ack.detail == 0
            start_index = len(link.frames)
            next_send = time.monotonic() + 0.1
            end = time.monotonic() + 1.4
            while time.monotonic() < end:
                if time.monotonic() >= next_send:
                    link.send_command(1, ARM, 0.5, susp=[60, 70, 55, 60])
                    next_send += 0.1
                link.pump(0.02)
            tels = [f.decode() for f in link.frames[start_index:] if f.msg_type == int(proto.MsgType.TELEMETRY)]
            assert len(tels) >= 15
            moving = [t for t in tels if t.mode == int(proto.Mode.MANUAL) and any(r > 0 for r in t.wheel_rpm)]
            assert moving, "robot never reported MANUAL with nonzero wheel rpm"
            assert tels[-1].mode == int(proto.Mode.MANUAL)
            assert tels[-1].wheel_rpm[0] > 60 and tels[-1].wheel_rpm[0] == tels[-1].wheel_rpm[2]
            assert tels[-1].wheel_rpm[1] > 60 and tels[-1].wheel_rpm[1] == tels[-1].wheel_rpm[3]
            assert tels[-1].timestamp_ms - tels[0].timestamp_ms > 900
            # Suspension targets [60,70,55,60] changed the symmetric 60 mm heights.
            assert tels[-1].suspension_mm[1] > tels[-1].suspension_mm[2] + 5.0
            # No protocol errors were injected by either side.
            assert link.parser.stats.errors == 0
            # Every ACK carries the seq of a command we actually sent.
            acks = link.ack_frames()
            assert all(0 <= a.acked_seq <= link.seq for a in acks)

            # IDLE stop command: robot disarms and reports zero speed.
            stop_seq = link.send_command(0, 0, 0.0, 0.0, susp=ZERO_SUSP)
            stop_ack = link.wait_for(
                lambda f: f.msg_type == int(proto.MsgType.ACK) and f.decode().acked_seq == stop_seq, timeout=1.5
            ).decode()
            assert stop_ack.status == 0
            stop_ts = tels[-1].timestamp_ms
            stopped = link.wait_for(
                lambda f: f.msg_type == int(proto.MsgType.TELEMETRY)
                and f.decode().mode == int(proto.Mode.IDLE)
                and f.decode().timestamp_ms > stop_ts,
                timeout=1.0,
            ).decode()
            assert stopped.wheel_rpm == [0, 0, 0, 0]
            link.pump(0.3)
            later = [f.decode() for f in link.frames if f.msg_type == int(proto.MsgType.TELEMETRY)][-3:]
            assert all(t.mode == int(proto.Mode.IDLE) and t.wheel_rpm == [0, 0, 0, 0] for t in later)
            assert link.parser.stats.bad_crc == 0 and link.parser.stats.bad_version == 0
        finally:
            link.close()


# --------------------------------------------------------------------------- #
# 2. Host backend (RobotClient) over a real subprocess: manual + AUTO + exports + disconnect
# --------------------------------------------------------------------------- #

def test_e2e_subprocess_host_backend_manual_auto_exports_and_disconnect(tmp_path: Path):
    with SimProcess("normal", seed=42) as sim:
        client = RobotClient(navigation=NavigationController(default_demo_map()))
        try:
            assert client.connect_tcp("127.0.0.1", sim.port, timeout=2.0) is True
            drive_client(client, 0.7)
            assert client.connected and client.status == "connected"
            assert client.hello is not None and client.last_telemetry is not None
            assert client.frames_rx > 5 and client.frames_tx > 5
            assert any(e.label == "HELLO 已握手" for e in client.events)
            assert len(client.records) >= 1
            assert client.last_telemetry.mode == int(proto.Mode.IDLE)

            # MANUAL + ARM: periodic COMMANDs make the robot move; odometry tracks it.
            client.set_mode(1)
            client.set_manual_velocity(0.5, 0.0)
            client.set_suspension_targets([60.0, 70.0, 55.0, 65.0])
            client.set_attitude_targets(1.0, -0.5)
            assert client.request_arm() is True
            # 1.2 s at 0.5 m/s keeps the robot clear of obstacle C (x >= 0.8 m, y <= -0.2 m).
            drive_client(client, 1.2)
            tel = client.last_telemetry
            assert tel.mode == int(proto.Mode.MANUAL) and client.is_robot_armed
            assert client.commanded == pytest.approx((0.5, 0.0))
            assert client.commands_sent >= 10
            assert client.pose[0] > 0.3, f"host odometry did not observe displacement: {client.pose}"
            assert abs(client.pose[1]) < 0.04 and abs(client.pose[2]) < 0.05
            assert all(r > 0 for r in tel.wheel_rpm)
            assert client.last_ack is not None and client.last_ack.status == 0
            assert tel.pitch_deg > 0.5 and tel.roll_deg < -0.2
            assert tel.suspension_mm[1] > tel.suspension_mm[0] + 5.0
            assert any(a.status == 0 for a in client.acks)
            assert client.parser.stats.errors == 0

            # AUTO: A* path + DWA command produce safe velocities and keep moving the robot.
            client.set_mode(2)
            assert client.set_goal(*DEFAULT_GOAL) is True
            assert client.navigation is not None and client.navigation.goal is not None
            drive_client(client, 1.5)
            assert client.last_telemetry.mode == int(proto.Mode.AUTO)
            assert client.navigation.status in ("track", "reached")
            assert len(client.navigation.path) >= 2
            assert client.nav_command is not None and client.nav_command.safe
            assert trajectory_is_safe(default_demo_map(), client.nav_command.trajectory, client.navigation.config.robot_radius_m)
            assert abs(client.nav_command.linear_mps) <= 0.7 + 1e-9
            assert client.pose[0] > 0.6, f"robot did not move under AUTO navigation: {client.pose}"
            assert client.commanded[0] == pytest.approx(client.nav_command.linear_mps, abs=1e-3)

            # Back to MANUAL with zero velocity: robot stays armed but wheels wind down.
            client.set_mode(1)
            client.set_manual_velocity(0.0, 0.0)
            drive_client(client, 0.6)
            assert client.is_robot_armed is True
            assert abs(client.estimated_speed) < 0.03
            assert max(abs(r) for r in client.last_telemetry.wheel_rpm) <= 2

            # ---- exports from real received telemetry --------------------
            csv_path = client.export_csv(tmp_path / "history.csv")
            html_path = client.export_html_report(tmp_path / "report.html")
            with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
                rows = list(csv.DictReader(fh))
            from pigbear_host.report import CSV_COLUMNS
            assert list(rows[0].keys()) == CSV_COLUMNS
            assert len(rows) == len(client.records) >= 15
            assert max(float(r["x_m"]) for r in rows) > 0.3
            assert any(float(r["gas_ppm"]) > 0 for r in rows)
            html_text = html_path.read_text(encoding="utf-8")
            assert "PIG-BEAR 巡检报告" in html_text and "<svg" in html_text
            assert "MQ-2" in html_text and "HELLO 已握手" in html_text
            assert sim.port and f"127.0.0.1:{sim.port}" in html_text
            assert len(html_text) > 5000

            # ---- disconnect while armed: server-side fallback makes robot safe
            assert client.is_robot_armed is True
            client.transport.close()
            client.tick()
            assert client.connected is False and client.status == "disconnected"
            assert client.arm_requested is False and client.commanded == (0.0, 0.0)
            assert any(e.label == "连接已断开" for e in client.events)
            time.sleep(0.35)
            fresh = RobotClient()
            try:
                assert fresh.connect_tcp("127.0.0.1", sim.port, timeout=2.0)
                drive_client(fresh, 0.7)
                t = fresh.last_telemetry
                assert t is not None
                assert t.mode == int(proto.Mode.IDLE) and t.wheel_rpm == [0, 0, 0, 0]
                assert t.fault_flags & int(proto.FaultFlag.LINK_TIMEOUT), "disconnect should latch link-timeout fault"
                assert fresh.pose == pytest.approx([0.0, 0.0, 0.0], abs=1e-9)
                assert any(e.label == "HELLO 已握手" for e in fresh.events)
            finally:
                fresh.disconnect()
        finally:
            if client.connected:
                client.disconnect()


# --------------------------------------------------------------------------- #
# 3. ESTOP over a real TCP socket (threaded server on an ephemeral port)
# --------------------------------------------------------------------------- #

def test_e2e_estop_stops_immediately_and_requires_clear_estop():
    server = RobotServer(host="127.0.0.1", port=0, scenario="normal", seed=42).start()
    client = RobotClient()
    try:
        assert server.port != 0
        assert client.connect_tcp("127.0.0.1", server.port, timeout=2.0)
        drive_client(client, 0.5)
        client.set_mode(1)
        client.set_manual_velocity(0.5, 0.0)
        assert client.request_arm() is True
        drive_client(client, 0.8)
        assert client.is_robot_armed and client.pose[0] > 0.12
        assert any(r > 0 for r in client.last_telemetry.wheel_rpm)

        assert client.emergency_stop() is True
        drive_client(client, 0.35)
        tel = client.last_telemetry
        assert tel.mode == int(proto.Mode.ESTOP) and tel.wheel_rpm == [0, 0, 0, 0]
        assert client.estop_latched is True
        assert any(e.source == "robot" and e.code == int(proto.EventCode.ESTOP) and e.level == "error" for e in client.events)
        pose_frozen = list(client.pose)
        drive_client(client, 0.3)
        assert client.last_telemetry.mode == int(proto.Mode.ESTOP)
        assert client.last_telemetry.wheel_rpm == [0, 0, 0, 0]
        assert client.pose == pytest.approx(pose_frozen, abs=1e-9)

        # A second raw client cannot arm the robot while ESTOP is latched.
        raw = RawRobotLink("127.0.0.1", server.port)
        try:
            raw.wait_for(lambda f: f.msg_type == int(proto.MsgType.HELLO), timeout=2.0)
            seq = raw.send_command(1, ARM, 0.4)
            ack = raw.wait_for(
                lambda f: f.msg_type == int(proto.MsgType.ACK) and f.decode().acked_seq == seq, timeout=1.5
            ).decode()
            assert ack.status == int(proto.AckStatus.ESTOP_ACTIVE)
        finally:
            raw.close()
        assert server.robot.mode == int(proto.Mode.ESTOP) and server.robot.estop is True

        # Host clear_estop -> robot IDLE & disarmed (not moving).
        assert client.clear_estop() is True
        drive_client(client, 0.7)
        assert client.estop_latched is False
        assert client.last_telemetry.mode == int(proto.Mode.IDLE)
        assert client.last_telemetry.wheel_rpm == [0, 0, 0, 0]
        assert client.is_robot_armed is False

        # Re-arm from MANUAL works and the robot moves again.
        client.set_mode(1)
        client.set_manual_velocity(0.3, 0.0)
        pose_before = list(client.pose)
        assert client.request_arm() is True
        drive_client(client, 0.8)
        assert client.last_telemetry.mode == int(proto.Mode.MANUAL)
        assert client.is_robot_armed and any(r > 0 for r in client.last_telemetry.wheel_rpm)
        assert client.pose[0] > pose_before[0] + 0.08
    finally:
        client.disconnect()
        server.stop()


# --------------------------------------------------------------------------- #
# 4. Command watchdog: silence > 500 ms stops robot, latches bit4, emits EVENT 0x0004
# --------------------------------------------------------------------------- #

def test_e2e_command_timeout_500ms_watchdog_and_recovery():
    server = RobotServer(host="127.0.0.1", port=0, scenario="normal", seed=42).start()
    raw = RawRobotLink("127.0.0.1", server.port)
    try:
        raw.wait_for(lambda f: f.msg_type == int(proto.MsgType.HELLO), timeout=2.0)
        tel0 = raw.wait_for(lambda f: f.msg_type == int(proto.MsgType.TELEMETRY), timeout=2.0).decode()
        assert tel0.mode == int(proto.Mode.IDLE)
        # Arm & drive with COMMAND every 0.1 s (well within 500 ms).
        for _ in range(6):
            raw.send_command(1, ARM, 0.5)
            raw.pump(0.1)
        assert server.robot.armed is True and server.robot.speed_mps > 0.3
        raw.wait_for(
            lambda f: f.msg_type == int(proto.MsgType.TELEMETRY) and f.decode().mode == int(proto.Mode.MANUAL), timeout=1.0
        )
        # One final command, then silence (socket stays open, no more COMMAND frames).
        raw.send_command(1, ARM, 0.5)
        raw.pump(0.03)
        t_last_cmd_robot = server.robot.now
        last_moving_index = len(raw.frames)
        # EVENT 0x0004 must arrive once the 500 ms window elapses.
        ev_frame = raw.wait_for(
            lambda f: f.msg_type == int(proto.MsgType.EVENT) and f.decode().code == int(proto.EventCode.LINK_TIMEOUT),
            timeout=1.6,
            start_index=last_moving_index,
        )
        ev = ev_frame.decode()
        assert ev.level == int(proto.EventLevel.ERROR) and ev.code == 4
        assert 480 <= ev.value <= 700, f"timeout value {ev.value} ms"
        # The EVENT is flushed from the tick before that tick's TELEMETRY; wait for the stop telemetry.
        raw.wait_for(
            lambda f: f.msg_type == int(proto.MsgType.TELEMETRY) and f.decode().mode == int(proto.Mode.IDLE),
            timeout=0.6,
            start_index=last_moving_index,
        )
        # First telemetry reporting IDLE/zero speed must not precede 500 ms of silence.
        new_tels = [f.decode() for f in raw.frames[last_moving_index:] if f.msg_type == int(proto.MsgType.TELEMETRY)]
        fault_tels = [t for t in new_tels if t.mode == int(proto.Mode.IDLE)]
        assert fault_tels, "no telemetry showing timeout stop"
        first_fault = fault_tels[0]
        elapsed_ms = first_fault.timestamp_ms - int(round(t_last_cmd_robot * 1000))
        assert 450 <= elapsed_ms <= 700, f"robot stopped after {elapsed_ms} ms, expected ~500 ms"
        assert first_fault.wheel_rpm == [0, 0, 0, 0]
        assert first_fault.fault_flags & int(proto.FaultFlag.LINK_TIMEOUT)
        # It stays stopped.
        raw.pump(0.4)
        tail = [f.decode() for f in raw.frames if f.msg_type == int(proto.MsgType.TELEMETRY)][-3:]
        assert all(t.mode == int(proto.Mode.IDLE) and t.wheel_rpm == [0, 0, 0, 0] for t in tail)

        # ARM without clear_faults is refused (FAULT, detail bit4 = 0x10).
        seq = raw.send_command(1, ARM, 0.4)
        ack = raw.wait_for(
            lambda f: f.msg_type == int(proto.MsgType.ACK) and f.decode().acked_seq == seq, timeout=1.2
        ).decode()
        assert ack.status == int(proto.AckStatus.FAULT) and ack.detail == int(proto.FaultFlag.LINK_TIMEOUT)

        # clear_faults + ARM resumes normal driving.
        base_idx = len(raw.frames)
        seq = raw.send_command(1, ARM | CLEAR_FAULTS, 0.4)
        ack = raw.wait_for(
            lambda f: f.msg_type == int(proto.MsgType.ACK) and f.decode().acked_seq == seq, timeout=1.2
        ).decode()
        assert ack.status == int(proto.AckStatus.OK) and ack.detail == 0
        for _ in range(5):
            raw.send_command(1, ARM, 0.4)
            raw.pump(0.1)
        resumed = [f.decode() for f in raw.frames[base_idx:] if f.msg_type == int(proto.MsgType.TELEMETRY)]
        assert any(t.mode == int(proto.Mode.MANUAL) and any(r > 0 for r in t.wheel_rpm) for t in resumed)
        assert server.robot.speed_mps > 0.2
    finally:
        raw.close()
        server.stop()


# --------------------------------------------------------------------------- #
# 5. Scenario injection over TCP: over-temperature triggers EVENT, latch, disarm
# --------------------------------------------------------------------------- #

def test_e2e_scenario_overtemp_event_fault_and_relatch():
    server = RobotServer(host="127.0.0.1", port=0, scenario="overtemp", config=RobotConfig(dt=0.01), seed=42).start()
    client = RobotClient()
    try:
        assert client.connect_tcp("127.0.0.1", server.port, timeout=2.0)
        drive_client(client, 0.35)
        client.set_mode(1)
        client.set_manual_velocity(0.4, 0.0)
        assert client.request_arm() is True
        drive_client(client, 0.28)
        # t ~ 0.65 s: robot is driving, the 0.8 s temperature step has not happened yet.
        assert client.last_telemetry.mode == int(proto.Mode.MANUAL)
        assert any(r > 0 for r in client.last_telemetry.wheel_rpm)

        # Wait for the over-temperature error event (injection at 0.8 s, 70 C crossing ~1.3 s).
        deadline = time.monotonic() + 4.5
        while time.monotonic() < deadline:
            client.tick()
            tel_now = client.last_telemetry
            if (
                any(e.source == "robot" and e.code == int(proto.EventCode.OVERTEMP) and e.level == "error" for e in client.events)
                and tel_now is not None
                and (tel_now.fault_flags & int(proto.FaultFlag.OVERTEMP))
                and not client.arm_requested
            ):
                break
            time.sleep(0.02)
        robot_events = [e for e in client.events if e.source == "robot"]
        temp_events = [e for e in robot_events if e.code == int(proto.EventCode.OVERTEMP)]
        assert [e.level for e in temp_events] == ["warning", "error"], [(e.level, e.label) for e in robot_events]
        assert temp_events[1].value is not None and 6990 <= temp_events[1].value <= 7150
        tel = client.last_telemetry
        assert tel.temperature_c > 70.0
        assert tel.mode == int(proto.Mode.IDLE) and tel.wheel_rpm == [0, 0, 0, 0]
        assert tel.fault_flags & int(proto.FaultFlag.OVERTEMP)
        assert not client.arm_requested and not client.request_arm()
        raw = RawRobotLink("127.0.0.1", server.port)
        try:
            seq = raw.send_command(1, ARM, 0.4)
            ack = raw.wait_for(lambda f: f.msg_type == int(proto.MsgType.ACK) and f.decode().acked_seq == seq)
            assert ack.decode().status == int(proto.AckStatus.FAULT)
        finally:
            raw.close()
        pose_frozen = list(client.pose)
        drive_client(client, 0.3)
        assert client.pose == pytest.approx(pose_frozen, abs=1e-9)
        assert client.last_telemetry.temperature_c > 70.0

        # ARM again while the fault is latched -> rejected, stays IDLE.
        client.set_mode(1)
        client.request_arm()
        drive_client(client, 0.3)
        assert client.is_robot_armed is False and client.arm_requested is False
        assert client.last_telemetry.mode == int(proto.Mode.IDLE)

        # clear_faults cannot clear a condition that is still physically present:
        # it immediately re-latches and ARM is refused with FAULT.
        client.request_clear_faults()
        drive_client(client, 0.15)
        assert client.last_telemetry.fault_flags & int(proto.FaultFlag.OVERTEMP)
        client.request_arm()
        drive_client(client, 0.3)
        assert client.is_robot_armed is False
        assert client.last_telemetry.fault_flags & int(proto.FaultFlag.OVERTEMP)
        assert client.pose == pytest.approx(pose_frozen, abs=1e-9)
    finally:
        client.disconnect()
        server.stop()


# --------------------------------------------------------------------------- #
# 6. Scenario injection over TCP: gas pulse triggers warning+error, then recovers
# --------------------------------------------------------------------------- #

def test_e2e_scenario_gas_event_disarm_and_clear_recovery():
    scenario = Scenario(
        name="gas_pulse",
        description="Gas pulse to 900 ppm then back to 18 ppm, for latch+recovery testing.",
        gas_tau_s=0.15,
        temp_tau_s=0.4,
        injections=[Injection(at_s=0.4, kind="gas", value=900.0), Injection(at_s=1.25, kind="gas", value=18.0)],
    )
    server = RobotServer(host="127.0.0.1", port=0, scenario=scenario, seed=42).start()
    client = RobotClient()
    try:
        assert client.connect_tcp("127.0.0.1", server.port, timeout=2.0)
        drive_client(client, 0.2)
        client.set_mode(1)
        client.set_manual_velocity(0.3, 0.0)
        assert client.request_arm() is True
        # Wait for gas error event (fault disarms the robot automatically).
        deadline = time.monotonic() + 3.5
        while time.monotonic() < deadline:
            client.tick()
            tel_now = client.last_telemetry
            if (
                any(e.source == "robot" and e.code == int(proto.EventCode.GAS) and e.level == "error" for e in client.events)
                and tel_now is not None
                and (tel_now.fault_flags & int(proto.FaultFlag.GAS))
                and not client.arm_requested
            ):
                break
            time.sleep(0.02)
        gas_events = [e for e in client.events if e.source == "robot" and e.code == int(proto.EventCode.GAS)]
        assert [e.level for e in gas_events] == ["warning", "error"], [(e.level, e.label) for e in client.events]
        assert gas_events[1].value is not None and 6000 <= gas_events[1].value <= 6250
        tel = client.last_telemetry
        assert tel.gas_ppm > 600.0 and tel.mode == int(proto.Mode.IDLE)
        assert tel.fault_flags & int(proto.FaultFlag.GAS)
        assert tel.wheel_rpm == [0, 0, 0, 0]
        assert client.arm_requested is False
        pose_frozen = list(client.pose)

        # Wait for the gas pulse to fall back below the error threshold.
        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline:
            client.tick()
            if client.last_telemetry.gas_ppm < 450.0:
                break
            time.sleep(0.02)
        assert client.last_telemetry.gas_ppm < 450.0
        assert client.last_telemetry.fault_flags & int(proto.FaultFlag.GAS)  # still latched
        # ARM without clearing is still refused.
        client.request_arm()
        drive_client(client, 0.25)
        assert client.is_robot_armed is False
        assert client.last_telemetry.fault_flags & int(proto.FaultFlag.GAS)

        # clear_faults now clears the latch; ARM resumes and the robot moves again.
        client.request_clear_faults()
        drive_client(client, 0.2)
        assert not (client.last_telemetry.fault_flags & int(proto.FaultFlag.GAS))
        client.set_mode(1)
        client.set_manual_velocity(0.3, 0.0)
        assert client.request_arm() is True
        drive_client(client, 0.8)
        assert client.last_telemetry.mode == int(proto.Mode.MANUAL)
        assert client.last_telemetry.fault_flags == 0
        assert client.is_robot_armed and any(r > 0 for r in client.last_telemetry.wheel_rpm)
        assert client.pose[0] > pose_frozen[0] + 0.05
    finally:
        client.disconnect()
        server.stop()
