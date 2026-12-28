"""PigBear robot + four-wheel active suspension simulator.

Entry point::

    python -m sim.robot_sim --port 8765 [--scenario normal] [--seed 42]

The :class:`RobotSimulator` model is pure/deterministic (fixed dt, simulated
time only) and is also used directly by unit tests.  The TCP transport lives in
:mod:`sim.server` and is started by :func:`main`.
"""

from __future__ import annotations

import argparse
import math
import sys
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple, Union

from .environment import (
    DEFAULT_THRESHOLDS,
    AlarmThresholds,
    EnvSample,
    EnvironmentModel,
)
from .kinematics import DifferentialDrive, KinematicsConfig
from .scenarios import Injection, Scenario, get_scenario
from .safety import SafetyConfig, SafetySupervisor
from .suspension import SuspensionArray, SuspensionConfig

import pigbear_protocol as proto

_F = proto.FaultFlag
Event = proto.Event
EventCode = proto.EventCode
EventLevel = proto.EventLevel


@dataclass
class RobotConfig:
    """All tunable robot parameters (time is simulated seconds, SI units)."""

    dt: float = 0.01
    # Mechanics
    wheel_radius_m: float = 0.060
    track_width_m: float = 0.32
    wheelbase_m: float = 0.36
    max_linear_mps: float = proto.LIMIT_LINEAR_MPS
    max_angular_rps: float = proto.LIMIT_ANGULAR_RPS
    velocity_tau_s: float = 0.06
    arena_half_x_m: float = 6.0
    arena_half_y_m: float = 4.0
    # Suspension
    suspension_min_mm: float = proto.LIMIT_SUSPENSION_MIN_MM
    suspension_max_mm: float = proto.LIMIT_SUSPENSION_MAX_MM
    max_pitch_target_deg: float = 15.0
    max_roll_target_deg: float = 15.0
    susp_natural_freq_rad_s: float = 12.0
    susp_damping_ratio: float = 0.7
    initial_suspension_mm: float = 60.0
    # Safety
    command_timeout_s: float = proto.COMMAND_TIMEOUT_S
    # Identity
    robot_class: int = proto.ROBOT_CLASS_DIFF_4W_ACTIVE_SUSPENSION
    fw_version: Tuple[int, int, int] = (0, 3, 0)
    capabilities: int = int(
        proto.Capability.CAN_MOTOR_BUS
        | proto.Capability.IMU
        | proto.Capability.ENVIRONMENT
        | proto.Capability.SUSPENSION_PWM
        | proto.Capability.WIFI_ESP32_LINK
    )

    def validate(self) -> None:
        if self.dt <= 0:
            raise ValueError("dt must be positive")
        if not (0 < self.suspension_min_mm < self.suspension_max_mm):
            raise ValueError("invalid suspension limits")
        if self.command_timeout_s <= 0:
            raise ValueError("command_timeout_s must be positive")


