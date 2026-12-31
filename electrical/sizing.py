#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""整车动力学选型与 12 V 电源预算计算（仅标准库）。"""
from __future__ import annotations

import argparse
import copy
import csv
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_ASSUMPTIONS = HERE / "assumptions.json"
REQUIRED_BRANCHES = ("main", "traction", "actuator", "logic_main", "logic_5v")
LOAD_BRANCHES = ("traction", "actuator", "logic_main", "logic_5v")
EPS = 1e-9


def _num(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} 必须为数值")
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f"{name} 必须为有限数值")
    return value


def _field(mapping, key, ctx):
    if not isinstance(mapping, dict):
        raise ValueError(f"{ctx} 必须为对象")
    if key not in mapping:
        raise ValueError(f"{ctx} 缺少字段 {key}")
    return mapping[key]


def _n(mapping, key, ctx, *, lo=None, hi=None, strict_lo=False, strict_hi=False):
    value = _num(_field(mapping, key, ctx), f"{ctx}.{key}")
    if lo is not None and (value <= lo if strict_lo else value < lo):
        raise ValueError(f"{ctx}.{key} 超出允许下限")
    if hi is not None and (value >= hi if strict_hi else value > hi):
        raise ValueError(f"{ctx}.{key} 超出允许上限")
    return value


def validate_assumptions(data):
    """Validate structure and hard constraints; raise ValueError on invalid input."""
    if not isinstance(data, dict):
        raise ValueError("假设文件根节点必须为对象")

    env = _field(data, "environment", "root")
    facility = _field(env, "facility", "environment")
    if facility != "non_explosive_lab":
        raise ValueError("environment.facility 仅支持 non_explosive_lab")
    if _field(env, "explosion_proof", "environment") is not False:
        raise ValueError("environment.explosion_proof 必须为 false")

    veh = _field(data, "vehicle", "root")
    for key in ("mass_kg", "wheel_radius_m", "wheelbase_m", "track_m", "cg_height_m",
                "gravity_m_s2", "friction_coeff"):
        _n(veh, key, "vehicle", lo=0.0, strict_lo=True)
    for key in ("air_density_kg_m3", "drag_area_m2", "rolling_resistance_coeff"):
        _n(veh, key, "vehicle", lo=0.0)
    if _n(veh, "driven_wheels", "vehicle") != 4:
        raise ValueError("vehicle.driven_wheels 必须为 4（四驱）")
    if _n(veh, "cylinders", "vehicle") != 4:
        raise ValueError("vehicle.cylinders 必须为 4（四缸）")
    for key in ("cg_longitudinal_fraction", "cg_lateral_fraction"):
        if abs(_n(veh, key, "vehicle") - 0.5) > 1e-9:
            raise ValueError(f"vehicle.{key} 必须为 0.5（质心水平居中）")

    req = _field(data, "requirements", "root")
    _n(req, "slope_deg", "requirements", lo=0.0, hi=90.0, strict_hi=True)
    _n(req, "max_speed_m_s", "requirements", lo=0.0, strict_lo=True)
    _n(req, "accel_up_slope_m_s2", "requirements", lo=0.0)
    _n(req, "accel_flat_m_s2", "requirements", lo=0.0)
    _n(req, "design_lateral_accel_m_s2", "requirements", lo=0.0)
    stroke_min = _n(req, "stroke_min_mm", "requirements", lo=0.0)
    stroke_max = _n(req, "stroke_max_mm", "requirements", lo=0.0)
    if stroke_max <= stroke_min:
        raise ValueError("requirements.stroke_max_mm 必须大于 stroke_min_mm")
    _n(req, "actuator_move_time_s", "requirements", lo=0.0, strict_lo=True)
    v_nom = _n(req, "bus_nominal_v", "requirements", lo=0.0, strict_lo=True)
    v_low = _n(req, "bus_low_voltage_limit_v", "requirements", lo=0.0, strict_lo=True)
    if v_low > v_nom:
        raise ValueError("requirements.bus_low_voltage_limit_v 不得高于 bus_nominal_v")

    sf = _field(data, "safety_factors", "root")
    for key in ("wheel_torque_margin", "actuator_force_margin"):
        _n(sf, key, "safety_factors", lo=1.0)

    motor = _field(data, "motor", "root")
    if _n(motor, "count", "motor") != _n(veh, "driven_wheels", "vehicle"):
        raise ValueError("motor.count 必须与 vehicle.driven_wheels 一致（4）")
    for key in ("torque_constant_nm_per_a", "back_emf_constant_v_s_per_rad",
                "driver_efficiency", "driver_min_voltage_v", "candidate_rated_torque_nm",
                "candidate_rated_speed_rad_s"):
        _n(motor, key, "motor", lo=0.0, strict_lo=True)
    _n(motor, "driver_efficiency", "motor", lo=0.0, hi=1.0)
    _n(motor, "terminal_resistance_ohm", "motor", lo=0.0)
    _n(motor, "driver_dropout_v", "motor", lo=0.0)

    act = _field(data, "actuator", "root")
    if _n(act, "count", "actuator") != _n(veh, "cylinders", "vehicle"):
        raise ValueError("actuator.count 必须与 vehicle.cylinders 一致（4）")
    _n(act, "motion_ratio_wheel_per_actuator", "actuator", lo=0.0, strict_lo=True)
    _n(act, "installation_angle_deg", "actuator", lo=-89.0, hi=89.0)
    _n(act, "linkage_efficiency", "actuator", lo=0.0, hi=1.0, strict_lo=True)
    _n(act, "motor_driver_efficiency", "actuator", lo=0.0, hi=1.0, strict_lo=True)
    _n(act, "driver_min_voltage_v", "actuator", lo=0.0, strict_lo=True)
    _n(act, "driver_dropout_v", "actuator", lo=0.0)
    _n(act, "candidate_rated_force_n", "actuator", lo=0.0, strict_lo=True)
    _n(act, "candidate_rated_speed_m_s", "actuator", lo=0.0, strict_lo=True)
    if _field(act, "holding_uses_brake", "actuator") is not True:
        raise ValueError("actuator.holding_uses_brake 必须为 true（驻坡由机械制动保持）")

    board = _field(data, "main_board", "root")
    _n(board, "load_5v_a", "main_board", lo=0.0, strict_lo=True)
    _n(board, "converter_efficiency", "main_board", lo=0.0, hi=1.0, strict_lo=True)
    p5 = _field(data, "power_5v", "root")
    for key in ("voltage_v", "converter_efficiency", "converter_min_input_v",
                "combined_output_limit_a"):
        _n(p5, key, "power_5v", lo=0.0, strict_lo=True)
    _n(p5, "converter_efficiency", "power_5v", lo=0.0, hi=1.0)
    forbidden = set(_field(p5, "forbidden_load_classes", "power_5v"))
    channels = _field(p5, "channels", "power_5v")
    if not isinstance(channels, list) or len(channels) != 2:
        raise ValueError("power_5v.channels 必须为两路（5V双路）")
    names = set()
    for ci, ch in enumerate(channels):
        ctx = f"power_5v.channels[{ci}]"
        name = _field(ch, "name", ctx)
        if not isinstance(name, str) or not name.strip() or name in names:
            raise ValueError(f"{ctx}.name 必须为非空且唯一")
        names.add(name)
        _n(ch, "max_current_a", ctx, lo=0.0, strict_lo=True)
        if _field(ch, "allowed_load_class", ctx) != "low_voltage":
            raise ValueError(f"{ctx}.allowed_load_class 仅允许 low_voltage")
        loads = _field(ch, "loads", ctx)
        if not isinstance(loads, list) or not loads:
            raise ValueError(f"{ctx}.loads 必须为非空数组")
        for li, load in enumerate(loads):
            lctx = f"{ctx}.loads[{li}]"
            if not isinstance(_field(load, "name", lctx), str) or not load["name"].strip():
                raise ValueError(f"{lctx}.name 必须为非空字符串")
            cls = _field(load, "class", lctx)
            if cls in forbidden or cls != "low_voltage":
                raise ValueError(f"{lctx}.class={cls!r} 不允许；5V双路仅可带低压(low_voltage)负载")
            _n(load, "current_a", lctx, lo=0.0)

    bat = _field(data, "battery", "root")
    if abs(_n(bat, "nominal_voltage_v", "battery", lo=0.0, strict_lo=True) - v_nom) > 1e-9:
        raise ValueError("battery.nominal_voltage_v 必须等于 requirements.bus_nominal_v")
    if abs(_n(bat, "low_voltage_cutoff_v", "battery", lo=0.0, strict_lo=True) - v_low) > 1e-9:
        raise ValueError("battery.low_voltage_cutoff_v 必须等于 requirements.bus_low_voltage_limit_v")
    _n(bat, "capacity_ah", "battery", lo=0.0, strict_lo=True)
    _n(bat, "max_depth_of_discharge", "battery", lo=0.0, hi=1.0, strict_lo=True)
    _n(bat, "energy_margin_fraction", "battery", lo=0.0)
    cont = _n(bat, "continuous_discharge_a", "battery", lo=0.0, strict_lo=True)
    peak = _n(bat, "peak_discharge_a", "battery", lo=0.0, strict_lo=True)
    if peak < cont:
        raise ValueError("battery.peak_discharge_a 不得小于 continuous_discharge_a")

    wiring = _field(data, "wiring", "root")
    _n(wiring, "copper_resistivity_ohm_mm2_per_m", "wiring", lo=0.0, strict_lo=True)
    branches = _field(wiring, "branches", "wiring")
    for key in REQUIRED_BRANCHES:
        br = _field(branches, key, "wiring.branches")
        ctx = f"wiring.branches.{key}"
        _n(br, "cable_length_m", ctx, lo=0.0)
        for field in ("cross_section_mm2", "ampacity_a", "fuse_a", "max_drop_percent"):
            _n(br, field, ctx, lo=0.0, strict_lo=True)
        if key != "main":
            _n(br, "min_load_voltage_v", ctx, lo=0.0, strict_lo=True)

    mission = _field(data, "mission", "root")
    segments = _field(mission, "segments", "mission")
    if not isinstance(segments, list) or not segments:
        raise ValueError("mission.segments 必须为非空数组")
    for si, seg in enumerate(segments):
        ctx = f"mission.segments[{si}]"
        if not isinstance(_field(seg, "name", ctx), str) or not seg["name"].strip():
            raise ValueError(f"{ctx}.name 必须为非空字符串")
        _n(seg, "duration_s", ctx, lo=0.0, strict_lo=True)
        _n(seg, "speed_m_s", ctx, lo=0.0)
        _n(seg, "slope_deg", ctx, lo=-90.0, hi=90.0, strict_lo=True, strict_hi=True)
        _n(seg, "accel_m_s2", ctx)
        _n(seg, "actuator_strokes", ctx, lo=0.0)

    return True


