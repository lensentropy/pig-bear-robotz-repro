"""Deterministic test / demo scenarios for the virtual robot environment.

A :class:`Scenario` bundles the initial environment, terrain and a list of
timed :class:`Injection` events.  The simulator applies every injection once
when ``sim_time >= at_s``.  Nothing here is random unless ``noise_std > 0``,
in which case the caller-supplied seed makes the sequence reproducible.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field, replace
from typing import Dict, List, Optional, Tuple

INJECTION_KINDS: Tuple[str, ...] = (
    "overtemp",          # step the temperature target -> value deg C (default 85)
    "gas",               # step the MQ-2 gas target -> value ppm (default 900)
    "humidity",          # step the humidity target -> value %RH (default 92)
    "tilt",              # step the terrain pitch -> value deg (default +15)
    "roll",              # step the terrain roll -> value deg (default +15)
    "battery_low",       # step the battery target -> value mV (default 10200)
    "estop",             # trigger the emergency stop latch
    "motor_overcurrent", # latch fault bit1 and emit EVENT 0x0006, value in mA
    "suspension_fault",  # latch fault bit7
    "imu_fault",         # latch fault bit0
    "watchdog",          # latch fault bit6
)


@dataclass(frozen=True)
class Injection:
    """One timed stimulus applied at simulated time ``at_s`` (seconds)."""

    at_s: float
    kind: str
    value: float = 0.0

    def __post_init__(self) -> None:
        if self.at_s < 0:
            raise ValueError(f"injection time must be >= 0, got {self.at_s}")
        if self.kind not in INJECTION_KINDS:
            raise ValueError(f"unknown injection kind {self.kind!r}; allowed: {INJECTION_KINDS}")


@dataclass
class Scenario:
    """Virtual environment description (all fields deterministic)."""

    name: str = "normal"
    description: str = ""
    ambient_temp_c: float = 24.5
    initial_temp_c: Optional[float] = None
    humidity_pct: float = 48.0
    gas_ppm: float = 18.0
    battery_mv: float = 12400.0
    initial_battery_mv: Optional[float] = None
    terrain_pitch_deg: float = 0.0
    terrain_roll_deg: float = 0.0
    temp_tau_s: float = 0.9
    humidity_tau_s: float = 1.5
    gas_tau_s: float = 0.5
    noise_std: float = 0.0
    seed: int = 42
    injections: List[Injection] = field(default_factory=list)

    def copy(self) -> "Scenario":
        return replace(self, injections=list(self.injections))


def _presets() -> Dict[str, Scenario]:
    normal = Scenario(
        name="normal",
        description="Comfortable indoor baseline: 24.5 C, 48 %RH, 18 ppm gas, 12.4 V, flat ground.",
    )

    demo = Scenario(
        name="demo",
        description=(
            "Screenshot / live-demo scenario: gentle terrain tilt, 56 %RH, "
            "gas rises into the warning band (300..600 ppm) without a fault."
        ),
        ambient_temp_c=24.8,
        humidity_pct=56.0,
        gas_ppm=22.0,
        battery_mv=12380.0,
        terrain_pitch_deg=1.2,
        terrain_roll_deg=-0.8,
        gas_tau_s=0.4,
        injections=[Injection(at_s=1.2, kind="gas", value=340.0)],
    )

    overtemp = Scenario(
        name="overtemp",
        description="Temperature step to 85 C at t=0.8 s -> error alarm (>70 C), fault bit2, disarm.",
        temp_tau_s=0.35,
        injections=[Injection(at_s=0.8, kind="overtemp", value=85.0)],
    )

    gas = Scenario(
        name="gas",
        description="MQ-2 gas step to 900 ppm at t=0.8 s -> error alarm (>600 ppm), fault bit3, disarm.",
        gas_tau_s=0.3,
        injections=[Injection(at_s=0.8, kind="gas", value=900.0)],
    )

    tilt = Scenario(
        name="tilt",
        description="Terrain pitch step to +16 deg at t=0.8 s -> tilt error (>12 deg), fault bit5.",
        injections=[Injection(at_s=0.8, kind="tilt", value=16.0)],
    )

    battery_low = Scenario(
        name="battery_low",
        description="Battery sags to 10.20 V at t=0.8 s -> warning at 11.2 V, error event 0x0007 below 10.5 V.",
        injections=[Injection(at_s=0.8, kind="battery_low", value=10200.0)],
    )

    humidity = Scenario(
        name="humidity",
        description="Humidity step to 92 %RH -> host advisory warning (>85 %RH); no protocol fault bit exists.",
        humidity_tau_s=0.4,
        injections=[Injection(at_s=0.8, kind="humidity", value=92.0)],
    )

    motor_overcurrent = Scenario(
        name="motor_overcurrent",
        description="Injected motor stall current 8500 mA at t=0.8 s -> fault bit1, EVENT 0x0006.",
        injections=[Injection(at_s=0.8, kind="motor_overcurrent", value=8500.0)],
    )

    suspension_fault = Scenario(
        name="suspension_fault",
        description="Injected suspension actuator fault at t=0.8 s -> fault bit7, latched.",
        injections=[Injection(at_s=0.8, kind="suspension_fault")],
    )

    estop = Scenario(
        name="estop",
        description="External emergency-stop stimulus at t=0.8 s (same latch as COMMAND mode ESTOP).",
        injections=[Injection(at_s=0.8, kind="estop")],
    )

    return {
        "normal": normal,
        "demo": demo,
        "overtemp": overtemp,
        "gas": gas,
        "tilt": tilt,
        "battery_low": battery_low,
        "humidity": humidity,
        "motor_overcurrent": motor_overcurrent,
        "suspension_fault": suspension_fault,
        "estop": estop,
    }


SCENARIOS: Dict[str, Scenario] = _presets()
SCENARIO_NAMES: Tuple[str, ...] = tuple(SCENARIOS.keys())


def get_scenario(name: str = "normal", seed: Optional[int] = None) -> Scenario:
    """Return a fresh copy of a preset scenario, optionally overriding the seed."""
    try:
        scenario = copy.deepcopy(SCENARIOS[name])
    except KeyError as exc:
        raise ValueError(f"unknown scenario {name!r}; choose from {SCENARIO_NAMES}") from exc
    if seed is not None:
        scenario.seed = int(seed)
    return scenario


__all__ = ["Injection", "Scenario", "SCENARIOS", "SCENARIO_NAMES", "get_scenario", "INJECTION_KINDS"]
