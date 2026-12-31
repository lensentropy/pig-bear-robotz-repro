from __future__ import annotations

import json
import math
import socket
import time
from collections import deque
from typing import Deque, List, Optional, Tuple

import rclpy
from diagnostic_msgs.msg import DiagnosticArray, DiagnosticStatus, KeyValue
from geometry_msgs.msg import PoseStamped, Twist
from rclpy.node import Node
from sensor_msgs.msg import BatteryState, Imu, RelativeHumidity, Temperature
from std_msgs.msg import Float32, Float32MultiArray, Int32MultiArray, String
from std_srvs.srv import Trigger

from .guard import BridgeGuard, MODE_ESTOP
from .path_setup import ensure_repo_paths

ensure_repo_paths()
import pigbear_protocol as proto  # noqa: E402

CMD_TIMEOUT_S = proto.COMMAND_TIMEOUT_S


def _wrap_angle(angle: float) -> float:
    return (angle + math.pi) % (2.0 * math.pi) - math.pi


class PigBearTelemetryBridge(Node):
    def __init__(self) -> None:
        super().__init__("pigbear_telemetry_bridge")
        self.declare_parameter("host", "127.0.0.1")
        self.declare_parameter("port", 8765)
        self.declare_parameter("command_rate_hz", 10.0)
        self.declare_parameter("heartbeat_rate_hz", 5.0)
        self.declare_parameter("reconnect_interval_s", 1.0)
        self.declare_parameter("wheel_radius_m", 0.060)
        self.declare_parameter("track_width_m", 0.32)
        self.declare_parameter("suspension_fl_mm", 60.0)
        self.declare_parameter("suspension_fr_mm", 60.0)
        self.declare_parameter("suspension_rl_mm", 60.0)
        self.declare_parameter("suspension_rr_mm", 60.0)
        self.declare_parameter("publish_diagnostics", True)

        self.host = str(self.get_parameter("host").value)
        self.port = int(self.get_parameter("port").value)
        self.command_interval_s = 1.0 / max(1.0, float(self.get_parameter("command_rate_hz").value))
        self.heartbeat_interval_s = 1.0 / max(1.0, float(self.get_parameter("heartbeat_rate_hz").value))
        self.reconnect_interval_s = float(self.get_parameter("reconnect_interval_s").value)
        self.wheel_radius_m = float(self.get_parameter("wheel_radius_m").value)
        self.track_width_m = float(self.get_parameter("track_width_m").value)
        self.suspension_targets = [
            float(self.get_parameter(f"suspension_{name}_mm").value) for name in ("fl", "fr", "rl", "rr")
        ]

        # ROS interface
        self.pub_temperature = self.create_publisher(Temperature, "~/temperature", 10)
        self.pub_humidity = self.create_publisher(RelativeHumidity, "~/humidity", 10)
        self.pub_gas = self.create_publisher(Float32, "~/gas_ppm", 10)
        self.pub_battery = self.create_publisher(BatteryState, "~/battery", 10)
        self.pub_imu = self.create_publisher(Imu, "~/imu", 10)
        self.pub_suspension = self.create_publisher(Float32MultiArray, "~/suspension_mm", 10)
        self.pub_wheel_rpm = self.create_publisher(Int32MultiArray, "~/wheel_rpm", 10)
        self.pub_pose = self.create_publisher(PoseStamped, "~/pose_estimate", 10)
        self.pub_diagnostics = self.create_publisher(DiagnosticArray, "~/diagnostics", 10)
        self.pub_status = self.create_publisher(String, "~/status", 10)
        # Relative topic "cmd_vel" resolves to /cmd_vel in the root namespace, matching nav_node.
        self.create_subscription(Twist, "cmd_vel", self._on_cmd_vel, 10)
        self.create_service(Trigger, "~/arm", self._srv_arm)
        self.create_service(Trigger, "~/disarm", self._srv_disarm)
        self.create_service(Trigger, "~/estop", self._srv_estop)
        self.create_service(Trigger, "~/clear_estop", self._srv_clear_estop)
        self.create_service(Trigger, "~/clear_faults", self._srv_clear_faults)

        # Link state
        self._sock: Optional[socket.socket] = None
        self._connected = False
        self._last_connect_attempt = -1e9
        self._parser = proto.StreamParser()
        self._tx_seq = 0
        self._last_rx = 0.0
        self._last_tx = 0.0
        self._next_command = 0.0
        self._next_heartbeat = 0.0
        self._hello: Optional[proto.Hello] = None
        self._telemetry: Optional[proto.Telemetry] = None
        self._last_ack: Optional[proto.Ack] = None
        self._events: Deque[dict] = deque(maxlen=20)

        # Control/safety state (ROS-independent and directly testable)
        self._guard = BridgeGuard(
            linear_limit_mps=proto.LIMIT_LINEAR_MPS,
            angular_limit_rps=proto.LIMIT_ANGULAR_RPS,
            command_timeout_s=CMD_TIMEOUT_S,
            telemetry_timeout_s=CMD_TIMEOUT_S,
        )

        # Odometry estimate
        self._pose = [0.0, 0.0, 0.0]
        self._last_odom_ts_ms: Optional[int] = None

        self._timer = self.create_timer(0.02, self._on_timer)
        self.get_logger().info(
            f"PigBear bridge starting: tcp://{self.host}:{self.port} "
            "(ROS 2 scaffold — verify on a ROS 2 installation before relying on it)"
        )

    # ------------------------------------------------------------------ #
    # Link management
    # ------------------------------------------------------------------ #
    def _try_connect(self, now: float) -> None:
        if self._connected or now - self._last_connect_attempt < self.reconnect_interval_s:
            return
        self._last_connect_attempt = now
        try:
            sock = socket.create_connection((self.host, self.port), timeout=0.5)
            sock.setblocking(False)
            try:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except OSError:
                pass
        except OSError as exc:
            self.get_logger().debug(f"connect failed: {exc}")
            return
        self._sock = sock
        self._connected = True
        self._parser = proto.StreamParser()
        self._tx_seq = 0
        self._last_rx = now
        self._last_tx = 0.0
        self._next_command = now
        self._next_heartbeat = now
        self._guard.reset()
        self._hello = None
        self._telemetry = None
        self._last_ack = None
        self._events.clear()
        self._pose = [0.0, 0.0, 0.0]
        self._last_odom_ts_ms = None
        self.get_logger().info(f"connected to tcp://{self.host}:{self.port}")

    def _close_socket(self, reason: str = "") -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
        self._sock = None
        if self._connected:
            self.get_logger().warning(f"disconnected from simulator ({reason}); robot safety relies on server watchdog")
        self._connected = False
        self._guard.reset()
        self._telemetry = None
        self._publish_status()

    def _send(self, message: proto.Message, now: float) -> bool:
        if not self._connected or self._sock is None:
            return False
        try:
            frame = proto.encode_message(message, self._tx_seq & 0xFF)
            self._sock.sendall(frame)
        except (OSError, proto.ProtocolError) as exc:
            self._close_socket(f"send failed: {exc}")
            return False
        self._tx_seq = (self._tx_seq + 1) & 0xFF
        self._last_tx = now
        return True

    # ------------------------------------------------------------------ #
    # Subscriptions / services
    # ------------------------------------------------------------------ #
    def _on_cmd_vel(self, msg: Twist) -> None:
        if not self._guard.on_cmd_vel(float(msg.linear.x), float(msg.angular.z), self._now()):
            self.get_logger().warning("rejected non-finite cmd_vel")

    def _srv_arm(self, request, response):
        now = self._now()
        self._guard.expire(now)
        if not self._connected:
            response.success = False
            response.message = "not connected to robot/simulator"
            return response
        if self._guard.estop_latched:
            response.success = False
            response.message = "ESTOP latched; call ~/clear_estop before arming"
            return response
        if not self._guard.request_arm(now):
            response.success = False
            response.message = "check telemetry and faults before arming"
            return response
        # Never combine CLEAR_FAULTS/CLEAR_ESTOP with ARM in one COMMAND.
        if self._guard.clear_faults_pending or self._guard.clear_estop_pending:
            if not self._send_command(now):
                response.success = False
                response.message = "failed to send pending clear command"
                return response
        if not self._send_command(now):
            response.success = False
            response.message = "failed to send ARM command"
            return response
        response.success = True
        response.message = "ARM requested (every COMMAND carries the arm bit until ~/disarm)"
        return response

    def _srv_disarm(self, request, response):
        self._guard.disarm()
        response.success = self._send_command(self._now())
        response.message = "disarm sent" if response.success else "disarm failed"
        return response

    def _srv_estop(self, request, response):
        self._guard.estop()
        response.success = self._send_command(self._now())
        response.message = "estop sent" if response.success else "estop failed"
        return response

    def _srv_clear_estop(self, request, response):
        self._guard.request_clear_estop()
        response.success = self._send_command(self._now())
        response.message = "clear_estop sent" if response.success else "clear_estop failed"
        return response

    def _srv_clear_faults(self, request, response):
        if self._guard.estop_latched:
            response.success = False
            response.message = "ESTOP active"
            return response
        self._guard.request_clear_faults()
        response.success = self._send_command(self._now())
        response.message = "clear_faults sent" if response.success else "clear_faults failed"
        return response

    # ------------------------------------------------------------------ #
    # Timer: RX poll + periodic HEARTBEAT / COMMAND
    # ------------------------------------------------------------------ #
    @staticmethod
    def _now() -> float:
        return time.monotonic()

    def _on_timer(self) -> None:
        now = self._now()
        if not self._connected:
            self._try_connect(now)
            return
        self._poll(now)
        if not self._connected:
            return
        self._guard.expire(now)
        if now >= self._next_heartbeat:
            self._next_heartbeat = now + self.heartbeat_interval_s
            self._send(proto.Heartbeat(uptime_ms=int(now * 1000.0) & 0xFFFFFFFF), now)
        if now >= self._next_command:
            self._next_command = now + self.command_interval_s
            self._send_command(now)
        if now - self._last_rx > max(1.0, 3.0 * self.command_interval_s):
            self._close_socket("link stale (no frames received)")

    def _send_command(self, now: float) -> bool:
        intent = self._guard.decide(now)
        flags = 0
        if intent.clear_faults:
            flags |= int(proto.CommandFlags.CLEAR_FAULTS)
        if intent.clear_estop:
            flags |= int(proto.CommandFlags.CLEAR_ESTOP)
        if intent.arm:
            flags |= int(proto.CommandFlags.ARM)

        if intent.mode == MODE_ESTOP:
            command = proto.Command(
                mode_target=int(proto.Mode.ESTOP), command_flags=0,
                suspension_target_mm=[0.0, 0.0, 0.0, 0.0],
            )
        elif intent.arm:
            command = proto.Command(
                mode_target=int(proto.Mode.AUTO),
                command_flags=flags,
                linear_mps=intent.linear_mps,
                angular_rps=intent.angular_rps,
                suspension_target_mm=list(self.suspension_targets),
            )
        else:
            command = proto.Command(
                mode_target=int(proto.Mode.IDLE), command_flags=flags,
                suspension_target_mm=[0.0, 0.0, 0.0, 0.0],
            )
        if not self._send(command, now):
            return False
        self._guard.mark_sent(intent)
        return True

    def _poll(self, now: float) -> None:
        sock = self._sock
        if sock is None:
            return
        for _ in range(16):
            try:
                data = sock.recv(4096)
            except (BlockingIOError, InterruptedError):
                break
            except OSError as exc:
                self._close_socket(f"recv failed: {exc}")
                return
            if not data:
                self._close_socket("peer closed connection")
                return
            for frame in self._parser.feed(data):
                self._handle_frame(frame, now)
                if not self._connected:
                    return
            if len(data) < 4096:
                break

    def _handle_frame(self, frame: proto.Frame, now: float) -> None:
        self._last_rx = now
        msg_type = int(frame.msg_type)
        if msg_type == int(proto.MsgType.HELLO):
            self._hello = frame.decode()
            self.get_logger().info(
                f"HELLO firmware v{self._hello.fw_major}.{self._hello.fw_minor}.{self._hello.fw_patch} "
                f"caps=0x{self._hello.capabilities:04X}"
            )
        elif msg_type == int(proto.MsgType.TELEMETRY):
            self._apply_telemetry(frame.decode(), now)
        elif msg_type == int(proto.MsgType.HEARTBEAT):
            self._last_rx = now
        elif msg_type == int(proto.MsgType.ACK):
            ack = frame.decode()
            self._last_ack = ack
            if int(ack.status) != int(proto.AckStatus.OK):
                self.get_logger().warning(
                    f"COMMAND seq={ack.acked_seq} rejected: status={int(ack.status)} detail=0x{int(ack.detail) & 0xFF:02X}"
                )
                self._guard.on_ack(
                    False, estop_active=int(ack.status) == int(proto.AckStatus.ESTOP_ACTIVE)
                )
        elif msg_type == int(proto.MsgType.EVENT):
            event = frame.decode()
            self._events.append(
                {"wall_time": time.time(), "level": int(event.level), "code": int(event.code), "value": int(event.value)}
            )
            self.get_logger().info(f"EVENT level={event.level} code=0x{int(event.code):04X} value={event.value}")

    # ------------------------------------------------------------------ #
    # Telemetry → ROS messages
    # ------------------------------------------------------------------ #
    def _apply_telemetry(self, tel: proto.Telemetry, now: float) -> None:
        self._telemetry = tel
        self._last_rx = now
        self._guard.on_telemetry(now, mode=int(tel.mode), stamp=tel.timestamp_ms, faults=tel.fault_flags)

        # Odometry estimate from wheel rpm and yaw rate (TELEMETRY has no x/y/yaw).
        ts_ms = int(tel.timestamp_ms)
        if self._last_odom_ts_ms is None:
            dt_s = 0.0
        else:
            dt_ms = (ts_ms - self._last_odom_ts_ms) & 0xFFFFFFFF
            if dt_ms >= 0x80000000:
                dt_ms -= 0x100000000
            dt_s = max(0.0, min(dt_ms / 1000.0, 0.5))
        self._last_odom_ts_ms = ts_ms
        avg_rpm = sum(tel.wheel_rpm) / 4.0
        v_est = avg_rpm * 2.0 * math.pi * self.wheel_radius_m / 60.0
        w_est = math.radians(tel.yaw_rate_dps)
        if dt_s > 0.0:
            x, y, th = self._pose
            th_mid = th + 0.5 * w_est * dt_s
            x += v_est * math.cos(th_mid) * dt_s
            y += v_est * math.sin(th_mid) * dt_s
            th = _wrap_angle(th + w_est * dt_s)
            self._pose = [x, y, th]

        stamp = self.get_clock().now().to_msg()
        frame_id = "base_link"

        temperature = Temperature()
        temperature.header.stamp = stamp
        temperature.header.frame_id = frame_id
        temperature.temperature = float(tel.temperature_c)
        temperature.variance = 0.0
        self.pub_temperature.publish(temperature)

        humidity = RelativeHumidity()
        humidity.header.stamp = stamp
        humidity.header.frame_id = frame_id
        humidity.relative_humidity = float(tel.humidity_pct) / 100.0
        humidity.variance = 0.0
        self.pub_humidity.publish(humidity)

        self.pub_gas.publish(Float32(data=float(tel.gas_ppm)))

        battery = BatteryState()
        battery.header.stamp = stamp
        battery.header.frame_id = frame_id
        battery.voltage = float(tel.battery_mv) / 1000.0
        battery.present = True
        battery.power_supply_status = BatteryState.POWER_SUPPLY_STATUS_DISCHARGING
        battery.percentage = float("nan")
        self.pub_battery.publish(battery)

        roll = math.radians(tel.roll_deg)
        pitch = math.radians(tel.pitch_deg)
        sr, cr = math.sin(roll / 2.0), math.cos(roll / 2.0)
        sp, cp = math.sin(pitch / 2.0), math.cos(pitch / 2.0)
        imu = Imu()
        imu.header.stamp = stamp
        imu.header.frame_id = frame_id
        imu.orientation.x = sr * cp
        imu.orientation.y = cr * sp
        imu.orientation.z = -sr * sp
        imu.orientation.w = cr * cp
        imu.angular_velocity.z = w_est
        imu.angular_velocity_covariance[0] = -1.0
        imu.linear_acceleration_covariance[0] = -1.0
        self.pub_imu.publish(imu)

        self.pub_suspension.publish(Float32MultiArray(data=[float(v) for v in tel.suspension_mm]))
        self.pub_wheel_rpm.publish(Int32MultiArray(data=[int(v) for v in tel.wheel_rpm]))

        pose = PoseStamped()
        pose.header.stamp = stamp
        pose.header.frame_id = "odom"
        pose.pose.position.x = self._pose[0]
        pose.pose.position.y = self._pose[1]
        pose.pose.position.z = 0.0
        pose.pose.orientation.x = 0.0
        pose.pose.orientation.y = 0.0
        pose.pose.orientation.z = math.sin(self._pose[2] / 2.0)
        pose.pose.orientation.w = math.cos(self._pose[2] / 2.0)
        self.pub_pose.publish(pose)

        self._publish_diagnostics(tel, stamp, frame_id)
        self._publish_status()

    def _publish_diagnostics(self, tel: proto.Telemetry, stamp, frame_id: str) -> None:
        if not bool(self.get_parameter("publish_diagnostics").value):
            return
        array = DiagnosticArray()
        array.header.stamp = stamp
        array.header.frame_id = frame_id
        status = DiagnosticStatus()
        status.name = "pigbear.faults"
        status.hardware_id = "pigbear"
        if int(tel.fault_flags) != 0:
            status.level = DiagnosticStatus.ERROR
            status.message = f"fault_flags=0x{int(tel.fault_flags):02X} mode={int(tel.mode)}"
        else:
            status.level = DiagnosticStatus.OK
            status.message = f"mode={int(tel.mode)} no latched faults"
        status.values = [
            KeyValue(key="mode", value=str(int(tel.mode))),
            KeyValue(key="fault_flags", value=f"0x{int(tel.fault_flags):02X}"),
            KeyValue(key="armed", value=str(int(tel.mode) in (int(proto.Mode.MANUAL), int(proto.Mode.AUTO)))),
            KeyValue(key="temperature_c", value=f"{tel.temperature_c:.2f}"),
            KeyValue(key="humidity_pct", value=f"{tel.humidity_pct:.2f}"),
            KeyValue(key="gas_ppm", value=f"{tel.gas_ppm:.1f}"),
            KeyValue(key="battery_mv", value=str(int(tel.battery_mv))),
            KeyValue(key="timestamp_ms", value=str(int(tel.timestamp_ms))),
        ]
        array.status = [status]
        self.pub_diagnostics.publish(array)

    def _publish_status(self) -> None:
        tel = self._telemetry
        payload = {
            "connected": self._connected,
            "arm_requested": self._guard.arm_requested,
            "estop_latched": self._guard.estop_latched,
            "last_rx_age_s": round(time.monotonic() - self._last_rx, 3) if self._connected else None,
            "hello": (
                {
                    "fw": f"{self._hello.fw_major}.{self._hello.fw_minor}.{self._hello.fw_patch}",
                    "capabilities": int(self._hello.capabilities),
                }
                if self._hello is not None
                else None
            ),
            "telemetry": (
                {
                    "timestamp_ms": int(tel.timestamp_ms),
                    "mode": int(tel.mode),
                    "fault_flags": int(tel.fault_flags),
                    "temperature_c": float(tel.temperature_c),
                    "humidity_pct": float(tel.humidity_pct),
                    "gas_ppm": float(tel.gas_ppm),
                    "battery_mv": int(tel.battery_mv),
                    "suspension_mm": [float(v) for v in tel.suspension_mm],
                    "wheel_rpm": [int(v) for v in tel.wheel_rpm],
                }
                if tel is not None
                else None
            ),
            "pose_estimate": {"x": self._pose[0], "y": self._pose[1], "yaw": self._pose[2]},
            "last_ack": (
                {"acked_seq": int(self._last_ack.acked_seq), "status": int(self._last_ack.status), "detail": int(self._last_ack.detail)}
                if self._last_ack is not None
                else None
            ),
            "events": list(self._events),
        }
        self.pub_status.publish(String(data=json.dumps(payload, ensure_ascii=False)))

    def destroy_node(self) -> bool:
        self._close_socket("node shutdown")
        return super().destroy_node()


def main(args: Optional[List[str]] = None) -> None:
    rclpy.init(args=args)
    node = PigBearTelemetryBridge()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