def _force_terms(veh, slope_deg, accel, speed):
    th = math.radians(slope_deg)
    m = float(veh["mass_kg"])
    g = float(veh["gravity_m_s2"])
    crr = float(veh["rolling_resistance_coeff"])
    grade = m * g * math.sin(th)
    rolling = crr * m * g * math.cos(th)
    inertia = m * accel
    drag = 0.5 * float(veh["air_density_kg_m3"]) * float(veh["drag_area_m2"]) * speed * speed
    return {
        "grade_n": grade,
        "rolling_n": rolling,
        "accel_n": inertia,
        "drag_n": drag,
        "total_n": grade + rolling + inertia + drag,
        "normal_total_n": m * g * math.cos(th),
    }


def _axle_loads(veh, slope_deg, accel_long, accel_lat=0.0):
    """Quasi-static normal loads; front is uphill for positive slope/accel."""
    th = math.radians(slope_deg)
    m = float(veh["mass_kg"])
    g = float(veh["gravity_m_s2"])
    h = float(veh["cg_height_m"])
    L = float(veh["wheelbase_m"])
    T = float(veh["track_m"])
    normal_total = m * g * math.cos(th)
    shift_long = m * (g * math.sin(th) + accel_long) * h / L
    front_axle = 0.5 * normal_total - shift_long
    rear_axle = 0.5 * normal_total + shift_long
    # Equal roll stiffness: half of total lateral transfer per axle, half per wheel.
    lat_wheel = m * accel_lat * h / (4.0 * T)
    corners = {
        "front_outer": 0.5 * front_axle + lat_wheel,
        "front_inner": 0.5 * front_axle - lat_wheel,
        "rear_outer": 0.5 * rear_axle + lat_wheel,
        "rear_inner": 0.5 * rear_axle - lat_wheel,
    }
    return {
        "normal_total_n": normal_total,
        "front_axle_n": front_axle,
        "rear_axle_n": rear_axle,
        "lateral_transfer_per_wheel_n": lat_wheel,
        "corners_n": corners,
        "worst_corner_n": max(0.0, max(corners.values())),
        "min_axle_n": min(front_axle, rear_axle),
    }


def solve_branch(power_w, v_upstream, resistance_ohm):
    """Constant-power load on a resistive line: V = Vs - P/V * R."""
    if power_w < 0 or v_upstream <= 0 or resistance_ohm < 0:
        raise ValueError("支路求解输入非法")
    if power_w == 0.0:
        return v_upstream, 0.0, 0.0
    disc = v_upstream * v_upstream - 4.0 * power_w * resistance_ohm
    if disc < 0.0:
        raise ValueError("线路电压崩溃：恒功率负载超过线路可传输极限")
    v_load = 0.5 * (v_upstream + math.sqrt(disc))
    current = power_w / v_load
    return v_load, current, v_upstream - v_load


