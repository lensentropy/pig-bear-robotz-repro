# -*- coding: utf-8 -*-
"""electrical/sizing.py 的数值与边界测试。"""
import copy
import csv
import importlib.util
import json
import math
import shutil
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("pig_sizing", ROOT / "electrical" / "sizing.py")
sizing = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sizing)


@pytest.fixture
def base():
    return sizing.load_assumptions(ROOT / "electrical" / "assumptions.json")


@pytest.fixture
def workdir():
    path = ROOT / "tests" / ("_tmp_sizing_" + uuid.uuid4().hex[:12])
    path.mkdir(parents=False, exist_ok=False)
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


def mutate(base, path, value):
    data = copy.deepcopy(base)
    node = data
    keys = path.split(".")
    for key in keys[:-1]:
        node = node[int(key)] if isinstance(node, list) else node[key]
    last = keys[-1]
    if isinstance(node, list):
        node[int(last)] = value
    else:
        node[last] = value
    return data


def checks_by_item(res, text, status=None):
    return [c for c in res["checks"]
            if text in c["item"] and (status is None or c["status"] == status)]


def test_given_constraints_and_input_contract(base):
    v, r = base["vehicle"], base["requirements"]
    assert v["mass_kg"] == pytest.approx(18.0)
    assert v["wheel_radius_m"] == pytest.approx(0.060)
    assert v["wheelbase_m"] == pytest.approx(0.360)
    assert v["track_m"] == pytest.approx(0.320)
    assert v["cg_height_m"] == pytest.approx(0.220)
    assert v["cg_longitudinal_fraction"] == 0.5
    assert v["cg_lateral_fraction"] == 0.5
    assert v["driven_wheels"] == 4 and v["cylinders"] == 4
    assert base["motor"]["count"] == 4 and base["actuator"]["count"] == 4
    assert r["stroke_min_mm"] == 20.0 and r["stroke_max_mm"] == 120.0
    assert r["slope_deg"] == 15.0
    assert r["bus_nominal_v"] == 12.0
    assert r["bus_low_voltage_limit_v"] == 10.5
    assert base["environment"] == {
        "facility": "non_explosive_lab", "explosion_proof": False
    }
    assert v["gravity_m_s2"] == pytest.approx(9.80665)
    assert v["friction_coeff"] == pytest.approx(0.60)
    assert r["accel_up_slope_m_s2"] == pytest.approx(0.5)
    assert r["actuator_move_time_s"] == pytest.approx(2.0)
    assert base["safety_factors"] == {"wheel_torque_margin": 1.5, "actuator_force_margin": 1.5}
    assert base["motor"]["torque_constant_nm_per_a"] == pytest.approx(0.15)
    assert base["battery"]["capacity_ah"] == pytest.approx(5.0)
    assert base["battery"]["max_depth_of_discharge"] == pytest.approx(0.80)
    assert base["battery"]["continuous_discharge_a"] == pytest.approx(30.0)
    assert base["battery"]["peak_discharge_a"] == pytest.approx(60.0)
    assert len(base["power_5v"]["channels"]) == 2
    for ch in base["power_5v"]["channels"]:
        assert ch["allowed_load_class"] == "low_voltage"
        assert all(load["class"] == "low_voltage" for load in ch["loads"])
    assert set(base["wiring"]["branches"]) == {"main", "traction", "actuator", "logic_main", "logic_5v"}
    assert sizing.validate_assumptions(base) is True


