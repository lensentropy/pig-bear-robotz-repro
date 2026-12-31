from __future__ import annotations

import ast
import math
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
PKG_ROOT = REPO / "ros2_ws" / "src" / "pigbear_robot_ros"
if str(PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(PKG_ROOT))

from pigbear_robot_ros.guard import BridgeGuard, MODE_AUTO, MODE_ESTOP, MODE_IDLE  # noqa: E402


def _armed_guard(now: float = 0.0) -> BridgeGuard:
    guard = BridgeGuard(command_timeout_s=0.5, telemetry_timeout_s=1.0)
    guard.on_telemetry(now)
    assert guard.request_arm(now)
    return guard


def test_cmd_vel_timeout_zeroes_stale_velocity_without_resurrection():
    guard = _armed_guard(0.0)
    assert guard.on_cmd_vel(0.5, -0.25, 0.1)
    intent = guard.decide(0.2)
    assert intent.arm and intent.mode == MODE_AUTO
    assert (intent.linear_mps, intent.angular_rps) == (0.5, -0.25)

    intent = guard.decide(0.61)
    assert intent.arm and intent.mode == MODE_AUTO
    assert (intent.linear_mps, intent.angular_rps) == (0.0, 0.0)
    assert (guard.linear_mps, guard.angular_rps) == (0.0, 0.0)

    assert guard.decide(50.0).linear_mps == 0.0


def test_non_finite_cmd_vel_is_rejected_and_limits_are_clamped():
    guard = _armed_guard(0.0)
    assert guard.on_cmd_vel(0.4, 0.2, 0.1)
    for bad_v, bad_w in (
        (math.nan, 0.0),
        (0.0, math.nan),
        (math.inf, 0.0),
        (0.0, -math.inf),
        (math.nan, math.inf),
    ):
        assert not guard.on_cmd_vel(bad_v, bad_w, 0.2)
    intent = guard.decide(0.3)
    assert (intent.linear_mps, intent.angular_rps) == (0.0, 0.0)

    assert guard.on_cmd_vel(99.0, -99.0, 0.4)
    intent = guard.decide(0.5)
    assert intent.linear_mps == pytest.approx(guard.linear_limit_mps)
    assert intent.angular_rps == pytest.approx(-guard.angular_limit_rps)


def test_heartbeat_only_no_telemetry_or_stale_telemetry_cannot_arm():
    guard = BridgeGuard(telemetry_timeout_s=1.0)
    assert not guard.request_arm(0.0)
    assert not guard.arm_requested

    guard.on_telemetry(10.0)
    assert guard.request_arm(10.5)
    guard.reset()
    guard.on_telemetry(10.0)
    assert not guard.request_arm(11.01)
    assert not guard.arm_requested


def test_telemetry_loss_disarms_and_recovery_never_auto_rearms():
    guard = _armed_guard(0.0)
    assert guard.on_cmd_vel(0.3, 0.0, 0.1)
    assert guard.decide(0.2).arm

    guard.expire(1.01)
    assert not guard.arm_requested
    assert guard.rearm_required
    assert not guard.decide(1.02).arm
    assert guard.decide(1.02).mode == MODE_IDLE

    guard.on_telemetry(1.1)
    assert guard.telemetry_fresh(1.2)
    assert not guard.arm_requested
    assert guard.rearm_required
    assert not guard.decide(1.2).arm

    # A long telemetry gap followed directly by a new frame is also a loss.
    other = _armed_guard(0.0)
    other.on_telemetry(2.0)
    assert not other.arm_requested
    assert other.rearm_required
    assert not other.decide(2.0).arm

    assert guard.request_arm(1.2)
    assert guard.arm_requested
    assert not guard.rearm_required
    assert guard.decide(1.2).arm


def test_reset_clears_all_state_for_reconnect():
    guard = _armed_guard(0.0)
    guard.on_cmd_vel(0.5, 0.5, 0.1)
    guard.request_clear_faults()
    guard.request_clear_estop()
    guard.estop()
    guard.rearm_required = True

    guard.reset()
    assert not guard.arm_requested
    assert not guard.estop_latched
    assert not guard.clear_faults_pending
    assert not guard.clear_estop_pending
    assert not guard.rearm_required
    assert (guard.linear_mps, guard.angular_rps) == (0.0, 0.0)
    assert not guard.telemetry_fresh(0.0)
    assert not guard.request_arm(0.0)
    assert guard.decide(0.0).mode == MODE_IDLE


