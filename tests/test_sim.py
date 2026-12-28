"""Simulator tests: kinematics, second-order suspension, safety state machine, scenarios."""

from __future__ import annotations

import math

import pytest

import pigbear_protocol as proto
from sim.environment import DEFAULT_THRESHOLDS, AlarmThresholds
from sim.robot_sim import RobotConfig, RobotSimulator
from sim.scenarios import Injection, Scenario, get_scenario

F = proto.FaultFlag


def make_cmd(
    mode=1,
    flags=int(proto.CommandFlags.ARM),
    linear=0.0,
    angular=0.0,
    pitch=0.0,
    roll=0.0,
    susp=None,
):
    return proto.Command(
        mode_target=mode,
        command_flags=flags,
        linear_mps=linear,
        angular_rps=angular,
        pitch_target_deg=pitch,
        roll_target_deg=roll,
        suspension_target_mm=list(susp if susp is not None else [60.0, 60.0, 60.0, 60.0]),
    )


def drive_for(sim: RobotSimulator, seconds: float, command: proto.Command, ack_log=None, seq: int = 10):
    """Send *command* at t0 and every 0.1 s while stepping fixed dt for *seconds*."""
    dt = sim.config.dt
    steps = int(round(seconds / dt))
    interval = 10
    ack = sim.handle_command(command, seq & 0xFF)
    if ack_log is not None:
        ack_log.append(ack)
    tel = sim.telemetry()
    sent = 0
    for i in range(1, steps + 1):
        if i % interval == 0 and i < steps:
            sent += 1
            ack = sim.handle_command(command, (seq + sent) & 0xFF)
            if ack_log is not None:
                ack_log.append(ack)
        tel = sim.step()
    return tel


# --------------------------------------------------------------------------- #
# Power-up and arming
# --------------------------------------------------------------------------- #

def test_initial_state_is_idle_disarmed_and_motionless():
    sim = RobotSimulator("normal", seed=42)
    assert sim.mode == int(proto.Mode.IDLE) and sim.armed is False and sim.estop is False
    assert sim.fault_flags == 0
    tel = sim.telemetry()
    assert tel.mode == 0 and tel.wheel_rpm == [0, 0, 0, 0]
    assert tel.suspension_mm == pytest.approx([60.0, 60.0, 60.0, 60.0])
    assert tel.temperature_c == pytest.approx(24.5)
    assert tel.humidity_pct == pytest.approx(48.0)
    assert tel.gas_ppm == pytest.approx(18.0)
    assert tel.battery_mv == 12400
    assert tel.fault_flags == 0 and tel.link_rssi_dbm == 0 and tel.reserved == 0
    for _ in range(50):
        tel = sim.step()
    assert tel.timestamp_ms == 500
    assert sim.pose == pytest.approx((0.0, 0.0, 0.0), abs=1e-12)
    assert tel.wheel_rpm == [0, 0, 0, 0]


def test_unarmed_commands_cannot_move_or_change_targets():
    sim = RobotSimulator("normal")
    status, detail = sim.handle_command(make_cmd(mode=1, flags=0, linear=1.0), 1)
    assert (status, detail) == (int(proto.AckStatus.INVALID), proto.ACK_DETAIL_MODE_REQUIRES_ARM)
    assert sim.mode == 0 and sim.armed is False
    for _ in range(40):
        tel = sim.step()
    assert tel.wheel_rpm == [0, 0, 0, 0] and sim.pose == pytest.approx((0.0, 0.0, 0.0))
    # Unarmed IDLE with all-zero targets is accepted and keeps everything stopped.
    idle = proto.Command(mode_target=0, command_flags=0, suspension_target_mm=[0.0, 0.0, 0.0, 0.0])
    assert sim.handle_command(idle, 2) == (int(proto.AckStatus.OK), 0)
    assert sim.armed is False and sim.mode == 0
    # AUTO without arm is rejected as well.
    assert sim.handle_command(make_cmd(mode=2, flags=0), 3)[0] == int(proto.AckStatus.INVALID)
    # Invalid mode_target is rejected with detail 1.
    assert sim.handle_command(make_cmd(mode=7, flags=1), 4) == (int(proto.AckStatus.INVALID), proto.ACK_DETAIL_INVALID_MODE)
    # The suspension keeps holding its last accepted (default) target.
    assert sim.safety.targets.suspension_target_mm == [60.0] * 4


