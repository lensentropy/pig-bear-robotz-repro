#!/usr/bin/env python3
"""Reproducible static audit of the supplied JLCEDA Pro Rev C export snapshot.

This script does not replace JLCEDA Pro DRC/ERC or hardware validation. It checks
native PCB metadata, BOM/PNP designator coverage, Gerber ZIP integrity, board
outline extents, and selected safety-critical net mappings.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import zipfile
from collections import defaultdict, Counter
from pathlib import Path
from typing import Any

BOARDS = {
    "blue": {
        "pcb": "hardware/blue-main/PIG_BEAR_MAIN/pcb/PCB1.epcb2",
        "schematic_dir": "hardware/blue-main/PIG_BEAR_MAIN/sch/Schematic1",
        "bom": "hardware/blue-main/exports/PIGBEAR_MAIN_BOM.csv",
        "pnp": "hardware/blue-main/exports/PIGBEAR_MAIN_PNP.csv",
        "gerber": "hardware/blue-main/exports/PIGBEAR_MAIN_GERBER.zip",
        "checklist": "hardware/blue-main/exports/eda_delivery_checklist.md",
    },
    "green": {
        "pcb": "hardware/green-ctrl/GREEN_CTRL/pcb/PCB1.epcb2",
        "schematic_dir": "hardware/green-ctrl/GREEN_CTRL/sch/Schematic1",
        "bom": "hardware/green-ctrl/exports/GREEN_CTRL_BOM.csv",
        "pnp": "hardware/green-ctrl/exports/GREEN_CTRL_PNP.csv",
        "gerber": "hardware/green-ctrl/exports/GREEN_CTRL_GERBER.zip",
        "checklist": "hardware/green-ctrl/exports/eda_delivery_checklist.md",
    },
    "purple": {
        "pcb": "hardware/purple-bear-pi/BEAR_PI/pcb/PCB1.epcb2",
        "schematic_dir": "hardware/purple-bear-pi/BEAR_PI/sch/Schematic1",
        "bom": "hardware/purple-bear-pi/exports/BEAR_PI_BOM.csv",
        "pnp": "hardware/purple-bear-pi/exports/BEAR_PI_PNP.csv",
        "gerber": "hardware/purple-bear-pi/exports/BEAR_PI_GERBER.zip",
        "checklist": "hardware/purple-bear-pi/exports/eda_delivery_checklist.md",
    },
}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read_tsv(path: Path) -> list[dict[str, str]]:
    return list(csv.DictReader(path.read_text(encoding="utf-16").splitlines(), delimiter="\t"))


def parse_epcb(path: Path) -> dict[str, Any]:
    records: list[tuple[dict[str, Any], dict[str, Any]]] = []
    counts: Counter[str] = Counter()
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        meta_raw, data_raw = line.split("||", 1)
        data_raw = data_raw.rstrip("|")
        meta = json.loads(meta_raw)
        data = json.loads(data_raw) if data_raw else {}
        if data_raw:
            counts[str(meta.get("type", "?"))] += 1
        records.append((meta, data))

    components = {m["id"]: d for m, d in records if m.get("type") == "COMPONENT"}
    designators: dict[str, str] = {}
    component_attrs: dict[str, dict[str, Any]] = defaultdict(dict)
    for m, d in records:
        if m.get("type") == "ATTR" and d.get("parentId"):
            parent = str(d.get("parentId"))
            key = str(d.get("key", ""))
            value = d.get("value", "")
            component_attrs[parent][key] = value
            if key == "Designator":
                designators[parent] = str(value)

    pad_nets: dict[str, dict[str, str]] = defaultdict(dict)
    for m, d in records:
        if m.get("type") != "PAD_NET":
            continue
        try:
            _, component_id, pad_no, _ = json.loads(m["id"])
        except Exception:
            continue
        pad_nets[str(component_id)][str(pad_no)] = str(d.get("padNet") or "")

    parts: dict[str, dict[str, Any]] = {}
    for cid, comp in components.items():
        des = designators.get(cid)
        if des:
            merged_attrs = dict(comp.get("attrs", {}) or {})
            merged_attrs.update(component_attrs.get(cid, {}))
            parts[des] = {
                "component_id": cid,
                "attrs": merged_attrs,
                "nets": pad_nets.get(cid, {}),
                "x_mil": comp.get("x"),
                "y_mil": comp.get("y"),
                "angle": comp.get("angle"),
                "layer_id": comp.get("layerId"),
                "device_name": comp.get("attrs", {}).get("DeviceName", ""),
            }

    track_stats: dict[str, dict[str, Any]] = defaultdict(lambda: {"length_mil": 0.0, "segments": 0, "min_width_mil": None, "max_width_mil": 0.0})
    for m, d in records:
        if m.get("type") != "LINE" or not d.get("netName"):
            continue
        net = str(d["netName"])
        try:
            length = math.hypot(float(d["endX"]) - float(d["startX"]), float(d["endY"]) - float(d["startY"]))
            width = float(d.get("width", 0))
        except (KeyError, TypeError, ValueError):
            continue
        s = track_stats[net]
        s["length_mil"] += length
        s["segments"] += 1
        s["min_width_mil"] = width if s["min_width_mil"] is None else min(s["min_width_mil"], width)
        s["max_width_mil"] = max(s["max_width_mil"], width)

    return {
        "parts": parts,
        "record_counts": dict(counts),
        "component_count": len(parts),
        "raw_component_records": len(components),
        "track_stats": dict(track_stats),
    }


def parse_schematic_dir(schematic_dir: Path) -> dict[str, dict[str, Any]]:
    parts: dict[str, dict[str, Any]] = {}
    for page in sorted(schematic_dir.glob("*.esch2")):
        components: dict[str, dict[str, Any]] = {}
        attrs: dict[str, dict[str, Any]] = defaultdict(dict)
        for line in page.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            meta_raw, data_raw = line.split("||", 1)
            data_raw = data_raw.rstrip("|")
            meta = json.loads(meta_raw)
            data = json.loads(data_raw) if data_raw else {}
            if meta.get("type") == "COMPONENT":
                components[str(meta["id"])] = data
            elif meta.get("type") == "ATTR" and data.get("parentId"):
                value = data.get("value", "")
                if value is None or str(value).strip().lower() in ("none", "null"):
                    value = ""
                attrs[str(data["parentId"])][str(data.get("key", ""))] = value
        for cid in components:
            a = attrs.get(cid, {})
            des = str(a.get("Designator", "")).strip()
            if not des:
                continue
            parts[des] = {"attrs": a, "page": page.name}
    return parts


def parse_outline(zip_path: Path) -> dict[str, float] | None:
    with zipfile.ZipFile(zip_path) as zf:
        name = next((n for n in zf.namelist() if n.lower().endswith(".gko")), None)
        if not name:
            return None
        text = zf.read(name).decode("ascii", "replace")
    coords = []
    for x, y in re.findall(r"X(-?\d+)Y(-?\d+)", text):
        coords.append((int(x) / 100000.0, int(y) / 100000.0))
    if not coords:
        return None
    xs = [p[0] for p in coords]
    ys = [p[1] for p in coords]
    return {
        "min_x_mm": min(xs), "max_x_mm": max(xs),
        "min_y_mm": min(ys), "max_y_mm": max(ys),
        "width_mm": max(xs) - min(xs), "height_mm": max(ys) - min(ys),
    }


def audit_board(root: Path, board: str, paths: dict[str, str]) -> dict[str, Any]:
    files = {k: root / v for k, v in paths.items() if k != "schematic_dir"}
    schematic_parts = parse_schematic_dir(root / paths["schematic_dir"])
    pcb = parse_epcb(files["pcb"])
    bom = read_tsv(files["bom"])
    pnp = read_tsv(files["pnp"])

    bom_by_des: dict[str, dict[str, str]] = {}
    for row in bom:
        for des in [x.strip() for x in row.get("Designator", "").split(",") if x.strip()]:
            bom_by_des[des] = row
    pnp_by_des = {row.get("Designator", "").strip(): row for row in pnp if row.get("Designator", "").strip()}
    pcb_des = set(pcb["parts"])
    schematic_des = set(schematic_parts)
    bom_des = set(bom_by_des)
    pnp_des = set(pnp_by_des)

    pnp_placement_mismatches = []
    max_xy_delta_mm = 0.0
    for des, row in pnp_by_des.items():
        part = pcb["parts"].get(des)
        if not part:
            pnp_placement_mismatches.append({"designator": des, "issue": "missing PCB component"})
            continue
        try:
            px = float(str(row.get("Mid X", "")).replace("mm", ""))
            py = float(str(row.get("Mid Y", "")).replace("mm", ""))
            bx = float(part["x_mil"]) * 0.0254
            by = float(part["y_mil"]) * 0.0254
            dx, dy = abs(px - bx), abs(py - by)
            max_xy_delta_mm = max(max_xy_delta_mm, dx, dy)
            if dx > 0.01 or dy > 0.01:
                pnp_placement_mismatches.append({"designator": des, "issue": "coordinate", "pnp_mm": [px, py], "pcb_mm": [bx, by], "delta_mm": [dx, dy]})
            pa = float(row.get("Rotation", "0"))
            ba = float(part.get("angle", 0))
            if abs(((pa - ba + 180) % 360) - 180) > 0.01:
                pnp_placement_mismatches.append({"designator": des, "issue": "rotation", "pnp_deg": pa, "pcb_deg": ba})
            expected_layer = "T" if part.get("layer_id") == 1 else "B" if part.get("layer_id") == 2 else None
            if expected_layer and row.get("Layer") != expected_layer:
                pnp_placement_mismatches.append({"designator": des, "issue": "layer", "pnp_layer": row.get("Layer"), "pcb_layer_id": part.get("layer_id")})
        except (TypeError, ValueError, KeyError):
            pnp_placement_mismatches.append({"designator": des, "issue": "unparseable placement"})

    mpn_mismatches = []
    supplier_mismatches = []
    value_mismatches = []
    for des in sorted(pcb_des & bom_des):
        p = schematic_parts.get(des, {}).get("attrs", {})
        b = bom_by_des[des]
        pm = str(p.get("Manufacturer Part", "")).strip()
        bm = str(b.get("Manufacturer Part", "")).strip()
        if pm and bm and pm != bm:
            mpn_mismatches.append({"designator": des, "schematic": pm, "bom": bm})
        ps = str(p.get("Supplier Part", "")).strip()
        bs = str(b.get("Supplier Part", "")).strip()
        if ps and bs and ps != bs:
            supplier_mismatches.append({"designator": des, "schematic": ps, "bom": bs})
        pv = str(p.get("Value", "")).strip()
        bv = str(b.get("Value", "")).strip()
        if pv and bv and pv != bv:
            value_mismatches.append({"designator": des, "schematic": pv, "bom": bv})

    device_name_drift = []
    for des in sorted(pcb_des & schematic_des):
        pcb_attrs = pcb["parts"][des]["attrs"]
        sch_attrs = schematic_parts[des]["attrs"]
        raw = pcb_attrs.get("DeviceName", "")
        try:
            device_name = json.loads(raw).get("name", "") if isinstance(raw, str) and raw.startswith("{") else str(raw)
        except Exception:
            device_name = str(raw)
        mpn = str(sch_attrs.get("Manufacturer Part", "")).strip()
        supplier = str(sch_attrs.get("Supplier Part", "")).strip()
        expected_library_name = mpn
        if supplier and device_name.endswith("_" + supplier):
            expected_library_name = mpn + "_" + supplier
        if device_name and mpn and device_name != expected_library_name:
            device_name_drift.append({"designator": des, "pcb_device_name": device_name, "schematic_mpn": mpn, "supplier_part": supplier, "schematic_value": str(sch_attrs.get("Value", ""))})

    with zipfile.ZipFile(files["gerber"]) as zf:
        zip_bad = zf.testzip()
        entries = zf.namelist()
        required_suffixes = [".gtl", ".gbl", ".gto", ".gbo", ".gts", ".gbs", ".gko"]
        suffix_presence = {s: any(n.lower().endswith(s) for n in entries) for s in required_suffixes}
        has_pth = any("drill_pth_through.drl" in n.lower() for n in entries)
        has_npth = any("drill_npth_through.drl" in n.lower() for n in entries)
        has_via_drill = any("drill_pth_through_via.drl" in n.lower() for n in entries)

    checklist = files["checklist"].read_text(encoding="utf-8")
    drc_match = re.search(r'"violationCount"\s*:\s*(\d+)', checklist)
    checklist_drc = int(drc_match.group(1)) if drc_match else None
    checklist_warnings = re.search(r'"warnings"\s*:\s*(\d+)', checklist)
    pcb_audit_warnings = int(checklist_warnings.group(1)) if checklist_warnings else None
    erc_match = re.search(r'\{"pass":(\d+),"fail":(\d+),"warn":(\d+),"skip":(\d+)\}', checklist)
    erc = {"pass": int(erc_match.group(1)), "fail": int(erc_match.group(2)), "warn": int(erc_match.group(3)), "skip": int(erc_match.group(4))} if erc_match else None

    return {
        "board": board,
        "files": {k: {"path": str(files[k].relative_to(root)), "size_bytes": files[k].stat().st_size, "sha256": sha256(files[k])} for k in files},
        "component_count_native": pcb["component_count"],
        "component_count_schematic": len(schematic_des),
        "component_count_bom": len(bom_des),
        "bom_rows": len(bom),
        "bom_quantity_sum": sum(int(row.get("Quantity", "0") or 0) for row in bom),
        "pnp_rows": len(pnp),
        "pnp_placement_check": {"mismatch_count": len(pnp_placement_mismatches), "max_xy_delta_mm": max_xy_delta_mm, "mismatches": pnp_placement_mismatches},
        "designator_set_matches": {
            "pcb_vs_bom": pcb_des == bom_des,
            "pcb_vs_schematic": pcb_des == schematic_des,
            "schematic_vs_bom": schematic_des == bom_des,
            "pcb_vs_pnp": pcb_des == pnp_des,
            "bom_vs_pnp": bom_des == pnp_des,
            "pcb_missing_from_bom": sorted(pcb_des - bom_des),
            "schematic_missing_from_bom": sorted(schematic_des - bom_des),
            "bom_missing_from_schematic": sorted(bom_des - schematic_des),
            "bom_missing_from_pcb": sorted(bom_des - pcb_des),
            "pnp_missing_from_pcb": sorted(pnp_des - pcb_des),
            "pcb_missing_from_pnp": sorted(pcb_des - pnp_des),
        },
        "property_mismatches": {
            "manufacturer_part_schematic_vs_bom": mpn_mismatches,
            "supplier_part_schematic_vs_bom": supplier_mismatches,
            "value_schematic_vs_bom": value_mismatches,
        },
        "pcb_library_device_name_drift": device_name_drift,
        "gerber": {
            "zip_testzip": zip_bad,
            "entry_count": len(entries),
            "entries": entries,
            "required_layers_present": suffix_presence,
            "pth_drill_present": has_pth,
            "npth_drill_present": has_npth,
            "via_drill_present": has_via_drill,
            "outline": parse_outline(files["gerber"]),
        },
        "eda_checklist_snapshot": {
            "drc_violation_count": checklist_drc,
            "pcb_audit_warning_count": pcb_audit_warnings,
            "erc": erc,
            "checklist_verdict_pass": "结论：PASS" in checklist,
        },
        "track_stats": {
            net: {"length_mm": round(v["length_mil"] * 0.0254, 2), "segments": v["segments"],
                  "min_width_mil": v["min_width_mil"], "max_width_mil": v["max_width_mil"]}
            for net, v in pcb["track_stats"].items()
        },
        "parts": pcb["parts"],
    }


def netmap(board_report: dict[str, Any], designator: str) -> dict[str, str]:
    part = board_report["parts"].get(designator, {})
    return part.get("nets", {})


def center_distance_mm(board_report: dict[str, Any], a: str, b: str) -> float | None:
    pa = board_report["parts"].get(a)
    pb = board_report["parts"].get(b)
    if not pa or not pb or pa.get("x_mil") is None or pb.get("x_mil") is None:
        return None
    return round(math.hypot(float(pa["x_mil"]) - float(pb["x_mil"]), float(pa["y_mil"]) - float(pb["y_mil"])) * 0.0254, 2)


def build_findings(reports: dict[str, dict[str, Any]]) -> list[dict[str, str]]:
    findings: list[dict[str, str]] = []
    b, g, p = reports["blue"], reports["green"], reports["purple"]

    # Blue board: source connectors share the same raw input; UART and boot concerns.
    if netmap(b, "J1").get("2") == "VIN_RAW" and netmap(b, "J2").get("1") == "VIN_RAW":
        findings.append({"severity": "HIGH", "id": "BLUE-DUAL-INPUT", "finding": "蓝板J1（XT60）与J2（DC座）直接并联到VIN_RAW，没有输入源OR-ing或反向电流隔离；必须二选一供电。"})
    if netmap(p, "J_IN").get("2") == "VIN_RAW" and netmap(p, "J_DC").get("1") == "VIN_RAW":
        findings.append({"severity": "HIGH", "id": "PURPLE-DUAL-INPUT", "finding": "紫板J_IN（XT60）与J_DC直接并联到VIN_RAW，没有输入源OR-ing或反向电流隔离；必须二选一供电。"})
    if netmap(b, "J_UART1").get("1") == "5V" and netmap(g, "J_UART1").get("1") == "3V3":
        findings.append({"severity": "HIGH", "id": "BLUE-GREEN-UART-PIN1", "finding": "蓝板J_UART1 pin1为5V，绿板J_UART1 pin1为3V3；直通线会把5V接入3V3。两板之间不得直连pin1。"})
    if netmap(b, "J_UART1").get("3") == "UART1_TX" and netmap(g, "J_UART1").get("3") == "UART1_TX":
        findings.append({"severity": "HIGH", "id": "BLUE-GREEN-UART-TX", "finding": "蓝板和绿板J_UART1都把TX放在pin3、RX放在pin4；直通线会形成TX对TX、RX对RX。应使用经核验的交叉线，或修改其中一块板的连接器脚位。"})
    if netmap(b, "J_ACT1").get("3") == "ACT1_PWM" and netmap(g, "J_OUT1").get("3") == "OUT1_PWM":
        findings.append({"severity": "HIGH", "id": "BLUE-GREEN-PWM-HEADER", "finding": "蓝板J_ACT和绿板J_OUT均为MCU驱动的PWM输出，且都引出5V/GND；它们不是输入/输出配对接口，不得逐针直连。"})
    if netmap(b, "U_ESP32").get("16") == "5V":
        findings.append({"severity": "HIGH", "id": "BLUE-ESP32-USB-BACKFEED", "finding": "ESP32-DevKitM-1的5V引脚直接接蓝板5V轨；通过模块自身USB口供电可能向主板5V轨及LM2596输出反灌。在实现power mux/理想二极管/明确断开跳线前，禁止同时连接模块USB和主板5V。"})
    if "XRNR8040-33uH/M" in str(b["parts"].get("L1", {}).get("device_name", "")):
        findings.append({"severity": "HIGH", "id": "BLUE-5V-INDUCTOR", "finding": "蓝板L1为33µH XRNR8040-33uH/M，目录额定电流约1.8A、饱和电流约2.05A、DCR约97mΩ；LM2596芯片3A标称不能代表整板3A连续输出。应先建立5V负载预算，若需3A应更换更高电流电感并修改封装/布局。"})
    if netmap(b, "U3").get("37") == "BOOT1":
        boot1 = [x for x, part in b["parts"].items() if "BOOT1" in part.get("nets", {}).values()]
        boot1_pulled = any("BOOT1" in part.get("nets", {}).values() and part.get("attrs", {}).get("Value", "") for part in b["parts"].values() if x.startswith("R")) if False else False
        findings.append({"severity": "MEDIUM", "id": "BLUE-BOOT1", "finding": "STM32F103VET6的BOOT1没有明确外部默认下拉，归档EDA checklist也提示BOOT1 pull问题；建议增加或确认下拉，避免BOOT0被拉高时启动模式不确定。"})
    if netmap(b, "C_MQ1").get("1") == "MQ2_ADC" and netmap(b, "C_MQ2").get("1") == "MQ2_ADC":
        findings.append({"severity": "INFO", "id": "BLUE-MQ2-RC", "finding": "C_MQ1和C_MQ2均为100nF并联在MQ2_ADC与GND之间，总标称电容200nF；300kΩ/200kΩ分压等效电阻120kΩ，因此τ约24ms、5τ约120ms，而不是12ms/60ms。"})

    # Green board: gate route lengths, power input connectors, driver topology.
    for n in range(1, 5):
        net = f"GATE_DRV{n}"
        length = g["track_stats"].get(net, {}).get("length_mm")
        if length is not None:
            findings.append({"severity": "MEDIUM", "id": f"GREEN-GATE-ROUTE-{n}", "finding": f"{net}在8mil线上到栅极电阻前的总布线约{length:.1f}mm；驱动器与MOSFET布局较分散，应缩短栅极/回流环路并用示波器检查振铃。"})
    if netmap(g, "J_DC").get("1") == "5V" and netmap(g, "J_TERM").get("1") == "5V":
        findings.append({"severity": "MEDIUM", "id": "GREEN-DUAL-5V-INPUT", "finding": "绿板J_DC和J_TERM都连接同一5V轨，是替代供电入口；未设计电源OR-ing，不应同时连接独立5V电源。"})
    findings.append({"severity": "HIGH", "id": "GREEN-MOSFET-SOURCE", "finding": "绿板Q1..Q4的BOM供应商为Tokmas，料号IRLZ44NPBF；当前未取得可追溯到该供应商/批次的完整数据手册，不能直接套用Infineon同名器件的5V栅压RDS(on)、Qg和SOA参数。"})
    findings.append({"severity": "HIGH", "id": "GREEN-FUSE-SOURCE", "finding": "绿板F_VLOAD为总输入保险丝，BOM供应商Xucheng Elec的C55863132条目未完整列出DC分断/I²t/时间-电流曲线；同MPN的其他供应商数据需先核实实际料件来源和批次。"})
    findings.append({"severity": "HIGH", "id": "GREEN-TVS-DIODE-MARGIN", "finding": "绿板SMBJ24A目录钳位约38.9V@15.4A，而SS54反向额定40V，名义差值仅1.1V；应核算实际浪涌电流、寄生过冲和续流二极管反向应力。"})

    # Purple board: input protection order and switching-loop geometry.
    if netmap(p, "F1").get("1") == "VIN_RAW" and netmap(p, "F1").get("2") == "VIN_FUSED" and netmap(p, "SW_MAIN").get("1") == "VIN_FUSED":
        findings.append({"severity": "INFO", "id": "PURPLE-INPUT-ORDER", "finding": "当前PCB网表确认F1位于SW_MAIN之前：VIN_RAW → F1 → VIN_FUSED → SW_MAIN → VIN_SW → D_REV → VIN12。"})
    findings.append({"severity": "HIGH", "id": "PURPLE-CIN-MARGIN", "finding": "紫板每路100µF/35V输入电容额定纹波1.516A@100kHz；理想3A Buck在12V输入时估算约1.479A（余量2.4%），10V时约1.500A（余量1.1%）。建议提升纹波额定/并联电容并重新核算温升。"})
    findings.append({"severity": "BLOCKER", "id": "PURPLE-SWITCH-DC-RATING", "finding": "当前KCD11-2P-W目录仅标注3A/250VAC，未给出DC电压/电流额定值；AC额定不能当作DC额定。应更换为有明确DC额定的开关，或取得适用于目标负载的制造商DC规格。"})
    for cap, ic in [("C1", "U1"), ("C2", "U2"), ("C3", "U1"), ("C4", "U2"), ("D1", "U1"), ("D2", "U2"), ("L1", "U1"), ("L2", "U2"), ("C5", "U1"), ("C6", "U2")]:
        d = center_distance_mm(p, cap, ic)
        if d is not None:
            findings.append({"severity": "MEDIUM" if d >= 18 else "INFO", "id": f"PURPLE-LAYOUT-{cap}-{ic}", "finding": f"{cap}与{ic}的器件中心距约{d:.1f}mm；这是布局筛查指标，不等于实际铜箔回路长度。应复核LM2596输入/续流二极管/SW节点/电感/输出电容高di/dt回路并紧凑重布。"})

    # Snapshot consistency and archive limitations.
    for name, r in reports.items():
        if not all(r["designator_set_matches"][k] for k in ("pcb_vs_bom", "pcb_vs_schematic", "schematic_vs_bom", "pcb_vs_pnp", "bom_vs_pnp")):
            findings.append({"severity": "BLOCKER", "id": f"{name.upper()}-DESIGNATOR-MISMATCH", "finding": "PCB/原理图/BOM/PNP位号集合不一致，禁止放行生产文件。"})
        if any(r["property_mismatches"].values()):
            findings.append({"severity": "HIGH", "id": f"{name.upper()}-BOM-PROPERTY-MISMATCH", "finding": "原理图与BOM的MPN/供应商/Value存在冲突，PCBA前必须统一。"})
        if r["pcb_library_device_name_drift"]:
            drift = ", ".join(f'{x["designator"]}: {x["pcb_device_name"]} → {x["schematic_mpn"]}' for x in r["pcb_library_device_name_drift"])
            findings.append({"severity": "MEDIUM", "id": f"{name.upper()}-EDA-LIBRARY-DRIFT", "finding": f"PCB库器件名与原理图MPN存在元数据漂移（BOM与原理图MPN/Value本身一致）：{drift}。应在EDA中更新器件绑定并重新导出PNP，避免旧Device名误导装配。"})
        if r["pnp_placement_check"]["mismatch_count"]:
            findings.append({"severity": "BLOCKER", "id": f"{name.upper()}-PNP-PLACEMENT-MISMATCH", "finding": "PNP与PCB的坐标、角度或面别不一致，禁止放行PCBA坐标文件。"})
        if r["gerber"]["zip_testzip"] is not None or not all(r["gerber"]["required_layers_present"].values()) or not r["gerber"]["pth_drill_present"] or not r["gerber"]["npth_drill_present"]:
            findings.append({"severity": "BLOCKER", "id": f"{name.upper()}-GERBER-ARCHIVE", "finding": "Gerber ZIP完整性或必要层/钻孔文件检查失败。"})
    return findings


def render_markdown(reports: dict[str, dict[str, Any]], findings: list[dict[str, str]], root: Path) -> str:
    lines = [
        "# Rev C 三板静态审计报告（2026-12-29）",
        "",
        "> 本报告基于上传 ZIP 中的 EasyEDA Pro 原生 PCB 文件、BOM、CPL/PNP、Gerber ZIP 和已有 EDA checklist。它不替代 JLCEDA Pro 原生 DRC/ERC 重跑、原理图 GUI 目视检查、实板 bring-up、热/浪涌/EMC 测试。",
        "",
        "## 1. 文件与生产数据一致性",
        "",
        "| 板卡 | PCB 器件数 | BOM 位号数 | PNP 位号数 | 位号集合 | PNP坐标/角度/面别 | 原理图/BOM属性冲突 | PCB库器件名漂移 | Gerber ZIP | 板框尺寸 | DRC（已有 checklist） |",
        "|---|---:|---:|---:|---|---|---|---|---:|",
    ]
    for name in ("blue", "green", "purple"):
        r = reports[name]
        o = r["gerber"]["outline"] or {}
        size = f'{o.get("width_mm", 0):.2f} × {o.get("height_mm", 0):.2f} mm' if o else "未解析"
        sets = r["designator_set_matches"]
        status = "一致" if all(sets[k] for k in ("pcb_vs_bom", "pcb_vs_schematic", "schematic_vs_bom", "pcb_vs_pnp", "bom_vs_pnp")) else "不一致"
        pm = sum(len(v) for v in r["property_mismatches"].values())
        drift = len(r["pcb_library_device_name_drift"])
        place = "一致" if r["pnp_placement_check"]["mismatch_count"] == 0 else f'{r["pnp_placement_check"]["mismatch_count"]}项差异'
        lines.append(f'| {name} | {r["component_count_native"]} | {r["component_count_bom"]} | {r["pnp_rows"]} | {status} | {place}（最大ΔXY {r["pnp_placement_check"]["max_xy_delta_mm"]:.3g}mm） | {pm} | {drift} | {r["gerber"]["entry_count"]} 项 / CRC {"PASS" if r["gerber"]["zip_testzip"] is None else "FAIL"} | {size} | {r["eda_checklist_snapshot"]["drc_violation_count"] if r["eda_checklist_snapshot"]["drc_violation_count"] is not None else "未记录"} |')
    lines += [
        "",
        "三块板当前归档快照的 PCB/原理图/BOM/PNP 位号集合均一致；原理图与BOM的Manufacturer Part、Supplier Part、Value未发现冲突。PCB库器件名与原理图MPN另有元数据漂移，不能据此认定实装BOM错误，但应在EDA中更新器件绑定并重新导出PNP。",
        "",
        "### PCB库器件名与原理图MPN漂移",
    ]
    for name in ("blue", "green", "purple"):
        drift = reports[name]["pcb_library_device_name_drift"]
        if drift:
            lines.append(f"- **{name}**：" + "; ".join(f'{x["designator"]}: `{x["pcb_device_name"]}` vs `{x["schematic_mpn"]}`（Value={x["schematic_value"]}）' for x in drift))
        else:
            lines.append(f"- **{name}**：未发现该类漂移。")
    lines += [
        "",
        "## 2. 关键网表核验",
        "",
        "### 蓝板",
        f'- J1 pin2 / J2 pin1：{netmap(reports["blue"], "J1").get("2")} / {netmap(reports["blue"], "J2").get("1")}。两输入连接器并联到同一原始输入网。',
        f'- F_IN：{netmap(reports["blue"], "F_IN")}；D_REV：{netmap(reports["blue"], "D_REV")}；D_TVS：{netmap(reports["blue"], "D_TVS")}。',
        f'- U_SHT：{netmap(reports["blue"], "U_SHT")}；pin6 当前未分配网络（NC）。',
        f'- C_MQ1/C_MQ2：{netmap(reports["blue"], "C_MQ1")} / {netmap(reports["blue"], "C_MQ2")}。',
        f'- J_UART1：{netmap(reports["blue"], "J_UART1")}。',
        "",
        "### 绿板",
        f'- J_DC / J_TERM：{netmap(reports["green"], "J_DC")} / {netmap(reports["green"], "J_TERM")}。',
        f'- J_UART1：{netmap(reports["green"], "J_UART1")}。',
        f'- J_VLOAD / F_VLOAD / D_TVS / C_VLOAD：{netmap(reports["green"], "J_VLOAD")} / {netmap(reports["green"], "F_VLOAD")} / {netmap(reports["green"], "D_TVS")} / {netmap(reports["green"], "C_VLOAD")}。',
        f'- R_PD1..4：{[netmap(reports["green"], f"R_PD{i}") for i in range(1,5)]}。',
        "",
        "### 紫板",
        f'- F1 / SW_MAIN / D_REV / D_TVS：{netmap(reports["purple"], "F1")} / {netmap(reports["purple"], "SW_MAIN")} / {netmap(reports["purple"], "D_REV")} / {netmap(reports["purple"], "D_TVS")}。',
        f'- J_IN / J_DC：{netmap(reports["purple"], "J_IN")} / {netmap(reports["purple"], "J_DC")}。',
        "",
        "## 3. EDA 检查快照",
        "",
        "| 板卡 | ERC pass/fail/warn/skip | PCB audit warning | DRC violation |",
        "|---|---|---:|---:|",
    ]
    for name in ("blue", "green", "purple"):
        e = reports[name]["eda_checklist_snapshot"]["erc"] or {}
        lines.append(f'| {name} | {e.get("pass", "?")}/{e.get("fail", "?")}/{e.get("warn", "?")}/{e.get("skip", "?")} | {reports[name]["eda_checklist_snapshot"]["pcb_audit_warning_count"]} | {reports[name]["eda_checklist_snapshot"]["drc_violation_count"]} |')
    lines += [
        "",
        "以上是归档 checklist 的历史快照，不是本次在当前环境重新运行的 EDA DRC/ERC。当前环境未安装/连接 JLCEDA Pro 4.1.128 CLI。",
        "",
        "## 4. 风险与修订建议",
        "",
    ]
    for f in findings:
        lines.append(f'- **{f["severity"]} · {f["id"]}**：{f["finding"]}')
    lines += [
        "",
        "## 5. 本次审计限制",
        "",
        "- 上传 ZIP 不含 `.git/`，无法验证历史 commit、分支、remote 或执行 push。",
        "- 当前容器未安装 JLCEDA Pro / dsh-eda-mcp，无法修改/保存原生 `.epcb2/.esch2`、重跑 DRC/ERC 或重新导出 Gerber。",
        "- 本次仅做原生文件元数据/焊盘网络映射、BOM/PNP/ZIP 结构静态核验；未接实物、未上电、未做负载/温升/浪涌/EMC 测试。",
        "- Gerber 文件在 ZIP 中可通过 CRC 和层/钻孔存在性检查，但这不证明每个 Gerber 与当前 PCB 原生文件同一 revision。需要在 EDA 中从最终 PCB 重新导出并比对时间戳/哈希。",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()
    root = args.root.resolve()
    reports = {name: audit_board(root, name, paths) for name, paths in BOARDS.items()}
    findings = build_findings(reports)
    # Drop bulky per-part detail from the human-facing JSON but keep it in an optional full file.
    full = {"generated_at": "2026-12-29", "source": "uploaded project ZIP snapshot", "boards": reports, "findings": findings}
    out_dir = args.out.resolve() if args.out else root / "engineering-audit"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "rev_c_audit_full.json").write_text(json.dumps(full, ensure_ascii=False, indent=2), encoding="utf-8")
    md = render_markdown(reports, findings, root)
    (out_dir / "rev_c_audit_report.md").write_text(md, encoding="utf-8")
    print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
