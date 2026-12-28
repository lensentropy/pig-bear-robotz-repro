"""Four-wheel active suspension model.

Each of the four actuators (FL/FR/RL/RR) is an independent second-order system

    h'' + 2*zeta*wn*h' + wn^2 * (h - r) = 0

driven toward its effective height target ``r``.  Integration uses fixed-step
semi-implicit Euler with deterministic sub-stepping (``wn * h <= 1/20``), and
hard end-stops at ``physical_min_mm .. physical_max_mm``.

Command mapping
---------------
``COMMAND.suspension_target_mm[i]`` sets the clamped base target of each
actuator (20..120 mm).  ``pitch_target_deg`` / ``roll_target_deg`` add a
geometric levelling bias around the mean height:

    delta_FL = +0.5*wheelbase*tan(pitch) + 0.5*track*tan(roll)
    delta_FR = +0.5*wheelbase*tan(pitch) - 0.5*track*tan(roll)
    delta_RL = -0.5*wheelbase*tan(pitch) + 0.5*track*tan(roll)
    delta_RR = -0.5*wheelbase*tan(pitch) - 0.5*track*tan(roll)

The effective per-wheel target is ``clamp(base_i + delta_i, 20, 120)``.
Measured body inclination is the rigid-plane geometry of the actual actuator
heights plus the terrain slope:

    pitch = terrain_pitch + atan2(front_avg - rear_avg, wheelbase)   (+ = nose up)
    roll  = terrain_roll  + atan2(left_avg  - right_avg, track)      (+ = left side up)
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import List, Sequence, Tuple

WHEEL_ORDER = ("FL", "FR", "RL", "RR")

# Sign pattern for [FL, FR, RL, RR] of (+pitch, +roll) contributions.
_PITCH_SIGNS = (1.0, 1.0, -1.0, -1.0)
_ROLL_SIGNS = (1.0, -1.0, 1.0, -1.0)


@dataclass
class SuspensionConfig:
    min_target_mm: float = 20.0
    max_target_mm: float = 120.0
    physical_min_mm: float = 10.0
    physical_max_mm: float = 130.0
    natural_freq_rad_s: float = 12.0
    damping_ratio: float = 0.7
    wheelbase_m: float = 0.36
    track_width_m: float = 0.32
    max_pitch_target_deg: float = 15.0
    max_roll_target_deg: float = 15.0
    initial_height_mm: float = 60.0

    def __post_init__(self) -> None:
        if self.min_target_mm >= self.max_target_mm:
            raise ValueError("min_target_mm must be < max_target_mm")
        if self.physical_min_mm > self.min_target_mm or self.physical_max_mm < self.max_target_mm:
            raise ValueError("physical limits must contain the command target range")
        if self.natural_freq_rad_s <= 0 or self.damping_ratio <= 0:
            raise ValueError("suspension natural frequency and damping must be positive")


@dataclass
class Actuator:
    """One second-order suspension actuator (position mm, velocity mm/s)."""

    position_mm: float = 60.0
    velocity_mm_s: float = 0.0

    def step(
        self,
        target_mm: float,
        dt: float,
        natural_freq_rad_s: float,
        damping_ratio: float,
        physical_min_mm: float,
        physical_max_mm: float,
    ) -> None:
        wn = natural_freq_rad_s
        zeta = damping_ratio
        # Deterministic sub-stepping keeps the semi-implicit Euler integrator
        # stable and converging for any fixed dt.
        max_substep = 1.0 / (wn * 20.0)
        substeps = max(1, int(math.ceil(dt / max_substep)))
        h = dt / substeps
        for _ in range(substeps):
            accel = wn * wn * (target_mm - self.position_mm) - 2.0 * zeta * wn * self.velocity_mm_s
            self.velocity_mm_s += accel * h
            self.position_mm += self.velocity_mm_s * h
            if self.position_mm < physical_min_mm:
                self.position_mm = physical_min_mm
                self.velocity_mm_s = max(0.0, self.velocity_mm_s)
            elif self.position_mm > physical_max_mm:
                self.position_mm = physical_max_mm
                self.velocity_mm_s = min(0.0, self.velocity_mm_s)


@dataclass
class SuspensionArray:
    config: SuspensionConfig = field(default_factory=SuspensionConfig)
    actuators: List[Actuator] = field(init=False)
    effective_targets_mm: List[float] = field(init=False)

    def __post_init__(self) -> None:
        self.actuators = [
            Actuator(position_mm=self.config.initial_height_mm, velocity_mm_s=0.0) for _ in range(4)
        ]
        self.effective_targets_mm = [self.config.initial_height_mm] * 4

    @property
    def heights_mm(self) -> List[float]:
        return [a.position_mm for a in self.actuators]

    @property
    def velocities_mm_s(self) -> List[float]:
        return [a.velocity_mm_s for a in self.actuators]

    def effective_targets(
        self, base_targets_mm: Sequence[float], pitch_target_deg: float, roll_target_deg: float
    ) -> List[float]:
        """Combine per-wheel base targets with pitch/roll levelling targets."""
        if len(base_targets_mm) != 4:
            raise ValueError("base_targets_mm must contain 4 values (FL, FR, RL, RR)")
        cfg = self.config
        pitch = max(-cfg.max_pitch_target_deg, min(cfg.max_pitch_target_deg, float(pitch_target_deg)))
        roll = max(-cfg.max_roll_target_deg, min(cfg.max_roll_target_deg, float(roll_target_deg)))
        wheelbase_mm = cfg.wheelbase_m * 1000.0
        track_mm = cfg.track_width_m * 1000.0
        pitch_delta = 0.5 * wheelbase_mm * math.tan(math.radians(pitch))
        roll_delta = 0.5 * track_mm * math.tan(math.radians(roll))
        out: List[float] = []
        for i in range(4):
            base = max(cfg.min_target_mm, min(cfg.max_target_mm, float(base_targets_mm[i])))
            effective = base + _PITCH_SIGNS[i] * pitch_delta + _ROLL_SIGNS[i] * roll_delta
            out.append(max(cfg.min_target_mm, min(cfg.max_target_mm, effective)))
        return out

    def step(self, effective_targets_mm: Sequence[float], dt: float) -> None:
        if len(effective_targets_mm) != 4:
            raise ValueError("effective_targets_mm must contain 4 values")
        self.effective_targets_mm = [float(v) for v in effective_targets_mm]
        cfg = self.config
        for actuator, target in zip(self.actuators, self.effective_targets_mm):
            actuator.step(
                target,
                dt,
                cfg.natural_freq_rad_s,
                cfg.damping_ratio,
                cfg.physical_min_mm,
                cfg.physical_max_mm,
            )

    def measured_tilt(self, terrain_pitch_deg: float = 0.0, terrain_roll_deg: float = 0.0) -> Tuple[float, float]:
        """Return (pitch_deg, roll_deg) from actual heights and terrain slope."""
        h = self.heights_mm
        front_avg = 0.5 * (h[0] + h[1])
        rear_avg = 0.5 * (h[2] + h[3])
        left_avg = 0.5 * (h[0] + h[2])
        right_avg = 0.5 * (h[1] + h[3])
        cfg = self.config
        geom_pitch = math.degrees(math.atan2(front_avg - rear_avg, cfg.wheelbase_m * 1000.0))
        geom_roll = math.degrees(math.atan2(left_avg - right_avg, cfg.track_width_m * 1000.0))
        return terrain_pitch_deg + geom_pitch, terrain_roll_deg + geom_roll


__all__ = ["WHEEL_ORDER", "SuspensionConfig", "Actuator", "SuspensionArray"]
