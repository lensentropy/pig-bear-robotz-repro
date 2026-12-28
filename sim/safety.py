"""Safety state machine: arming, ESTOP latch, command timeout and fault latch.

Rules implemented (mirrors protocol/SPEC.md section 4 and the firmware logic):

* Power-up state is IDLE and disarmed; no motion is possible until a valid
  COMMAND carrying the ``arm`` bit is accepted.
* ``arm`` is level-triggered: every COMMAND received while armed must carry
  the bit, otherwise the robot disarms and returns to IDLE.  A COMMAND for
  MANUAL/AUTO without the bit is rejected (ACK INVALID, detail=2).
* ``mode_target=ESTOP`` has the highest priority: it latches ESTOP, stops the
  drive in the same tick and emits EVENT 0x0005.  While ESTOP is latched all
  other commands are refused with ACK ESTOP_ACTIVE until a COMMAND with
  ``clear_estop`` arrives; clearing leaves the robot IDLE and disarmed (the
  same COMMAND may additionally request ARM, which is then checked normally).
* Any valid COMMAND frame refreshes the link timer.  If more than 500 ms pass
  without one while armed in MANUAL/AUTO, the robot zeroes its velocity
  targets, disarms, returns to IDLE, latches fault bit4 and emits EVENT 0x0004.
* Critical conditions (overtemp, gas, tilt, battery critical, injected motor
  overcurrent / IMU / watchdog / suspension faults) latch the corresponding
  fault bit, emit an error EVENT when a code exists, and immediately disarm.
* ``clear_faults`` clears latched fault bits; conditions that are still
  physically present re-latch on the same evaluation pass, so an active alarm
  can never be cleared away.  While any fault bit is latched (including the
  link-timeout bit) or the battery is critical, ARM is refused with ACK FAULT.
* Velocity / angular / suspension height / pitch-roll targets are clamped to
  the SPEC limits before they are stored (firmware/simulator never trusts the
  host).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Dict, List, Mapping, Optional, Tuple

import pigbear_protocol as proto

_F = proto.FaultFlag
Mode = proto.Mode
AckStatus = proto.AckStatus
Event = proto.Event
EventCode = proto.EventCode
EventLevel = proto.EventLevel

# Event code produced by a latched fault bit (None -> telemetry-only fault).
_FAULT_EVENT_CODE: Dict[int, Optional[int]] = {
    int(_F.IMU): None,
    int(_F.MOTOR_OVERCURRENT): int(EventCode.MOTOR_OVERCURRENT),
    int(_F.OVERTEMP): int(EventCode.OVERTEMP),
    int(_F.GAS): int(EventCode.GAS),
    int(_F.LINK_TIMEOUT): int(EventCode.LINK_TIMEOUT),
    int(_F.TILT): int(EventCode.TILT),
    int(_F.WATCHDOG): None,
    int(_F.SUSPENSION): None,
}


@dataclass
class SafetyConfig:
    command_timeout_s: float = proto.COMMAND_TIMEOUT_S
    max_linear_mps: float = proto.LIMIT_LINEAR_MPS
    max_angular_rps: float = proto.LIMIT_ANGULAR_RPS
    min_suspension_mm: float = proto.LIMIT_SUSPENSION_MIN_MM
    max_suspension_mm: float = proto.LIMIT_SUSPENSION_MAX_MM
    max_pitch_target_deg: float = 15.0
    max_roll_target_deg: float = 15.0
    initial_suspension_mm: float = 60.0


@dataclass
class MotionTargets:
    linear_mps: float = 0.0
    angular_rps: float = 0.0
    pitch_target_deg: float = 0.0
    roll_target_deg: float = 0.0
    suspension_target_mm: List[float] = field(default_factory=lambda: [60.0, 60.0, 60.0, 60.0])


class SafetySupervisor:
    """Pure state machine (no timing / I/O); driven by handle_command, tick, update_conditions."""

    def __init__(self, config: Optional[SafetyConfig] = None, emit: Optional[Callable[[Event], None]] = None) -> None:
        self.config = config or SafetyConfig()
        self._emit_cb = emit
        self.mode: int = int(Mode.IDLE)
        self.armed: bool = False
        self.estop: bool = False
        self.latched_faults: int = 0
        self.battery_critical: bool = False
        self.last_cmd_time: float = 0.0
        self.targets = MotionTargets(
            suspension_target_mm=[self.config.initial_suspension_mm] * 4
        )
        # Simple observability counters.
        self.counters: Dict[str, int] = {
            "commands": 0,
            "accepted": 0,
            "rejected": 0,
            "estop_entries": 0,
            "timeouts": 0,
            "fault_latches": 0,
            "events": 0,
        }

    # ------------------------------------------------------------------ #
    # Helpers
    # ------------------------------------------------------------------ #
    def _emit(self, level: int, code: int, value: int) -> None:
        value = max(-0x80000000, min(0x7FFFFFFF, int(value)))
        event = Event(level=int(level), code=int(code), value=value)
        self.counters["events"] += 1
        if self._emit_cb is not None:
            self._emit_cb(event)

    def _emit_fault_event(self, bit: int, value: int) -> None:
        code = _FAULT_EVENT_CODE.get(int(bit))
        if code is not None:
            self._emit(int(EventLevel.ERROR), code, value)

    def _zero_velocity_targets(self) -> None:
        self.targets.linear_mps = 0.0
        self.targets.angular_rps = 0.0

    @property
    def motion_active(self) -> bool:
        return (
            self.armed
            and not self.estop
            and self.mode in (int(Mode.MANUAL), int(Mode.AUTO))
        )

    @property
    def fault_flags(self) -> int:
        return int(self.latched_faults) & 0xFF

    def _force_safe_disarm(self) -> None:
        """Stop immediately after a fault / alarm (ESTOP state is preserved)."""
        self.armed = False
        self._zero_velocity_targets()
        if not self.estop:
            self.mode = int(Mode.IDLE)

    # ------------------------------------------------------------------ #
    # Fault / event inputs
    # ------------------------------------------------------------------ #
    def update_conditions(
        self,
        active_faults: Mapping[int, int],
        now: float,
        battery_critical: bool = False,
        battery_mv: int = 0,
    ) -> None:
        """Latch every active fault bit not yet latched; latch battery critical edge."""
        for bit, value in active_faults.items():
            bit = int(bit) & 0xFF
            if bit == 0:
                continue
            if not (self.latched_faults & bit):
                self.latched_faults |= bit
                self.counters["fault_latches"] += 1
                self._emit_fault_event(bit, int(value))
                self._force_safe_disarm()
        if battery_critical:
            if not self.battery_critical:
                self.battery_critical = True
                self._emit(int(EventLevel.ERROR), int(EventCode.BATTERY_LOW), int(battery_mv))
                self._force_safe_disarm()
        else:
            self.battery_critical = False

    def inject_fault(self, bit: int, value: int = 0, now: float = 0.0) -> None:
        """Latch an externally injected fault (motor overcurrent, suspension fault, ...)."""
        bit = int(bit) & 0xFF
        if bit == 0:
            return
        if not (self.latched_faults & bit):
            self.latched_faults |= bit
            self.counters["fault_latches"] += 1
            self._emit_fault_event(bit, int(value))
            self._force_safe_disarm()

    def trigger_estop(self, now: float = 0.0) -> None:
        """Latch ESTOP from COMMAND mode 3 or an external scenario injection."""
        already = self.estop
        if not already:
            self.counters["estop_entries"] += 1
            self._emit(int(EventLevel.ERROR), int(EventCode.ESTOP), 0)
        self.estop = True
        self.armed = False
        self.mode = int(Mode.ESTOP)
        self._zero_velocity_targets()

    def clear_estop(self) -> None:
        """Clear the ESTOP latch, leaving the robot IDLE and disarmed."""
        if not self.estop:
            return
        self.estop = False
        self.armed = False
        self.mode = int(Mode.IDLE)
        self._zero_velocity_targets()

    # ------------------------------------------------------------------ #
    # Commands
    # ------------------------------------------------------------------ #
    def handle_command(
        self,
        command: proto.Command,
        seq: int,
        now: float,
        active_faults: Optional[Mapping[int, int]] = None,
        battery_critical: bool = False,
        battery_mv: int = 0,
    ) -> Tuple[int, int]:
        """Process one CRC-valid COMMAND frame; returns (ACK status, ACK detail)."""
        cfg = self.config
        self.counters["commands"] += 1
        self.last_cmd_time = max(self.last_cmd_time, float(now))
        active_faults = dict(active_faults or {})
        if active_faults or battery_critical:
            self.update_conditions(active_faults, now, battery_critical, battery_mv)

        mode_target = int(command.mode_target)
        flags = int(command.command_flags)

        if mode_target not in (0, 1, 2, 3):
            self.counters["rejected"] += 1
            return int(AckStatus.INVALID), int(proto.ACK_DETAIL_INVALID_MODE)

        # ESTOP target has highest priority (also while already in ESTOP).
        if mode_target == 3:
            self.trigger_estop(now)
            self._zero_velocity_targets()
            return int(AckStatus.OK), 0

        if self.estop:
            if not (flags & int(proto.CommandFlags.CLEAR_ESTOP)):
                self.counters["rejected"] += 1
                self._zero_velocity_targets()
                return int(AckStatus.ESTOP_ACTIVE), 0
            # clear_estop allows this command to proceed as a normal (disarmed) command.
            self.clear_estop()

        if flags & int(proto.CommandFlags.CLEAR_FAULTS):
            self.latched_faults = 0
            # Physically present conditions must re-latch immediately.
            if active_faults or battery_critical:
                self.update_conditions(active_faults, now, battery_critical, battery_mv)

        if mode_target == int(Mode.IDLE):
            self.armed = False
            self.mode = int(Mode.IDLE)
            self._zero_velocity_targets()
            self.counters["accepted"] += 1
            return int(AckStatus.OK), 0

        # MANUAL / AUTO require the arm bit on this very command.
        if not (flags & int(proto.CommandFlags.ARM)):
            self.armed = False
            self.mode = int(Mode.IDLE)
            self._zero_velocity_targets()
            self.counters["rejected"] += 1
            return int(AckStatus.INVALID), int(proto.ACK_DETAIL_MODE_REQUIRES_ARM)

        blockers = self.fault_flags
        if blockers or self.battery_critical:
            self.armed = False
            self.mode = int(Mode.IDLE)
            self._zero_velocity_targets()
            self.counters["rejected"] += 1
            return int(AckStatus.FAULT), blockers

        # Accept and clamp targets (simulator/firmware never trusts the host).
        self.armed = True
        self.mode = mode_target
        self.targets.linear_mps = max(-cfg.max_linear_mps, min(cfg.max_linear_mps, float(command.linear_mps)))
        self.targets.angular_rps = max(-cfg.max_angular_rps, min(cfg.max_angular_rps, float(command.angular_rps)))
        self.targets.pitch_target_deg = max(
            -cfg.max_pitch_target_deg, min(cfg.max_pitch_target_deg, float(command.pitch_target_deg))
        )
        self.targets.roll_target_deg = max(
            -cfg.max_roll_target_deg, min(cfg.max_roll_target_deg, float(command.roll_target_deg))
        )
        susp = list(command.suspension_target_mm)
        if len(susp) != 4:
            raise ValueError("COMMAND.suspension_target_mm must contain 4 values")
        self.targets.suspension_target_mm = [
            max(cfg.min_suspension_mm, min(cfg.max_suspension_mm, float(v))) for v in susp
        ]
        self.counters["accepted"] += 1
        return int(AckStatus.OK), 0

    # ------------------------------------------------------------------ #
    # Time / link supervision
    # ------------------------------------------------------------------ #
    def _link_timeout(self, now: float, elapsed_s: float) -> None:
        if self.estop:
            return
        self.armed = False
        self.mode = int(Mode.IDLE)
        self._zero_velocity_targets()
        if not (self.latched_faults & int(_F.LINK_TIMEOUT)):
            self.latched_faults |= int(_F.LINK_TIMEOUT)
            self.counters["fault_latches"] += 1
            self.counters["timeouts"] += 1
            self._emit(int(EventLevel.ERROR), int(EventCode.LINK_TIMEOUT), int(round(max(0.0, elapsed_s) * 1000.0)))

    def tick(self, now: float) -> None:
        """Evaluate the 500 ms COMMAND watchdog on every simulation tick."""
        if self.estop:
            return
        if self.armed or self.mode in (int(Mode.MANUAL), int(Mode.AUTO)):
            elapsed = float(now) - self.last_cmd_time
            if elapsed > self.config.command_timeout_s + 1e-9:
                self._link_timeout(now, elapsed)

    def handle_link_lost(self, now: float) -> None:
        """Called by the server when the last controlling TCP client disconnects."""
        if self.estop:
            self.armed = False
            self._zero_velocity_targets()
            return
        if self.armed or self.mode in (int(Mode.MANUAL), int(Mode.AUTO)):
            elapsed = max(0.0, float(now) - self.last_cmd_time)
            self._link_timeout(now, elapsed)
        else:
            self._zero_velocity_targets()


__all__ = ["SafetyConfig", "MotionTargets", "SafetySupervisor"]