def test_baseline_dynamics_torque_adhesion_and_tipover(base):
    res = sizing.compute(base)
    m, g, r = base["vehicle"]["mass_kg"], base["vehicle"]["gravity_m_s2"], base["vehicle"]["wheel_radius_m"]
    L, T, h = base["vehicle"]["wheelbase_m"], base["vehicle"]["track_m"], base["vehicle"]["cg_height_m"]
    mu, crr = base["vehicle"]["friction_coeff"], base["vehicle"]["rolling_resistance_coeff"]
    th = math.radians(base["requirements"]["slope_deg"])
    force = m * g * (math.sin(th) + crr * math.cos(th)) + m * base["requirements"]["accel_up_slope_m_s2"]
    torque_req = force * r / 4.0

    wt = res["wheel_torque"]
    assert wt["governing_scenario"] == "15°坡道起步"
    assert wt["required_per_wheel_nm"] == pytest.approx(torque_req, rel=1e-12)
    assert wt["design_per_wheel_nm"] == pytest.approx(torque_req * 1.5, rel=1e-12)
    assert wt["max_wheel_speed_rad_s"] == pytest.approx(base["requirements"]["max_speed_m_s"] / r)
    assert res["scenarios"][0]["total_n"] == pytest.approx(force, rel=1e-12)

    adh = res["adhesion"]
    assert adh["max_grade_deg"] == pytest.approx(math.degrees(math.atan(mu - crr)))
    assert adh["max_flat_accel_traction_m_s2"] == pytest.approx((mu - crr) * g)
    assert adh["total_adhesion_on_grade_n"] == pytest.approx(mu * m * g * math.cos(th))
    # The front axle unloads on an uphill start; equal-torque 4WD is limited by that axle.
    front_axle = 0.5 * m * g * math.cos(th) - m * (g * math.sin(th) + base["requirements"]["accel_up_slope_m_s2"]) * h / L
    front_wheel_torque_limit = mu * (front_axle / 2.0) * r
    assert adh["governing_front_axle_n"] == pytest.approx(front_axle)
    assert adh["governing_wheel_adhesion_torque_nm"] == pytest.approx(front_wheel_torque_limit)
    assert torque_req <= front_wheel_torque_limit  # required operation passes, margin warning is reported
    assert wt["design_per_wheel_nm"] > front_wheel_torque_limit
    assert any("前轴单轮附着" in w for w in res["warnings"])

    tip = res["tipover"]
    assert tip["static_side_rollover_factor_ssf"] == pytest.approx(T / (2 * h))
    assert tip["lateral_tip_angle_deg"] == pytest.approx(math.degrees(math.atan(T / (2 * h))))
    assert tip["longitudinal_tip_angle_deg"] == pytest.approx(math.degrees(math.atan(L / (2 * h))))
    assert tip["min_tip_angle_deg"] == pytest.approx(min(math.degrees(math.atan(T / (2 * h))),
                                                         math.degrees(math.atan(L / (2 * h)))))
    assert tip["lateral_accel_tip_flat_m_s2"] == pytest.approx(g * T / (2 * h))
    assert tip["longitudinal_accel_tip_on_slope_m_s2"] == pytest.approx(
        g * (L / (2 * h) * math.cos(th) - math.sin(th)))
    assert tip["cg_longitudinal_projection_margin_m"] == pytest.approx(L / 2 - h * math.tan(th))
    assert res["summary"]["all_checks_passed"] is True
    assert res["summary"]["checks_failed"] == 0
    assert res["summary"]["warnings_count"] >= 2
    assert all(w for w in res["warnings"])


