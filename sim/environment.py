"""Virtual environment: temperature, humidity, MQ-2 gas, battery, terrain.

The model is a deterministic first-order plant per channel driven by the
scenario.  Fixed-dt integration uses the exact exponential step
``x += (target - x) * (1 - exp(-dt / tau))``, so the result is independent of
how the host slices wall-clock time as long as dt is fixed.  Optional seeded
measurement noise is the only random source; it is disabled by default
(``noise_std == 0``).
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Dict, List, Optional

from .scenarios import Scenario


@dataclass(frozen=True)
class AlarmThresholds:
    """Default alarm thresholds (values in physical engineering units).

    * Temperature: warning >= 55 C, error >= 70 C   (fault bit2 / EVENT 0x0001)
    * MQ-2 gas:    warning >= 300 ppm, error >= 600 ppm (fault bit3 / EVENT 0x0002)
    * Tilt:        warning >= 8 deg, error >= 12 deg  (fault bit5 / EVENT 0x0003)
    * Battery:     warning <= 11.2 V, error <= 10.5 V  (EVENT 0x0007; no fault bit)
    * Humidity:    warning >= 85 %RH, error >= 95 %RH (host advisory only: the
      protocol defines neither a humidity event code nor a fault bit)
    * Motor overcurrent (injected): error >= 8000 mA  (fault bit1 / EVENT 0x0006)
    """

    temp_warning_c: float = 55.0
    temp_error_c: float = 70.0
    gas_warning_ppm: float = 300.0
    gas_error_ppm: float = 600.0
    tilt_warning_deg: float = 8.0
    tilt_error_deg: float = 12.0
    battery_warning_mv: int = 11200
    battery_error_mv: int = 10500
    humidity_warning_pct: float = 85.0
    humidity_error_pct: float = 95.0
    overcurrent_error_ma: int = 8000


DEFAULT_THRESHOLDS = AlarmThresholds()


@dataclass
class EnvSample:
    """Measured environment values for one telemetry frame."""

    temperature_c: float
    humidity_pct: float
    gas_ppm: float
    battery_mv: int
    terrain_pitch_deg: float
    terrain_roll_deg: float


class EnvironmentModel:
    """Deterministic virtual sensor plant."""

    TEMP_TAU_FALLBACK = 0.9

    def __init__(self, scenario: Scenario) -> None:
        self.scenario = scenario.copy()
        self._rng = random.Random(scenario.seed)
        self.temperature_c = (
            float(scenario.initial_temp_c)
            if scenario.initial_temp_c is not None
            else float(scenario.ambient_temp_c)
        )
        self.humidity_pct = float(scenario.humidity_pct)
        self.gas_ppm = float(scenario.gas_ppm)
        self.battery_mv = float(
            scenario.initial_battery_mv if scenario.initial_battery_mv is not None else scenario.battery_mv
        )
        self.target_temp_c = float(scenario.ambient_temp_c)
        self.target_humidity_pct = float(scenario.humidity_pct)
        self.target_gas_ppm = float(scenario.gas_ppm)
        self.terrain_pitch_deg = float(scenario.terrain_pitch_deg)
        self.terrain_roll_deg = float(scenario.terrain_roll_deg)
        self.self_heating_gain_c = 1.2
        self.battery_override_mv: Optional[float] = None
        self.battery_override_tau_s = 0.25
        self.last_sample = self._make_sample(apply_noise=False)

    # ------------------------------------------------------------------ #
    # Scenario hooks
    # ------------------------------------------------------------------ #
    def set_temp_target(self, value_c: float) -> None:
        self.target_temp_c = float(value_c)

    def set_humidity_target(self, value_pct: float) -> None:
        self.target_humidity_pct = min(100.0, max(0.0, float(value_pct)))

    def set_gas_target(self, value_ppm: float) -> None:
        self.target_gas_ppm = max(0.0, float(value_ppm))

    def set_terrain(self, pitch_deg: Optional[float] = None, roll_deg: Optional[float] = None) -> None:
        if pitch_deg is not None:
            self.terrain_pitch_deg = float(pitch_deg)
        if roll_deg is not None:
            self.terrain_roll_deg = float(roll_deg)

    def set_battery_override(self, value_mv: float) -> None:
        self.battery_override_mv = max(0.0, float(value_mv))

    # ------------------------------------------------------------------ #
    # Plant integration
    # ------------------------------------------------------------------ #
    @staticmethod
    def _approach(current: float, target: float, dt: float, tau: float) -> float:
        if tau <= 0:
            return target
        alpha = 1.0 - math.exp(-dt / tau)
        return current + (target - current) * alpha

    def step(self, dt: float, speed_mps: float = 0.0, angular_rps: float = 0.0) -> EnvSample:
        """Advance the plant by fixed *dt* seconds and return noisy measurements."""
        sc = self.scenario

        # Temperature: ambient target + mild self-heating proportional to load.
        load_v = min(1.5, abs(speed_mps) / 1.5) ** 2
        load_w = min(1.3, abs(angular_rps) / 2.0) ** 2
        temp_target = self.target_temp_c + self.self_heating_gain_c * load_v + 0.15 * load_w
        self.temperature_c = self._approach(self.temperature_c, temp_target, dt, sc.temp_tau_s)
        self.temperature_c = min(150.0, max(-40.0, self.temperature_c))

        # Humidity.
        self.humidity_pct = self._approach(
            self.humidity_pct, self.target_humidity_pct, dt, sc.humidity_tau_s
        )
        self.humidity_pct = min(100.0, max(0.0, self.humidity_pct))

        # MQ-2 gas concentration.
        self.gas_ppm = self._approach(self.gas_ppm, self.target_gas_ppm, dt, sc.gas_tau_s)
        self.gas_ppm = min(6553.5, max(0.0, self.gas_ppm))

        # Battery: small continuous drain while powered; override ramps to a sag level.
        if self.battery_override_mv is not None:
            self.battery_mv = self._approach(
                self.battery_mv, self.battery_override_mv, dt, self.battery_override_tau_s
            )
        else:
            drain_mv_per_s = 0.02 + 1.2 * min(1.5, abs(speed_mps) / 1.5) + 0.08 * min(1.5, abs(angular_rps) / 2.0)
            self.battery_mv = max(9000.0, self.battery_mv - drain_mv_per_s * dt)

        self.last_sample = self._make_sample(apply_noise=True)
        return self.last_sample

    # ------------------------------------------------------------------ #
    # Measurement
    # ------------------------------------------------------------------ #
    def _make_sample(self, apply_noise: bool) -> EnvSample:
        noise = self.scenario.noise_std
        if apply_noise and noise > 0:
            temp = self.temperature_c + noise * 0.5 * self._rng.gauss(0.0, 1.0)
            hum = self.humidity_pct + noise * 0.5 * self._rng.gauss(0.0, 1.0)
            gas = self.gas_ppm + noise * 2.0 * self._rng.gauss(0.0, 1.0)
            batt = self.battery_mv + noise * 10.0 * self._rng.gauss(0.0, 1.0)
            pitch = self.terrain_pitch_deg + noise * 0.1 * self._rng.gauss(0.0, 1.0)
            roll = self.terrain_roll_deg + noise * 0.1 * self._rng.gauss(0.0, 1.0)
        else:
            temp, hum, gas, batt = self.temperature_c, self.humidity_pct, self.gas_ppm, self.battery_mv
            pitch, roll = self.terrain_pitch_deg, self.terrain_roll_deg
        return EnvSample(
            temperature_c=round(temp, 3),
            humidity_pct=min(100.0, max(0.0, round(hum, 3))),
            gas_ppm=max(0.0, round(gas, 3)),
            battery_mv=int(round(max(0.0, min(65535.0, batt)))),
            terrain_pitch_deg=pitch,
            terrain_roll_deg=roll,
        )

    def current_sample(self) -> EnvSample:
        return self.last_sample

    # ------------------------------------------------------------------ #
    # Alarm evaluation helpers
    # ------------------------------------------------------------------ #
    def warning_conditions(
        self, sample: EnvSample, max_abs_tilt_deg: float, thresholds: AlarmThresholds = DEFAULT_THRESHOLDS
    ) -> Dict[int, int]:
        """Return warning-level (level=1) events for thresholds currently in warning band.

        The dict maps event code -> EVENT value in protocol units.
        """
        out: Dict[int, int] = {}
        t = sample.temperature_c
        if thresholds.temp_warning_c <= t < thresholds.temp_error_c:
            out[0x0001] = int(round(t * 100.0))
        g = sample.gas_ppm
        if thresholds.gas_warning_ppm <= g < thresholds.gas_error_ppm:
            out[0x0002] = int(round(g * 10.0))
        if thresholds.tilt_warning_deg <= max_abs_tilt_deg < thresholds.tilt_error_deg:
            out[0x0003] = int(round(max_abs_tilt_deg * 100.0))
        b = sample.battery_mv
        if thresholds.battery_error_mv < b <= thresholds.battery_warning_mv:
            out[0x0007] = int(b)
        return out

    def active_error_faults(
        self, sample: EnvSample, max_abs_tilt_deg: float, thresholds: AlarmThresholds = DEFAULT_THRESHOLDS
    ) -> tuple[Dict[int, int], bool, int]:
        """Return (fault_bits -> event value, battery_critical, battery_mv)."""
        active: Dict[int, int] = {}
        if sample.temperature_c >= thresholds.temp_error_c:
            active[1 << 2] = int(round(sample.temperature_c * 100.0))
        if sample.gas_ppm >= thresholds.gas_error_ppm:
            active[1 << 3] = int(round(sample.gas_ppm * 10.0))
        if max_abs_tilt_deg >= thresholds.tilt_error_deg:
            active[1 << 5] = int(round(max_abs_tilt_deg * 100.0))
        battery_critical = sample.battery_mv <= thresholds.battery_error_mv
        return active, battery_critical, int(sample.battery_mv)

    def humidity_alarm(self, sample: Optional[EnvSample] = None, thresholds: AlarmThresholds = DEFAULT_THRESHOLDS) -> Optional[str]:
        """Host-advisory humidity alarm (no protocol bit exists)."""
        sample = sample or self.last_sample
        if sample.humidity_pct >= thresholds.humidity_error_pct:
            return "error"
        if sample.humidity_pct >= thresholds.humidity_warning_pct:
            return "warning"
        return None


__all__ = [
    "AlarmThresholds",
    "DEFAULT_THRESHOLDS",
    "EnvSample",
    "EnvironmentModel",
]