def distribution_state(v_source, branch_powers, branch_resistors, main_resistor):
    """Solve main + branch constant-power resistive network by bisection."""
    def evaluate(v_dist):
        branches = {}
        total_at_dist = 0.0
        for name in LOAD_BRANCHES:
            p = float(branch_powers[name])
            r = float(branch_resistors[name])
            v_load, i_b, drop_b = solve_branch(p, v_dist, r)
            loss = i_b * i_b * r
            branches[name] = {
                "power_w": p,
                "load_voltage_v": v_load,
                "upstream_voltage_v": v_dist,
                "current_a": i_b,
                "drop_v": drop_b,
                "drop_percent": (drop_b / v_dist * 100.0) if v_dist > 0 else 0.0,
                "wire_loss_w": loss,
                "resistance_ohm": r,
            }
            total_at_dist += p + loss
        i_main = total_at_dist / v_dist if total_at_dist > 0 else 0.0
        return branches, total_at_dist, i_main

    if all(float(branch_powers[n]) == 0.0 for n in LOAD_BRANCHES):
        branches = {
            n: {
                "power_w": 0.0, "load_voltage_v": v_source, "upstream_voltage_v": v_source,
                "current_a": 0.0, "drop_v": 0.0, "drop_percent": 0.0, "wire_loss_w": 0.0,
                "resistance_ohm": float(branch_resistors[n]),
            }
            for n in LOAD_BRANCHES
        }
        main_drop = 0.0
        return {
            "source_voltage_v": v_source, "bus_voltage_v": v_source,
            "battery_current_a": 0.0, "main_drop_v": 0.0, "main_drop_percent": 0.0,
            "main_wire_loss_w": 0.0, "branch_power_at_distribution_w": 0.0,
            "battery_power_w": 0.0, "total_wire_loss_w": 0.0, "branches": branches,
        }

    def f(v_dist):
        try:
            _, p_dist, i_main = evaluate(v_dist)
        except ValueError:
            return -math.inf, None
        return v_dist - v_source + main_resistor * i_main, (v_dist, p_dist, i_main)

    hi = v_source
    f_hi, _ = f(hi)
    if f_hi < -EPS:
        raise ValueError("电源电压不足以驱动恒功率负载")
    if main_resistor == 0.0 or f_hi <= EPS:
        v_dist = v_source
    else:
        lo, hi_v = 0.0, v_source
        for _ in range(120):
            mid = 0.5 * (lo + hi_v)
            f_mid, _ = f(mid)
            if f_mid > 0.0:
                hi_v = mid
            else:
                lo = mid
        v_dist = 0.5 * (lo + hi_v)
    branches, p_dist, i_main = evaluate(v_dist)
    main_drop = v_source - v_dist
    main_loss = i_main * i_main * main_resistor
    total_loss = main_loss + sum(b["wire_loss_w"] for b in branches.values())
    return {
        "source_voltage_v": v_source,
        "bus_voltage_v": v_dist,
        "battery_current_a": i_main,
        "main_drop_v": main_drop,
        "main_drop_percent": main_drop / v_source * 100.0,
        "main_wire_loss_w": main_loss,
        "branch_power_at_distribution_w": p_dist,
        "battery_power_w": v_source * i_main,
        "total_wire_loss_w": total_loss,
        "branches": branches,
    }


def _add_check(checks, category, item, value, unit, limit, op, note=""):
    ok = False
    if value is not None and limit is not None and math.isfinite(value) and math.isfinite(limit):
        if op == "<=":
            ok = value <= limit + EPS
        elif op == "<":
            ok = value < limit
        elif op == ">=":
            ok = value >= limit - EPS
        elif op == ">":
            ok = value > limit
        else:
            raise ValueError(f"未知比较符 {op}")
    checks.append({
        "category": category,
        "item": item,
        "value": value,
        "unit": unit,
        "limit": limit,
        "operator": op,
        "status": "PASS" if ok else "FAIL",
        "note": note,
    })