def test_adhesion_tipover_and_slope_boundaries(base):
    res15 = sizing.compute(base)
    zero = sizing.compute(mutate(base, "requirements.slope_deg", 0.0))
    zero_force = zero["scenarios"][0]["total_n"]
    slope_force = res15["scenarios"][0]["total_n"]
    # Requirement slope changes only the slope component in the start scenario.
    assert res15["wheel_torque"]["required_per_wheel_nm"] > zero["wheel_torque"]["required_per_wheel_nm"]
    assert zero_force == pytest.approx(base["vehicle"]["rolling_resistance_coeff"] * base["vehicle"]["mass_kg"]
                                       * base["vehicle"]["gravity_m_s2"] + base["vehicle"]["mass_kg"]
                                       * base["requirements"]["accel_up_slope_m_s2"])
    # 15 deg adds grade force but slightly reduces rolling force and has no drag at zero speed.
    mg = base["vehicle"]["mass_kg"] * base["vehicle"]["gravity_m_s2"]
    crr = base["vehicle"]["rolling_resistance_coeff"]
    assert slope_force - zero_force == pytest.approx(
        mg * (math.sin(math.radians(15.0)) - crr * (1.0 - math.cos(math.radians(15.0)))))

    # 35 deg: below the 36.03 deg tip angle but above the 29.68 deg adhesion gradeability.
    steep = sizing.compute(mutate(base, "requirements.slope_deg", 35.0))
    assert checks_by_item(steep, "需求坡度 < 最小静态倾覆角", "PASS")
    assert checks_by_item(steep, "需求坡度 ≤ 四驱最大附着爬坡度", "FAIL")
    assert checks_by_item(steep, "控制场景单轮需求扭矩", "FAIL")
    assert steep["summary"]["all_checks_passed"] is False

    # Exact lateral tip angle is not accepted (strict inequality).
    exact_tip = res15["tipover"]["lateral_tip_angle_deg"]
    at_tip = sizing.compute(mutate(base, "requirements.slope_deg", exact_tip))
    assert checks_by_item(at_tip, "需求坡度 < 最小静态倾覆角", "FAIL")
    assert checks_by_item(at_tip, "需求坡度 < 最小静态倾覆角")[0]["note"]

    # 40 deg exceeds both tip angles and yields negative front axle load.
    over = sizing.compute(mutate(base, "requirements.slope_deg", 40.0))
    assert checks_by_item(over, "需求坡度 < 最小静态倾覆角", "FAIL")
    assert checks_by_item(over, "选型工况最小轴法向载荷 ≥ 0", "FAIL")

    # Uphill acceleration beyond the on-slope tip threshold fails the tip check.
    tip_acc = res15["tipover"]["longitudinal_accel_tip_on_slope_m_s2"]
    over_acc = sizing.compute(mutate(base, "requirements.accel_up_slope_m_s2", tip_acc + 0.1))
    assert checks_by_item(over_acc, "坡道设计纵向加速度 < 坡道纵向倾覆阈值", "FAIL")

    # Lower friction: 15 deg still below gradeability 25.17 deg, but required torque slips.
    low_mu = sizing.compute(mutate(base, "vehicle.friction_coeff", 0.50))
    assert low_mu["adhesion"]["max_grade_deg"] == pytest.approx(math.degrees(math.atan(0.50 - 0.03)))
    assert checks_by_item(low_mu, "控制场景单轮需求扭矩", "FAIL")
    assert checks_by_item(low_mu, "平路设计加速度", "PASS")
    high_acc = sizing.compute(mutate(base, "requirements.accel_flat_m_s2", 5.6))
    assert checks_by_item(high_acc, "平路设计加速度 ≤ 附着极限加速度", "FAIL")


def test_actuator_loads_stroke_speed_and_candidate_limits(base):
    res = sizing.compute(base)
    act = res["actuator"]
    v, req, sf = base["vehicle"], base["requirements"], base["safety_factors"]
    th = math.radians(req["slope_deg"])
    normal = v["mass_kg"] * v["gravity_m_s2"] * math.cos(th)
    shift = v["mass_kg"] * (v["gravity_m_s2"] * math.sin(th) + req["accel_up_slope_m_s2"]) * v["cg_height_m"] / v["wheelbase_m"]
    front, rear = normal / 2 - shift, normal / 2 + shift
    lat = v["mass_kg"] * req["design_lateral_accel_m_s2"] * v["cg_height_m"] / (4 * v["track_m"])
    worst = max(front / 2 + lat, rear / 2 + lat)
    force_req = worst / base["actuator"]["linkage_efficiency"]
    assert act["sizing_front_axle_n"] == pytest.approx(front)
    assert act["sizing_rear_axle_n"] == pytest.approx(rear)
    assert act["worst_corner_load_n"] == pytest.approx(worst)
    assert act["required_force_per_actuator_n"] == pytest.approx(force_req)
    assert act["design_force_per_actuator_n"] == pytest.approx(force_req * sf["actuator_force_margin"])
    assert act["usable_stroke_m"] == pytest.approx((req["stroke_max_mm"] - req["stroke_min_mm"]) / 1000)
    assert act["design_speed_m_s"] == pytest.approx(act["usable_stroke_m"] / req["actuator_move_time_s"])
    assert act["mech_power_per_actuator_w"] == pytest.approx(act["design_force_per_actuator_n"] * act["design_speed_m_s"])
    assert act["bus_power_total_w"] == pytest.approx(
        4 * act["mech_power_per_actuator_w"] / base["actuator"]["motor_driver_efficiency"])
    assert res["summary"]["all_checks_passed"] is True

    # Motion ratio 2 doubles actuator force and power.
    mr2 = sizing.compute(mutate(base, "actuator.motion_ratio_wheel_per_actuator", 2.0))
    assert mr2["actuator"]["required_force_per_actuator_n"] == pytest.approx(2 * force_req)
    assert mr2["actuator"]["bus_power_total_w"] == pytest.approx(2 * act["bus_power_total_w"])

    weak = sizing.compute(mutate(base, "actuator.candidate_rated_force_n", 100.0))
    assert checks_by_item(weak, "执行器设计推力 ≤ 候选额定推力", "FAIL")
    slow = sizing.compute(mutate(base, "actuator.candidate_rated_speed_m_s", 0.04))
    assert checks_by_item(slow, "执行器设计速度 ≤ 候选额定速度", "FAIL")

    # Stroke lower/upper boundaries: equal bounds invalid; smaller usable stroke lowers speed/energy.
    with pytest.raises(ValueError):
        sizing.compute(mutate(base, "requirements.stroke_max_mm", 20.0))
    with pytest.raises(ValueError):
        sizing.compute(mutate(base, "requirements.stroke_min_mm", -1.0))
    with pytest.raises(ValueError):
        sizing.compute(mutate(base, "requirements.actuator_move_time_s", 0.0))
    short = sizing.compute(mutate(base, "requirements.stroke_max_mm", 70.0))
    assert short["actuator"]["usable_stroke_m"] == pytest.approx(0.050)
    assert short["actuator"]["design_speed_m_s"] == pytest.approx(0.025)
    assert short["energy"]["actuator_energy_wh"] < res["energy"]["actuator_energy_wh"]
    assert short["summary"]["all_checks_passed"] is True


