from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

MODE_IDLE = "idle"
MODE_AUTO = "auto"
MODE_ESTOP = "estop"
TELEMETRY_MODE_ESTOP = 3


@dataclass(frozen=True)
class CommandIntent:
    mode: str
    arm: bool = False
    clear_faults: bool = False
    clear_estop: bool = False
    linear_mps: float = 0.0
    angular_rps: float = 0.0


class BridgeGuard:
    """ROS-independent safety/command state for the telemetry bridge."""

    def __init__(
        self,
        linear_limit_mps: float = 1.5,
        angular_limit_rps: float = 2.0,
        command_timeout_s: float = 0.5,
        telemetry_timeout_s: float = 0.5,
    ) -> None:
        self.linear_limit_mps = float(linear_limit_mps)
        self.angular_limit_rps = float(angular_limit_rps)
        self.command_timeout_s = float(command_timeout_s)
        self.telemetry_timeout_s = float(telemetry_timeout_s)
        self.reset()

    def reset(self) -> None:
        """Clear all session state, including on connect/reconnect."""
        self.arm_requested = False
        self.estop_latched = False
        self.clear_faults_pending = False
        self.clear_estop_pending = False
        self.rearm_required = False
        self._last_stamp = None
        self.fault_flags = 0
        self.linear_mps = 0.0
        self.angular_rps = 0.0
        self._last_cmd_time: Optional[float] = None
        self._last_telemetry_time: Optional[float] = None

    def _zero_velocity(self) -> None:
        self.linear_mps = 0.0
        self.angular_rps = 0.0
        self._last_cmd_time = None

    def on_telemetry(self, now: float, mode: int = 0, stamp: Optional[int] = None, faults: int = 0) -> None:
        self.expire(now)
        duplicate = stamp is not None and stamp == self._last_stamp
        if stamp is not None and self._last_stamp is not None:
            if (stamp - self._last_stamp) & 0xFFFFFFFF >= 0x80000000:
                self.disarm()
        if not duplicate:
            self._last_stamp = stamp
            self._last_telemetry_time = float(now)
            self.fault_flags = faults
        if faults:
            self.fault_flags |= faults
            self.disarm()
        if int(mode) == TELEMETRY_MODE_ESTOP:
            self.estop_latched = True
            self.arm_requested = False
            self._zero_velocity()

    def telemetry_fresh(self, now: float) -> bool:
        return (
            self._last_telemetry_time is not None
            and 0.0 <= float(now) - self._last_telemetry_time < self.telemetry_timeout_s
        )

    def expire(self, now: float) -> None:
        now = float(now)
        if (
            self._last_cmd_time is not None
            and now - self._last_cmd_time >= self.command_timeout_s
        ):
            self._zero_velocity()
        if (
            self._last_telemetry_time is not None
            and now - self._last_telemetry_time >= self.telemetry_timeout_s
            and self.arm_requested
        ):
            self.arm_requested = False
            self.rearm_required = True
            self._zero_velocity()

    def on_cmd_vel(self, linear_mps: float, angular_rps: float, now: float) -> bool:
        self.expire(now)
        try:
            linear = float(linear_mps)
            angular = float(angular_rps)
        except (TypeError, ValueError, OverflowError):
            self._zero_velocity()
            return False
        if not (math.isfinite(linear) and math.isfinite(angular)):
            self._zero_velocity()
            return False
        self.linear_mps = max(-self.linear_limit_mps, min(self.linear_limit_mps, linear))
        self.angular_rps = max(-self.angular_limit_rps, min(self.angular_limit_rps, angular))
        self._last_cmd_time = float(now)
        return True

    def request_arm(self, now: float) -> bool:
        self.expire(now)
        if self.estop_latched or self.fault_flags or not self.telemetry_fresh(now):
            return False
        if not self.arm_requested:
            self._zero_velocity()
        self.arm_requested = True
        self.rearm_required = False
        return True

    def disarm(self) -> None:
        self.arm_requested = False
        self._zero_velocity()

    def estop(self) -> None:
        self.estop_latched = True
        self.clear_estop_pending = False
        self.clear_faults_pending = False
        self.arm_requested = False
        self._zero_velocity()

    def request_clear_estop(self) -> None:
        self.estop_latched = False
        self.arm_requested = False
        self._zero_velocity()
        self.clear_estop_pending = True

    def request_clear_faults(self) -> None:
        self.disarm()
        self.clear_faults_pending = True

    def on_ack(self, status_ok: bool, estop_active: bool = False) -> None:
        if status_ok:
            return
        self.arm_requested = False
        self._zero_velocity()
        if estop_active:
            self.estop_latched = True

    def decide(self, now: float) -> CommandIntent:
        self.expire(now)
        if self.estop_latched:
            return CommandIntent(mode=MODE_ESTOP)
        if self.clear_faults_pending or self.clear_estop_pending:
            return CommandIntent(
                mode=MODE_IDLE,
                clear_faults=self.clear_faults_pending,
                clear_estop=self.clear_estop_pending,
            )
        if self.arm_requested and self.telemetry_fresh(now):
            return CommandIntent(
                mode=MODE_AUTO,
                arm=True,
                linear_mps=self.linear_mps,
                angular_rps=self.angular_rps,
            )
        return CommandIntent(mode=MODE_IDLE)

    def mark_sent(self, intent: CommandIntent) -> None:
        if intent.clear_faults:
            self.clear_faults_pending = False
        if intent.clear_estop:
            self.clear_estop_pending = False