def compute(data):
    """Return a structured, JSON-serializable result computed from assumptions."""
    validate_assumptions(data)
    veh = data["vehicle"]
    req = data["requirements"]
    sf = data["safety_factors"]
    motor = data["motor"]
    act = data["actuator"]
    p5 = data["power_5v"]
    bat = data["battery"]
    wiring = data["wiring"]

    m = float(veh["mass_kg"])
    g = float(veh["gravity_m_s2"])
    r = float(veh["wheel_radius_m"])
    L = float(veh["wheelbase_m"])
    T = float(veh["track_m"])
    h = float(veh["cg_height_m"])
    mu = float(veh["friction_coeff"])
    crr = float(veh["rolling_resistance_coeff"])
    th_req = math.radians(float(req["slope_deg"]))
    checks = []
    warnings = []

    scenario_defs = [
        {
            "name": f"{req['slope_deg']:g}°坡道起步",
            "slope_deg": float(req["slope_deg"]),
            "accel_m_s2": float(req["accel_up_slope_m_s2"]),
            "speed_m_s": 0.0,
            "note": "初速0，不计风阻；坡道+加速+滚阻",
        },
        {
            "name": f"{req['slope_deg']:g}°坡道最高速",
            "slope_deg": float(req["slope_deg"]),
            "accel_m_s2": 0.0,
            "speed_m_s": float(req["max_speed_m_s"]),
            "note": "坡道匀速，含风阻与滚阻",
        },
        {
            "name": "平路加速",
            "slope_deg": 0.0,
            "accel_m_s2": float(req["accel_flat_m_s2"]),
            "speed_m_s": float(req["max_speed_m_s"]),
            "note": "平路加速至最高车速，含风阻与滚阻",
        },
    ]
    scenarios = []
    for sd in scenario_defs:
        terms = _force_terms(veh, sd["slope_deg"], sd["accel_m_s2"], sd["speed_m_s"])
        f_req = terms["total_n"]
        loads = _axle_loads(veh, sd["slope_deg"], sd["accel_m_s2"])
        t_wheel = max(f_req, 0.0) * r / 4.0
        min_wheel_load = loads["min_axle_n"] / 2.0
        t_adh_wheel = max(mu * max(min_wheel_load, 0.0) * r, 0.0)
        total_adh = mu * loads["normal_total_n"]
        scenarios.append({
            **sd,
            **terms,
            "wheel_torque_nm": t_wheel,
            "front_axle_n": loads["front_axle_n"],
            "rear_axle_n": loads["rear_axle_n"],
            "min_wheel_load_n": min_wheel_load,
            "adhesion_limit_total_n": total_adh,
            "adhesion_limit_wheel_torque_nm": t_adh_wheel,
            "adhesion_utilization_total": (max(f_req, 0.0) / total_adh) if total_adh > 0 else None,
            "adhesion_utilization_wheel": (t_wheel / t_adh_wheel) if t_adh_wheel > 0 else None,
        })
    governing = max(scenarios, key=lambda s: s["wheel_torque_nm"])
    torque_req = governing["wheel_torque_nm"]
    torque_margin = float(sf["wheel_torque_margin"])
    torque_design = torque_req * torque_margin
    omega_max = float(req["max_speed_m_s"]) / r
    wheel_torque = {
        "required_per_wheel_nm": torque_req,
        "design_per_wheel_nm": torque_design,
        "margin": torque_margin,
        "governing_scenario": governing["name"],
        "max_wheel_speed_rad_s": omega_max,
        "max_wheel_speed_rpm": omega_max * 60.0 / (2.0 * math.pi),
        "candidate_rated_torque_nm": float(motor["candidate_rated_torque_nm"]),
        "candidate_rated_speed_rad_s": float(motor["candidate_rated_speed_rad_s"]),
        "torque_utilization_of_candidate": torque_design / float(motor["candidate_rated_torque_nm"]),
    }
    _add_check(checks, "轮扭矩", "设计轮端扭矩 ≤ 候选电机额定转矩", torque_design, "N·m",
               float(motor["candidate_rated_torque_nm"]), "<=",
               f"需求{torque_req:.3f}×裕度{torque_margin:g}，控制场景：{governing['name']}")
    _add_check(checks, "轮扭矩", "最高车速轮转速 ≤ 候选电机额定转速", omega_max, "rad/s",
               float(motor["candidate_rated_speed_rad_s"]), "<=",
               f"最高车速{req['max_speed_m_s']} m/s，轮半径{r} m")

    gradeability = math.degrees(math.atan(mu - crr)) if mu > crr else 0.0
    traction_accel_limit = max(0.0, (mu - crr) * g)
    adhesion = {
        "friction_coeff": mu,
        "rolling_resistance_coeff": crr,
        "total_normal_on_grade_n": m * g * math.cos(th_req),
        "total_adhesion_on_grade_n": mu * m * g * math.cos(th_req),
        "max_grade_deg": gradeability,
        "max_flat_accel_traction_m_s2": traction_accel_limit,
        "governing_scenario": governing["name"],
        "governing_front_axle_n": governing["front_axle_n"],
        "governing_wheel_adhesion_torque_nm": governing["adhesion_limit_wheel_torque_nm"],
        "governing_wheel_utilization": governing["adhesion_utilization_wheel"],
    }
    _add_check(checks, "附着", "需求坡度 ≤ 四驱最大附着爬坡度", float(req["slope_deg"]), "deg",
               gradeability, "<=", f"tanθmax=μ-Crr={mu:g}-{crr:g}，未计风阻与加速")
    _add_check(checks, "附着", "控制场景总驱动力 ≤ 总附着力",
               max(governing["total_n"], 0.0), "N", governing["adhesion_limit_total_n"], "<=",
               f"控制场景：{governing['name']}")
    _add_check(checks, "附着", "控制场景单轮需求扭矩 ≤ 最小轴单轮附着扭矩", torque_req, "N·m",
               governing["adhesion_limit_wheel_torque_nm"], "<=",
               f"前轴上坡减载；最小轴单轮载荷{governing['min_wheel_load_n']:.2f} N，等扭矩四驱假设")
    _add_check(checks, "附着", "平路设计加速度 ≤ 附着极限加速度",
               float(req["accel_flat_m_s2"]), "m/s²", traction_accel_limit, "<=",
               "附着极限加速度(μ-Crr)g，未计风阻")
    if torque_design > governing["adhesion_limit_wheel_torque_nm"]:
        warnings.append(
            f"设计轮端扭矩{torque_design:.3f} N·m（含{torque_margin:g}倍裕度）超过"
            f"{governing['name']}前轴单轮附着扭矩{governing['adhesion_limit_wheel_torque_nm']:.3f} N·m；"
            "等扭矩四驱不能全额输出该裕度，需牵引力控制/前后扭矩分配或提高附着条件。"
        )
    wheel_util = governing["adhesion_utilization_wheel"]
    if wheel_util is not None and wheel_util > 0.90:
        warnings.append(
            f"控制场景单轮需求扭矩已达前轴单轮附着扭矩的{wheel_util*100:.1f}%，"
            "15°坡道起步附着裕度偏小。"
        )

    lat_tip_deg = math.degrees(math.atan(T / (2.0 * h)))
    long_tip_deg = math.degrees(math.atan(L / (2.0 * h)))
    min_tip_deg = min(lat_tip_deg, long_tip_deg)
    ssf = T / (2.0 * h)
    a_lat_tip_flat = g * T / (2.0 * h)
    a_lat_tip_on_slope = g * T / (2.0 * h) * math.cos(th_req)
    a_long_tip_flat = g * L / (2.0 * h)
    a_long_tip_on_slope = g * (L / (2.0 * h) * math.cos(th_req) - math.sin(th_req))
    cg_long_margin = L / 2.0 - h * math.tan(th_req)
    tipover = {
        "static_side_rollover_factor_ssf": ssf,
        "lateral_tip_angle_deg": lat_tip_deg,
        "longitudinal_tip_angle_deg": long_tip_deg,
        "min_tip_angle_deg": min_tip_deg,
        "slope_margin_to_min_tip_deg": min_tip_deg - float(req["slope_deg"]),
        "lateral_accel_tip_flat_m_s2": a_lat_tip_flat,
        "lateral_accel_tip_on_slope_m_s2": a_lat_tip_on_slope,
        "longitudinal_accel_tip_flat_m_s2": a_long_tip_flat,
        "longitudinal_accel_tip_on_slope_m_s2": a_long_tip_on_slope,
        "cg_longitudinal_projection_margin_m": cg_long_margin,
    }
    _add_check(checks, "倾覆", "需求坡度 < 最小静态倾覆角", float(req["slope_deg"]), "deg",
               min_tip_deg, "<", f"纵向{ long_tip_deg:.2f}°、横向{lat_tip_deg:.2f}°取小；刚性车体假设")
    _add_check(checks, "倾覆", "坡道设计纵向加速度 < 坡道纵向倾覆阈值",
               float(req["accel_up_slope_m_s2"]), "m/s²", a_long_tip_on_slope, "<",
               "阈值 g[(L/2h)cosθ-sinθ]；负值表示静置即倾覆")
    _add_check(checks, "倾覆", "设计横向加速度 < 坡道横向倾覆阈值",
               float(req["design_lateral_accel_m_s2"]), "m/s²", a_lat_tip_on_slope, "<",
               "阈值 g(T/2h)cosθ，等侧倾刚度假设")
    _add_check(checks, "倾覆", "质心纵向投影距坡上支撑边界 > 0", cg_long_margin, "m", 0.0, ">",
               "L/2 - h·tanθ")
    if ssf < 1.0:
        warnings.append(
            f"静态侧倾因子SSF=T/(2h)={ssf:.3f}<1：横向无侧倾约束时稳定角仅{lat_tip_deg:.2f}°，"
            "需限制横向加速度并避免侧坡/急转。"
        )

    act_loads = _axle_loads(veh, float(req["slope_deg"]), float(req["accel_up_slope_m_s2"]),
                            float(req["design_lateral_accel_m_s2"]))
    mr = float(act["motion_ratio_wheel_per_actuator"])
    act_angle = math.radians(float(act["installation_angle_deg"]))
    act_eff = float(act["linkage_efficiency"])
    act_force_req = act_loads["worst_corner_n"] * mr / (math.cos(act_angle) * act_eff)
    act_margin = float(sf["actuator_force_margin"])
    act_force_design = act_force_req * act_margin
    usable_stroke_m = (float(req["stroke_max_mm"]) - float(req["stroke_min_mm"])) / 1000.0
    act_speed = usable_stroke_m / float(req["actuator_move_time_s"])
    act_mech_each = act_force_design * act_speed
    act_bus_each = act_mech_each / float(act["motor_driver_efficiency"])
    act_bus_total = act_bus_each * int(act["count"])
    actuator = {
        "count": int(act["count"]),
        "stroke_min_mm": float(req["stroke_min_mm"]),
        "stroke_max_mm": float(req["stroke_max_mm"]),
        "usable_stroke_m": usable_stroke_m,
        "move_time_s": float(req["actuator_move_time_s"]),
        "design_speed_m_s": act_speed,
        "motion_ratio_wheel_per_actuator": mr,
        "installation_angle_deg": float(act["installation_angle_deg"]),
        "linkage_efficiency": act_eff,
        "sizing_front_axle_n": act_loads["front_axle_n"],
        "sizing_rear_axle_n": act_loads["rear_axle_n"],
        "sizing_corners_n": act_loads["corners_n"],
        "worst_corner_load_n": act_loads["worst_corner_n"],
        "required_force_per_actuator_n": act_force_req,
        "design_force_per_actuator_n": act_force_design,
        "mech_power_per_actuator_w": act_mech_each,
        "bus_power_per_actuator_w": act_bus_each,
        "bus_power_total_w": act_bus_total,
        "candidate_rated_force_n": float(act["candidate_rated_force_n"]),
        "candidate_rated_speed_m_s": float(act["candidate_rated_speed_m_s"]),
        "force_utilization_of_candidate": act_force_design / float(act["candidate_rated_force_n"]),
        "speed_utilization_of_candidate": act_speed / float(act["candidate_rated_speed_m_s"]),
    }
    _add_check(checks, "执行器", "执行器设计推力 ≤ 候选额定推力", act_force_design, "N",
               float(act["candidate_rated_force_n"]), "<=",
               f"最不利角载荷{act_loads['worst_corner_n']:.2f} N（坡道+纵向/横向加速度）")
    _add_check(checks, "执行器", "执行器设计速度 ≤ 候选额定速度", act_speed, "m/s",
               float(act["candidate_rated_speed_m_s"]), "<=",
               f"有效行程{usable_stroke_m*1000:.1f} mm / {req['actuator_move_time_s']} s")
    _add_check(checks, "执行器", "选型工况最小轴法向载荷 ≥ 0", act_loads["min_axle_n"], "N", 0.0, ">=",
               "负值表示该工况已倾覆，载荷假设失效")
    _add_check(checks, "执行器", "执行器有效行程 > 0", usable_stroke_m * 1000.0, "mm", 0.0, ">",
               f"给定行程{req['stroke_min_mm']:g}-{req['stroke_max_mm']:g} mm")

    p5_voltage = float(p5["voltage_v"])
    p5_eta = float(p5["converter_efficiency"])
    channels_out = []
    total_5v_current = 0.0
    for ch in p5["channels"]:
        loads_out = []
        ch_current = 0.0
        for load in ch["loads"]:
            i = float(load["current_a"])
            ch_current += i
            loads_out.append({"name": load["name"], "class": load["class"], "current_a": i,
                              "power_w": p5_voltage * i})
        total_5v_current += ch_current
        ch_limit = float(ch["max_current_a"])
        channels_out.append({
            "name": ch["name"],
            "max_current_a": ch_limit,
            "total_current_a": ch_current,
            "power_w": p5_voltage * ch_current,
            "utilization": ch_current / ch_limit,
            "loads": loads_out,
        })
        _add_check(checks, "5V电源", f"{ch['name']} 电流 ≤ 单路限值", ch_current, "A", ch_limit, "<=",
                   f"仅低压负载；单路限值{ch_limit:g} A")
    shared_limit = float(p5["combined_output_limit_a"])
    p5_dc_power = p5_voltage * total_5v_current
    main_board = data["main_board"]
    board_power = 5.0 * float(main_board["load_5v_a"]) / float(main_board["converter_efficiency"])
    aux_power = p5_dc_power / p5_eta
    logic_bus_power = board_power + aux_power
    power_5v = {
        "voltage_v": p5_voltage,
        "converter_efficiency": p5_eta,
        "converter_min_input_v": float(p5["converter_min_input_v"]),
        "combined_output_limit_a": shared_limit,
        "channels": channels_out,
        "total_5v_current_a": total_5v_current,
        "total_5v_dc_power_w": p5_dc_power,
        "input_power_w": aux_power,
        "input_current_at_nominal_a": aux_power / float(req["bus_nominal_v"]),
        "input_current_at_low_a": aux_power / float(req["bus_low_voltage_limit_v"]),
        "only_low_voltage": True,
    }
    _add_check(checks, "5V电源", "双路总电流 ≤ 5V转换器共享限值", total_5v_current, "A",
               shared_limit, "<=", "5V双路仅低压；共享限值按电源板1.8 A降额")

    kt = float(motor["torque_constant_nm_per_a"])
    ke = float(motor["back_emf_constant_v_s_per_rad"])
    r_motor = float(motor["terminal_resistance_ohm"])
    motor_eta = float(motor["driver_efficiency"])
    motor_i_peak = torque_design / kt
    traction_mech = 4.0 * torque_design * omega_max
    traction_copper = 4.0 * motor_i_peak * motor_i_peak * r_motor
    traction_bus = (traction_mech + traction_copper) / motor_eta
    motor_required_bus_v = ke * omega_max + motor_i_peak * r_motor + float(motor["driver_dropout_v"])
    branch_powers = {
        "traction": traction_bus,
        "actuator": act_bus_total,
        "logic_main": board_power,
        "logic_5v": aux_power,
    }
    rho = float(wiring["copper_resistivity_ohm_mm2_per_m"])
    branch_resistors = {}
    for key in REQUIRED_BRANCHES:
        br = wiring["branches"][key]
        branch_resistors[key] = rho * 2.0 * float(br["cable_length_m"]) / float(br["cross_section_mm2"])
    main_r = branch_resistors["main"]

    operating_points = {}
    for label, vsource in (("nominal", float(req["bus_nominal_v"])),
                           ("low_voltage", float(req["bus_low_voltage_limit_v"]))):
        operating_points[label] = distribution_state(vsource, branch_powers, branch_resistors, main_r)
    low = operating_points["low_voltage"]
    nom = operating_points["nominal"]
    total_bus_power = sum(branch_powers.values())
    min_load_voltage = {
        "traction": max(float(wiring["branches"]["traction"]["min_load_voltage_v"]),
                        float(motor["driver_min_voltage_v"]), motor_required_bus_v),
        "actuator": max(float(wiring["branches"]["actuator"]["min_load_voltage_v"]),
                        float(act["driver_min_voltage_v"])),
        "logic_main": float(wiring["branches"]["logic_main"]["min_load_voltage_v"]),
        "logic_5v": max(float(wiring["branches"]["logic_5v"]["min_load_voltage_v"]),
                        float(p5["converter_min_input_v"])),
    }
    peak = {
        "definition": "四轮主驱同时按设计轮端扭矩与最高车速、四缸同时按设计推力与设计速度、主控板及双路电源按全部负载电流；保守并发假设",
        "motor_current_per_motor_a": motor_i_peak,
        "traction_mech_power_w": traction_mech,
        "traction_copper_loss_w": traction_copper,
        "traction_bus_power_w": traction_bus,
        "actuator_bus_power_w": act_bus_total,
        "logic_bus_power_w": logic_bus_power,
        "total_bus_power_w": total_bus_power,
        "motor_required_bus_voltage_v": motor_required_bus_v,
        "battery_current_nominal_a": nom["battery_current_a"],
        "battery_current_low_a": low["battery_current_a"],
        "battery_power_nominal_w": nom["battery_power_w"],
        "battery_power_low_w": low["battery_power_w"],
        "min_load_voltage_requirements_v": min_load_voltage,
    }
    for key, br in wiring["branches"].items():
        if key == "main":
            state_i = low["battery_current_a"]
            max_drop = float(br["max_drop_percent"])
            _add_check(checks, "线压降", "干线压降率 ≤ 限值（低压极限）", low["main_drop_percent"], "%",
                       max_drop, "<=", f"{br['label']}；恒功率负载模型，20°C铜")
            _add_check(checks, "线路", "干线电流 ≤ 保险丝额定", state_i, "A", float(br["fuse_a"]), "<=",
                       f"{br['label']}；峰值并发/低压极限")
            _add_check(checks, "线路", "干线电流 ≤ 载流量", state_i, "A", float(br["ampacity_a"]), "<=",
                       f"{br['label']}；未计温度/线束降额")
        else:
            b_low = low["branches"][key]
            b_nom = nom["branches"][key]
            _add_check(checks, "线压降", f"{br['label']}压降率 ≤ 限值（低压极限）",
                       b_low["drop_percent"], "%", float(br["max_drop_percent"]), "<=",
                       f"上游{low['bus_voltage_v']:.3f} V，负载端{b_low['load_voltage_v']:.3f} V")
            _add_check(checks, "低电压", f"{br['label']}负载端电压 ≥ 最低需求（低压极限）",
                       b_low["load_voltage_v"], "V", min_load_voltage[key], ">=",
                       "最低需求取线束限值、驱动器最低电压及电机所需母线电压的最大值")
            _add_check(checks, "线路", f"{br['label']}电流 ≤ 保险丝额定",
                       b_low["current_a"], "A", float(br["fuse_a"]), "<=", "低压极限峰值并发")
            _add_check(checks, "线路", f"{br['label']}电流 ≤ 载流量",
                       b_low["current_a"], "A", float(br["ampacity_a"]), "<=",
                       "未计温度/线束降额")
    _add_check(checks, "低电压", "主驱工作点所需母线电压 ≤ 主驱负载端电压（低压极限）",
               motor_required_bus_v, "V", low["branches"]["traction"]["load_voltage_v"], "<=",
               "Ke·ω + I·R + 驱动器压降；采用设计转矩与最高车速")
    _add_check(checks, "电池", "峰值并发电池电流 ≤ 峰值放电能力", low["battery_current_a"], "A",
               float(bat["peak_discharge_a"]), "<=", "低压极限下恒功率电流最大")
    _add_check(checks, "低电压", "电池低压截止值 < 标称母线电压", float(req["bus_low_voltage_limit_v"]),
               "V", float(req["bus_nominal_v"]), "<", "截止值按负载端")
    if low["battery_current_a"] > float(bat["continuous_discharge_a"]):
        warnings.append(
            f"峰值并发电池电流{low['battery_current_a']:.2f} A超过连续放电假设"
            f"{bat['continuous_discharge_a']} A（峰值允许{bat['peak_discharge_a']} A）；"
            "仅可作为短时峰值。"
        )

    segments_out = []
    total_drive_wh = total_act_wh = total_logic_wh = 0.0
    total_duration = 0.0
    act_motor_eta = float(act["motor_driver_efficiency"])
    for seg in data["mission"]["segments"]:
        dur = float(seg["duration_s"])
        speed = float(seg["speed_m_s"])
        slope = float(seg["slope_deg"])
        acc = float(seg["accel_m_s2"])
        strokes = float(seg["actuator_strokes"])
        terms = _force_terms(veh, slope, acc, speed)
        f = terms["total_n"]
        drive_power = 0.0
        copper = 0.0
        if speed > 0.0 and f > 0.0:
            omega = speed / r
            t_total = f * r
            t_w = t_total / 4.0
            i_m = t_w / kt
            p_mech = t_total * omega
            copper = 4.0 * i_m * i_m * r_motor
            drive_power = (p_mech + copper) / motor_eta
            drive_note = f"驱动：轮端总力{f:.2f} N，机械功率{p_mech:.2f} W"
        elif speed > 0.0:
            drive_note = "负牵引力，按无再生制动处理（不回收能量）"
        else:
            drive_note = "静止：坡道由机械制动保持，不计电机保持电流"
        e_drive = drive_power * dur / 3600.0
        e_act = strokes * act_force_design * usable_stroke_m / act_motor_eta / 3600.0
        e_logic = logic_bus_power * dur / 3600.0
        e_total = e_drive + e_act + e_logic
        total_drive_wh += e_drive
        total_act_wh += e_act
        total_logic_wh += e_logic
        total_duration += dur
        segments_out.append({
            "name": seg["name"],
            "duration_s": dur,
            "speed_m_s": speed,
            "slope_deg": slope,
            "accel_m_s2": acc,
            "actuator_strokes": strokes,
            "total_force_n": f,
            "drive_power_w": drive_power,
            "motor_copper_loss_w": copper,
            "drive_energy_wh": e_drive,
            "actuator_energy_wh": e_act,
            "logic_power_w": logic_bus_power,
            "logic_energy_wh": e_logic,
            "total_energy_wh": e_total,
            "note": drive_note,
        })
    total_wh = total_drive_wh + total_act_wh + total_logic_wh
    usable_wh = float(bat["capacity_ah"]) * float(bat["nominal_voltage_v"]) * float(bat["max_depth_of_discharge"])
    required_with_margin_wh = total_wh * (1.0 + float(bat["energy_margin_fraction"]))
    required_ah = required_with_margin_wh / (float(bat["nominal_voltage_v"]) * float(bat["max_depth_of_discharge"]))
    avg_current = total_wh * 3600.0 / (float(bat["nominal_voltage_v"]) * total_duration) if total_duration > 0 else 0.0
    energy = {
        "segments": segments_out,
        "total_duration_s": total_duration,
        "drive_energy_wh": total_drive_wh,
        "actuator_energy_wh": total_act_wh,
        "logic_energy_wh": total_logic_wh,
        "total_energy_wh": total_wh,
        "energy_margin_fraction": float(bat["energy_margin_fraction"]),
        "required_with_margin_wh": required_with_margin_wh,
        "battery_usable_energy_wh": usable_wh,
        "required_capacity_ah": required_ah,
        "battery_capacity_ah": float(bat["capacity_ah"]),
        "capacity_utilization": required_ah / float(bat["capacity_ah"]),
        "average_bus_current_a": avg_current,
        "notes": "未计线路损耗、静态功耗与轻载效率下降，由能量裕度系数覆盖",
    }
    _add_check(checks, "能量", "含裕度需求容量 ≤ 电池标称容量（受DoD约束）", required_ah, "Ah",
               float(bat["capacity_ah"]), "<=",
               f"任务总能量{total_wh:.3f} Wh×{1+float(bat['energy_margin_fraction']):.2f}，"
               f"DoD={bat['max_depth_of_discharge']}")
    _add_check(checks, "电池", "任务平均母线电流 ≤ 电池连续放电能力", avg_current, "A",
               float(bat["continuous_discharge_a"]), "<=", "按标称母线电压与任务总时长折算")

    passed = sum(1 for c in checks if c["status"] == "PASS")
    failed = sum(1 for c in checks if c["status"] == "FAIL")
    result = {
        "environment": copy.deepcopy(data["environment"]),
        "inputs": {
            "mass_kg": m, "wheel_radius_m": r, "wheelbase_m": L, "track_m": T,
            "cg_height_m": h, "driven_wheels": int(veh["driven_wheels"]),
            "cylinders": int(veh["cylinders"]), "slope_deg": float(req["slope_deg"]),
            "stroke_min_mm": float(req["stroke_min_mm"]), "stroke_max_mm": float(req["stroke_max_mm"]),
            "bus_nominal_v": float(req["bus_nominal_v"]),
            "bus_low_voltage_limit_v": float(req["bus_low_voltage_limit_v"]),
        },
        "scenarios": scenarios,
        "wheel_torque": wheel_torque,
        "adhesion": adhesion,
        "tipover": tipover,
        "actuator": actuator,
        "power_5v": power_5v,
        "branch_powers_w": branch_powers,
        "branch_resistances_ohm": branch_resistors,
        "peak": peak,
        "operating_points": operating_points,
        "energy": energy,
        "checks": checks,
        "warnings": warnings,
        "summary": {
            "checks_total": len(checks),
            "checks_passed": passed,
            "checks_failed": failed,
            "all_checks_passed": failed == 0,
            "warnings_count": len(warnings),
        },
    }
    return result