def test_5v_dual_channels_are_low_voltage_only_and_limited(base):
    res = sizing.compute(base)
    p5 = res["power_5v"]
    assert len(p5["channels"]) == 2 and p5["only_low_voltage"] is True
    total = sum(l["current_a"] for ch in p5["channels"] for l in ch["loads"])
    assert p5["total_5v_current_a"] == pytest.approx(total)
    assert p5["total_5v_dc_power_w"] == pytest.approx(5.0 * total)
    assert p5["input_power_w"] == pytest.approx(5.0 * total / base["power_5v"]["converter_efficiency"])
    assert all(l["class"] == "low_voltage" for ch in p5["channels"] for l in ch["loads"])
    assert checks_by_item(res, "5V_A 电流 ≤ 单路限值", "PASS")
    assert checks_by_item(res, "5V_B 电流 ≤ 单路限值", "PASS")
    assert checks_by_item(res, "双路总电流 ≤ 5V转换器共享限值", "PASS")

    # Traction/actuator/high-power loads must never be attached to the 5 V rails.
    for bad_class in ("traction", "actuator", "motor", "high_power", "logic"):
        bad = mutate(base, "power_5v.channels.0.loads.0.class", bad_class)
        with pytest.raises(ValueError):
            sizing.compute(bad)
    with pytest.raises(ValueError):
        sizing.compute(mutate(base, "power_5v.channels.0.allowed_load_class", "actuator"))
    with pytest.raises(ValueError):
        sizing.compute(mutate(base, "power_5v.channels", base["power_5v"]["channels"][:1]))
    with pytest.raises(ValueError):
        sizing.compute(mutate(base, "power_5v.channels", base["power_5v"]["channels"] + [copy.deepcopy(base["power_5v"]["channels"][0])]))

    # Per-channel overload: A=1.7 A, B=0.55 A, total=2.25 A -> channel A and shared limit fail.
    overload = mutate(base, "power_5v.channels.0.loads", [
        {"name": "主控与通信", "current_a": 1.45, "class": "low_voltage"},
        {"name": "状态显示", "current_a": 0.25, "class": "low_voltage"},
    ])
    res_over = sizing.compute(overload)
    assert checks_by_item(res_over, "5V_A 电流 ≤ 单路限值", "FAIL")
    assert checks_by_item(res_over, "5V_B 电流 ≤ 单路限值", "PASS")
    assert checks_by_item(res_over, "双路总电流 ≤ 5V转换器共享限值", "FAIL")

    # Shared limit only: A=1.0 A, B=1.0 A (each <=1.5, total 2.0 >1.8).
    shared = mutate(base, "power_5v.channels.0.loads", [{"name": "A", "current_a": 1.0, "class": "low_voltage"}])
    shared = mutate(shared, "power_5v.channels.1.loads", [{"name": "B", "current_a": 1.0, "class": "low_voltage"}])
    res_shared = sizing.compute(shared)
    assert checks_by_item(res_shared, "5V_A 电流 ≤ 单路限值", "PASS")
    assert checks_by_item(res_shared, "双路总电流 ≤ 5V转换器共享限值", "FAIL")
    # Main traction/actuator branches remain separate from the 5 V budget.
    assert set(res["branch_powers_w"]) == {"traction", "actuator", "logic_main", "logic_5v"}
    assert res["branch_powers_w"]["logic_5v"] == pytest.approx(p5["input_power_w"])
    assert res["branch_powers_w"]["traction"] > res["branch_powers_w"]["logic_5v"]


