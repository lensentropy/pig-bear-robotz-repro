"""Transport-independent monitoring / control backend for the PyQt5 host.

``RobotClient`` owns one PigBear Link v1 byte stream (TCP or serial), parses
incoming frames with the shared :class:`pigbear_protocol.StreamParser`,
maintains odometry, history and alarm logs, sends periodic HEARTBEAT (5 Hz) and
COMMAND (10 Hz) frames while connected, and optionally closes the navigation
loop in AUTO mode using A* + DWA.

The backend has no Qt imports, so it can be driven from tests or scripts::

    client = RobotClient(navigation=NavigationController(default_demo_map()))
    client.connect_tcp("127.0.0.1", 8765)
    for _ in range(40):
        client.tick()
        time.sleep(0.05)
"""

from __future__ import annotations

import math
import time
from collections import deque
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Sequence, Tuple, Union

import pigbear_protocol as proto

from .alarms import (
    ACK_STATUS_NAMES,
    DEFAULT_THRESHOLDS,
    EVENT_LEVEL_NAMES,
    EVENT_LEVEL_ZH,
    EVENT_LABELS,
    HostThresholds,
    active_alarms as evaluate_active_alarms,
    describe_capabilities,
    event_label,
    mode_label,
)
from .navigation import DWACommand, NavigationController, wrap_angle
from .report import build_html_report, export_csv
from .transport import SerialTransport, TcpTransport, Transport, TransportError, parse_endpoint

Mode = proto.Mode
CommandFlags = proto.CommandFlags


@dataclass
class LogEntry:
    wall_time: str
    mono_time: float
    sim_time_ms: Optional[int]
    level: str  # "info" | "warning" | "error"
    source: str  # "robot" | "host" | "derived"
    code: Optional[int]
    label: str
    value: Optional[int] = None
    detail: str = ""

    @property
    def level_zh(self) -> str:
        return {"info": "信息", "warning": "警告", "error": "错误"}.get(self.level, self.level)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class AckRecord:
    wall_time: str
    mono_time: float
    seq: int
    status: int
    detail: int
    status_name: str


@dataclass
class ClientConfig:
    command_interval_s: float = 0.1
    heartbeat_interval_s: float = 0.2
    link_timeout_s: float = 1.0
    record_interval_s: float = 0.2
    history_limit: int = 20000
    wheel_radius_m: float = 0.060
    track_width_m: float = 0.32
    event_limit: int = 500
    ack_limit: int = 200
    max_odometry_dt_s: float = 0.5


def _iso_now() -> str:
    return datetime.now().isoformat(timespec="milliseconds")


def _clamp(value: float, lo: float, hi: float) -> float:
    value = float(value)
    if not math.isfinite(value):
        raise ValueError("控制目标必须是有限数值")
    return max(lo, min(hi, value))