def test_manual_arm_drive_displacement_and_wheel_signs():
    sim = RobotSimulator("normal")
    cmd = make_cmd(mode=1, flags=1, linear=0.6, angular=0.0)
    tel = drive_for(sim, 1.5, cmd)
    assert tel.mode == 1 and sim.armed is True
    assert sim.pose[0] > 0.65 and abs(sim.pose[1]) < 1e-9 and abs(sim.pose[2]) < 1e-9
    assert all(r > 60 for r in tel.wheel_rpm)  # ~95 rpm for 0.6 m/s with r=60 mm
    assert tel.wheel_rpm[0] == tel.wheel_rpm[2] and tel.wheel_rpm[1] == tel.wheel_rpm[3]
    assert tel.yaw_rate_dps == pytest.approx(0.0)

    # Differential yaw: positive angular command turns CCW, left wheels slower/negative.
    sim2 = RobotSimulator("normal")
    tel2 = drive_for(sim2, 0.8, make_cmd(mode=1, linear=0.0, angular=1.0))
    assert tel2.mode == 1
    assert sim2.pose[2] > 0.5
    assert tel2.wheel_rpm[0] < 0 < tel2.wheel_rpm[1]
    assert tel2.wheel_rpm[0] == tel2.wheel_rpm[2] and tel2.wheel_rpm[1] == tel2.wheel_rpm[3]
    assert tel2.yaw_rate_dps == pytest.approx(math.degrees(sim2.angular_rps), rel=1e-3)
    # Switching to IDLE stops sending motion (drive decays to halt, robot reports IDLE).
    tel3 = drive_for(sim2, 0.6, proto.Command(mode_target=0, command_flags=0, suspension_target_mm=[0.0] * 4))
    assert tel3.mode == 0 and tel3.wheel_rpm == [0, 0, 0, 0]


def test_velocity_attitude_and_suspension_clamping():
    sim = RobotSimulator("normal")
    cmd = make_cmd(mode=1, linear=5.0, angular=-9.0, pitch=30.0, roll=-30.0, susp=[0.0, 10.0, 200.0, 60.0])
    ack = sim.handle_command(cmd, 1)
    assert ack == (int(proto.AckStatus.OK), 0)
    t = sim.safety.targets
    assert t.linear_mps == pytest.approx(1.5)
    assert t.angular_rps == pytest.approx(-2.0)
    assert t.pitch_target_deg == pytest.approx(15.0)
    assert t.roll_target_deg == pytest.approx(-15.0)
    assert t.suspension_target_mm == pytest.approx([20.0, 20.0, 120.0, 60.0])
    effective = sim.suspension.effective_targets(t.suspension_target_mm, t.pitch_target_deg, t.roll_target_deg)
    assert all(20.0 <= v <= 120.0 for v in effective)
    tel = drive_for(sim, 0.8, cmd, seq=1)
    assert abs(sim.speed_mps) <= 1.5 + 1e-9
    assert abs(sim.angular_rps) <= 2.0 + 1e-9
    assert all(10.0 <= h <= 130.0 for h in tel.suspension_mm)
    assert abs(tel.yaw_rate_dps) <= 200.0 + 0.2


# --------------------------------------------------------------------------- #
# Timeout / ESTOP
# --------------------------------------------------------------------------- #