def test_low_voltage_limit_line_drop_and_power_flow(base):
    res = sizing.compute(base)
    nom, low = res["operating_points"]["nominal"], res["operating_points"]["low_voltage"]
    assert low["battery_current_a"] > nom["battery_current_a"]
    assert low["bus_voltage_v"] < nom["bus_voltage_v"]
    assert low["main_drop_v"] == pytest.approx(low["source_voltage_v"] - low["bus_voltage_v"])
    for key in ("traction", "actuator", "logic_main", "logic_5v"):
        assert low["branches"][key]["current_a"] > nom["branches"][key]["current_a"]
        assert low["branches"][key]["drop_v"] > nom["branches"][key]["drop_v"]
        assert low["branches"][key]["load_voltage_v"] < nom["branches"][key]["load_voltage_v"]
        b = low["branches"][key]
        assert b["drop_v"] == pytest.approx(b["upstream_voltage_v"] - b["load_voltage_v"])
        assert b["current_a"] == pytest.approx(b["power_w"] / b["load_voltage_v"])
        br = base["wiring"]["branches"][key]
        r_expected = (base["wiring"]["copper_resistivity_ohm_mm2_per_m"] * 2 * br["cable_length_m"]
                      / br["cross_section_mm2"])
        assert res["branch_resistances_ohm"][key] == pytest.approx(r_expected)
    # Energy balance at the source: load powers + all wire I^2R losses.
    assert low["battery_power_w"] == pytest.approx(sum(res["branch_powers_w"].values()) + low["total_wire_loss_w"])
    assert low["battery_power_w"] == pytest.approx(low["source_voltage_v"] * low["battery_current_a"])
    assert res["summary"]["all_checks_passed"] is True
    assert checks_by_item(res, "主驱工作点所需母线电压", "PASS")
    assert res["peak"]["motor_required_bus_voltage_v"] < low["branches"]["traction"]["load_voltage_v"]

    # Closed-form constant-power branch: V = (Vs + sqrt(Vs^2 - 4PR)) / 2.
    p, vs, r = 100.0, 12.0, 0.05
    v_expected = (vs + math.sqrt(vs * vs - 4 * p * r)) / 2
    v_load, current, drop = sizing.solve_branch(p, vs, r)
    assert v_load == pytest.approx(v_expected)
    assert current == pytest.approx(p / v_expected)
    assert drop == pytest.approx(vs - v_expected)
    assert sizing.solve_branch(p, vs, 0.0)[0] == pytest.approx(vs)
    assert sizing.solve_branch(0.0, vs, 1.0) == (vs, 0.0, 0.0)
    v_more, _, drop_more = sizing.solve_branch(p, vs, 2 * r)
    assert v_more < v_load and drop_more > drop
    with pytest.raises(ValueError):
        sizing.solve_branch(1000.0, 12.0, 1.0)  # P*R > Vs^2/4 -> voltage collapse

    # Larger conductor reduces drop; too small conductor causes voltage collapse.
    fat = sizing.compute(mutate(base, "wiring.branches.traction.cross_section_mm2", 5.0))
    assert fat["operating_points"]["low_voltage"]["branches"]["traction"]["drop_v"] < \
        low["branches"]["traction"]["drop_v"]
    with pytest.raises(ValueError):
        sizing.compute(mutate(base, "wiring.branches.traction.cross_section_mm2", 0.0001))

    # Lower bus limit: traction load voltage must still be >= 9.0 V.
    low9 = mutate(base, "requirements.bus_low_voltage_limit_v", 9.0)
    low9 = mutate(low9, "battery.low_voltage_cutoff_v", 9.0)
    res_low9 = sizing.compute(low9)
    assert checks_by_item(res_low9, "主驱支路负载端电压 ≥ 最低需求", "FAIL")
    assert checks_by_item(res_low9, "P2 双路电源板输入支路负载端电压 ≥ 最低需求", "PASS")
    assert checks_by_item(res_low9, "电池低压截止值 < 标称母线电压", "PASS")

    # Battery peak capability boundary.
    weak_bat = mutate(base, "battery.peak_discharge_a", 20.0)
    weak_bat = mutate(weak_bat, "battery.continuous_discharge_a", 10.0)
    res_bat = sizing.compute(weak_bat)
    assert checks_by_item(res_bat, "峰值并发电池电流 ≤ 峰值放电能力", "FAIL")
    assert any("超过连续放电" in w for w in res_bat["warnings"])