def test_clear_faults_and_arm_are_sent_in_separate_commands():
    guard = _armed_guard(0.0)
    guard.on_cmd_vel(0.2, 0.0, 0.1)
    guard.request_clear_faults()

    clear_cmd = guard.decide(0.2)
    assert clear_cmd.clear_faults and not clear_cmd.arm
    assert clear_cmd.mode == MODE_IDLE
    assert not clear_cmd.clear_estop
    guard.mark_sent(clear_cmd)
    assert not guard.clear_faults_pending

    assert not guard.decide(0.2).arm
    assert guard.request_arm(0.2)
    arm_cmd = guard.decide(0.2)
    assert arm_cmd.arm and not arm_cmd.clear_faults and not arm_cmd.clear_estop
    assert arm_cmd.mode == MODE_AUTO
    assert arm_cmd.linear_mps == 0.0


def test_estop_blocks_arm_and_clear_estop_requires_explicit_rearm():
    guard = _armed_guard(0.0)
    guard.estop()
    assert guard.estop_latched and not guard.arm_requested
    assert not guard.request_arm(0.1)
    assert guard.decide(0.1).mode == MODE_ESTOP

    guard.request_clear_estop()
    clear_cmd = guard.decide(0.2)
    assert clear_cmd.clear_estop and not clear_cmd.arm
    assert clear_cmd.mode == MODE_IDLE
    guard.mark_sent(clear_cmd)
    assert not guard.arm_requested
    assert not guard.decide(0.3).arm
    assert guard.request_arm(0.3)
    assert guard.decide(0.3).arm


def test_rejected_ack_disarms_and_clears_velocity():
    guard = _armed_guard(0.0)
    guard.on_cmd_vel(0.4, 0.0, 0.1)
    guard.on_ack(False, estop_active=True)
    assert guard.estop_latched
    assert not guard.arm_requested
    assert (guard.linear_mps, guard.angular_rps) == (0.0, 0.0)


def test_telemetry_mode_estop_latches_estop():
    guard = _armed_guard(0.0)
    guard.on_telemetry(0.1, mode=3)
    assert guard.estop_latched
    assert not guard.arm_requested
    assert guard.decide(0.2).mode == MODE_ESTOP


def test_bridge_integrates_guard_without_importing_ros_in_guard():
    bridge = (PKG_ROOT / "pigbear_robot_ros" / "telemetry_bridge.py").read_text(encoding="utf-8")
    ast.parse(bridge)
    assert "from .guard import BridgeGuard" in bridge
    assert "self._guard.request_arm(now)" in bridge
    assert "self._guard.on_cmd_vel" in bridge
    assert "self._guard.on_telemetry" in bridge
    assert "self._guard.reset()" in bridge

    guard_source = (PKG_ROOT / "pigbear_robot_ros" / "guard.py").read_text(encoding="utf-8")
    tree = ast.parse(guard_source)
    imports = {
        alias.name.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in (node.names if isinstance(node, ast.Import) else [ast.alias(name=node.module or "")])
    }
    assert not any(name in {"rclpy", "ros2", "geometry_msgs", "sensor_msgs", "std_msgs"} for name in imports)


def test_frozen_clock_fault_and_rollover():
    g = BridgeGuard()
    g.on_telemetry(0, stamp=0xfffffff0)
    assert g.request_arm(0)
    g.on_telemetry(0.1, stamp=10)
    assert g.decide(0.1).arm
    g.on_telemetry(0.4, stamp=10)
    assert not g.decide(0.61).arm
    g.on_telemetry(0.62, stamp=11, faults=128)
    assert not g.request_arm(0.62)
    g.on_telemetry(0.63, stamp=12)
    assert not g.decide(0.63).arm
    assert g.request_arm(0.63)
    g.on_telemetry(0.64, stamp=1)
    assert not g.decide(0.65).arm