class RobotSimulator:
    """Deterministic robot model: kinematics + suspension + safety + environment."""

    def __init__(
        self,
        scenario: Union[str, Scenario] = "normal",
        seed: Optional[int] = None,
        config: Optional[RobotConfig] = None,
        thresholds: Optional[AlarmThresholds] = None,
    ) -> None:
        self.config = config or RobotConfig()
        self.config.validate()
        if isinstance(scenario, Scenario):
            self.scenario = scenario.copy()
            if seed is not None:
                self.scenario.seed = int(seed)
        else:
            self.scenario = get_scenario(str(scenario), seed=seed)
        self.thresholds = thresholds or DEFAULT_THRESHOLDS

        cfg = self.config
        self.drive = DifferentialDrive(
            KinematicsConfig(
                wheel_radius_m=cfg.wheel_radius_m,
                track_width_m=cfg.track_width_m,
                wheelbase_m=cfg.wheelbase_m,
                max_linear_mps=cfg.max_linear_mps,
                max_angular_rps=cfg.max_angular_rps,
                velocity_tau_s=cfg.velocity_tau_s,
                arena_half_x_m=cfg.arena_half_x_m,
                arena_half_y_m=cfg.arena_half_y_m,
            )
        )
        self.suspension = SuspensionArray(
            SuspensionConfig(
                min_target_mm=cfg.suspension_min_mm,
                max_target_mm=cfg.suspension_max_mm,
                natural_freq_rad_s=cfg.susp_natural_freq_rad_s,
                damping_ratio=cfg.susp_damping_ratio,
                wheelbase_m=cfg.wheelbase_m,
                track_width_m=cfg.track_width_m,
                max_pitch_target_deg=cfg.max_pitch_target_deg,
                max_roll_target_deg=cfg.max_roll_target_deg,
                initial_height_mm=cfg.initial_suspension_mm,
            )
        )
        self._pending_events: List[Event] = []
        self.safety = SafetySupervisor(
            SafetyConfig(
                command_timeout_s=cfg.command_timeout_s,
                max_linear_mps=cfg.max_linear_mps,
                max_angular_rps=cfg.max_angular_rps,
                min_suspension_mm=cfg.suspension_min_mm,
                max_suspension_mm=cfg.suspension_max_mm,
                max_pitch_target_deg=cfg.max_pitch_target_deg,
                max_roll_target_deg=cfg.max_roll_target_deg,
                initial_suspension_mm=cfg.initial_suspension_mm,
            ),
            emit=self._pending_events.append,
        )
        self.env = EnvironmentModel(self.scenario)
        self.now: float = 0.0
        self._applied_injections: set = set()
        self._warning_prev: Dict[int, bool] = {}
        self._sample: EnvSample = self.env.current_sample()
        self._tilt: Tuple[float, float] = self.suspension.measured_tilt(
            self._sample.terrain_pitch_deg, self._sample.terrain_roll_deg
        )

    # ------------------------------------------------------------------ #
    # Convenience properties
    # ------------------------------------------------------------------ #
    @property
    def pose(self) -> Tuple[float, float, float]:
        return self.drive.pose

    @property
    def speed_mps(self) -> float:
        return self.drive.v_mps

    @property
    def angular_rps(self) -> float:
        return self.drive.omega_rps

    @property
    def mode(self) -> int:
        return self.safety.mode

    @property
    def armed(self) -> bool:
        return self.safety.armed

    @property
    def estop(self) -> bool:
        return self.safety.estop

    @property
    def fault_flags(self) -> int:
        return self.safety.fault_flags

    @property
    def max_abs_tilt_deg(self) -> float:
        return max(abs(self._tilt[0]), abs(self._tilt[1]))

    @property
    def tilt_deg(self) -> Tuple[float, float]:
        return self._tilt

    @property
    def suspension_heights_mm(self) -> List[float]:
        return self.suspension.heights_mm

    @property
    def env_sample(self) -> EnvSample:
        return self._sample

    # ------------------------------------------------------------------ #
    # Protocol-facing outputs
    # ------------------------------------------------------------------ #
    def hello(self) -> proto.Hello:
        maj, mnr, pat = self.config.fw_version
        return proto.Hello(
            protocol_version=proto.PROTOCOL_VERSION,
            robot_class=self.config.robot_class,
            fw_major=int(maj),
            fw_minor=int(mnr),
            fw_patch=int(pat),
            capabilities=int(self.config.capabilities),
            max_payload=proto.MAX_PAYLOAD,
        )

    def heartbeat(self) -> proto.Heartbeat:
        return proto.Heartbeat(uptime_ms=int(round(self.now * 1000.0)) & 0xFFFFFFFF)

    def telemetry(self) -> proto.Telemetry:
        rpms = self.drive.wheel_rpms()
        return proto.Telemetry(
            timestamp_ms=int(round(self.now * 1000.0)) & 0xFFFFFFFF,
            pitch_deg=round(self._tilt[0], 4),
            roll_deg=round(self._tilt[1], 4),
            yaw_rate_dps=round(math.degrees(self.drive.omega_rps), 4),
            suspension_mm=[round(h, 4) for h in self.suspension.heights_mm],
            battery_mv=int(self._sample.battery_mv),
            temperature_c=round(self._sample.temperature_c, 4),
            humidity_pct=round(self._sample.humidity_pct, 4),
            gas_ppm=round(self._sample.gas_ppm, 4),
            wheel_rpm=list(rpms),
            mode=int(self.safety.mode),
            fault_flags=int(self.safety.fault_flags),
            link_rssi_dbm=0,
            reserved=0,
        )

    def drain_events(self) -> List[Event]:
        events = list(self._pending_events)
        self._pending_events.clear()
        return events

    # ------------------------------------------------------------------ #
    # Commands
    # ------------------------------------------------------------------ #
    def _active_info(self) -> Tuple[Dict[int, int], bool, int]:
        return self.env.active_error_faults(self._sample, self.max_abs_tilt_deg, self.thresholds)

    def handle_command(self, command: proto.Command, seq: int) -> Tuple[int, int]:
        """Apply one COMMAND at the robot's current simulated time."""
        active, battery_critical, battery_mv = self._active_info()
        return self.safety.handle_command(
            command,
            seq,
            self.now,
            active_faults=active,
            battery_critical=battery_critical,
            battery_mv=battery_mv,
        )

    def on_link_lost(self) -> None:
        """Called by the server when the last client disconnects."""
        self.safety.handle_link_lost(self.now)

    # ------------------------------------------------------------------ #
    # Scenario injections
    # ------------------------------------------------------------------ #
    def _apply_due_injections(self, now: float) -> None:
        for index, injection in enumerate(self.scenario.injections):
            if index in self._applied_injections:
                continue
            if now + 1e-9 >= injection.at_s:
                self._applied_injections.add(index)
                self._apply_injection(injection, now)

    def _apply_injection(self, injection: Injection, now: float) -> None:
        kind = injection.kind
        value = injection.value
        if kind in ("overtemp", "temp"):
            self.env.set_temp_target(value if value else 85.0)
        elif kind == "gas":
            self.env.set_gas_target(value if value else 900.0)
        elif kind == "humidity":
            self.env.set_humidity_target(value if value else 92.0)
        elif kind == "tilt":
            self.env.set_terrain(pitch_deg=value if value else 15.0)
        elif kind == "roll":
            self.env.set_terrain(roll_deg=value if value else 15.0)
        elif kind == "battery_low":
            self.env.set_battery_override(value if value else 10200.0)
        elif kind == "estop":
            self.safety.trigger_estop(now)
        elif kind == "motor_overcurrent":
            self.safety.inject_fault(int(_F.MOTOR_OVERCURRENT), int(value) if value else 8500, now)
        elif kind == "suspension_fault":
            self.safety.inject_fault(int(_F.SUSPENSION), 0, now)
        elif kind == "imu_fault":
            self.safety.inject_fault(int(_F.IMU), 0, now)
        elif kind == "watchdog":
            self.safety.inject_fault(int(_F.WATCHDOG), 0, now)
        else:  # pragma: no cover - Injection validates kinds at construction
            raise ValueError(f"unknown injection kind {kind!r}")

    # ------------------------------------------------------------------ #
    # Fixed-step integration
    # ------------------------------------------------------------------ #
    def step(self, dt: Optional[float] = None) -> proto.Telemetry:
        """Advance exactly one fixed tick and return the fresh telemetry."""
        dt = self.config.dt if dt is None else float(dt)
        if dt <= 0:
            raise ValueError("dt must be positive")
        self.now += dt
        self._apply_due_injections(self.now)

        cfg = self.config
        # Suspension always tracks the last accepted targets (holds pose when idle).
        targets = self.safety.targets
        effective = self.suspension.effective_targets(
            targets.suspension_target_mm, targets.pitch_target_deg, targets.roll_target_deg
        )
        self.suspension.step(effective, dt)

        # Environment is driven by the drive's current speed (before this tick's update).
        self._sample = self.env.step(dt, self.drive.v_mps, self.drive.omega_rps)
        self._tilt = self.suspension.measured_tilt(
            self._sample.terrain_pitch_deg, self._sample.terrain_roll_deg
        )

        # Safety supervision happens BEFORE kinematics so a timeout / latched
        # fault hard-stops the drive within the very same tick.
        active, battery_critical, battery_mv = self._active_info()
        self.safety.update_conditions(active, self.now, battery_critical, battery_mv)
        self.safety.tick(self.now)

        if self.safety.motion_active:
            self.drive.set_target(targets.linear_mps, targets.angular_rps)
        self.drive.step(dt, motion_enabled=self.safety.motion_active)

        self._update_warning_events()
        return self.telemetry()

    def advance(self, seconds: float) -> proto.Telemetry:
        """Advance an exact integer number of fixed ticks covering *seconds*."""
        steps = int(round(float(seconds) / self.config.dt))
        if steps < 0:
            raise ValueError("seconds must be >= 0")
        telemetry = self.telemetry()
        for _ in range(steps):
            telemetry = self.step()
        return telemetry

    def _update_warning_events(self) -> None:
        warnings = self.env.warning_conditions(self._sample, self.max_abs_tilt_deg, self.thresholds)
        for code in (0x0001, 0x0002, 0x0003, 0x0007):
            active = code in warnings
            if active and not self._warning_prev.get(code, False):
                self._pending_events.append(
                    Event(level=int(EventLevel.WARNING), code=int(code), value=int(warnings[code]))
                )
            self._warning_prev[code] = active