def test_energy_budget_no_regen_and_battery_capacity_boundary(base):
    res = sizing.compute(base)
    en = res["energy"]
    assert en["total_energy_wh"] == pytest.approx(en["drive_energy_wh"] + en["actuator_energy_wh"] + en["logic_energy_wh"])
    assert en["total_energy_wh"] == pytest.approx(sum(s["total_energy_wh"] for s in en["segments"]))
    assert len(en["segments"]) == len(base["mission"]["segments"])
    assert en["required_with_margin_wh"] == pytest.approx(en["total_energy_wh"] * (1 + base["battery"]["energy_margin_fraction"]))
    assert en["required_capacity_ah"] == pytest.approx(
        en["required_with_margin_wh"] / (base["battery"]["nominal_voltage_v"] * base["battery"]["max_depth_of_discharge"]))
    assert en["battery_usable_energy_wh"] == pytest.approx(
        base["battery"]["capacity_ah"] * base["battery"]["nominal_voltage_v"] * base["battery"]["max_depth_of_discharge"])
    assert en["capacity_utilization"] == pytest.approx(en["required_capacity_ah"] / base["battery"]["capacity_ah"])
    assert checks_by_item(res, "含裕度需求容量 ≤ 电池标称容量", "PASS")

    # Segment with 8 full one-way strokes uses design force and motor/driver efficiency.
    seg = next(s for s in en["segments"] if s["actuator_strokes"] == 8.0)
    act = res["actuator"]
    expected_act = 8.0 * act["design_force_per_actuator_n"] * act["usable_stroke_m"] / \
        base["actuator"]["motor_driver_efficiency"] / 3600.0
    assert seg["actuator_energy_wh"] == pytest.approx(expected_act)
    assert seg["drive_power_w"] == 0.0  # speed is zero

    # Holding on a slope, stationary: positive force but no motor energy (mechanical brake holds).
    hold = {
        "name": "坡道静止保持", "duration_s": 10.0, "speed_m_s": 0.0,
        "slope_deg": 15.0, "accel_m_s2": 0.0, "actuator_strokes": 0.0,
    }
    hold_data = mutate(base, "mission.segments", [hold])
    res_hold = sizing.compute(hold_data)
    hs = res_hold["energy"]["segments"][0]
    assert hs["total_force_n"] > 0
    assert hs["drive_power_w"] == 0.0 and hs["drive_energy_wh"] == 0.0
    assert hs["total_energy_wh"] == pytest.approx(res["peak"]["logic_bus_power_w"] * 10.0 / 3600.0)

    # Downhill with positive speed: negative traction force is clamped, no regeneration.
    downhill = {
        "name": "下坡", "duration_s": 20.0, "speed_m_s": 1.0,
        "slope_deg": -20.0, "accel_m_s2": 0.0, "actuator_strokes": 0.0,
    }
    res_down = sizing.compute(mutate(base, "mission.segments", [downhill]))
    ds = res_down["energy"]["segments"][0]
    assert ds["total_force_n"] < 0
    assert ds["drive_power_w"] == 0.0 and ds["drive_energy_wh"] == 0.0

    # Capacity boundary: 0.01 Ah is far below the mission requirement.
    small = sizing.compute(mutate(base, "battery.capacity_ah", 0.01))
    assert checks_by_item(small, "含裕度需求容量 ≤ 电池标称容量", "FAIL")
    assert small["energy"]["total_energy_wh"] == pytest.approx(en["total_energy_wh"])
    assert checks_by_item(small, "峰值并发电池电流 ≤ 峰值放电能力", "PASS")