class RobotClient:
    """Upper-computer protocol backend (single-threaded, poll-driven)."""

    def __init__(
        self,
        *,
        command_interval_s: float = 0.1,
        heartbeat_interval_s: float = 0.2,
        link_timeout_s: float = 1.0,
        record_interval_s: float = 0.2,
        history_limit: int = 20000,
        wheel_radius_m: float = 0.060,
        track_width_m: float = 0.32,
        thresholds: Optional[HostThresholds] = None,
        navigation: Optional[NavigationController] = None,
        event_limit: int = 500,
        ack_limit: int = 200,
    ) -> None:
        for value in (command_interval_s, heartbeat_interval_s, link_timeout_s, record_interval_s,
                      wheel_radius_m, track_width_m):
            if not math.isfinite(value) or value <= 0:
                raise ValueError("intervals and vehicle dimensions must be finite and positive")
        if command_interval_s >= proto.COMMAND_TIMEOUT_S:
            raise ValueError("command_interval_s must be well below the 500 ms robot timeout")
        self.config = ClientConfig(
            command_interval_s=float(command_interval_s),
            heartbeat_interval_s=float(heartbeat_interval_s),
            link_timeout_s=float(link_timeout_s),
            record_interval_s=float(record_interval_s),
            history_limit=int(history_limit),
            wheel_radius_m=float(wheel_radius_m),
            track_width_m=float(track_width_m),
            event_limit=int(event_limit),
            ack_limit=int(ack_limit),
        )
        self.thresholds = thresholds or DEFAULT_THRESHOLDS
        self.navigation = navigation

        self.transport: Optional[Transport] = None
        self.connected: bool = False
        self.status: str = "disconnected"  # disconnected | connected | link_stale
        self.last_disconnect_reason: str = ""
        self.source = ""
        self.last_error: str = ""

        # Protocol receive state
        self.parser = proto.StreamParser()
        self.hello: Optional[proto.Hello] = None
        self.last_telemetry: Optional[proto.Telemetry] = None
        self.last_heartbeat: Optional[proto.Heartbeat] = None
        self.last_ack: Optional[proto.Ack] = None
        self.last_rx_time: float = 0.0
        self.last_telemetry_time: float = 0.0
        self.last_tx_time: float = 0.0
        self._connected_at: float = 0.0

        # Counters
        self.frames_rx: int = 0
        self.frames_tx: int = 0
        self.commands_sent: int = 0
        self._tx_seq: int = 0

        # Periodic TX scheduling
        self._next_heartbeat_time: float = math.inf
        self._next_command_time: float = math.inf

        # Desired control state (setpoints from the UI)
        self.mode_target: int = int(Mode.IDLE)
        self.arm_requested: bool = False
        self.linear_setpoint: float = 0.0
        self.angular_setpoint: float = 0.0
        self.pitch_target_deg: float = 0.0
        self.roll_target_deg: float = 0.0
        self.suspension_targets_mm: List[float] = [60.0, 60.0, 60.0, 60.0]
        self._clear_faults_pending: bool = False
        self._clear_estop_pending: bool = False
        self._estop_latched: bool = False
        self._ignore_estop_until: float = 0.0
        self._last_reject_key: Optional[Tuple[int, int, int]] = None
        self._last_reject_log_time: float = -math.inf

        self.last_command: Optional[proto.Command] = None
        self.commanded: Tuple[float, float] = (0.0, 0.0)
        self.nav_command: Optional[DWACommand] = None

        # Odometry / pose estimate (TELEMETRY carries no x/y/yaw; host integrates it)
        self.pose: List[float] = [0.0, 0.0, 0.0]
        self._last_odom_ts_ms: Optional[int] = None
        self.estimated_speed: float = 0.0
        self.estimated_angular: float = 0.0

        # Logs & history
        self.events: Deque[LogEntry] = deque(maxlen=self.config.event_limit)
        self.acks: Deque[AckRecord] = deque(maxlen=self.config.ack_limit)
        self.records: List[Dict[str, Any]] = []
        self._last_record_time: float = -math.inf

    # Time and logging helpers
    @staticmethod
    def _now(now: Optional[float]) -> float:
        return time.monotonic() if now is None else float(now)

    def _log(
        self,
        now: float,
        level: str,
        label: str,
        detail: str = "",
        *,
        source: str = "host",
        code: Optional[int] = None,
        value: Optional[int] = None,
    ) -> LogEntry:
        entry = LogEntry(
            wall_time=_iso_now(),
            mono_time=round(now, 3),
            sim_time_ms=int(self.last_telemetry.timestamp_ms) if self.last_telemetry is not None else None,
            level=level,
            source=source,
            code=code,
            label=label,
            value=value,
            detail=detail,
        )
        self.events.append(entry)
        return entry

    # Connection management
    @property
    def transport_description(self) -> str:
        return self.transport.description if self.transport is not None else "未连接"

    def _reset_session(self) -> None:
        self.parser = proto.StreamParser()
        self.hello = None
        self.last_telemetry = None
        self.last_heartbeat = None
        self.last_ack = None
        self.last_telemetry_time = 0.0
        self.frames_rx = 0
        self.frames_tx = 0
        self.commands_sent = 0
        self._tx_seq = 0
        self.arm_requested = False
        self._clear_faults_pending = False
        self._clear_estop_pending = False
        self._estop_latched = False
        self._ignore_estop_until = 0.0
        self._last_reject_key = None
        self._last_reject_log_time = -math.inf
        self.last_command = None
        self.commanded = (0.0, 0.0)
        self.nav_command = None
        self.pose = [0.0, 0.0, 0.0]
        self._last_odom_ts_ms = None
        self.estimated_speed = 0.0
        self.estimated_angular = 0.0
        self.mode_target = int(Mode.IDLE)
        self.records.clear()
        self.events.clear()
        self.acks.clear()
        self._last_record_time = -math.inf
        self.last_error = ""
        self._cancel_motion()

    def _cancel_motion(self) -> None:
        self.arm_requested = False
        self.nav_command = None
        self.commanded = (0.0, 0.0)
        self.linear_setpoint = self.angular_setpoint = 0.0
        self.pitch_target_deg = self.roll_target_deg = 0.0
        self.suspension_targets_mm = [60.0] * 4
        self.clear_goal()

    def _feedback_age(self, now: float) -> float:
        return now - (self.last_telemetry_time if self.last_telemetry is not None else self._connected_at)

    def _check_feedback(self, now: float) -> None:
        age = self._feedback_age(now)
        if age >= min(self.config.link_timeout_s, proto.COMMAND_TIMEOUT_S):
            if self.status != "link_stale":
                self._log(now, "error", "遥测超时", f"{age:.2f} s 未更新，撤销使能")
                self._cancel_motion()
                self.status = "link_stale"
        elif self.status == "link_stale" and self.last_telemetry is not None:
            self.status = "connected"

    def _attach(self, transport: Transport, now: Optional[float] = None) -> bool:
        now = self._now(now)
        if self.connected or self.transport is not None:
            self.disconnect("切换连接")
        self._reset_session()
        self.transport = transport
        self.source = transport.description
        self.connected = True
        self.status = "connected"
        self.last_disconnect_reason = ""
        self.last_rx_time = now
        self._connected_at = now
        self._next_heartbeat_time = now
        self._next_command_time = now
        self._log(now, "info", "已连接", transport.description)
        return True

    def connect_tcp(self, host: str = "127.0.0.1", port: int = proto.DEFAULT_TCP_PORT, timeout: float = 2.0) -> bool:
        transport = TcpTransport(host, int(port), connect_timeout=timeout)
        try:
            transport.open()
        except TransportError as exc:
            self.last_error = str(exc)
            self._log(time.monotonic(), "error", "连接失败", str(exc))
            return False
        return self._attach(transport)

    def connect_serial(self, port: str, baudrate: int = proto.DEFAULT_BAUDRATE) -> bool:
        transport = SerialTransport(port, int(baudrate))
        try:
            transport.open()
        except TransportError as exc:
            self.last_error = str(exc)
            self._log(time.monotonic(), "error", "串口打开失败", str(exc))
            return False
        return self._attach(transport)

    def connect_endpoint(self, url: str, timeout: float = 2.0) -> bool:
        """Connect using ``tcp://host:port`` / ``serial://COM3?baud=115200`` / ``COM3``."""
        try:
            transport = parse_endpoint(url, connect_timeout=timeout)
            transport.open()
        except TransportError as exc:
            self.last_error = str(exc)
            self._log(time.monotonic(), "error", "连接失败", str(exc))
            return False
        return self._attach(transport)

    def disconnect(self, reason: str = "用户断开") -> None:
        now = time.monotonic()
        transport = self.transport
        was_linked = self.connected or transport is not None
        self._cancel_motion()
        if self.connected and transport is not None and self.last_command is not None and self.last_command.arm:
            stop = proto.Command(mode_target=int(Mode.ESTOP if self._estop_latched else Mode.IDLE),
                                 suspension_target_mm=[0.0] * 4)
            try:
                transport.write(proto.encode_message(stop, self._tx_seq & 0xFF))
            except TransportError as exc:
                self._log(now, "error", "停止指令未送达", str(exc))
        self.transport = None
        self.connected = False
        self.status = "disconnected"
        self.last_disconnect_reason = reason
        if transport is not None:
            transport.close()
        self.arm_requested = False
        self._clear_faults_pending = False
        self._clear_estop_pending = False
        self._estop_latched = False
        self.nav_command = None
        self.commanded = (0.0, 0.0)
        self._next_heartbeat_time = math.inf
        self._next_command_time = math.inf
        if was_linked:
            self._log(now, "warning", "连接已断开", reason)

    # Frame handling
    def _send_frame(self, message: proto.Message, now: float) -> bool:
        if not self.connected or self.transport is None:
            return False
        try:
            frame = proto.encode_message(message, self._tx_seq & 0xFF)
        except Exception as exc:
            self._log(now, "error", "编码失败", str(exc))
            return False
        try:
            self.transport.write(frame)
        except TransportError as exc:
            self.last_error = str(exc)
            self.disconnect(f"发送失败：{exc}")
            return False
        self._tx_seq = (self._tx_seq + 1) & 0xFF
        self.frames_tx += 1
        self.last_tx_time = now
        return True

    def _handle_frame(self, frame: proto.Frame, now: float) -> None:
        msg_type = int(frame.msg_type)
        if msg_type == int(proto.MsgType.HELLO):
            hello = frame.decode()
            assert isinstance(hello, proto.Hello)
            self.hello = hello
            self._log(
                now,
                "info",
                "HELLO 已握手",
                f"固件 v{hello.fw_major}.{hello.fw_minor}.{hello.fw_patch}，能力：{describe_capabilities(hello.capabilities)}，"
                f"最大负载 {hello.max_payload} 字节，协议 v{hello.protocol_version}",
                source="robot",
            )
        elif msg_type == int(proto.MsgType.TELEMETRY):
            telemetry = frame.decode()
            assert isinstance(telemetry, proto.Telemetry)
            self._apply_telemetry(telemetry, now)
        elif msg_type == int(proto.MsgType.HEARTBEAT):
            heartbeat = frame.decode()
            assert isinstance(heartbeat, proto.Heartbeat)
            self.last_heartbeat = heartbeat
            self.last_rx_time = now
        elif msg_type == int(proto.MsgType.ACK):
            ack = frame.decode()
            assert isinstance(ack, proto.Ack)
            self.last_ack = ack
            name = ACK_STATUS_NAMES.get(int(ack.status), str(ack.status))
            self.acks.append(
                AckRecord(_iso_now(), round(now, 3), int(ack.acked_seq), int(ack.status), int(ack.detail), name)
            )
            if int(ack.status) != int(proto.AckStatus.OK):
                key = (int(ack.acked_seq), int(ack.status), int(ack.detail))
                if key != self._last_reject_key or now - self._last_reject_log_time >= 1.0:
                    self._last_reject_key = key
                    self._last_reject_log_time = now
                    level = "warning" if int(ack.status) in (int(proto.AckStatus.BUSY), int(proto.AckStatus.ESTOP_ACTIVE)) else "error"
                    self._log(
                        now,
                        level,
                        "命令被拒绝",
                        f"ACK seq={ack.acked_seq} status={name} detail=0x{int(ack.detail) & 0xFF:02X}",
                    )
                if int(ack.status) == int(proto.AckStatus.ESTOP_ACTIVE):
                    self._estop_latched = True
                if self.arm_requested and int(ack.status) in (
                    int(proto.AckStatus.FAULT),
                    int(proto.AckStatus.INVALID),
                    int(proto.AckStatus.ESTOP_ACTIVE),
                ):
                    self._cancel_motion()
            else:
                self._last_reject_key = None
            # Keep last_rx_time fresh on ACK too (link liveness).
            self.last_rx_time = now
        elif msg_type == int(proto.MsgType.EVENT):
            event = frame.decode()
            assert isinstance(event, proto.Event)
            level = EVENT_LEVEL_NAMES.get(int(event.level), "info")
            self._log(
                now,
                level,
                event_label(event.code),
                f"触发值 {event.value}（0x{int(event.code):04X}）",
                source="robot",
                code=int(event.code),
                value=int(event.value),
            )
            self.last_rx_time = now

    def _apply_telemetry(self, t: proto.Telemetry, now: float) -> None:
        if self.last_telemetry is not None:
            delta = (int(t.timestamp_ms) - int(self.last_telemetry.timestamp_ms)) & 0xFFFFFFFF
            if delta == 0 and int(t.mode) != int(Mode.ESTOP) and not t.fault_flags:
                return
            if delta >= 0x80000000:
                self._cancel_motion()
                self._last_odom_ts_ms = None
                self._log(now, "warning", "设备时钟回退", "已撤销使能")
            if delta == 0:
                now = self.last_telemetry_time
        if t.fault_flags and self.arm_requested:
            self._cancel_motion()
            self._log(now, "error", "设备故障，已撤销使能", f"0x{int(t.fault_flags):02X}")
        self.last_telemetry = t
        self.last_telemetry_time = now
        self.last_rx_time = now

        ts_ms = int(t.timestamp_ms)
        if self._last_odom_ts_ms is None:
            dt_s = 0.0
        else:
            dt_ms = (ts_ms - self._last_odom_ts_ms) & 0xFFFFFFFF
            if dt_ms >= 0x80000000:
                dt_ms -= 0x100000000
            if dt_ms < 0:
                dt_ms = 0
            dt_s = min(dt_ms / 1000.0, self.config.max_odometry_dt_s)
        self._last_odom_ts_ms = ts_ms
        avg_rpm = sum(t.wheel_rpm) / 4.0
        circumference = 2.0 * math.pi * self.config.wheel_radius_m
        v_est = avg_rpm * circumference / 60.0
        w_est = math.radians(t.yaw_rate_dps)
        if dt_s > 0:
            x, y, theta = self.pose
            theta_mid = theta + 0.5 * w_est * dt_s
            x += v_est * math.cos(theta_mid) * dt_s
            y += v_est * math.sin(theta_mid) * dt_s
            theta = wrap_angle(theta + w_est * dt_s)
            self.pose = [x, y, theta]
        self.estimated_speed = v_est
        self.estimated_angular = w_est

        if int(t.mode) == int(Mode.ESTOP) and not self._estop_latched and now >= self._ignore_estop_until:
            self._estop_latched = True
            self._cancel_motion()
            self._log(now, "warning", "急停锁存")

        if now - self._last_record_time >= self.config.record_interval_s or not self.records:
            self._append_record(now, t)

    def _append_record(self, now: float, t: proto.Telemetry) -> None:
        x, y, theta = self.pose
        record: Dict[str, Any] = {
            "wall_time": _iso_now(),
            "host_monotonic_s": round(now, 3),
            "timestamp_ms": int(t.timestamp_ms),
            "mode": int(t.mode),
            "mode_name": mode_label(t.mode),
            "armed": 1 if int(t.mode) in (int(Mode.MANUAL), int(Mode.AUTO)) else 0,
            "x_m": round(x, 4),
            "y_m": round(y, 4),
            "yaw_rad": round(theta, 4),
            "yaw_deg": round(math.degrees(theta), 2),
            "pitch_deg": round(float(t.pitch_deg), 3),
            "roll_deg": round(float(t.roll_deg), 3),
            "yaw_rate_dps": round(float(t.yaw_rate_dps), 3),
            "susp_fl_mm": round(float(t.suspension_mm[0]), 2),
            "susp_fr_mm": round(float(t.suspension_mm[1]), 2),
            "susp_rl_mm": round(float(t.suspension_mm[2]), 2),
            "susp_rr_mm": round(float(t.suspension_mm[3]), 2),
            "battery_mv": int(t.battery_mv),
            "battery_v": round(int(t.battery_mv) / 1000.0, 3),
            "temperature_c": round(float(t.temperature_c), 3),
            "humidity_pct": round(float(t.humidity_pct), 3),
            "gas_ppm": round(float(t.gas_ppm), 3),
            "rpm_fl": int(t.wheel_rpm[0]),
            "rpm_fr": int(t.wheel_rpm[1]),
            "rpm_rl": int(t.wheel_rpm[2]),
            "rpm_rr": int(t.wheel_rpm[3]),
            "fault_flags": int(t.fault_flags),
            "est_v_mps": round(self.estimated_speed, 4),
            "est_w_rps": round(self.estimated_angular, 4),
            "cmd_v_mps": round(self.commanded[0], 4),
            "cmd_w_rps": round(self.commanded[1], 4),
            "nav_status": self.navigation.status if self.navigation is not None else "",
        }
        self.records.append(record)
        limit = self.config.history_limit
        if len(self.records) > limit:
            del self.records[: len(self.records) - limit]
        self._last_record_time = now

    # Polling and periodic TX
    def poll(self, now: Optional[float] = None) -> int:
        """Read all currently available bytes, dispatch frames. Returns frames processed."""
        now = self._now(now)
        processed = 0
        if not self.connected or self.transport is None:
            return 0
        self._check_feedback(now)
        for _ in range(16):
            try:
                data = self.transport.read(4096)
            except TransportError as exc:
                self.last_error = str(exc)
                self.disconnect(f"读取失败：{exc}")
                return processed
            if not data:
                break
            try:
                frames = self.parser.feed(data)
            except Exception as exc:  # pragma: no cover - defensive
                self._log(now, "error", "协议解析异常", str(exc))
                frames = []
            self.frames_rx += len(frames)
            for frame in frames:
                self._handle_frame(frame, now)
                processed += 1
                if not self.connected:
                    return processed
            if len(data) < 4096:
                break

        self._check_feedback(now)
        return processed

    def tick(self, now: Optional[float] = None) -> None:
        """One UI/control cycle: poll RX, then send periodic HEARTBEAT / COMMAND."""
        now = self._now(now)
        if not self.connected:
            return
        self.poll(now)
        if not self.connected:
            return
        if now >= self._next_heartbeat_time:
            self._next_heartbeat_time = now + self.config.heartbeat_interval_s
            self._send_frame(proto.Heartbeat(uptime_ms=int(now * 1000.0) & 0xFFFFFFFF), now)
        if self.connected and now >= self._next_command_time:
            self._next_command_time = now + self.config.command_interval_s
            self._transmit_command(now)

    # COMMAND construction / transmission
    def _build_command(self, now: float) -> proto.Command:
        if self._estop_latched:
            self.nav_command = None
            return proto.Command(
                mode_target=int(Mode.ESTOP),
                command_flags=0,
                linear_mps=0.0,
                angular_rps=0.0,
                pitch_target_deg=0.0,
                roll_target_deg=0.0,
                suspension_target_mm=[0.0, 0.0, 0.0, 0.0],
            )

        flags = 0
        if self._clear_estop_pending:
            flags |= int(CommandFlags.CLEAR_ESTOP)
        if self._clear_faults_pending:
            flags |= int(CommandFlags.CLEAR_FAULTS)
        mode_target = int(self.mode_target)
        armed_control = bool(self.arm_requested and mode_target in (int(Mode.MANUAL), int(Mode.AUTO)))

        if not armed_control:
            self.nav_command = None
            # Non-zero speed or height targets must be accompanied by arm; an
            # unarmed host therefore sends an all-zero IDLE command.
            return proto.Command(
                mode_target=int(Mode.IDLE),
                command_flags=flags,
                linear_mps=0.0,
                angular_rps=0.0,
                pitch_target_deg=0.0,
                roll_target_deg=0.0,
                suspension_target_mm=[0.0, 0.0, 0.0, 0.0],
            )

        flags |= int(CommandFlags.ARM)
        if mode_target == int(Mode.AUTO):
            linear = 0.0
            angular = 0.0
            if self.navigation is not None and self.navigation.goal is not None:
                nav_cmd = self.navigation.update((self.pose[0], self.pose[1], self.pose[2]), now)
                self.nav_command = nav_cmd
                linear = nav_cmd.linear_mps
                angular = nav_cmd.angular_rps
            else:
                self.nav_command = None
        else:
            self.nav_command = None
            linear = self.linear_setpoint
            angular = self.angular_setpoint

        return proto.Command(
            mode_target=mode_target,
            command_flags=flags,
            linear_mps=_clamp(linear, -proto.LIMIT_LINEAR_MPS, proto.LIMIT_LINEAR_MPS),
            angular_rps=_clamp(angular, -proto.LIMIT_ANGULAR_RPS, proto.LIMIT_ANGULAR_RPS),
            pitch_target_deg=_clamp(self.pitch_target_deg, -15.0, 15.0),
            roll_target_deg=_clamp(self.roll_target_deg, -15.0, 15.0),
            suspension_target_mm=[_clamp(v, proto.LIMIT_SUSPENSION_MIN_MM, proto.LIMIT_SUSPENSION_MAX_MM) for v in self.suspension_targets_mm],
        )

    def _transmit_command(self, now: float) -> bool:
        command = self._build_command(now)
        if not self._send_frame(command, now):
            return False
        self.last_command = command
        self.commands_sent += 1
        if command.arm:
            self.commanded = (float(command.linear_mps), float(command.angular_rps))
        else:
            self.commanded = (0.0, 0.0)
        self._clear_faults_pending = False
        self._clear_estop_pending = False
        return True

    def send_command_now(self, now: Optional[float] = None) -> bool:
        """Transmit a COMMAND immediately (used by ESTOP / ARM / mode buttons)."""
        now = self._now(now)
        if not self.connected:
            return False
        self.poll(now)
        if not self.connected:
            return False
        ok = self._transmit_command(now)
        if ok:
            self._next_command_time = now + self.config.command_interval_s
        return ok

    # User-facing control API
    def set_mode(self, mode: Union[int, Mode]) -> None:
        value = int(mode)
        if value not in (int(Mode.IDLE), int(Mode.MANUAL), int(Mode.AUTO)):
            raise ValueError("mode must be IDLE(0), MANUAL(1) or AUTO(2); use emergency_stop() for ESTOP")
        self.mode_target = value
        if value == int(Mode.IDLE):
            self.arm_requested = False
        self.nav_command = None
        self.send_command_now()

    def request_arm(self) -> bool:
        now = self._now(None)
        if not self.connected:
            return False
        self.poll(now)
        if not self.connected or self.status != "connected" or self.last_telemetry is None:
            self._log(now, "warning", "无法使能", "等待遥测")
            return False
        if self.last_telemetry.fault_flags:
            self._log(now, "warning", "无法使能", "设备故障未解除")
            return False
        if self._estop_latched or self.last_telemetry.mode == int(Mode.ESTOP):
            self._log(now, "warning", "无法使能", "急停锁存中，请先解除急停")
            return False
        if int(self.mode_target) not in (int(Mode.MANUAL), int(Mode.AUTO)):
            self._log(now, "warning", "无法使能", "请先选择 MANUAL 或 AUTO 模式")
            return False
        self.arm_requested = True
        return self.send_command_now(now) and self.arm_requested

    def disarm(self) -> None:
        self.arm_requested = False
        self.nav_command = None
        self.send_command_now()

    def toggle_arm(self) -> bool:
        if self.arm_requested or self.is_robot_armed:
            self.disarm()
            return False
        return self.request_arm()

    def emergency_stop(self) -> bool:
        now = self._now(None)
        self._estop_latched = True
        self._cancel_motion()
        self._clear_estop_pending = False
        self._clear_faults_pending = False
        self.nav_command = None
        self._log(now, "error", "上位机发出急停", "COMMAND mode_target=ESTOP")
        return self.send_command_now(now)

    def clear_estop(self) -> bool:
        now = self._now(None)
        self._estop_latched = False
        self.arm_requested = False
        self._clear_estop_pending = True
        self._ignore_estop_until = now + 0.5
        self._log(now, "info", "上位机请求解除急停", "COMMAND clear_estop")
        return self.send_command_now(now)

    def request_clear_faults(self) -> bool:
        now = self._now(None)
        if self._estop_latched:
            return False
        self._cancel_motion()
        self._clear_faults_pending = True
        self._log(now, "info", "上位机请求清除可恢复故障", "COMMAND clear_faults")
        return self.send_command_now(now)

    def set_manual_velocity(self, linear_mps: float, angular_rps: float) -> None:
        self.linear_setpoint, self.angular_setpoint = (
            _clamp(linear_mps, -proto.LIMIT_LINEAR_MPS, proto.LIMIT_LINEAR_MPS),
            _clamp(angular_rps, -proto.LIMIT_ANGULAR_RPS, proto.LIMIT_ANGULAR_RPS),
        )

    def set_suspension_targets(self, values: Sequence[float]) -> None:
        if len(values) != 4:
            raise ValueError("need 4 suspension targets (FL, FR, RL, RR)")
        self.suspension_targets_mm = [
            _clamp(v, proto.LIMIT_SUSPENSION_MIN_MM, proto.LIMIT_SUSPENSION_MAX_MM) for v in values
        ]

    def set_attitude_targets(self, pitch_deg: float, roll_deg: float) -> None:
        self.pitch_target_deg, self.roll_target_deg = (
            _clamp(pitch_deg, -15.0, 15.0), _clamp(roll_deg, -15.0, 15.0)
        )

    def set_goal(self, x: float, y: float) -> bool:
        if self.navigation is None or not (math.isfinite(x) and math.isfinite(y)):
            return False
        ok = self.navigation.set_goal((float(x), float(y)))
        self.nav_command = None
        now = self._now(None)
        if ok and self.navigation.goal is not None:
            gx, gy = self.navigation.goal
            self._log(now, "info", "已设置导航目标", f"({gx:.2f}, {gy:.2f}) m")
        else:
            self._log(now, "warning", "导航目标不可用", f"({x:.2f}, {y:.2f}) m 附近没有可通行栅格")
        return ok

    def clear_goal(self) -> None:
        if self.navigation is not None:
            self.navigation.clear_goal()
        self.nav_command = None

    # Derived state for the UI / reports
    @property
    def is_robot_armed(self) -> bool:
        return self.status == "connected" and self.last_telemetry is not None and int(self.last_telemetry.mode) in (
            int(Mode.MANUAL),
            int(Mode.AUTO),
        )

    @property
    def estop_latched(self) -> bool:
        return self._estop_latched

    @property
    def robot_mode(self) -> Optional[int]:
        return int(self.last_telemetry.mode) if self.last_telemetry is not None else None

    @property
    def telemetry(self) -> Optional[proto.Telemetry]:
        return self.last_telemetry

    @property
    def link_age_s(self) -> float:
        if not self.connected:
            return math.inf
        return max(0.0, time.monotonic() - self.last_rx_time)

    def active_alarms(self) -> List[Any]:
        if self.status != "connected" or self.last_telemetry is None:
            return []
        return evaluate_active_alarms(self.last_telemetry, self.thresholds)

    def alarm_feed(self, limit: int = 60) -> List[LogEntry]:
        """Active derived alarms (newest state) followed by recent events, newest first."""
        items: List[LogEntry] = []
        now = time.monotonic()
        ts = int(self.last_telemetry.timestamp_ms) if self.last_telemetry is not None else None
        for alarm in self.active_alarms():
            items.append(
                LogEntry(
                    wall_time="当前",
                    mono_time=round(now, 3),
                    sim_time_ms=ts,
                    level=alarm.severity,
                    source="derived",
                    code=None,
                    label=alarm.label,
                    value=None,
                    detail=alarm.detail,
                )
            )
        for entry in reversed(self.events):
            items.append(entry)
            if len(items) >= limit:
                break
        return items[:limit]

    def info(self) -> Dict[str, Any]:
        hello = self.hello
        nav = self.navigation
        return {
            "transport": self.source or self.transport_description,
            "connected": self.connected,
            "status": self.status,
            "firmware": f"v{hello.fw_major}.{hello.fw_minor}.{hello.fw_patch}" if hello is not None else "—",
            "protocol_version": hello.protocol_version if hello is not None else "—",
            "frames_rx": self.frames_rx,
            "frames_tx": self.frames_tx,
            "commands_sent": self.commands_sent,
            "parser_errors": self.parser.stats.errors,
            "goal": f"({nav.goal[0]:.2f}, {nav.goal[1]:.2f}) m" if nav is not None and nav.goal is not None else "—",
            "nav_status": nav.status if nav is not None else "—",
            "mode": mode_label(self.last_telemetry.mode) if self.last_telemetry is not None else "—",
        }

    # Export
    def export_csv(self, path: Union[str, Path]) -> Path:
        return export_csv(self.records, path)

    def export_html_report(self, path: Union[str, Path]) -> Path:
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        build_html_report(
            self.records,
            events=[entry.to_dict() for entry in self.events],
            client_info=self.info(),
            path=out,
            active_alarms=self.active_alarms(),
        )
        return out


__all__ = ["LogEntry", "AckRecord", "ClientConfig", "RobotClient"]