# --------------------------------------------------------------------------- #
# CLI entry point
# --------------------------------------------------------------------------- #

def _parse_injection(spec: str) -> Injection:
    """Parse ``AT:KIND[:VALUE]`` e.g. ``1.5:overtemp:85``."""
    parts = spec.split(":")
    if len(parts) < 2 or len(parts) > 3:
        raise argparse.ArgumentTypeError(f"invalid injection {spec!r}; expected AT:KIND[:VALUE]")
    try:
        at_s = float(parts[0])
        value = float(parts[2]) if len(parts) == 3 else 0.0
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid number in injection {spec!r}") from exc
    try:
        return Injection(at_s=at_s, kind=parts[1], value=value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m sim.robot_sim",
        description="PigBear four-wheel differential + active suspension simulator (TCP, PigBear Link v1).",
    )
    parser.add_argument("--host", default="127.0.0.1", help="bind address (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=proto.DEFAULT_TCP_PORT, help="TCP port (default 8765; 0 = ephemeral)")
    parser.add_argument("--scenario", default="normal", help="scenario preset name (normal, demo, overtemp, gas, tilt, battery_low, motor_overcurrent, suspension_fault, estop, humidity)")
    parser.add_argument("--seed", type=int, default=None, help="override scenario RNG seed (default 42)")
    parser.add_argument("--dt", type=float, default=0.01, help="fixed simulation step in seconds (default 0.01)")
    parser.add_argument("--telemetry-hz", type=float, default=20.0, help="TELEMETRY rate (default 20 Hz)")
    parser.add_argument("--heartbeat-hz", type=float, default=5.0, help="HEARTBEAT rate (default 5 Hz)")
    parser.add_argument("--duration", type=float, default=0.0, help="exit automatically after this many seconds (0 = run until Ctrl+C)")
    parser.add_argument("--inject", action="append", type=_parse_injection, default=[], metavar="AT:KIND[:VALUE]", help="add a timed injection, repeatable (e.g. 1.5:overtemp:85)")
    parser.add_argument("--quiet", action="store_true", help="suppress startup log line")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_arg_parser().parse_args(argv)
    if args.port < 0 or args.port > 65535:
        raise SystemExit("--port must be in 0..65535")
    if args.dt <= 0 or args.telemetry_hz <= 0 or args.heartbeat_hz <= 0:
        raise SystemExit("--dt / --telemetry-hz / --heartbeat-hz must be positive")
    scenario = get_scenario(args.scenario, seed=args.seed)
    scenario.injections.extend(args.inject)
    scenario.injections.sort(key=lambda inj: inj.at_s)

    from .server import RobotServer

    server = RobotServer(
        host=args.host,
        port=args.port,
        scenario=scenario,
        config=RobotConfig(dt=args.dt),
        telemetry_hz=args.telemetry_hz,
        heartbeat_hz=args.heartbeat_hz,
    )
    server.start()
    if not args.quiet:
        print(
            f"[pigbear-sim] listening on tcp://{server.host}:{server.port} "
            f"scenario={scenario.name} seed={scenario.seed} dt={args.dt} "
            f"telemetry={args.telemetry_hz}Hz heartbeat={args.heartbeat_hz}Hz",
            flush=True,
        )
    started = time.monotonic()
    try:
        while server.is_running:
            if args.duration > 0 and time.monotonic() - started >= args.duration:
                break
            time.sleep(0.05)
    except KeyboardInterrupt:
        if not args.quiet:
            print("[pigbear-sim] stopping (Ctrl+C)", flush=True)
    finally:
        server.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