@pytest.mark.parametrize("path,value", [
    ("vehicle.mass_kg", 0.0),
    ("vehicle.mass_kg", True),
    ("vehicle.wheel_radius_m", -0.06),
    ("vehicle.cg_longitudinal_fraction", 0.4),
    ("vehicle.driven_wheels", 2),
    ("vehicle.cylinders", 3),
    ("vehicle.friction_coeff", 0.0),
    ("environment.explosion_proof", True),
    ("environment.facility", "explosive_zone"),
    ("requirements.slope_deg", -1.0),
    ("requirements.slope_deg", 90.0),
    ("requirements.max_speed_m_s", 0.0),
    ("requirements.stroke_min_mm", 120.0),
    ("requirements.stroke_max_mm", 10.0),
    ("requirements.bus_low_voltage_limit_v", 13.0),
    ("safety_factors.wheel_torque_margin", 0.9),
    ("motor.count", 2),
    ("motor.driver_efficiency", 1.1),
    ("actuator.count", 2),
    ("actuator.holding_uses_brake", False),
    ("actuator.installation_angle_deg", 90.0),
    ("power_5v.converter_efficiency", 0.0),
    ("battery.nominal_voltage_v", 11.1),
    ("battery.low_voltage_cutoff_v", 10.0),
    ("battery.max_depth_of_discharge", 1.1),
    ("battery.continuous_discharge_a", 70.0),
    ("wiring.branches.main.cross_section_mm2", 0.0),
    ("wiring.branches.traction.fuse_a", 0.0),
    ("mission.segments", []),
    ("mission.segments.0.duration_s", 0.0),
    ("mission.segments.0.actuator_strokes", -1.0),
])
def test_validation_rejects_invalid_inputs(base, path, value):
    with pytest.raises(ValueError):
        sizing.compute(mutate(base, path, value))


def test_validation_missing_and_nonfinite_fields(base):
    no_mass = copy.deepcopy(base)
    del no_mass["vehicle"]["mass_kg"]
    with pytest.raises(ValueError):
        sizing.compute(no_mass)
    with pytest.raises(ValueError):
        sizing.compute([])
    with pytest.raises(ValueError):
        sizing.compute(mutate(base, "vehicle.mass_kg", float("nan")))
    with pytest.raises(ValueError):
        sizing.compute(mutate(base, "mission.segments.0.accel_m_s2", float("inf")))
    with pytest.raises(ValueError):
        sizing.compute(mutate(base, "power_5v.channels.0.loads", []))
    with pytest.raises(ValueError):
        sizing.compute(mutate(base, "power_5v.channels.0.loads.0.current_a", -0.1))