def test_command_timeout_500ms_stops_and_latches_until_clear():
    sim = RobotSimulator("normal")
    ack = sim.handle_command(make_cmd(mode=1, linear=0.5), 1)
    assert ack == (int(proto.AckStatus.OK), 0)
    tel = None
    for _ in range(49):
        tel = sim.step()
    assert sim.now == pytest.approx(0.49)
    assert tel.mode == 1 and sim.armed is True and tel.fault_flags == 0
    assert sim.speed_mps > 0.4 and all(r > 0 for r in tel.wheel_rpm)
    for _ in range(2):
        tel = sim.step()  # 0.50 still tolerated, 0.51 triggers
    assert sim.now == pytest.approx(0.51)
    assert tel.mode == int(proto.Mode.IDLE) and sim.armed is False
    assert tel.wheel_rpm == [0, 0, 0, 0] and sim.speed_mps == 0.0
    assert tel.fault_flags & int(F.LINK_TIMEOUT)
    events = sim.drain_events()
    timeout_events = [e for e in events if e.code == int(proto.EventCode.LINK_TIMEOUT)]
    assert len(timeout_events) == 1
    assert timeout_events[0].level == int(proto.EventLevel.ERROR)
    assert 500 <= timeout_events[0].value <= 520
    pose_at_stop = sim.pose
    for _ in range(30):
        tel = sim.step()
    assert sim.pose == pytest.approx(pose_at_stop) and tel.wheel_rpm == [0, 0, 0, 0]
    assert sim.drain_events() == []
    # Without clear_faults the latched link-timeout bit blocks ARM.
    assert sim.handle_command(make_cmd(mode=1, linear=0.5), 2) == (int(proto.AckStatus.FAULT), int(F.LINK_TIMEOUT))
    assert sim.armed is False and sim.mode == 0
    # clear_faults + arm in one command recovers.
    clear_arm = make_cmd(mode=1, flags=int(proto.CommandFlags.ARM | proto.CommandFlags.CLEAR_FAULTS), linear=0.4)
    assert sim.handle_command(clear_arm, 3) == (int(proto.AckStatus.OK), 0)
    assert sim.armed is True and sim.mode == 1 and sim.fault_flags == 0
    for _ in range(20):
        tel = sim.step()
    assert sim.speed_mps > 0.3 and all(r > 0 for r in tel.wheel_rpm)


def test_estop_latches_stops_immediately_and_needs_explicit_clear():
    sim = RobotSimulator("normal")
    tel = drive_for(sim, 0.6, make_cmd(mode=1, linear=0.5))
    assert tel.mode == 1 and sim.speed_mps > 0.3
    # ESTOP has priority even when ARM/CLEAR_ESTOP bits are set on the same frame.
    estop_cmd = make_cmd(mode=3, flags=int(proto.CommandFlags.ARM | proto.CommandFlags.CLEAR_ESTOP), linear=0.5)
    assert sim.handle_command(estop_cmd, 50) == (int(proto.AckStatus.OK), 0)
    tel = sim.step()
    assert tel.mode == int(proto.Mode.ESTOP) and sim.estop is True and sim.armed is False
    assert tel.wheel_rpm == [0, 0, 0, 0] and sim.speed_mps == 0.0
    events = sim.drain_events()
    estop_events = [e for e in events if e.code == int(proto.EventCode.ESTOP)]
    assert len(estop_events) == 1 and estop_events[0].level == 2
    pose_frozen = sim.pose
    for _ in range(25):
        tel = sim.step()
    assert sim.pose == pytest.approx(pose_frozen) and tel.mode == 3
    # Any normal command without clear_estop is refused with ESTOP_ACTIVE.
    assert sim.handle_command(make_cmd(mode=1, linear=0.5), 51) == (int(proto.AckStatus.ESTOP_ACTIVE), 0)
    assert sim.handle_command(make_cmd(mode=0, flags=0), 52) == (int(proto.AckStatus.ESTOP_ACTIVE), 0)
    assert sim.mode == 3 and sim.estop is True
    for _ in range(10):
        tel = sim.step()
    assert tel.mode == 3 and tel.wheel_rpm == [0, 0, 0, 0] and sim.pose == pytest.approx(pose_frozen)
    # clear_estop alone leaves robot IDLE and disarmed.
    assert sim.handle_command(make_cmd(mode=0, flags=int(proto.CommandFlags.CLEAR_ESTOP)), 53) == (int(proto.AckStatus.OK), 0)
    tel = sim.step()
    assert tel.mode == 0 and sim.estop is False and sim.armed is False
    # Plain arm without clear_estop would not have worked; now it does.
    assert sim.handle_command(make_cmd(mode=1, linear=0.3), 54) == (int(proto.AckStatus.OK), 0)
    for _ in range(10):
        tel = sim.step()
    assert tel.mode == 1 and sim.speed_mps > 0.1 and all(r > 0 for r in tel.wheel_rpm)


