"""Host-side alarm evaluation and human-readable labels (pure Python)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

import pigbear_protocol as proto


@dataclass(frozen=True)
class HostThresholds:
    """Advisory / alarm thresholds mirroring the simulator defaults.

    Temperature, gas and tilt errors are also latched as protocol fault bits by
    the robot; battery and humidity thresholds are host-side advisories because
    the protocol has no fault bit for them (battery has EVENT 0x0007 only).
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


DEFAULT_THRESHOLDS = HostThresholds()

MODE_LABELS = {
    0: "IDLE 待机",
    1: "MANUAL 手动",
    2: "AUTO 自动",
    3: "ESTOP 急停",
}

EVENT_LABELS = {
    0x0001: "超温",
    0x0002: "MQ-2 气体超限",
    0x0003: "倾角超限",
    0x0004: "链路口令超时",
    0x0005: "急停",
    0x0006: "电机过流",
    0x0007: "电池欠压",
}

EVENT_LEVEL_NAMES = {0: "info", 1: "warning", 2: "error"}
EVENT_LEVEL_ZH = {0: "信息", 1: "警告", 2: "错误"}

ACK_STATUS_NAMES = {0: "OK", 1: "BUSY", 2: "ESTOP_ACTIVE", 3: "INVALID", 4: "FAULT"}

FAULT_BITS = {
    0: ("IMU 故障", "error"),
    1: ("电机过流", "error"),
    2: ("温度超限", "error"),
    3: ("MQ-2 气体超限", "error"),
    4: ("链路口令超时", "error"),
    5: ("倾角超限", "error"),
    6: ("看门狗故障", "error"),
    7: ("悬挂故障", "error"),
}

CAPABILITY_LABELS = {
    0: "CAN 电机总线",
    1: "IMU",
    2: "环境传感",
    3: "悬挂 PWM",
    4: "WiFi/ESP32",
}


def describe_capabilities(capabilities: int) -> str:
    names = [label for bit, label in CAPABILITY_LABELS.items() if capabilities & (1 << bit)]
    return "、".join(names) if names else "无"


def fault_bit_labels(fault_flags: int) -> List[str]:
    return [FAULT_BITS[bit][0] for bit in range(8) if fault_flags & (1 << bit)]


def mode_label(mode: int) -> str:
    return MODE_LABELS.get(int(mode), f"未知模式({mode})")


def event_label(code: int) -> str:
    return EVENT_LABELS.get(int(code), f"未知事件(0x{int(code):04X})")


@dataclass
class ActiveAlarm:
    severity: str  # "warning" | "error" | "info"
    source: str
    label: str
    detail: str = ""


def active_alarms(telemetry: proto.Telemetry, thresholds: HostThresholds = DEFAULT_THRESHOLDS) -> List[ActiveAlarm]:
    """Evaluate current telemetry into a list of active alarms (errors first)."""
    alarms: List[ActiveAlarm] = []
    t = telemetry
    flags = int(t.fault_flags)

    # Latched protocol fault bits.
    for bit in range(8):
        if flags & (1 << bit):
            name, sev = FAULT_BITS[bit]
            alarms.append(ActiveAlarm(sev, f"fault_bit{bit}", f"故障锁存：{name}", f"fault_flags bit{bit}"))

    if int(t.mode) == int(proto.Mode.ESTOP):
        alarms.append(ActiveAlarm("error", "estop", "急停已锁存", "需发送 clear_estop 解除"))

    # Temperature.
    if not (flags & int(proto.FaultFlag.OVERTEMP)):
        if t.temperature_c >= thresholds.temp_error_c:
            alarms.append(ActiveAlarm("error", "temperature", f"温度过高：{t.temperature_c:.1f} °C", f"≥ {thresholds.temp_error_c:g} °C"))
        elif t.temperature_c >= thresholds.temp_warning_c:
            alarms.append(ActiveAlarm("warning", "temperature", f"温度偏高：{t.temperature_c:.1f} °C", f"≥ {thresholds.temp_warning_c:g} °C"))

    # Gas.
    if not (flags & int(proto.FaultFlag.GAS)):
        if t.gas_ppm >= thresholds.gas_error_ppm:
            alarms.append(ActiveAlarm("error", "gas", f"MQ-2 气体浓度超限：{t.gas_ppm:.1f} ppm", f"≥ {thresholds.gas_error_ppm:g} ppm"))
        elif t.gas_ppm >= thresholds.gas_warning_ppm:
            alarms.append(ActiveAlarm("warning", "gas", f"MQ-2 气体浓度偏高：{t.gas_ppm:.1f} ppm", f"≥ {thresholds.gas_warning_ppm:g} ppm"))

    # Tilt.
    max_tilt = max(abs(t.pitch_deg), abs(t.roll_deg))
    if not (flags & int(proto.FaultFlag.TILT)):
        if max_tilt >= thresholds.tilt_error_deg:
            alarms.append(ActiveAlarm("error", "tilt", f"车身倾角超限：{max_tilt:.2f}°", f"≥ {thresholds.tilt_error_deg:g}°"))
        elif max_tilt >= thresholds.tilt_warning_deg:
            alarms.append(ActiveAlarm("warning", "tilt", f"车身倾角偏大：{max_tilt:.2f}°", f"≥ {thresholds.tilt_warning_deg:g}°"))

    # Battery (no fault bit in the protocol).
    if t.battery_mv <= thresholds.battery_error_mv:
        alarms.append(ActiveAlarm("error", "battery", f"电池欠压：{t.battery_mv / 1000.0:.2f} V", f"≤ {thresholds.battery_error_mv / 1000.0:.2f} V"))
    elif t.battery_mv <= thresholds.battery_warning_mv:
        alarms.append(ActiveAlarm("warning", "battery", f"电池电量偏低：{t.battery_mv / 1000.0:.2f} V", f"≤ {thresholds.battery_warning_mv / 1000.0:.2f} V"))

    # Humidity (host advisory only).
    if t.humidity_pct >= thresholds.humidity_error_pct:
        alarms.append(ActiveAlarm("error", "humidity", f"湿度超限：{t.humidity_pct:.1f} %RH", f"≥ {thresholds.humidity_error_pct:g} %RH"))
    elif t.humidity_pct >= thresholds.humidity_warning_pct:
        alarms.append(ActiveAlarm("warning", "humidity", f"湿度过高：{t.humidity_pct:.1f} %RH", f"≥ {thresholds.humidity_warning_pct:g} %RH（上位机提示）"))

    order = {"error": 0, "warning": 1, "info": 2}
    alarms.sort(key=lambda a: order.get(a.severity, 3))
    return alarms


__all__ = [
    "HostThresholds",
    "DEFAULT_THRESHOLDS",
    "MODE_LABELS",
    "EVENT_LABELS",
    "EVENT_LEVEL_NAMES",
    "EVENT_LEVEL_ZH",
    "ACK_STATUS_NAMES",
    "FAULT_BITS",
    "ActiveAlarm",
    "describe_capabilities",
    "fault_bit_labels",
    "mode_label",
    "event_label",
    "active_alarms",
]