def test_outputs_csv_json_reproducible(base, workdir):
    res1 = sizing.write_outputs(base, workdir / "run1")
    res2 = sizing.compute(base)
    assert json.dumps(res1, sort_keys=True, ensure_ascii=False) == json.dumps(res2, sort_keys=True, ensure_ascii=False)
    out = workdir / "run1"
    for name in ("results.csv", "results.json"):
        assert (out / name).is_file() and (out / name).stat().st_size > 0
    assert not list(out.glob("*README*")) and not list(out.glob("*readme*"))

    raw_csv = (out / "results.csv").read_bytes()
    assert raw_csv.startswith(b"\xef\xbb\xbf")  # utf-8-sig for spreadsheet use
    with (out / "results.csv").open("r", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert rows and set(rows[0]) == {"category", "item", "value", "unit", "limit", "status", "note"}
    assert {r["status"] for r in rows} <= {"INFO", "PASS", "FAIL"}
    check_rows = [r for r in rows if r["category"].startswith("检查/")]
    assert len(check_rows) == len(res1["checks"]) == res1["summary"]["checks_total"]
    assert len(check_rows) == res1["summary"]["checks_passed"] + res1["summary"]["checks_failed"]
    assert all(r["status"] == "PASS" for r in check_rows)
    assert not [r for r in rows if r["status"] == "FAIL"]
    for r in rows:
        if r["value"] != "":
            float(r["value"])
        if r["limit"] != "":
            float(r["limit"])
    joined = " ".join(f"{r['category']} {r['item']}" for r in rows)
    for keyword in ("轮扭矩", "附着", "倾覆", "执行器", "5V电源", "峰值并发", "线压降", "低电压", "能量", "电池", "检查/"):
        assert keyword in joined

    saved = json.loads((out / "results.json").read_text(encoding="utf-8"))
    assert saved["assumptions"] == base
    assert saved["results"]["summary"]["all_checks_passed"] is True
    assert saved["results"]["inputs"]["mass_kg"] == 18.0
    assert saved["results"]["power_5v"]["only_low_voltage"] is True
    assert saved["results"]["warnings"]

    saved_res = saved["results"]
    assert saved_res["wheel_torque"]["design_per_wheel_nm"] == pytest.approx(
        saved_res["wheel_torque"]["required_per_wheel_nm"] * base["safety_factors"]["wheel_torque_margin"])
    assert saved_res["power_5v"]["total_5v_current_a"] == pytest.approx(0.80)
    assert saved_res["power_5v"]["input_power_w"] == pytest.approx(
        5.0 * 0.80 / base["power_5v"]["converter_efficiency"])
    assert saved_res["peak"]["total_bus_power_w"] == pytest.approx(sum(saved_res["branch_powers_w"].values()))
    assert saved_res["actuator"]["design_force_per_actuator_n"] == pytest.approx(
        saved_res["actuator"]["required_force_per_actuator_n"] * base["safety_factors"]["actuator_force_margin"])
    by_item = {(r["category"], r["item"]): r for r in rows}
    torque_row = by_item[("轮扭矩", "单轮设计扭矩（含裕度）")]
    assert float(torque_row["value"]) == pytest.approx(saved_res["wheel_torque"]["design_per_wheel_nm"], abs=1e-6)
    assert float(torque_row["limit"]) == pytest.approx(
        saved_res["wheel_torque"]["candidate_rated_torque_nm"], abs=1e-6)

    # Both output runs are byte-identical, and re-running writes the same files.
    sizing.write_outputs(base, workdir / "run2")
    for name in ("results.csv", "results.json"):
        assert (workdir / "run2" / name).read_bytes() == (out / name).read_bytes()


def test_main_exit_codes_and_cli_boundary(base, workdir, capsys):
    out = workdir / "ok"
    assert sizing.main(["--assumptions", str(ROOT / "electrical" / "assumptions.json"), "--out", str(out)]) == 0
    assert (out / "results.csv").is_file()
    ok_summary = json.loads((out / "results.json").read_text(encoding="utf-8"))["results"]["summary"]
    assert ok_summary["all_checks_passed"] is True
    assert ok_summary["checks_failed"] == 0
    assert ok_summary["checks_passed"] == ok_summary["checks_total"] > 0

    bad_json = workdir / "bad.json"
    bad_json.write_text("{not valid json", encoding="utf-8")
    assert sizing.main(["--assumptions", str(bad_json), "--out", str(workdir / "bad")]) == 2
    assert "ERROR" in capsys.readouterr().err

    failing = mutate(base, "requirements.slope_deg", 40.0)
    fail_path = workdir / "failing.json"
    fail_path.write_text(json.dumps(failing, ensure_ascii=False), encoding="utf-8")
    out_fail = workdir / "fail"
    assert sizing.main(["--assumptions", str(fail_path), "--out", str(out_fail)]) == 1
    saved = json.loads((out_fail / "results.json").read_text(encoding="utf-8"))
    assert saved["results"]["summary"]["checks_failed"] > 0
    with (out_fail / "results.csv").open("r", encoding="utf-8-sig", newline="") as fh:
        fail_rows = [r for r in csv.DictReader(fh) if r["status"] == "FAIL"]
    assert len(fail_rows) == saved["results"]["summary"]["checks_failed"]
    assert fail_rows


def test_rev_g_independent_logic_feeds(base):
    res = sizing.compute(base)
    p1 = res["branch_powers_w"]["logic_main"]
    p2 = res["branch_powers_w"]["logic_5v"]
    assert p1 == pytest.approx(5 * .45 / .85)
    assert p2 == pytest.approx(5 * (.25 + .30 + .25) / .85)
    assert res["peak"]["logic_bus_power_w"] == pytest.approx(p1 + p2)
    more = sizing.compute(mutate(base, "main_board.load_5v_a", .60))
    assert more["branch_powers_w"]["logic_5v"] == p2
    assert more["branch_powers_w"]["logic_main"] > p1