def test_estop_scenario_injection_triggers_latch():
    sim = RobotSimulator("estop", seed=42)
    tel = drive_for(sim, 0.5, make_cmd(mode=1, linear=0.4))
    assert tel.mode == 1 and tel.fault_flags == 0
    # Continue holding ARM across the t=0.8 s injection.
    cmd = make_cmd(mode=1, linear=0.4)
    seen_estop = False
    for i in range(50):
        if i % 10 == 0:
            sim.handle_command(cmd, (10 + i) & 0xFF)
        tel = sim.step()
        if tel.mode == 3:
            seen_estop = True
            assert tel.wheel_rpm == [0, 0, 0, 0] and sim.speed_mps == 0.0
            break
    assert seen_estop and sim.estop is True
    events = sim.drain_events()
    assert any(e.code == int(proto.EventCode.ESTOP) and e.level == 2 for e in events)


# --------------------------------------------------------------------------- #
# Suspension / tilt
# --------------------------------------------------------------------------- #

def test_suspension_second_order_response_inertia_overshoot_and_settling():
    cfg = RobotConfig(susp_damping_ratio=0.7, susp_natural_freq_rad_s=12.0)
    sim = RobotSimulator("normal", config=cfg)
    cmd = make_cmd(mode=1, linear=0.0, susp=[90.0, 60.0, 60.0, 60.0])
    sim.handle_command(cmd, 1)
    tel = sim.step()
    # First 10 ms: inertia means it cannot jump to the target.
    assert 60.0 < tel.suspension_mm[0] < 61.0
    assert sim.suspension.velocities_mm_s[0] > 0.0
    max_h = tel.suspension_mm[0]
    for i in range(2, 181):
        if i % 10 == 0:
            sim.handle_command(cmd, (1 + i // 10) & 0xFF)
        tel = sim.step()
        max_h = max(max_h, tel.suspension_mm[0])
    # Under-damped second-order plant overshoots slightly then settles.
    assert max_h > 90.2, f"expected under-damped overshoot, max={max_h}"
    assert tel.suspension_mm[0] == pytest.approx(90.0, abs=0.25)
    assert abs(sim.suspension.velocities_mm_s[0]) < 1.0
    assert tel.suspension_mm[1:] == pytest.approx([60.0, 60.0, 60.0], abs=0.05)


def test_pitch_and_roll_targets_level_via_geometric_height_bias():
    sim = RobotSimulator("normal")
    cmd = make_cmd(mode=1, pitch=5.0, roll=0.0, susp=[60.0] * 4)
    tel = drive_for(sim, 1.6, cmd)
    # Effective targets: front +0.5*360*tan(5deg)=+15.75 mm, rear -15.75 mm.
    assert tel.suspension_mm == pytest.approx([75.75, 75.75, 44.25, 44.25], abs=0.35)
    assert tel.pitch_deg == pytest.approx(5.0, abs=0.12)
    assert tel.roll_deg == pytest.approx(0.0, abs=0.08)

    sim2 = RobotSimulator("normal")
    tel2 = drive_for(sim2, 1.6, make_cmd(mode=1, pitch=0.0, roll=4.0, susp=[60.0] * 4))
    # roll + = left side up: FL/RL +0.5*320*tan(4deg)=+11.19 mm
    assert tel2.suspension_mm == pytest.approx([71.19, 48.81, 71.19, 48.81], abs=0.35)
    assert tel2.roll_deg == pytest.approx(4.0, abs=0.12)
    assert tel2.pitch_deg == pytest.approx(0.0, abs=0.08)


def test_terrain_slope_adds_to_measured_tilt():
    scenario = Scenario(name="slope", terrain_pitch_deg=3.0, terrain_roll_deg=-2.0, injections=[])
    sim = RobotSimulator(scenario)
    tel = drive_for(sim, 0.6, make_cmd(mode=1, susp=[60.0] * 4))
    assert tel.pitch_deg == pytest.approx(3.0, abs=0.05)
    assert tel.roll_deg == pytest.approx(-2.0, abs=0.05)
    assert tel.fault_flags == 0  # 3 / -2 degrees is below the 8 degree warning threshold


# --------------------------------------------------------------------------- #
# Environment, alarms, fault latch
# --------------------------------------------------------------------------- #

def test_deterministic_with_seed_and_dt():
    script = [make_cmd(mode=1, linear=0.5, angular=0.2)]

    def run(sim: RobotSimulator):
        out = []
        for i in range(150):
            if i % 10 == 0:
                sim.handle_command(script[0], (i // 10) & 0xFF)
            t = sim.step()
            out.append((t.timestamp_ms, t.temperature_c, t.humidity_pct, t.gas_ppm, t.battery_mv, t.mode,
                        tuple(t.wheel_rpm), tuple(t.suspension_mm), t.pitch_deg, t.roll_deg))
        return out

    a = run(RobotSimulator("demo", seed=7))
    b = run(RobotSimulator("demo", seed=7))
    assert a == b
    noisy_scenario = Scenario(name="noisy", noise_std=0.6, injections=[])
    c = run(RobotSimulator(noisy_scenario, seed=11))
    d = run(RobotSimulator(noisy_scenario, seed=11))
    e = run(RobotSimulator(noisy_scenario, seed=12))
    assert c == d and c != e
    # Same scenario name resolves to a fresh copy each time.
    assert get_scenario("normal") is not get_scenario("normal")


def test_demo_warning_event_is_advisory_only():
    sim = RobotSimulator("demo", seed=42)
    for _ in range(450):
        tel = sim.step()
    events = sim.drain_events()
    warn = [e for e in events if e.code == int(proto.EventCode.GAS)]
    assert len(warn) == 1 and warn[0].level == int(proto.EventLevel.WARNING)
    assert tel.gas_ppm == pytest.approx(340.0, abs=1.0)
    assert tel.fault_flags == 0 and tel.mode == 0
    assert sim.env.humidity_alarm() is None


def test_overtemp_scenario_disarms_latches_blocks_arm_and_emits_events():
    sim = RobotSimulator("overtemp", seed=42)
    cmd = make_cmd(mode=1, linear=0.4)
    sim.handle_command(cmd, 1)
    saw_fault_while_armed = False
    fault_tick = None
    for tick in range(1, 241):
        if tick % 10 == 0:
            sim.handle_command(cmd, (1 + tick // 10) & 0xFF)
        tel = sim.step()
        if tel.fault_flags & int(F.OVERTEMP):
            if fault_tick is None:
                fault_tick = tick
                assert sim.armed is False and tel.mode == 0
                assert tel.wheel_rpm == [0, 0, 0, 0] and sim.speed_mps == 0.0
            if tel.mode == 0 and tick > fault_tick + 2:
                break
    assert fault_tick is not None and 100 <= fault_tick <= 160
    assert tel.temperature_c > 70.0
    assert tel.fault_flags & int(F.OVERTEMP)
    events = sim.drain_events()
    temp_events = [e for e in events if e.code == int(proto.EventCode.OVERTEMP)]
    assert [e.level for e in temp_events] == [int(proto.EventLevel.WARNING), int(proto.EventLevel.ERROR)]
    assert 6990 <= temp_events[1].value <= 7100  # value captured at the 70 C crossing (0.01 C units)
    pose_frozen = sim.pose
    for _ in range(20):
        tel = sim.step()
    assert sim.pose == pytest.approx(pose_frozen) and tel.wheel_rpm == [0, 0, 0, 0]
    # Active over-temperature blocks ARM even after clear_faults (re-latches immediately).
    clear_arm = make_cmd(mode=1, flags=int(proto.CommandFlags.ARM | proto.CommandFlags.CLEAR_FAULTS), linear=0.4)
    status, detail = sim.handle_command(clear_arm, 40)
    assert status == int(proto.AckStatus.FAULT) and detail & int(F.OVERTEMP)
    assert sim.armed is False and sim.fault_flags & int(F.OVERTEMP)
    assert sim.handle_command(make_cmd(mode=1, linear=0.4), 41)[0] == int(proto.AckStatus.FAULT)


def test_gas_scenario_warning_and_error_events():
    sim = RobotSimulator("gas", seed=42)
    tel = sim.telemetry()
    for _ in range(200):
        tel = sim.step()
    assert tel.gas_ppm > 600.0
    assert tel.fault_flags & int(F.GAS)
    assert tel.mode == 0 and sim.armed is False
    events = sim.drain_events()
    gas_events = [e for e in events if e.code == int(proto.EventCode.GAS)]
    assert [e.level for e in gas_events] == [int(proto.EventLevel.WARNING), int(proto.EventLevel.ERROR)]
    assert 6000 <= gas_events[1].value <= 6120  # value captured at the 600 ppm crossing (0.1 ppm units)
    assert sim.handle_command(make_cmd(mode=1, linear=0.2), 1)[0] == int(proto.AckStatus.FAULT)


def test_tilt_scenario_error_and_warning_only_scenario():
    sim = RobotSimulator("tilt", seed=42)
    tel = sim.telemetry()
    for _ in range(130):
        tel = sim.step()
    assert tel.pitch_deg > 12.0
    assert tel.fault_flags & int(F.TILT)
    events = sim.drain_events()
    tilt_err = [e for e in events if e.code == int(proto.EventCode.TILT) and e.level == 2]
    assert len(tilt_err) == 1 and 1590 <= tilt_err[0].value <= 1620
    assert tel.mode == 0

    # A smaller slope only raises a warning event and never latches a fault.
    warn_scenario = Scenario(name="tilt_warn", terrain_pitch_deg=9.0, injections=[])
    sim2 = RobotSimulator(warn_scenario)
    for _ in range(60):
        tel2 = sim2.step()
    events2 = sim2.drain_events()
    assert [e.level for e in events2 if e.code == int(proto.EventCode.TILT)] == [int(proto.EventLevel.WARNING)]
    assert tel2.fault_flags == 0 and sim2.armed is False
    assert sim2.handle_command(make_cmd(mode=1), 1)[0] == int(proto.AckStatus.OK)


def test_battery_low_scenario_events_and_arm_block_without_fault_bit():
    sim = RobotSimulator("battery_low", seed=42)
    tel = sim.telemetry()
    for _ in range(260):
        tel = sim.step()
    assert tel.battery_mv <= DEFAULT_THRESHOLDS.battery_error_mv
    assert tel.battery_mv == pytest.approx(10200, abs=60)
    events = sim.drain_events()
    batt_events = [e for e in events if e.code == int(proto.EventCode.BATTERY_LOW)]
    assert [e.level for e in batt_events] == [int(proto.EventLevel.WARNING), int(proto.EventLevel.ERROR)]
    assert 10470 <= batt_events[1].value <= 10500  # value captured at the 10.5 V crossing
    # There is no battery fault bit: the event/ARM blocker is the only latch-free signal.
    assert tel.fault_flags == 0 and tel.mode == 0
    assert sim.handle_command(make_cmd(mode=1, linear=0.3), 1) == (int(proto.AckStatus.FAULT), 0)
    clear_arm = make_cmd(mode=1, flags=int(proto.CommandFlags.ARM | proto.CommandFlags.CLEAR_FAULTS), linear=0.3)
    assert sim.handle_command(clear_arm, 2)[0] == int(proto.AckStatus.FAULT)
    assert sim.armed is False


def test_humidity_scenario_host_advisory_only():
    sim = RobotSimulator("humidity", seed=42)
    tel = sim.telemetry()
    for _ in range(320):
        tel = sim.step()
    assert tel.humidity_pct >= 91.5
    assert sim.env.humidity_alarm() == "warning"
    assert sim.env.humidity_alarm(tel) == "warning"
    events = sim.drain_events()
    assert events == []  # protocol defines no humidity event code or fault bit
    assert tel.fault_flags == 0
    th = AlarmThresholds(humidity_warning_pct=80.0, humidity_error_pct=90.0)
    assert sim.env.humidity_alarm(tel, th) == "error"
    assert sim.handle_command(make_cmd(mode=1), 1)[0] == int(proto.AckStatus.OK)


def test_motor_overcurrent_injection_event_disarm_and_recovery():
    sim = RobotSimulator("motor_overcurrent", seed=42)
    cmd = make_cmd(mode=1, linear=0.4)
    sim.handle_command(cmd, 1)
    for tick in range(1, 100):
        if tick % 10 == 0:
            sim.handle_command(cmd, (1 + tick // 10) & 0xFF)
        tel = sim.step()
    assert tel.fault_flags & int(F.MOTOR_OVERCURRENT)
    assert sim.armed is False and tel.mode == 0
    assert sim.speed_mps == 0.0 and tel.wheel_rpm == [0, 0, 0, 0]
    events = sim.drain_events()
    oc = [e for e in events if e.code == int(proto.EventCode.MOTOR_OVERCURRENT)]
    assert len(oc) == 1 and oc[0].level == 2 and oc[0].value == 8500
    # Still latched: ARM alone is rejected.
    assert sim.handle_command(cmd, 30)[0] == int(proto.AckStatus.FAULT)
    # clear_faults + ARM recovers (one-shot injection is not physically persistent).
    clear_arm = make_cmd(mode=1, flags=int(proto.CommandFlags.ARM | proto.CommandFlags.CLEAR_FAULTS), linear=0.4)
    status, detail = sim.handle_command(clear_arm, 31)
    assert (status, detail) == (int(proto.AckStatus.OK), 0)
    for _ in range(20):
        tel = sim.step()
    assert tel.mode == 1 and sim.speed_mps > 0.2 and all(r > 0 for r in tel.wheel_rpm)


def test_suspension_fault_latches_without_event_and_blocks_arm():
    sim = RobotSimulator("suspension_fault", seed=42)
    for _ in range(120):
        tel = sim.step()
    assert tel.fault_flags == int(F.SUSPENSION)
    assert sim.drain_events() == []
    status, detail = sim.handle_command(make_cmd(mode=1), 1)
    assert status == int(proto.AckStatus.FAULT) and detail == int(F.SUSPENSION)
    clear_arm = make_cmd(mode=1, flags=int(proto.CommandFlags.ARM | proto.CommandFlags.CLEAR_FAULTS))
    assert sim.handle_command(clear_arm, 2) == (int(proto.AckStatus.OK), 0)


def test_pose_stays_inside_virtual_arena_bounds():
    sim = RobotSimulator("normal")
    tel = drive_for(sim, 8.0, make_cmd(mode=1, linear=1.5), seq=1)
    assert sim.pose[0] == pytest.approx(6.0)
    assert sim.pose[1] == pytest.approx(0.0, abs=1e-9)
    assert tel.mode == 1


def test_hello_and_heartbeat_payloads():
    sim = RobotSimulator("normal")
    sim.advance(1.25)
    hello = sim.hello()
    assert hello.protocol_version == 1 and hello.robot_class == 1
    assert (hello.fw_major, hello.fw_minor, hello.fw_patch) == (0, 3, 0)
    assert hello.capabilities == 0x1F and hello.max_payload == 128
    hb = sim.heartbeat()
    assert hb.uptime_ms == 1250
    assert proto.decode_payload(int(proto.MsgType.HELLO), hello.encode_payload()) == hello
    assert proto.decode_payload(int(proto.MsgType.HEARTBEAT), hb.encode_payload()) == hb
    tel = sim.telemetry()
    assert proto.decode_payload(int(proto.MsgType.TELEMETRY), tel.encode_payload()) == tel
