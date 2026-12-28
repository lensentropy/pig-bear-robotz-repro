"""Four-wheel differential-drive kinematics (planar, no-slip assumption).

Left wheels  (FL, RL): v_L = v - omega * track/2
Right wheels (FR, RR): v_R = v + omega * track/2

The body velocity follows the accepted target through a first-order lag
(``velocity_tau_s``), which gives realistic wheel spin-up.  Whenever the safety
supervisor says motion is not allowed (not armed, IDLE, ESTOP, latched fault),
the drive is *hard stopped*: actual v/omega and the integrator are zeroed in
the same tick, so a stopped robot emits zero wheel rpm immediately.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List, Tuple


@dataclass
class KinematicsConfig:
    wheel_radius_m: float = 0.060
    track_width_m: float = 0.32
    wheelbase_m: float = 0.36
    max_linear_mps: float = 1.5
    max_angular_rps: float = 2.0
    velocity_tau_s: float = 0.06
    arena_half_x_m: float = 6.0
    arena_half_y_m: float = 4.0

    def __post_init__(self) -> None:
        if self.wheel_radius_m <= 0 or self.track_width_m <= 0:
            raise ValueError("wheel radius and track width must be positive")
        if self.max_linear_mps <= 0 or self.max_angular_rps <= 0:
            raise ValueError("velocity limits must be positive")


class DifferentialDrive:
    """Planar pose + wheel speed model for a 4-wheel differential robot."""

    def __init__(self, config: KinematicsConfig | None = None) -> None:
        self.config = config or KinematicsConfig()
        self.x_m = 0.0
        self.y_m = 0.0
        self.theta_rad = 0.0
        self.v_mps = 0.0
        self.omega_rps = 0.0
        self.target_v_mps = 0.0
        self.target_omega_rps = 0.0
        self.hard_stopped = True

    # ------------------------------------------------------------------ #
    def clamp_velocity(self, linear_mps: float, angular_rps: float) -> Tuple[float, float]:
        cfg = self.config
        return (
            max(-cfg.max_linear_mps, min(cfg.max_linear_mps, float(linear_mps))),
            max(-cfg.max_angular_rps, min(cfg.max_angular_rps, float(angular_rps))),
        )

    def set_target(self, linear_mps: float, angular_rps: float) -> Tuple[float, float]:
        v, w = self.clamp_velocity(linear_mps, angular_rps)
        self.target_v_mps = v
        self.target_omega_rps = w
        return v, w

    def stop(self, immediate: bool = True) -> None:
        self.target_v_mps = 0.0
        self.target_omega_rps = 0.0
        if immediate:
            self.v_mps = 0.0
            self.omega_rps = 0.0
            self.hard_stopped = True

    def step(self, dt: float, motion_enabled: bool) -> Tuple[float, float, float]:
        """Advance one fixed tick. Returns the new (x, y, theta)."""
        if dt <= 0:
            raise ValueError("dt must be positive")
        cfg = self.config
        if not motion_enabled:
            self.stop(immediate=True)
            return self.pose
        self.hard_stopped = False
        tau = cfg.velocity_tau_s
        if tau <= 0:
            self.v_mps = self.target_v_mps
            self.omega_rps = self.target_omega_rps
        else:
            alpha = 1.0 - math.exp(-dt / tau)
            self.v_mps += (self.target_v_mps - self.v_mps) * alpha
            self.omega_rps += (self.target_omega_rps - self.omega_rps) * alpha
            if abs(self.target_v_mps - self.v_mps) < 1e-6:
                self.v_mps = self.target_v_mps
            if abs(self.target_omega_rps - self.omega_rps) < 1e-6:
                self.omega_rps = self.target_omega_rps

        # Midpoint integration of the unicycle pose.
        theta_mid = self.theta_rad + 0.5 * self.omega_rps * dt
        self.x_m += self.v_mps * math.cos(theta_mid) * dt
        self.y_m += self.v_mps * math.sin(theta_mid) * dt
        self.theta_rad = self._wrap_angle(self.theta_rad + self.omega_rps * dt)
        # Virtual arena bounds (walls are not physics obstacles; DWA avoids them).
        self.x_m = max(-cfg.arena_half_x_m, min(cfg.arena_half_x_m, self.x_m))
        self.y_m = max(-cfg.arena_half_y_m, min(cfg.arena_half_y_m, self.y_m))
        return self.pose

    # ------------------------------------------------------------------ #
    @staticmethod
    def _wrap_angle(angle: float) -> float:
        return (angle + math.pi) % (2.0 * math.pi) - math.pi

    @property
    def pose(self) -> Tuple[float, float, float]:
        return (self.x_m, self.y_m, self.theta_rad)

    def wheel_linear_speeds(self) -> Tuple[float, float, float, float]:
        """Return (FL, FR, RL, RR) ground speeds in m/s."""
        half_track = 0.5 * self.config.track_width_m
        left = self.v_mps - self.omega_rps * half_track
        right = self.v_mps + self.omega_rps * half_track
        return (left, right, left, right)

    def wheel_rpms(self) -> List[int]:
        """Return (FL, FR, RL, RR) wheel speeds in integer rpm."""
        circumference = 2.0 * math.pi * self.config.wheel_radius_m
        out: List[int] = []
        for speed in self.wheel_linear_speeds():
            rpm = speed / circumference * 60.0
            out.append(int(round(max(-32768.0, min(32767.0, rpm)))))
        return out


__all__ = ["KinematicsConfig", "DifferentialDrive"]