def _csv_row(category, item, value, unit="", limit=None, status="INFO", note=""):
    def fmt(x):
        if x is None:
            return ""
        if isinstance(x, (int, float)):
            return round(float(x), 6)
        return x
    return {
        "category": category,
        "item": item,
        "value": fmt(value),
        "unit": unit,
        "limit": fmt(limit),
        "status": status,
        "note": note,
    }


def build_rows(data, res):
    rows = []
    wt, adh, tip, act, p5 = (res["wheel_torque"], res["adhesion"], res["tipover"],
                             res["actuator"], res["power_5v"])
    for sc in res["scenarios"]:
        rows.append(_csv_row(
            "动力学场景", f"{sc['name']} 单轮需求扭矩", sc["wheel_torque_nm"], "N·m",
            sc["adhesion_limit_wheel_torque_nm"], "INFO",
            f"总驱动力{sc['total_n']:.3f} N；单轮附着限值{sc['adhesion_limit_wheel_torque_nm']:.3f} N·m；"
            f"轮附着利用率{sc['adhesion_utilization_wheel']:.3f}" if sc["adhesion_utilization_wheel"] is not None else sc["note"],
        ))
    rows.extend([
        _csv_row("轮扭矩", "单轮需求扭矩", wt["required_per_wheel_nm"], "N·m", None, "INFO", f"控制场景：{wt['governing_scenario']}"),
        _csv_row("轮扭矩", "单轮设计扭矩（含裕度）", wt["design_per_wheel_nm"], "N·m",
                 wt["candidate_rated_torque_nm"], "INFO", f"裕度{wt['margin']:g}"),
        _csv_row("轮扭矩", "最高车速轮转速", wt["max_wheel_speed_rad_s"], "rad/s",
                 wt["candidate_rated_speed_rad_s"], "INFO", f"{wt['max_wheel_speed_rpm']:.2f} rpm"),
        _csv_row("附着", "四驱最大附着爬坡度", adh["max_grade_deg"], "deg", None, "INFO", "tanθmax=μ-Crr，未计风阻/加速"),
        _csv_row("附着", "坡道总附着力", adh["total_adhesion_on_grade_n"], "N", None, "INFO", f"坡道总法向力{adh['total_normal_on_grade_n']:.3f} N"),
        _csv_row("附着", "控制场景前轴载荷", adh["governing_front_axle_n"], "N", None, "INFO", "上坡加速前轴减载"),
        _csv_row("附着", "控制场景单轮附着扭矩", adh["governing_wheel_adhesion_torque_nm"], "N·m", None, "INFO", "按最小轴单轮法向载荷×μ×r"),
        _csv_row("附着", "平路附着极限加速度", adh["max_flat_accel_traction_m_s2"], "m/s²", None, "INFO", "(μ-Crr)g"),
        _csv_row("倾覆", "静态纵向倾覆角", tip["longitudinal_tip_angle_deg"], "deg", None, "INFO", "atan(L/2h)"),
        _csv_row("倾覆", "静态横向倾覆角", tip["lateral_tip_angle_deg"], "deg", None, "INFO", "atan(T/2h)"),
        _csv_row("倾覆", "最小倾覆角相对需求坡度裕度", tip["slope_margin_to_min_tip_deg"], "deg", None, "INFO", f"需求坡度{res['inputs']['slope_deg']:g}°"),
        _csv_row("倾覆", "静态侧倾因子SSF", tip["static_side_rollover_factor_ssf"], "1", None, "INFO", "T/(2h)"),
        _csv_row("倾覆", "平路纵向倾覆阈值加速度", tip["longitudinal_accel_tip_flat_m_s2"], "m/s²", None, "INFO", "gL/(2h)"),
        _csv_row("倾覆", "坡道纵向倾覆阈值加速度", tip["longitudinal_accel_tip_on_slope_m_s2"], "m/s²", None, "INFO", "g[(L/2h)cosθ-sinθ]"),
        _csv_row("倾覆", "坡道横向倾覆阈值加速度", tip["lateral_accel_tip_on_slope_m_s2"], "m/s²", None, "INFO", "g(T/2h)cosθ"),
        _csv_row("倾覆", "质心纵向投影距支撑边界", tip["cg_longitudinal_projection_margin_m"], "m", None, "INFO", "L/2-h·tanθ"),
        _csv_row("执行器", "选型最不利单角法向载荷", act["worst_corner_load_n"], "N", None, "INFO", "15°坡+纵向/横向设计加速度，等侧倾刚度"),
        _csv_row("执行器", "单缸需求推力", act["required_force_per_actuator_n"], "N", None, "INFO", "最不利角载荷×运动比/(cos安装角×连杆效率)"),
        _csv_row("执行器", "单缸设计推力（含裕度）", act["design_force_per_actuator_n"], "N", act["candidate_rated_force_n"], "INFO", f"候选额定{act['candidate_rated_force_n']:g} N"),
        _csv_row("执行器", "有效行程", act["usable_stroke_m"] * 1000.0, "mm", None, "INFO", f"给定{act['stroke_min_mm']:g}-{act['stroke_max_mm']:g} mm"),
        _csv_row("执行器", "设计速度", act["design_speed_m_s"], "m/s", act["candidate_rated_speed_m_s"], "INFO", "有效行程/动作时间"),
        _csv_row("执行器", "单缸机械功率", act["mech_power_per_actuator_w"], "W", None, "INFO", "推力×速度"),
        _csv_row("执行器", "单缸母线电功率", act["bus_power_per_actuator_w"], "W", None, "INFO", "机械功率/电机驱动器效率"),
        _csv_row("执行器", "四缸并发母线功率", act["bus_power_total_w"], "W", None, "INFO", "峰值并发假设"),
    ])
    for ch in p5["channels"]:
        for load in ch["loads"]:
            rows.append(_csv_row("5V电源", f"{ch['name']} / {load['name']} 电流", load["current_a"], "A",
                                 None, "INFO", f"class={load['class']}，仅低压"))
        rows.append(_csv_row("5V电源", f"{ch['name']} 合计电流", ch["total_current_a"], "A",
                             ch["max_current_a"], "INFO", f"单路限值{ch['max_current_a']:g} A"))
    rows.extend([
        _csv_row("5V电源", "双路合计5V电流", p5["total_5v_current_a"], "A", p5["combined_output_limit_a"], "INFO", "仅低压负载"),
        _csv_row("5V电源", "5V直流功率", p5["total_5v_dc_power_w"], "W", None, "INFO", f"{p5['voltage_v']:g} V×总电流"),
        _csv_row("5V电源", "5V转换器12V侧输入功率", p5["input_power_w"], "W", None, "INFO", f"效率{p5['converter_efficiency']:g}"),
    ])
    peak = res["peak"]
    rows.extend([
        _csv_row("电源预算", "峰值并发总母线功率（负载侧）", peak["total_bus_power_w"], "W", None, "INFO", peak["definition"]),
        _csv_row("电源预算", "主驱支路母线功率", peak["traction_bus_power_w"], "W", None, "INFO",
                 f"机械{peak['traction_mech_power_w']:.2f} W + 铜损{peak['traction_copper_loss_w']:.2f} W，含驱动效率"),
        _csv_row("电源预算", "执行器支路母线功率", peak["actuator_bus_power_w"], "W", None, "INFO", "四缸并发"),
        _csv_row("电源预算", "主控板输入功率", res["branch_powers_w"]["logic_main"], "W", None, "INFO", "P1"),
        _csv_row("电源预算", "逻辑支路输入总功率", peak["logic_bus_power_w"], "W", None, "INFO", "P1 + P2"),
        _csv_row("电源预算", "主驱所需母线电压", peak["motor_required_bus_voltage_v"], "V", None, "INFO", "Ke·ω+I·R+驱动器压降，设计转矩/最高速"),
    ])
    for key in REQUIRED_BRANCHES:
        br = data["wiring"]["branches"][key]
        rows.append(_csv_row("线路", f"{br['label']} 往返电阻", res["branch_resistances_ohm"][key], "Ω", None, "INFO",
                             f"ρ=20°C，长度{br['cable_length_m']} m，截面{br['cross_section_mm2']} mm²"))
    for label, text in (("nominal", "标称12V"), ("low_voltage", "低压极限10.5V")):
        op = res["operating_points"][label]
        rows.extend([
            _csv_row("电源预算", f"{text} 电池端母线电压", op["bus_voltage_v"], "V", op["source_voltage_v"], "INFO", "含干线压降"),
            _csv_row("电源预算", f"{text} 电池电流", op["battery_current_a"], "A", None, "INFO", "峰值并发，恒功率负载"),
            _csv_row("线压降", f"{text} 干线压降", op["main_drop_v"], "V", None, "INFO", f"{op['main_drop_percent']:.3f}%"),
            _csv_row("线压降", f"{text} 全部线路损耗", op["total_wire_loss_w"], "W", None, "INFO", "干线+三条支路I²R"),
        ])
        for key in LOAD_BRANCHES:
            b = op["branches"][key]
            lbl = data["wiring"]["branches"][key]["label"]
            rows.append(_csv_row("电源预算", f"{text} {lbl} 支路功率", b["power_w"], "W", None, "INFO", "负载侧恒功率"))
            rows.append(_csv_row("线压降", f"{text} {lbl} 电流", b["current_a"], "A", None, "INFO", f"负载端{b['load_voltage_v']:.3f} V"))
            rows.append(_csv_row("线压降", f"{text} {lbl} 压降", b["drop_v"], "V", None, "INFO", f"{b['drop_percent']:.3f}%"))
            rows.append(_csv_row("低电压", f"{text} {lbl} 负载端电压", b["load_voltage_v"], "V",
                                 peak["min_load_voltage_requirements_v"][key], "INFO", "最低需求见检查表"))
    en = res["energy"]
    for seg in en["segments"]:
        rows.append(_csv_row("能量", f"{seg['name']} 总能量", seg["total_energy_wh"], "Wh", None, "INFO",
                             f"驱动{seg['drive_energy_wh']:.4f} Wh + 执行器{seg['actuator_energy_wh']:.4f} Wh + 逻辑{seg['logic_energy_wh']:.4f} Wh；{seg['note']}"))
    rows.extend([
        _csv_row("能量", "任务总能量", en["total_energy_wh"], "Wh", None, "INFO", f"总时长{en['total_duration_s']:.1f} s"),
        _csv_row("能量", "主驱/执行器/逻辑能量", en["drive_energy_wh"], "Wh", None, "INFO",
                 f"主驱{en['drive_energy_wh']:.4f} Wh，执行器{en['actuator_energy_wh']:.4f} Wh，逻辑{en['logic_energy_wh']:.4f} Wh"),
        _csv_row("能量", "含裕度所需能量", en["required_with_margin_wh"], "Wh", en["battery_usable_energy_wh"], "INFO",
                 f"能量裕度{en['energy_margin_fraction']:g}，电池可用{en['battery_usable_energy_wh']:.2f} Wh"),
        _csv_row("电池", "所需电池容量（含裕度/DoD）", en["required_capacity_ah"], "Ah", en["battery_capacity_ah"], "INFO",
                 f"电池标称{en['battery_capacity_ah']:g} Ah"),
        _csv_row("电池", "任务平均母线电流", en["average_bus_current_a"], "A", data["battery"]["continuous_discharge_a"], "INFO",
                 "按标称12V"),
        _csv_row("低电压", "电池负载端低压截止", res["inputs"]["bus_low_voltage_limit_v"], "V", None, "INFO", "低压极限计算所用母线源电压"),
    ])
    for chk in res["checks"]:
        rows.append(_csv_row("检查/" + chk["category"], chk["item"], chk["value"], chk["unit"],
                             chk["limit"], chk["status"],
                             f"{chk['operator']}；{chk['note']}"))
    return rows


def write_outputs(data, out_dir):
    """Compute and write CSV/JSON outputs; returns compute result."""
    res = compute(data)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rows = build_rows(data, res)
    csv_path = out / "results.csv"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["category", "item", "value", "unit", "limit", "status", "note"])
        writer.writeheader()
        writer.writerows(rows)
    with (out / "results.json").open("w", encoding="utf-8") as fh:
        json.dump({"assumptions": data, "results": res}, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    return res


def load_assumptions(path=None):
    path = Path(path) if path is not None else DEFAULT_ASSUMPTIONS
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def main(argv=None):
    parser = argparse.ArgumentParser(description="整车动力学选型与12V电源预算")
    parser.add_argument("--assumptions", default=str(DEFAULT_ASSUMPTIONS))
    parser.add_argument("--out", default=str(HERE))
    args = parser.parse_args(argv)
    try:
        data = load_assumptions(args.assumptions)
        res = write_outputs(data, args.out)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    s = res["summary"]
    print(f"写出结果到 {Path(args.out).resolve()}")
    print(f"检查: PASS={s['checks_passed']} FAIL={s['checks_failed']} 警告={s['warnings_count']}")
    return 0 if s["all_checks_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
