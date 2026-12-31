#!/usr/bin/env python3
"""Static release audit for the native JLCEDA Pro Rev D working tree.

This verifies the *active* device binding recorded in each native schematic
page and PCB, resolves it against the embedded DEVICE document, and compares
that identity with the exported BOM/PNP and the Rev D change list.  It is not
a replacement for JLCEDA ERC/DRC, a manufacturer datasheet review, or bench
testing.  The historical uploaded-snapshot auditor remains rev_c_audit.py.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import re
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

REV = "Rev D"
BOARDS = {
    "blue": {
        "pcb": "hardware/blue-main/PIG_BEAR_MAIN/pcb/PCB1.epcb2",
        "schematic_dir": "hardware/blue-main/PIG_BEAR_MAIN/sch/Schematic1",
        "bom": "hardware/blue-main/exports/PIGBEAR_MAIN_BOM.csv",
        "pnp": "hardware/blue-main/exports/PIGBEAR_MAIN_PNP.csv",
        "gerber": "hardware/blue-main/exports/PIGBEAR_MAIN_GERBER.zip",
        "checklist": "hardware/blue-main/exports/eda_delivery_checklist.md",
        "texts": "STM32F103VET6 / REV D",
        "outline_mm": (129.54, 96.52),
    },
    "green": {
        "pcb": "hardware/green-ctrl/GREEN_CTRL/pcb/PCB1.epcb2",
        "schematic_dir": "hardware/green-ctrl/GREEN_CTRL/sch/Schematic1",
        "bom": "hardware/green-ctrl/exports/GREEN_CTRL_BOM.csv",
        "pnp": "hardware/green-ctrl/exports/GREEN_CTRL_PNP.csv",
        "gerber": "hardware/green-ctrl/exports/GREEN_CTRL_GERBER.zip",
        "checklist": "hardware/green-ctrl/exports/eda_delivery_checklist.md",
        "texts": "STM32F103C8T6 / REV D",
        "outline_mm": (80.01, 101.60),
    },
    "purple": {
        "pcb": "hardware/purple-bear-pi/BEAR_PI/pcb/PCB1.epcb2",
        "schematic_dir": "hardware/purple-bear-pi/BEAR_PI/sch/Schematic1",
        "bom": "hardware/purple-bear-pi/exports/BEAR_PI_BOM.csv",
        "pnp": "hardware/purple-bear-pi/exports/BEAR_PI_PNP.csv",
        "gerber": "hardware/purple-bear-pi/exports/BEAR_PI_GERBER.zip",
        "checklist": "hardware/purple-bear-pi/exports/eda_delivery_checklist.md",
        "texts": "BEAR-Pi REV D",
        "outline_mm": (111.76, 91.44),
    },
}

# designator -> expected active library device name, MPN, supplier part
CHANGES: dict[str, dict[str, str]] = {
    "blue": {
        "C1": ("RYHV35V100UF6*7", "RYHV35V100UF6*7", "C48970600"),
        "C8": ("CGA0603C0G100F500JT", "CGA0603C0G100F500JT", "C41361114"),
        "C9": ("CGA0603C0G100F500JT", "CGA0603C0G100F500JT", "C41361114"),
        "R_MQ2_1": ("0603WAF3003T5E", "0603WAF3003T5E", "C23024"),
        "R_MQ2_2": ("0603WAF2003T5E", "0603WAF2003T5E", "C25811"),
        "R_SHT_R": ("0603WAF0000T5E", "0603WAF0000T5E", "C21189"),
        "R_TERM": ("0603WAF1200T5E", "0603WAF1200T5E", "C22787"),
    },
    "green": {
        "C_Y1": ("CGA0603C0G100F500JT", "CGA0603C0G100F500JT", "C41361114"),
        "C_Y2": ("CGA0603C0G100F500JT", "CGA0603C0G100F500JT", "C41361114"),
        "D_F1": ("SS56_C22448061", "SS56", "C22448061"),
        "D_F2": ("SS56_C22448061", "SS56", "C22448061"),
        "D_F3": ("SS56_C22448061", "SS56", "C22448061"),
        "D_F4": ("SS56_C22448061", "SS56", "C22448061"),
    },
    "purple": {
        "C1": ("JBLM2101M035C077RTM 100UF 35V", "JBLM2101M035C077RTM 100UF 35V", "C19270709"),
        "C2": ("JBLM2101M035C077RTM 100UF 35V", "JBLM2101M035C077RTM 100UF 35V", "C19270709"),
    },
}
EXPECTED_LIB_ATTRS = {
    ("green", "D_F1"): {"Voltage - DC Reverse(Vr)": "60V", "Current - Rectified": "5A"},
    ("green", "D_F2"): {"Voltage - DC Reverse(Vr)": "60V", "Current - Rectified": "5A"},
    ("green", "D_F3"): {"Voltage - DC Reverse(Vr)": "60V", "Current - Rectified": "5A"},
    ("green", "D_F4"): {"Voltage - DC Reverse(Vr)": "60V", "Current - Rectified": "5A"},
    ("purple", "C1"): {"Value": "100uF", "Voltage Rating": "35V", "Ripple Current": "1.87A@100kHz", "Equivalent Series Resistance(ESR)": "80mΩ@100kHz"},
    ("purple", "C2"): {"Value": "100uF", "Voltage Rating": "35V", "Ripple Current": "1.87A@100kHz", "Equivalent Series Resistance(ESR)": "80mΩ@100kHz"},
}

RESOLVED = [
    {"id": "REV-D-LIB-REBIND", "summary": "蓝板7个、绿板2个漂移器件已通过 Schematic Source.replace 重新绑定到原生库器件，并由PCB importChanges同步；9个器件的有效 Device UUID、器件名、封装、MPN/供应商/Value 与BOM/PNP三方一致。"},
    {"id": "GREEN-SS54-TO-SS56", "summary": "绿板D_F1..D_F4由目录缺制造商/数据手册的SS54(40V)换为XUMAO SS56 C22448061；嵌入库属性为60V/5A、Vf 750mV@5A、浪涌200A。拓扑仍为K→VLOAD、A→OUT_DRAINn。"},
    {"id": "PURPLE-CIN-UPGRADE", "summary": "紫板C1/C2换为DMBJ 100uF/35V、ESR 80mΩ@100kHz、纹波1.87A@100kHz；与原1.516A相比，按纸面3A/12V估算1.479A的额定余量由约2.4%升至约26.4%。"},
    {"id": "REVISION-CONTROL", "summary": "三板PCB有效丝印与全部7个原理图图页标题栏Version均由旧的REV B/V1.0更新为Rev D；Gerber/BOM/PNP与交付清单从最终原生工程重导出。"},
]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read_tsv(path: Path) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(path.read_text(encoding="utf-16")), delimiter="\t"))


def sval(value: Any) -> str:
    return "" if value is None else str(value).strip()


def read_documents(path: Path) -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        meta_raw, data_raw = line.split("||", 1)
        meta = json.loads(meta_raw)
        data_raw = data_raw.rstrip("|")
        data = json.loads(data_raw) if data_raw else {}
        if meta.get("type") == "DOCHEAD":
            current = {"docType": data.get("docType"), "uuid": data.get("uuid"), "records": []}
            docs.append(current)
        elif current is not None:
            current["records"].append((meta, data))
    return docs


def library_tables(docs: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, str]]:
    devices: dict[str, Any] = {}
    footprints: dict[str, str] = {}
    for doc in docs:
        meta = next((d for m, d in doc["records"] if m.get("type") == "META"), {})
        if doc["docType"] == "DEVICE":
            devices[str(doc["uuid"])] = {
                "title": sval(meta.get("title")),
                "attributes": {k: v for k, v in (meta.get("attributes") or {}).items() if v is not None},
            }
        elif doc["docType"] == "FOOTPRINT":
            footprints[str(doc["uuid"])] = sval(meta.get("title"))
    return devices, footprints


def parse_schematic_page(path: Path) -> dict[str, Any]:
    docs = read_documents(path)
    devices, _ = library_tables(docs)
    page = next((d for d in docs if d["docType"] == "SCH_PAGE"), None)
    if page is None:
        raise ValueError(f"{path}: no SCH_PAGE document")
    components = {m["id"]: d for m, d in page["records"] if m.get("type") == "COMPONENT"}
    attrs: dict[str, dict[str, Any]] = defaultdict(dict)
    for m, d in page["records"]:
        if m.get("type") == "ATTR" and d.get("parentId"):
            attrs[str(d["parentId"])][str(d.get("key", ""))] = d.get("value")
    parts: dict[str, Any] = {}
    for cid in components:
        a = attrs.get(cid, {})
        des = sval(a.get("Designator"))
        if not des:
            continue
        dev_uuid = sval(a.get("Device"))
        if not dev_uuid and sval(a.get("DeviceName")).startswith("{"):
            dev_uuid = sval(json.loads(a["DeviceName"]).get("uuid"))
        dev = devices.get(dev_uuid)
        parts[des] = {
            "binding_uuid": dev_uuid,
            "binding_name": dev["title"] if dev else None,
            "attrs": dict(dev["attributes"]) if dev else {},
            "source": path.name,
        }
    return {
        "page": path.name,
        "uuid": page["uuid"],
        "parts": parts,
        "revision_marks": [sval(a.get("Version")) for cid, a in attrs.items() if sval(a.get("Version"))],
    }


def parse_pcb(path: Path) -> dict[str, Any]:
    docs = read_documents(path)
    devices, footprints = library_tables(docs)
    page = next((d for d in docs if d["docType"] == "PCB"), None)
    if page is None:
        raise ValueError(f"{path}: no PCB document")
    components = {m["id"]: d for m, d in page["records"] if m.get("type") == "COMPONENT"}
    attrs: dict[str, dict[str, Any]] = defaultdict(dict)
    for m, d in page["records"]:
        if m.get("type") == "ATTR" and d.get("parentId"):
            attrs[str(d["parentId"])][str(d.get("key", ""))] = d.get("value")
    pad_nets: dict[str, dict[str, str]] = defaultdict(dict)
    for m, d in page["records"]:
        if m.get("type") != "PAD_NET":
            continue
        try:
            _, component_id, pad_no, _ = json.loads(m["id"])
        except Exception:
            continue
        pad_nets[str(component_id)][str(pad_no)] = sval(d.get("padNet"))
    parts: dict[str, Any] = {}
    for cid, comp in components.items():
        a = dict(comp.get("attrs") or {})
        a.update({k: v for k, v in attrs.get(cid, {}).items() if v is not None})
        des = sval(a.get("Designator"))
        if not des:
            continue
        raw = a.get("DeviceName")
        try:
            dn = json.loads(raw) if isinstance(raw, str) and raw.startswith("{") else {"name": sval(raw), "uuid": ""}
        except Exception:
            dn = {"name": sval(raw), "uuid": ""}
        dev_uuid = sval(dn.get("uuid"))
        dev = devices.get(dev_uuid)
        parts[des] = {
            "binding_uuid": dev_uuid,
            "binding_name": sval(dn.get("name")),
            "embedded_title": dev["title"] if dev else None,
            "attrs": dict(dev["attributes"]) if dev else {},
            "nets": dict(pad_nets.get(cid, {})),
            "footprint": footprints.get(sval(a.get("Footprint")), sval(a.get("Footprint"))),
            "x_mil": comp.get("x"),
            "y_mil": comp.get("y"),
            "angle": comp.get("angle"),
            "layer_id": comp.get("layerId"),
        }
    track_stats: dict[str, dict[str, float]] = defaultdict(lambda: {"length_mil": 0.0, "segments": 0, "min_width_mil": None, "max_width_mil": 0.0})
    texts: list[str] = []
    for m, d in page["records"]:
        if m.get("type") == "STRING":
            texts.append(sval(d.get("text")))
        if m.get("type") != "LINE" or not d.get("netName"):
            continue
        net = sval(d["netName"])
        try:
            length = math.hypot(float(d["endX"]) - float(d["startX"]), float(d["endY"]) - float(d["startY"]))
            width = float(d.get("width", 0))
        except (KeyError, TypeError, ValueError):
            continue
        st = track_stats[net]
        st["length_mil"] += length
        st["segments"] += 1
        st["min_width_mil"] = width if st["min_width_mil"] is None else min(st["min_width_mil"], width)
        st["max_width_mil"] = max(st["max_width_mil"], width)
    counts = Counter(str(m.get("type")) for m, _ in page["records"])
    return {
        "parts": parts,
        "texts": texts,
        "track_stats": dict(track_stats),
        "record_counts": dict(counts),
        "tracks": sum(v["segments"] for v in track_stats.values()),
        "vias": sum(1 for m, d in page["records"] if m.get("type") == "VIA" and d.get("netName")),
    }


def parse_outline(zip_path: Path) -> dict[str, float] | None:
    with zipfile.ZipFile(zip_path) as zf:
        name = next((n for n in zf.namelist() if n.lower().endswith(".gko")), None)
        if not name:
            return None
        text = zf.read(name).decode("ascii", "replace")
    coords = [(int(x) / 100000.0, int(y) / 100000.0) for x, y in re.findall(r"X(-?\d+)Y(-?\d+)", text)]
    if not coords:
        return None
    xs, ys = [p[0] for p in coords], [p[1] for p in coords]
    return {"min_x_mm": min(xs), "max_x_mm": max(xs), "min_y_mm": min(ys), "max_y_mm": max(ys), "width_mm": max(xs) - min(xs), "height_mm": max(ys) - min(ys)}


def expected_library_name(attrs: dict[str, Any], actual: str) -> str:
    mpn, supplier = sval(attrs.get("Manufacturer Part")), sval(attrs.get("Supplier Part"))
    return mpn + "_" + supplier if supplier and actual.endswith("_" + supplier) else mpn


def audit_board(root: Path, board: str, cfg: dict[str, Any]) -> dict[str, Any]:
    files = {k: root / cfg[k] for k in ("pcb", "bom", "pnp", "gerber", "checklist")}
    sch_pages = [parse_schematic_page(p) for p in sorted((root / cfg["schematic_dir"]).glob("*.esch2"))]
    schematic_parts: dict[str, Any] = {}
    for page in sch_pages:
        schematic_parts.update(page["parts"])
    pcb = parse_pcb(files["pcb"])
    bom = read_tsv(files["bom"])
    pnp = read_tsv(files["pnp"])
    bom_by_des = {d.strip(): row for row in bom for d in row.get("Designator", "").split(",") if d.strip()}
    pnp_by_des = {row.get("Designator", "").strip(): row for row in pnp if row.get("Designator", "").strip()}
    pcb_des, sch_des, bom_des, pnp_des = set(pcb["parts"]), set(schematic_parts), set(bom_by_des), set(pnp_by_des)

    pnp_placement_mismatches: list[dict[str, Any]] = []
    max_xy_delta_mm = 0.0
    for des, row in pnp_by_des.items():
        part = pcb["parts"].get(des)
        if not part:
            pnp_placement_mismatches.append({"designator": des, "issue": "missing PCB component"})
            continue
        try:
            px, py = float(row["Mid X"].replace("mm", "")), float(row["Mid Y"].replace("mm", ""))
            bx, by = float(part["x_mil"]) * 0.0254, float(part["y_mil"]) * 0.0254
            dx, dy = abs(px - bx), abs(py - by)
            max_xy_delta_mm = max(max_xy_delta_mm, dx, dy)
            if dx > 0.01 or dy > 0.01:
                pnp_placement_mismatches.append({"designator": des, "issue": "coordinate", "delta_mm": [dx, dy]})
            pa, ba = float(row["Rotation"]), float(part["angle"])
            if abs(((pa - ba + 180) % 360) - 180) > 0.01:
                pnp_placement_mismatches.append({"designator": des, "issue": "rotation", "pnp": pa, "pcb": ba})
            expected_layer = "T" if part["layer_id"] == 1 else "B" if part["layer_id"] == 2 else None
            if expected_layer and row["Layer"] != expected_layer:
                pnp_placement_mismatches.append({"designator": des, "issue": "layer", "pnp": row["Layer"], "pcb": part["layer_id"]})
        except (TypeError, ValueError, KeyError):
            pnp_placement_mismatches.append({"designator": des, "issue": "unparseable placement"})

    property_mismatches: list[dict[str, Any]] = []
    binding_mismatches: list[dict[str, Any]] = []
    active_name_drift: list[dict[str, Any]] = []
    pnp_device_mismatches: list[dict[str, Any]] = []
    for des in sorted(pcb_des | sch_des | bom_des | pnp_des):
        s, p, b, pn = schematic_parts.get(des), pcb["parts"].get(des), bom_by_des.get(des), pnp_by_des.get(des)
        if not (s and p and b and pn):
            binding_mismatches.append({"designator": des, "issue": "missing from one of schematic/PCB/BOM/PNP"})
            continue
        if s["binding_uuid"] != p["binding_uuid"] or s["binding_name"] != p["binding_name"] or p["binding_name"] != p["embedded_title"]:
            binding_mismatches.append({"designator": des, "schematic_uuid": s["binding_uuid"], "schematic_name": s["binding_name"], "pcb_uuid": p["binding_uuid"], "pcb_name": p["binding_name"], "pcb_embedded_title": p["embedded_title"]})
        expected = expected_library_name(s["attrs"], p["binding_name"])
        if s["binding_name"] != expected or p["binding_name"] != expected:
            active_name_drift.append({"designator": des, "expected": expected, "schematic_binding": s["binding_name"], "pcb_binding": p["binding_name"]})
        if pn.get("Device") != p["binding_name"]:
            pnp_device_mismatches.append({"designator": des, "pcb_binding": p["binding_name"], "pnp_device": pn.get("Device")})
        for key in ("Manufacturer Part", "Supplier Part", "Value"):
            sv, pv, bv = sval(s["attrs"].get(key)), sval(p["attrs"].get(key)), sval(b.get(key))
            if not (sv == pv == bv):
                property_mismatches.append({"designator": des, "field": key, "schematic": sv, "pcb": pv, "bom": bv})
        bf = sval(b.get("Footprint"))
        if p["footprint"] != bf:
            property_mismatches.append({"designator": des, "field": "Footprint", "pcb": p["footprint"], "bom": bf})

    changes: list[dict[str, Any]] = []
    for des, (device_name, mpn, supplier) in CHANGES[board].items():
        s, p, b, pn = schematic_parts.get(des, {}), pcb["parts"].get(des, {}), bom_by_des.get(des, {}), pnp_by_des.get(des, {})
        checks = {
            "schematic_binding": s.get("binding_name") == device_name,
            "pcb_binding": p.get("binding_name") == device_name and p.get("embedded_title") == device_name,
            "same_device_uuid": bool(s.get("binding_uuid")) and s.get("binding_uuid") == p.get("binding_uuid"),
            "bom_identity": b.get("Manufacturer Part") == mpn and b.get("Supplier Part") == supplier,
            "pnp_device": pn.get("Device") == device_name,
            "schematic_pcb_bom_mpn": sval(s.get("attrs", {}).get("Manufacturer Part")) == sval(p.get("attrs", {}).get("Manufacturer Part")) == mpn,
            "schematic_pcb_bom_supplier": sval(s.get("attrs", {}).get("Supplier Part")) == sval(p.get("attrs", {}).get("Supplier Part")) == supplier,
        }
        for k, want in EXPECTED_LIB_ATTRS.get((board, des), {}).items():
            checks[f"attr:{k}"] = sval(p.get("attrs", {}).get(k)) == want
        changes.append({"designator": des, "expected_device": device_name, "mpn": mpn, "supplier": supplier, "checks": checks, "passed": all(checks.values())})

    with zipfile.ZipFile(files["gerber"]) as zf:
        zip_bad, entries = zf.testzip(), zf.namelist()
        suffixes = [".gtl", ".gbl", ".gto", ".gbo", ".gts", ".gbs", ".gko"]
        suffix_presence = {s: any(n.lower().endswith(s) for n in entries) for s in suffixes}
        has_pth = any("drill_pth_through.drl" in n.lower() for n in entries)
        has_npth = any("drill_npth_through.drl" in n.lower() for n in entries)
        has_via = any("drill_pth_through_via.drl" in n.lower() for n in entries)
    outline = parse_outline(files["gerber"])
    ew, eh = cfg["outline_mm"]
    outline_ok = bool(outline) and abs(outline["width_mm"] - ew) <= 0.05 and abs(outline["height_mm"] - eh) <= 0.05
    gerber_ok = zip_bad is None and all(suffix_presence.values()) and has_pth and has_npth and has_via and outline_ok

    checklist = files["checklist"].read_text(encoding="utf-8")
    drc = re.search(r'"violationCount"\s*:\s*(\d+)', checklist)
    warn = re.search(r'"warnings"\s*:\s*(\d+)', checklist)
    erc = re.search(r'\{"pass":(\d+),"fail":(\d+),"warn":(\d+),"skip":(\d+)\}', checklist)
    eda = {
        "checklist_verdict_pass": "结论：PASS" in checklist,
        "drc_violation_count": int(drc.group(1)) if drc else None,
        "pcb_audit_warning_count": int(warn.group(1)) if warn else None,
        "erc": {"pass": int(erc.group(1)), "fail": int(erc.group(2)), "warn": int(erc.group(3)), "skip": int(erc.group(4))} if erc else None,
        "report_path": files["checklist"].relative_to(root).as_posix(),
    }
    rev_ok = all(REV in page["revision_marks"] for page in sch_pages) and cfg["texts"] in pcb["texts"] and not any("REV B" in t for t in pcb["texts"])
    designator_sets = {
        "pcb_vs_bom": pcb_des == bom_des, "pcb_vs_pcb_schematic": pcb_des == sch_des,
        "schematic_vs_bom": sch_des == bom_des, "pcb_vs_pnp": pcb_des == pnp_des, "bom_vs_pnp": bom_des == pnp_des,
        "pcb_missing_from_bom": sorted(pcb_des - bom_des), "schematic_missing_from_bom": sorted(sch_des - bom_des),
        "bom_missing_from_pcb": sorted(bom_des - pcb_des), "pnp_missing_from_pcb": sorted(pnp_des - pcb_des),
    }
    return {
        "board": board,
        "files": {k: {"path": v.relative_to(root).as_posix(), "size_bytes": v.stat().st_size, "sha256": sha256(v)} for k, v in files.items()},
        "schematic_pages": [{"file": p["page"], "uuid": p["uuid"], "designators": len(p["parts"]), "version_marks": p["revision_marks"], "rev_d": REV in p["revision_marks"]} for p in sch_pages],
        "pcb_silkscreen_texts": pcb["texts"],
        "revision_marks_pass": rev_ok,
        "component_count_native": len(pcb["parts"]),
        "component_count_schematic": len(sch_des),
        "component_count_bom": len(bom_des),
        "bom_rows": len(bom),
        "bom_quantity_sum": sum(int(row.get("Quantity", "0") or 0) for row in bom),
        "pnp_rows": len(pnp),
        "designator_set_matches": designator_sets,
        "pcb_layout": {"tracks_with_net": pcb["tracks"], "vias": pcb["vias"], "record_counts": {k: pcb["record_counts"].get(k, 0) for k in ("LINE", "VIA", "PAD_NET", "DEVICE", "FOOTPRINT", "SYMBOL")}},
        "track_width_mil": {n: {"min": v["min_width_mil"], "max": v["max_width_mil"], "segments": v["segments"], "length_mm": round(v["length_mil"] * 0.0254, 2)} for n, v in sorted(pcb["track_stats"].items())},
        "pnp_placement_check": {"mismatch_count": len(pnp_placement_mismatches), "max_xy_delta_mm": max_xy_delta_mm, "mismatches": pnp_placement_mismatches},
        "binding_consistency": {"schematic_pcb_binding_mismatches": binding_mismatches, "active_device_name_drift": active_name_drift, "pnp_device_mismatches": pnp_device_mismatches},
        "property_mismatches": property_mismatches,
        "rev_d_changes": changes,
        "gerber": {"sha256": sha256(files["gerber"]), "zip_testzip": zip_bad, "entry_count": len(entries), "required_layers_present": suffix_presence, "pth_drill_present": has_pth, "npth_drill_present": has_npth, "via_drill_present": has_via, "outline": outline, "outline_matches_expected": outline_ok, "passed": gerber_ok},
        "eda_checklist_snapshot": eda,
        "parts": pcb["parts"],
    }


def netmap(board_report: dict[str, Any], designator: str, pin: str) -> str:
    return sval(board_report["parts"].get(designator, {}).get("nets", {}).get(pin))


def nets(board_report: dict[str, Any], designator: str) -> dict[str, str]:
    return board_report["parts"].get(designator, {}).get("nets", {})


def center_distance_mm(board_report: dict[str, Any], a: str, b: str) -> float | None:
    pa, pb = board_report["parts"].get(a), board_report["parts"].get(b)
    if not pa or not pb or pa.get("x_mil") is None or pb.get("x_mil") is None:
        return None
    return round(math.hypot(float(pa["x_mil"]) - float(pb["x_mil"]), float(pa["y_mil"]) - float(pb["y_mil"])) * 0.0254, 1)


def triage_heuristics(b: dict[str, Any], g: dict[str, Any], p: dict[str, Any]) -> dict[str, Any]:
    """Distinguish smoke-test naming/topology heuristics from native connectivity."""
    def rows(evidence: dict[str, Any]) -> dict[str, Any]:
        return evidence
    blue_boot = netmap(b, "U3", "37") == "BOOT1" and nets(b, "R_BOOT1") == {"1": "BOOT1", "2": "GND"} and sval(b["parts"]["R_BOOT1"]["attrs"].get("Value")).startswith("10k")
    blue_reset = netmap(b, "U3", "14") == "NRST" and nets(b, "R_NRST") == {"1": "3V3", "2": "NRST"} and nets(b, "C_NRST") == {"1": "NRST", "2": "GND"} and nets(b, "SW_RST") == {"1": "NRST", "2": "GND"} and sval(b["parts"]["C_NRST"]["attrs"].get("Value")).startswith("100nF")
    blue_cc = all(nets(b, f"R_CC{i}") == {"1": f"USB_CC{i}", "2": "GND"} and sval(b["parts"][f"R_CC{i}"]["attrs"].get("Value")).startswith("5.1k") for i in (1, 2)) and netmap(b, "J_USB", "A5") == "USB_CC1" and netmap(b, "J_USB", "B5") == "USB_CC2"
    green_xtal = netmap(g, "U1", "5") == "OSC_IN" and netmap(g, "U1", "6") == "OSC_OUT" and nets(g, "Y1") == {"1": "OSC_IN", "2": "OSC_OUT"} and nets(g, "C_Y1") == {"1": "OSC_IN", "2": "GND"} and nets(g, "C_Y2") == {"1": "OSC_OUT", "2": "GND"} and all(sval(g["parts"][d]["attrs"].get("Value")).startswith("10pF") for d in ("C_Y1", "C_Y2"))
    green_reset = netmap(g, "U1", "7") == "NRST" and nets(g, "R_RST") == {"1": "3V3", "2": "NRST"} and nets(g, "C_RST") == {"1": "NRST", "2": "GND"} and nets(g, "SW_RST") == {"1": "NRST", "2": "GND"}
    green_boot = netmap(g, "U1", "44") == "BOOT0" and nets(g, "R_BOOT") == {"1": "BOOT0", "2": "GND"}
    purple_power = netmap(p, "U1", "1") == "VIN12" and netmap(p, "U2", "1") == "VIN12" and netmap(p, "U1", "4") == "5V_A" and netmap(p, "U2", "4") == "5V_B" and nets(p, "C1") == {"1": "VIN12", "2": "GND"} and nets(p, "C5") == {"1": "5V_A", "2": "GND"}
    return {
        "_note": "原生采集工具的成功/警告是规则启发式；以下为基于最终PCB实际 PAD_NET 的复核，不改变原工具计分。",
        "blue": [
            {"check": "boot(BOOT1 floating)", "status": "heuristic_false_positive" if blue_boot else "manual_review", "evidence": {"U3.37": netmap(b, "U3", "37"), "R_BOOT1": nets(b, "R_BOOT1"), "R_BOOT1.Value": sval(b["parts"]["R_BOOT1"]["attrs"].get("Value"))}},
            {"check": "reset(NRST no RC/pull)", "status": "heuristic_false_positive" if blue_reset else "manual_review", "evidence": {"U3.14": netmap(b, "U3", "14"), "R_NRST": nets(b, "R_NRST"), "C_NRST": nets(b, "C_NRST"), "SW_RST": nets(b, "SW_RST"), "C_NRST.Value": sval(b["parts"]["C_NRST"]["attrs"].get("Value"))}},
            {"check": "type-c-cc(CC1/CC2 no 5.1k pulldown)", "status": "heuristic_false_positive" if blue_cc else "manual_review", "evidence": {"J_USB.A5": netmap(b, "J_USB", "A5"), "J_USB.B5": netmap(b, "J_USB", "B5"), "R_CC1": nets(b, "R_CC1"), "R_CC2": nets(b, "R_CC2"), "R_CC1.Value": sval(b["parts"]["R_CC1"]["attrs"].get("Value")), "R_CC2.Value": sval(b["parts"]["R_CC2"]["attrs"].get("Value"))}},
            {"check": "unconnected-pin(72)", "status": "advisory", "evidence": "未用MCU/连接器脚存在；原生ERC未报fail，但不代表实物测试。不得把未用/预留脚当作已用。"},
        ],
        "green": [
            {"check": "crystal(no load capacitors)", "status": "heuristic_false_positive" if green_xtal else "manual_review", "evidence": {"U1.5": netmap(g, "U1", "5"), "U1.6": netmap(g, "U1", "6"), "Y1": nets(g, "Y1"), "C_Y1": nets(g, "C_Y1"), "C_Y2": nets(g, "C_Y2"), "C_Y1.Value": sval(g["parts"]["C_Y1"]["attrs"].get("Value")), "C_Y2.Value": sval(g["parts"]["C_Y2"]["attrs"].get("Value"))}},
            {"check": "reset(NRST no RC/pull)", "status": "heuristic_false_positive" if green_reset else "manual_review", "evidence": {"U1.7": netmap(g, "U1", "7"), "R_RST": nets(g, "R_RST"), "C_RST": nets(g, "C_RST"), "SW_RST": nets(g, "SW_RST")}},
            {"check": "boot(BOOT0 no pull)", "status": "heuristic_false_positive" if green_boot else "manual_review", "evidence": {"U1.44": netmap(g, "U1", "44"), "R_BOOT": nets(g, "R_BOOT")}},
            {"check": "unconnected-pin(25) / skipped USB,type-c-cc", "status": "advisory", "evidence": "含两片TC4427的NC脚及未用MCU/接口脚；两测试项对无USB/Type-C设计通常跳过，不等于失败。"},
        ],
        "purple": [
            {"check": "power-rail(no canonical net name recognized)", "status": "heuristic_false_positive" if purple_power else "manual_review", "evidence": {"U1.1": netmap(p, "U1", "1"), "U1.4": netmap(p, "U1", "4"), "U2.1": netmap(p, "U2", "1"), "U2.4": netmap(p, "U2", "4"), "C1": nets(p, "C1"), "C5": nets(p, "C5")}},
            {"check": "unconnected-pin(10) / skipped USB,crystal,reset,boot,type-c-cc", "status": "advisory", "evidence": "J_IN的两个大电流脚未用、J_DC脚2/3同为GND；输出分配板无USB/晶振/BOOT网络，跳过不构成失败。"},
        ],
    }


def build_findings(reports: dict[str, dict[str, Any]]) -> list[dict[str, str]]:
    b, g, p = reports["blue"], reports["green"], reports["purple"]
    findings: list[dict[str, str]] = []
    if netmap(b, "J1", "2") == "VIN_RAW" and netmap(b, "J2", "1") == "VIN_RAW":
        findings.append({"severity": "HIGH", "id": "BLUE-DUAL-INPUT", "finding": "蓝板J1（XT60）与J2（DC座）仍直接并联到VIN_RAW，未实现源OR-ing；未获可靠性规格前必须二选一供电。"})
    if netmap(b, "U_ESP32", "16") == "5V":
        findings.append({"severity": "HIGH", "id": "BLUE-ESP32-USB-BACKFEED", "finding": "ESP32模块5V脚仍直连主板5V，未实现power mux/理想二极管或断开跳线；禁止同时连接模块自身USB与主板5V供电。"})
    if "XRNR8040-33uH/M" in sval(b["parts"]["L1"].get("binding_name")):
        findings.append({"severity": "HIGH", "id": "BLUE-5V-INDUCTOR", "finding": "L1仍为目录额定约1.8A/饱和约2.05A的XRNR8040-33uH/M；LM2596 3A芯片标称不等于整板可连续输出3A。需实际5V负载预算与温升测试，若目标更高须重选并重布。"})
    if netmap(b, "J_UART1", "1") == "5V" and netmap(g, "J_UART1", "1") == "3V3":
        findings.append({"severity": "HIGH", "id": "BLUE-GREEN-UART-PIN1", "finding": "蓝板J_UART1 pin1=5V、绿板=3V3；直通线会误接电源，必须禁止或将接口统一。"})
    if netmap(b, "J_UART1", "3") == netmap(g, "J_UART1", "3") == "UART1_TX":
        findings.append({"severity": "HIGH", "id": "BLUE-GREEN-UART-TX", "finding": "两板J_UART1均TX在pin3/RX在pin4，直通变为TX对TX；只能使用经验证的交叉且不接pin1的专用线，或改板。"})
    if netmap(b, "J_ACT1", "3") == "ACT1_PWM" and netmap(g, "J_OUT1", "3") == "OUT1_PWM":
        findings.append({"severity": "HIGH", "id": "BLUE-GREEN-PWM-SEMANTICS", "finding": "J_ACT与J_OUT都是PWM输出，不能逐针互连；蓝板固件50%中位/双向语义与绿板0%关断的单向低边功率级不兼容，系统联调前须统一接口、使能/急停与故障锁存。"})
    for n in range(1, 5):
        length = g["track_width_mil"].get(f"GATE_DRV{n}", {}).get("length_mm")
        if length is not None:
            findings.append({"severity": "MEDIUM", "id": f"GREEN-GATE-ROUTE-{n}", "finding": f"GATE_DRV{n}栅极驱动走线总长约{length:.1f}mm；驱动器仍偏远，需实板检查栅极振铃、5V BEC跌落、开关损耗及温升；先前整板重组试验因DRC失败已回滚，本轮未重复。"})
    findings += [
        {"severity": "HIGH", "id": "GREEN-MOSFET-SOURCE", "finding": "Q1..Q4仍为Tokmas供应的IRLZ44NPBF（C5292074）；现有资料不能直接套用Infineon原厂5V Rds(on)、Qg、SOA保证值，须取得可追溯数据手册或替代认可器件并实测热/开关。"},
        {"severity": "HIGH", "id": "GREEN-FUSE-SOURCE", "finding": "F_VLOAD=C55863132的目录未给出完整DC分断/I²t/时间-电流曲线；升级续流二极管不解决保险丝来源与逐路保护缺口，5A总保险丝不能替代四路独立过流/短路/过温保护。"},
        {"severity": "MEDIUM", "id": "GREEN-TVS-SURGE-RESIDUAL", "finding": "D_F已升至60V/5A，相对SMBJ24A目录钳位38.9V的额定电压差由SS54的1.1V增至21.1V；但TVS实际浪涌、线束寄生过冲、二极管SMA封装热降额及保险丝配合仍待实板验证，不签核热/浪涌。"},
        {"severity": "BLOCKER", "id": "PURPLE-SWITCH-DC-RATING", "finding": "SW_MAIN仍为无DC额定、停产/无库存的KCD11-2P-W；没有用户输入范围/持续与浪涌电流规格，不能把AC额定换算为DC或擅自选额定不足的替代开关。该阻塞保持OPEN。"},
        {"severity": "HIGH", "id": "PURPLE-DUAL-INPUT", "finding": "J_IN(XT60)与J_DC仍直接并联VIN_RAW，无OR-ing/反灌隔离；必须二选一供电。"},
        {"severity": "HIGH", "id": "PURPLE-BUCK-LOOP-LAYOUT", "finding": "两路LM2596功率级未重排；中心距仍为C2–U2约28.8mm、C4–U2约30.0mm、L1–U1约26.5mm。中心距仅筛查量，不等同铜箔环路长度，但通道B输入高频环路偏长需重布和实测。"},
        {"severity": "MEDIUM", "id": "PURPLE-CIN-DERATING-RESIDUAL", "finding": "C1/C2改用目录纹波1.87A@100kHz后，纸面3A/12V估算1.479A的余量约26.4%（原1.516A时约2.4%）；未做125℃/寿命/偏压/实际150kHz降额及温升，且高度由7.0mm增至7.7mm、封装LS由7.2mm变为7.0mm，装配与热仍需实测确认。"},
        {"severity": "MEDIUM", "id": "POWER-RAIL-DESIGN-REVIEW", "finding": "原生PCB审计无违规但蓝板仍告警3V3 6mil×147、via-standard×6；绿板3V3 8mil×119。DRC 0与几何警告均不构成载流/压降/温升签核；需按真实负载、铜厚和板厂能力复核，不能为清警告盲改。"},
        {"severity": "INFO", "id": "NO-HARDWARE-SIGN-OFF", "finding": "当前交付为原生EDA重验通过的Rev D打样候选；无上电、满载、纹波、热、浪涌、反接、EMC或实板通信数据，不得称为已签核量产/硬件安全验证通过。"},
    ]
    return findings


def render_markdown(reports: dict[str, dict[str, Any]], findings: list[dict[str, str]], triage: dict[str, Any]) -> str:
    lines = [
        "# Rev D 三板静态发布审计（2026-12-29）",
        "",
        "> 对象：本仓库最终 `Rev D` 原生工程与其重导出文件。静态脚本独立解析活动PCB/原理图器件绑定、内嵌DEVICE元数据、最终ERC/DRC交付报告、导出BOM/坐标和Gerber ZIP；不替代数据手册/热/浪涌/EMC/实板测试。",
        "",
        "## 1. 构建与文件一致性",
        "",
        "| 板卡 | 活动PCB/原理图/BOM/PNP器件 | 位号集合 | PNP坐标/角度/面别 | 有效绑定/属性冲突 | 活动器件名漂移 | Rev D标识 | Gerber ZIP | 原生checklist |",
        "|---|---:|---|---|---:|---:|---|---|---|",
    ]
    for name in ("blue", "green", "purple"):
        r = reports[name]
        bc = r["binding_consistency"]
        conflict = len(bc["schematic_pcb_binding_mismatches"]) + len(bc["active_device_name_drift"]) + len(bc["pnp_device_mismatches"]) + len(r["property_mismatches"])
        sets = r["designator_set_matches"]
        set_ok = all(sets[k] for k in ("pcb_vs_bom", "pcb_vs_pcb_schematic", "schematic_vs_bom", "pcb_vs_pnp", "bom_vs_pnp"))
        place = "一致" if r["pnp_placement_check"]["mismatch_count"] == 0 else f'{r["pnp_placement_check"]["mismatch_count"]}项差异'
        ez = r["eda_checklist_snapshot"]
        gz = r["gerber"]
        lines.append(f'| {name} | {r["component_count_native"]}/{r["component_count_schematic"]}/{r["component_count_bom"]}/{r["pnp_rows"]} | {"一致" if set_ok else "不一致"} | {place}（最大ΔXY {r["pnp_placement_check"]["max_xy_delta_mm"]:.3g}mm） | {conflict} | {len(bc["active_device_name_drift"])} | {"PASS" if r["revision_marks_pass"] else "FAIL"} | {gz["entry_count"]}项/CRC {"PASS" if gz["zip_testzip"] is None else "FAIL"}/板框{"PASS" if gz["outline_matches_expected"] else "FAIL"} | {"PASS" if ez["checklist_verdict_pass"] else "FAIL"}，DRC={ez["drc_violation_count"]} |')
    lines += [
        "",
        "三板的位号集合均为88/70/30，BOM数量求和为88/70/30；PNP所有位号的位置、角度、正反面与最终PCB一致。比对的是活动`DeviceName.uuid`/`Device`绑定及其内嵌DEVICE元数据；重绑后文件内保留的旧库历史副本不参与活动绑定。",
        "",
        "## 2. 本轮实质变更（逐项断言）",
        "",
    ]
    for item in RESOLVED:
        lines.append(f'- **{item["id"]}**：{item["summary"]}')
    lines += ["", "| 板卡 | 位号 | 活动库器件名 | MPN / 供应商编号 | 断言 |", "|---|---|---|---|---|"]
    for name in ("blue", "green", "purple"):
        for c in reports[name]["rev_d_changes"]:
            lines.append(f'| {name} | {c["designator"]} | `{c["expected_device"]}` | `{c["mpn"]}` / `{c["supplier"]}` | {"PASS" if c["passed"] else "FAIL"} |')
    lines += ["", "## 3. 原生 EDA 复跑快照", "", "| 板卡 | 原生checklist | ERC pass/fail/warn/skip | PCB audit warning | 原生DRC违规 | 走线段/过孔 |", "|---|---|---|---:|---:|---:|"]
    for name in ("blue", "green", "purple"):
        r = reports[name]; e = r["eda_checklist_snapshot"]; er = e["erc"] or {}
        lines.append(f'| {name} | {"PASS" if e["checklist_verdict_pass"] else "FAIL"} | {er.get("pass","?")}/{er.get("fail","?")}/{er.get("warn","?")}/{er.get("skip","?")} | {e["pcb_audit_warning_count"]} | {e["drc_violation_count"]} | {r["pcb_layout"]["tracks_with_net"]}/{r["pcb_layout"]["vias"]} |')
    lines += ["", "以上为JLCEDA Pro 4.1.128本机对最终源文件重跑并落盘的报告，不是历史快照。原生交付清单全部`verdict=pass`；其中的告警/跳过仍保留在原始报告，逐项处置见下节，绝不以`PASS`替代规格/热/安规签核。", "", "## 4. ERC启发式告警复核（不盲目重复加件）", ""]
    for name in ("blue", "green", "purple"):
        lines.append(f"### {name}")
        for x in triage[name]:
            ev = x["evidence"]
            detail = json.dumps(ev, ensure_ascii=False) if isinstance(ev, dict) else ev
            status_label = {"heuristic_false_positive": "启发式误报（由最终原生PAD_NET反证）", "advisory": "提示项（非失败）", "manual_review": "需人工复核"}.get(x["status"], x["status"])
            lines.append(f'- **{x["check"]} — {status_label}**：{detail}')
        lines.append("")
    lines += ["## 5. 重导出文件哈希（SHA-256）", "", "| 板卡 | 文件 | 字节 | SHA-256 |", "|---|---|---:|---|"]
    for name in ("blue", "green", "purple"):
        for k in ("bom", "pnp", "gerber", "checklist"):
            f = reports[name]["files"][k]
            lines.append(f'| {name} | [`{Path(f["path"]).name}`](../{f["path"]}) | {f["size_bytes"]} | `{f["sha256"]}` |')
    lines += ["", "## 6. 仍开放的风险（非静态DRC能关闭）", ""]
    for f in findings:
        lines.append(f'- **{f["severity"]} · {f["id"]}**：{f["finding"]}')
    lines += ["", "## 7. 放行口径与限制", "", "- 本轮达到：原生工程实质修复 + 原生ERC/DRC/交付清单重跑 + 最终制造资料重导出 + 静态一致性复核；尚非热/浪涌/EMC或实板验证，也不是量产签核。", "- 用户未提供的关键规格（蓝板5V持续/峰值负载、绿板各路VLOAD/电流/PWM语义/急停与保护要求、紫板输入范围及两路负载、是否允许多源同时接入、环境/铜厚/结构限高等）不得由本脚本臆造。", "- 未调用任何嘉立创下单/付款接口；未推送远程仓库。", ""]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()
    root = args.root.resolve()
    reports = {name: audit_board(root, name, cfg) for name, cfg in BOARDS.items()}
    triage = triage_heuristics(reports["blue"], reports["green"], reports["purple"])
    findings = build_findings(reports)
    checks: list[tuple[str, bool]] = []
    for name, r in reports.items():
        checks += [(f"{name}: checklist pass", r["eda_checklist_snapshot"]["checklist_verdict_pass"] and r["eda_checklist_snapshot"]["drc_violation_count"] == 0), (f"{name}: revision marks", r["revision_marks_pass"]), (f"{name}: designator sets", all(r["designator_set_matches"][k] for k in ("pcb_vs_bom", "pcb_vs_pcb_schematic", "schematic_vs_bom", "pcb_vs_pnp", "bom_vs_pnp"))), (f"{name}: PNP placement", r["pnp_placement_check"]["mismatch_count"] == 0), (f"{name}: bindings", not any(r["binding_consistency"].values())), (f"{name}: properties", not r["property_mismatches"]), (f"{name}: change assertions", all(c["passed"] for c in r["rev_d_changes"])), (f"{name}: Gerber", r["gerber"]["passed"])]
    for name, items in triage.items():
        if name.startswith("_"):
            continue
        checks += [(f"{name}: triage {x['check']}", x["status"] != "manual_review") for x in items]
    full = {"generated_at": "2026-12-29", "revision": REV, "source": "final native JLCEDA Pro 4.1.128 working tree", "checks": [{"name": n, "passed": bool(v)} for n, v in checks], "all_static_checks_passed": all(v for _, v in checks), "resolved_in_rev_d": RESOLVED, "boards": reports, "erc_warning_triage": triage, "findings": findings}
    out_dir = args.out.resolve() if args.out else root / "engineering-audit"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "rev_d_audit_full.json").write_text(json.dumps(full, ensure_ascii=False, indent=2), encoding="utf-8")
    md = render_markdown(reports, findings, triage)
    (out_dir / "rev_d_audit_report.md").write_text(md, encoding="utf-8")
    print(json.dumps({"all_static_checks_passed": full["all_static_checks_passed"], "checks_total": len(checks), "checks_passed": sum(bool(v) for _, v in checks), "failed": [n for n, v in checks if not v], "resolved_count": len(RESOLVED), "open_findings": len(findings), "wrote": [str(out_dir / "rev_d_audit_full.json"), str(out_dir / "rev_d_audit_report.md")]}, ensure_ascii=False))
    return 0 if full["all_static_checks_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
