#!/usr/bin/env python3
"""dscheck.py - 只读、独立的 Rev D -> Rev E PCB/原理图/原生网表复核工具。

范围与约束：
* 仅使用 Python 标准库；不联网、不调用嘉立创/任何外部服务。
* 只读 repo/、design/、bd/gd/pd.sch、b/g/p.sch；不写任何文件（仅 stdout）。
* 解析逻辑参考 repo/tools/rev_d_audit.py 的 read_documents / parse_pcb /
  parse_schematic_page 思路，但本脚本独立实现并加强：
  - 逐物理焊盘保留 PAD_NET 记录（不因同号焊盘覆盖）；
  - 对照内嵌 FOOTPRINT 的 PAD 原语核对焊盘编号/元素/网络；
  - 对照 PCB、各页原理图、原生网表三方的活动器件 UUID、封装 UUID/名、
    Unique ID、引脚网络；
  - 允许的唯一计划差异：绿板 J_UART1 pin1=NC、pin3=RX、pin4=TX，
    其余任何网络/焊盘/器件/封装差异均作为未预期差异报告。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

BOARDS = {
    "blue": {
        "label": "蓝板",
        "base": "hardware/blue-main/PIG_BEAR_MAIN",
        "pcb": "pcb/PCB1.epcb2",
        "sch": "sch/Schematic1",
        "baseline_net": "bd.sch",
        "final_net": "b.sch",
    },
    "green": {
        "label": "绿板",
        "base": "hardware/green-ctrl/GREEN_CTRL",
        "pcb": "pcb/PCB1.epcb2",
        "sch": "sch/Schematic1",
        "baseline_net": "gd.sch",
        "final_net": "g.sch",
    },
    "purple": {
        "label": "紫板",
        "base": "hardware/purple-bear-pi/BEAR_PI",
        "pcb": "pcb/PCB1.epcb2",
        "sch": "sch/Schematic1",
        "baseline_net": "pd.sch",
        "final_net": "p.sch",
    },
}
BOARD_ORDER = ("blue", "green", "purple")

# 计划允许且仅允许绿板 J_UART1 的以下脚位网络变化。
EXPECTED_BOARD = "green"
EXPECTED_DES = "J_UART1"
EXPECTED_PINS = {
    "1": {"kind": "nc", "label": "NC", "accepted": set()},
    "3": {"kind": "rx", "label": "RX", "accepted": {"UART1_RX", "RX"}},
    "4": {"kind": "tx", "label": "TX", "accepted": {"UART1_TX", "TX"}},
}
NC_LITERAL_VALUES = {"NC", "N/C", "NO_CONNECT", "NO-CONNECT", "UNCONNECTED"}


class DsCheckError(Exception):
    """Input / parse failure that should be shown without a traceback."""


def sval(value: Any) -> str:
    return "" if value is None else str(value).strip()


def norm_net(value: Any) -> str:
    return sval(value)


def natural_key(text: Any) -> list[Any]:
    return [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", str(text))]


def parse_json_object(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip().startswith("{"):
        try:
            obj = json.loads(value)
            return obj if isinstance(obj, dict) else {}
        except (ValueError, TypeError):
            return {}
    return {}


def field_uuid(value: Any) -> str:
    """Accept UUID string, or JSON/dict with uuid/name field."""
    if isinstance(value, dict):
        return sval(value.get("uuid") or value.get("name"))
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("{"):
            obj = parse_json_object(text)
            return sval(obj.get("uuid") or obj.get("name"))
        return text
    return sval(value)


def is_nc_net(value: Any) -> bool:
    n = norm_net(value).upper()
    return n == "" or n in NC_LITERAL_VALUES or n.startswith("NC_")


def is_literal_nc_name(value: Any) -> bool:
    n = norm_net(value).upper()
    return n != "" and (n in NC_LITERAL_VALUES or n.startswith("NC_"))


def issue(code: str, message: str, **extra: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"code": code, "message": message}
    out.update(extra)
    return out


def relpath(path: Path, start: Path | None = None) -> str:
    start = (start or Path.cwd()).resolve()
    try:
        return path.resolve().relative_to(start).as_posix()
    except ValueError:
        return str(path)


def display_net(value: Any) -> str:
    text = norm_net(value)
    return text if text else "<NC>"


class Reader:
    """Read-only text reader with byte/file usage accounting."""

    def __init__(self) -> None:
        self.files = 0
        self.bytes = 0
        self.paths: list[str] = []

    def read_text(self, path: Path) -> str:
        if not path.is_file():
            raise DsCheckError(f"文件不存在或不是普通文件: {path}")
        try:
            data = path.read_bytes()
        except OSError as exc:
            raise DsCheckError(f"无法读取 {path}: {exc}") from exc
        self.files += 1
        self.bytes += len(data)
        self.paths.append(str(path))
        try:
            return data.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise DsCheckError(f"不是有效 UTF-8 文本: {path}: {exc}") from exc


# ---------------------------------------------------------------------------
# Native .epcb2 / .esch2 parsing
# ---------------------------------------------------------------------------

def read_documents(path: Path, reader: Reader) -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    text = reader.read_text(path)
    for lineno, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        if "||" not in line:
            raise DsCheckError(f"{path}:{lineno}: 缺少 '||' 文档分隔符")
        meta_raw, data_raw = line.split("||", 1)
        try:
            meta = json.loads(meta_raw)
        except ValueError as exc:
            raise DsCheckError(f"{path}:{lineno}: meta JSON 无效: {exc}") from exc
        data_raw = data_raw.rstrip("|")
        try:
            data = json.loads(data_raw) if data_raw else {}
        except ValueError as exc:
            raise DsCheckError(f"{path}:{lineno}: data JSON 无效: {exc}") from exc
        if not isinstance(data, dict):
            data = {}
        if meta.get("type") == "DOCHEAD":
            current = {
                "docType": data.get("docType"),
                "uuid": data.get("uuid"),
                "records": [],
            }
            docs.append(current)
        elif current is not None:
            current["records"].append((meta, data))
    return docs


def library_tables(docs: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return embedded DEVICE and FOOTPRINT metadata (including PAD primitives)."""
    devices: dict[str, Any] = {}
    footprints: dict[str, Any] = {}
    for doc in docs:
        meta = next((d for m, d in doc["records"] if m.get("type") == "META"), {})
        if doc["docType"] == "DEVICE":
            attrs = {
                str(k): v
                for k, v in (meta.get("attributes") or {}).items()
                if v is not None
            }
            devices[str(doc["uuid"])] = {
                "title": sval(meta.get("title")),
                "attributes": attrs,
            }
        elif doc["docType"] == "FOOTPRINT":
            pads: list[dict[str, Any]] = []
            for m, d in doc["records"]:
                if m.get("type") != "PAD":
                    continue
                pads.append(
                    {
                        "element": str(m.get("id", "")),
                        "num": sval(d.get("num")),
                        "plated": d.get("plated"),
                        "pad_type": sval(d.get("padType")),
                        "layer": d.get("layerId"),
                    }
                )
            footprints[str(doc["uuid"])] = {
                "title": sval(meta.get("title")),
                "pads": pads,
            }
    return devices, footprints


def _merged_component_attrs(
    page: dict[str, Any],
) -> tuple[dict[str, dict[str, Any]], list[tuple[dict[str, Any], dict[str, Any]]]]:
    parent_attrs: dict[str, dict[str, Any]] = defaultdict(dict)
    for m, d in page["records"]:
        if m.get("type") == "ATTR" and d.get("parentId"):
            key = sval(d.get("key"))
            if key:
                parent_attrs[str(d["parentId"])][key] = d.get("value")
    comps: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for m, d in page["records"]:
        if m.get("type") == "COMPONENT":
            comps.append((m, d))
    return parent_attrs, comps


def parse_pcb(path: Path, reader: Reader) -> dict[str, Any]:
    docs = read_documents(path, reader)
    devices, footprints = library_tables(docs)
    page = next((d for d in docs if d["docType"] == "PCB"), None)
    if page is None:
        raise DsCheckError(f"{path}: 找不到 PCB 文档")
    parent_attrs, components = _merged_component_attrs(page)

    pad_records_by_cid: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for m, d in page["records"]:
        if m.get("type") != "PAD_NET":
            continue
        try:
            arr = json.loads(m.get("id", ""))
        except (ValueError, TypeError):
            continue
        if not isinstance(arr, list) or len(arr) < 4 or arr[0] != "PAD_NET":
            continue
        cid, pad_no, element = str(arr[1]), str(arr[2]), str(arr[3])
        has_payload = "padNet" in d
        pad_records_by_cid[cid].append(
            {
                "pad": pad_no,
                "element": element,
                "net": norm_net(d.get("padNet")) if has_payload else None,
                "has_payload": has_payload,
            }
        )

    parts: dict[str, Any] = {}
    issues: list[dict[str, Any]] = []
    inactive_components = 0
    for m, d in components:
        cid = str(m.get("id", ""))
        a = dict(d.get("attrs") or {})
        a.update({k: v for k, v in parent_attrs.get(cid, {}).items() if v is not None})
        des = sval(a.get("Designator"))
        if not des:
            # 文件内存在无位号/空记录占位 COMPONENT（基线蓝7/绿7/紫8），不是活动器件。
            inactive_components += 1
            continue
        if des in parts:
            issues.append(
                issue(
                    "pcb_duplicate_designator",
                    f"PCB 位号重复: {des}",
                    designator=des,
                    component_id=cid,
                )
            )
            continue

        unique_id = sval(a.get("Unique ID"))
        dn = parse_json_object(a.get("DeviceName"))
        dev_attr = field_uuid(a.get("Device"))
        dev_dn = field_uuid(dn.get("uuid"))
        device_uuid = dev_dn or dev_attr
        if dev_attr and dev_dn and dev_attr != dev_dn:
            issues.append(
                issue(
                    "pcb_device_binding_conflict",
                    f"{des}: PCB Device 属性 UUID 与 DeviceName.uuid 不一致",
                    designator=des,
                    device_attr=dev_attr,
                    device_name_uuid=dev_dn,
                )
            )
        dev_info = devices.get(device_uuid)
        embedded_title = sval(dev_info["title"]) if dev_info else ""
        dev_attrs = dict(dev_info["attributes"]) if dev_info else {}
        binding_name = sval(dn.get("name")) or embedded_title
        if not dev_info:
            issues.append(
                issue(
                    "pcb_missing_embedded_device",
                    f"{des}: 活动器件 UUID {device_uuid or '?'} 未找到内嵌 DEVICE 文档",
                    designator=des,
                    device_uuid=device_uuid,
                )
            )
        if sval(dn.get("name")) and embedded_title and sval(dn.get("name")) != embedded_title:
            issues.append(
                issue(
                    "pcb_device_title_drift",
                    f"{des}: DeviceName.name 与内嵌 DEVICE.title 不一致",
                    designator=des,
                    device_name=sval(dn.get("name")),
                    embedded_title=embedded_title,
                )
            )

        fp_raw = a.get("Footprint")
        fp_obj = parse_json_object(fp_raw)
        fp_uuid = field_uuid(fp_obj.get("uuid") if fp_obj else fp_raw)
        fp_name_attr = parse_json_object(a.get("FootprintName"))
        fp_info = footprints.get(fp_uuid)
        fp_title = sval(fp_info["title"]) if fp_info else ""
        if fp_info is None:
            issues.append(
                issue(
                    "pcb_missing_embedded_footprint",
                    f"{des}: PCB 封装 UUID {fp_uuid or '?'} 未找到内嵌 FOOTPRINT 文档",
                    designator=des,
                    footprint_uuid=fp_uuid,
                )
            )
        if sval(fp_name_attr.get("name")) and fp_title and sval(fp_name_attr.get("name")) != fp_title:
            issues.append(
                issue(
                    "pcb_footprint_name_drift",
                    f"{des}: FootprintName 与内嵌 FOOTPRINT.title 不一致",
                    designator=des,
                    attr_name=sval(fp_name_attr.get("name")),
                    embedded_title=fp_title,
                )
            )
        # DEVICE 元数据里的封装也应与活动 PCB 封装一致。
        dev_fp_uuid = field_uuid(dev_attrs.get("Footprint"))
        if dev_fp_uuid and fp_uuid and dev_fp_uuid != fp_uuid:
            issues.append(
                issue(
                    "pcb_device_footprint_mismatch",
                    f"{des}: DEVICE 元数据 Footprint UUID 与 PCB 活动封装 UUID 不一致",
                    designator=des,
                    device_footprint_uuid=dev_fp_uuid,
                    pcb_footprint_uuid=fp_uuid,
                )
            )
        dev_fp_name = sval(parse_json_object(dev_attrs.get("FootprintName")).get("name"))
        if dev_fp_name and fp_title and dev_fp_name != fp_title:
            issues.append(
                issue(
                    "pcb_device_footprint_name_mismatch",
                    f"{des}: DEVICE 元数据 FootprintName 与 PCB 内嵌封装名不一致",
                    designator=des,
                    device_footprint_name=dev_fp_name,
                    pcb_footprint_name=fp_title,
                )
            )

        physical_records = list(pad_records_by_cid.get(cid, []))
        # 稳定排序仅用于清晰输出，不依赖内部 element/id 是否因 importChanges 改变。
        physical_records.sort(
            key=lambda r: (natural_key(r["pad"]), natural_key(r["element"]), norm_net(r["net"]))
        )
        fp_pads = list(fp_info["pads"]) if fp_info else []
        fp_by_elem = {p["element"]: p for p in fp_pads if p["element"]}
        pn_by_elem: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for rec in physical_records:
            if rec["element"]:
                pn_by_elem[rec["element"]].append(rec)

        if fp_pads:
            for elem, pad in fp_by_elem.items():
                if elem not in pn_by_elem:
                    issues.append(
                        issue(
                            "pcb_missing_pad_net_record",
                            f"{des}: 封装焊盘 {pad['num']} (element {elem}) 缺少 PAD_NET 记录",
                            designator=des,
                            pin=pad["num"],
                            element=elem,
                        )
                    )
            for elem, recs in pn_by_elem.items():
                if elem not in fp_by_elem:
                    issues.append(
                        issue(
                            "pcb_extra_pad_net_record",
                            f"{des}: PAD_NET element {elem} 不在活动封装 PAD 原语中",
                            designator=des,
                            pad=recs[0]["pad"],
                            element=elem,
                        )
                    )
                elif len(recs) > 1:
                    issues.append(
                        issue(
                            "pcb_duplicate_pad_net_element",
                            f"{des}: PAD_NET element {elem} 出现 {len(recs)} 次",
                            designator=des,
                            pad=recs[0]["pad"],
                            element=elem,
                        )
                    )
                elif fp_by_elem[elem]["num"] != recs[0]["pad"]:
                    issues.append(
                        issue(
                            "pcb_pad_number_mismatch",
                            f"{des}: 封装焊盘编号 {fp_by_elem[elem]['num']} 与 PAD_NET 编号 {recs[0]['pad']} 不一致",
                            designator=des,
                            element=elem,
                            footprint_num=fp_by_elem[elem]["num"],
                            pad_net_num=recs[0]["pad"],
                        )
                    )

        pads_by_pin: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for rec in physical_records:
            pads_by_pin[rec["pad"]].append(rec)
            if rec["net"] is None:
                issues.append(
                    issue(
                        "pcb_missing_pad_net_payload",
                        f"{des}.{rec['pad']}: PAD_NET 记录缺少 padNet 字段（element {rec['element']}）",
                        designator=des,
                        pin=rec["pad"],
                        element=rec["element"],
                    )
                )

        pin_nets: dict[str, str] = {}
        pin_net_lists: dict[str, list[str]] = {}
        multi_pad_pins: dict[str, int] = {}
        for pin in sorted(pads_by_pin, key=natural_key):
            nets = [norm_net(rec["net"]) for rec in pads_by_pin[pin]]
            pin_net_lists[pin] = nets
            distinct = sorted(set(nets))
            if len(distinct) > 1:
                issues.append(
                    issue(
                        "pcb_multi_pad_net_conflict",
                        f"{des}.{pin}: 同一引脚号的多条物理焊盘记录网络不一致: {distinct}",
                        designator=des,
                        pin=pin,
                        nets=distinct,
                        elements=[rec["element"] for rec in pads_by_pin[pin]],
                    )
                )
            elif distinct:
                pin_nets[pin] = distinct[0]
            if len(pads_by_pin[pin]) > 1:
                multi_pad_pins[pin] = len(pads_by_pin[pin])

        fp_num_counts = Counter(p["num"] for p in fp_pads)
        duplicate_pad_nums = {
            num: count for num, count in fp_num_counts.items() if count > 1
        }
        if duplicate_pad_nums and fp_pads:
            # 同号多焊盘是重点风险对象，即使网络一致也记录下来。
            for pin, count in duplicate_pad_nums.items():
                recs = pads_by_pin.get(pin, [])
                if len(recs) != count:
                    issues.append(
                        issue(
                            "pcb_multi_pad_record_count",
                            f"{des}.{pin}: 封装同号焊盘 {count} 个，但 PAD_NET 记录 {len(recs)} 条",
                            designator=des,
                            pin=pin,
                            footprint_pads=count,
                            pad_net_records=len(recs),
                        )
                    )

        parts[des] = {
            "designator": des,
            "component_id": cid,
            "unique_id": unique_id,
            "device_attr": dev_attr,
            "device_name_uuid": dev_dn,
            "device_uuid": device_uuid,
            "binding_name": binding_name,
            "device_name_dn": sval(dn.get("name")),
            "embedded_title": embedded_title,
            "device_attrs": dev_attrs,
            "footprint_uuid": fp_uuid,
            "footprint_name": fp_title,
            "footprint_pads": fp_pads,
            "pads": physical_records,
            "pads_by_pin": {k: list(v) for k, v in pads_by_pin.items()},
            "pin_nets": pin_nets,
            "pin_net_lists": pin_net_lists,
            "multi_pad_pins": multi_pad_pins,
            "duplicate_pad_nums": duplicate_pad_nums,
            "x_mil": d.get("x"),
            "y_mil": d.get("y"),
            "angle": d.get("angle"),
            "layer_id": d.get("layerId"),
        }

    return {
        "path": str(path),
        "parts": parts,
        "issues": issues,
        "inactive_components": inactive_components,
        "embedded_device_count": len(devices),
        "embedded_footprint_count": len(footprints),
    }


def parse_schematic_pages(sch_dir: Path, reader: Reader) -> dict[str, Any]:
    if not sch_dir.is_dir():
        raise DsCheckError(f"原理图目录不存在: {sch_dir}")
    page_files = sorted(sch_dir.glob("*.esch2"))
    if not page_files:
        raise DsCheckError(f"原理图目录没有 .esch2 文件: {sch_dir}")
    pages: list[dict[str, Any]] = []
    all_parts: dict[str, Any] = {}
    issues: list[dict[str, Any]] = []
    for path in page_files:
        docs = read_documents(path, reader)
        devices, footprints = library_tables(docs)
        page_doc = next((d for d in docs if d["docType"] == "SCH_PAGE"), None)
        if page_doc is None:
            raise DsCheckError(f"{path}: 找不到 SCH_PAGE 文档")
        parent_attrs, components = _merged_component_attrs(page_doc)
        page_parts: dict[str, Any] = {}
        for m, d in components:
            cid = str(m.get("id", ""))
            a = dict(d.get("attrs") or {})
            a.update({k: v for k, v in parent_attrs.get(cid, {}).items() if v is not None})
            des = sval(a.get("Designator"))
            if not des:
                continue
            if des in page_parts:
                issues.append(
                    issue(
                        "sch_duplicate_designator_in_page",
                        f"{path.name}: 位号 {des} 在本页重复",
                        designator=des,
                        page=path.name,
                    )
                )
                continue
            dn = parse_json_object(a.get("DeviceName"))
            dev_attr = field_uuid(a.get("Device"))
            dev_dn = field_uuid(dn.get("uuid"))
            device_uuid = dev_attr or dev_dn
            if dev_attr and dev_dn and dev_attr != dev_dn:
                issues.append(
                    issue(
                        "sch_device_binding_conflict",
                        f"{path.name}/{des}: Device 属性与 DeviceName.uuid 不一致",
                        designator=des,
                        page=path.name,
                        device_attr=dev_attr,
                        device_name_uuid=dev_dn,
                    )
                )
            dev_info = devices.get(device_uuid)
            embedded_title = sval(dev_info["title"]) if dev_info else ""
            dev_attrs = dict(dev_info["attributes"]) if dev_info else {}
            binding_name = sval(dn.get("name")) or embedded_title
            if not dev_info:
                issues.append(
                    issue(
                        "sch_missing_embedded_device",
                        f"{path.name}/{des}: 器件 UUID {device_uuid or '?'} 未找到内嵌 DEVICE 文档",
                        designator=des,
                        page=path.name,
                        device_uuid=device_uuid,
                    )
                )
            if sval(dn.get("name")) and embedded_title and sval(dn.get("name")) != embedded_title:
                issues.append(
                    issue(
                        "sch_device_title_drift",
                        f"{path.name}/{des}: DeviceName.name 与内嵌 DEVICE.title 不一致",
                        designator=des,
                        page=path.name,
                        device_name=sval(dn.get("name")),
                        embedded_title=embedded_title,
                    )
                )
            fp_uuid = field_uuid(dev_attrs.get("Footprint"))
            fp_info = footprints.get(fp_uuid)
            fp_name = sval(fp_info["title"]) if fp_info else ""
            fp_meta = parse_json_object(dev_attrs.get("FootprintName"))
            fp_meta_uuid = field_uuid(fp_meta.get("uuid"))
            fp_meta_name = sval(fp_meta.get("name"))
            if fp_meta_uuid and fp_uuid and fp_meta_uuid != fp_uuid:
                issues.append(
                    issue(
                        "sch_footprint_metadata_conflict",
                        f"{path.name}/{des}: DEVICE 中 FootprintName.uuid 与 Footprint UUID 不一致",
                        designator=des,
                        page=path.name,
                        footprint_uuid=fp_uuid,
                        footprint_name_uuid=fp_meta_uuid,
                    )
                )
            if fp_meta_name and fp_name and fp_meta_name != fp_name:
                issues.append(
                    issue(
                        "sch_footprint_name_drift",
                        f"{path.name}/{des}: DEVICE.FootprintName 与内嵌 FOOTPRINT.title 不一致",
                        designator=des,
                        page=path.name,
                        footprint_name_meta=fp_meta_name,
                        footprint_name_embedded=fp_name,
                    )
                )
            part = {
                "designator": des,
                "component_id": cid,
                "page": path.name,
                "page_uuid": page_doc.get("uuid"),
                "unique_id": sval(a.get("Unique ID")),
                "device_attr": dev_attr,
                "device_name_uuid": dev_dn,
                "device_uuid": device_uuid,
                "binding_name": binding_name,
                "device_name_dn": sval(dn.get("name")),
                "embedded_title": embedded_title,
                "device_attrs": dev_attrs,
                "footprint_uuid": fp_uuid,
                "footprint_name": fp_name or fp_meta_name,
                "footprint_name_meta": fp_meta_name,
            }
            page_parts[des] = part
            if des in all_parts:
                issues.append(
                    issue(
                        "sch_duplicate_designator_across_pages",
                        f"位号 {des} 跨页重复: {all_parts[des]['page']} / {path.name}",
                        designator=des,
                        pages=[all_parts[des]["page"], path.name],
                    )
                )
            else:
                all_parts[des] = part
        pages.append(
            {
                "page": path.name,
                "uuid": page_doc.get("uuid"),
                "parts": page_parts,
                "designator_count": len(page_parts),
            }
        )
    return {
        "sch_dir": str(sch_dir),
        "pages": pages,
        "parts": all_parts,
        "issues": issues,
    }


# ---------------------------------------------------------------------------
# Native netlist JSON (JLCEDA API data.net) parsing
# ---------------------------------------------------------------------------

def extract_data_net(path: Path, reader: Reader) -> tuple[dict[str, Any], dict[str, Any]]:
    text = reader.read_text(path)
    try:
        outer = json.loads(text)
    except ValueError as exc:
        raise DsCheckError(f"{path}: JSON 无效: {exc}") from exc
    if not isinstance(outer, dict):
        raise DsCheckError(f"{path}: 顶层不是 JSON 对象")
    if outer.get("ok") is False:
        raise DsCheckError(f"{path}: API JSON ok=false")
    raw: Any
    meta: dict[str, Any] = {}
    if "data" in outer:
        data = outer.get("data")
        if not isinstance(data, dict):
            raise DsCheckError(f"{path}: data 不是对象")
        if "net" not in data:
            raise DsCheckError(f"{path}: 缺少 data.net 字段")
        raw = data.get("net")
    elif "net" in outer:
        raw = outer.get("net")
    elif "components" in outer:
        raw = outer
    else:
        raise DsCheckError(f"{path}: 找不到 data.net 或 components")
    depth = 0
    while isinstance(raw, str):
        depth += 1
        if depth > 3:
            raise DsCheckError(f"{path}: data.net 字符串嵌套过深")
        try:
            raw = json.loads(raw)
        except ValueError as exc:
            raise DsCheckError(f"{path}: data.net 字符串不是有效 JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise DsCheckError(f"{path}: data.net 解析后不是对象")
    if not isinstance(raw.get("components"), (dict, list)):
        raise DsCheckError(f"{path}: data.net 缺少 components 对象")
    meta["version"] = sval(raw.get("version"))
    meta["project_id"] = sval(raw.get("projectId"))
    return raw, meta


def parse_netlist(path: Path, reader: Reader) -> dict[str, Any]:
    net, meta = extract_data_net(path, reader)
    components_raw = net.get("components")
    if isinstance(components_raw, dict):
        comp_items = list(components_raw.items())
    elif isinstance(components_raw, list):
        comp_items = [(str(i), c) for i, c in enumerate(components_raw)]
    else:
        comp_items = []

    parts: dict[str, Any] = {}
    issues: list[dict[str, Any]] = []
    for key, comp in comp_items:
        if not isinstance(comp, dict):
            continue
        props = comp.get("props") or {}
        if not isinstance(props, dict):
            props = {}
        des = sval(props.get("Designator"))
        if not des:
            continue
        if des in parts:
            issues.append(
                issue(
                    "net_duplicate_designator",
                    f"网表位号重复: {des}",
                    designator=des,
                )
            )
            continue
        unique_attr = sval(props.get("Unique ID"))
        unique_key = str(key)
        if unique_attr and unique_attr != unique_key:
            issues.append(
                issue(
                    "net_unique_id_key_mismatch",
                    f"{des}: 网表 components 键 {unique_key} 与 props.Unique ID {unique_attr} 不一致",
                    designator=des,
                    key=unique_key,
                    unique_id=unique_attr,
                )
            )
        device_uuid = field_uuid(props.get("Device"))
        if not device_uuid:
            device_uuid = field_uuid(parse_json_object(props.get("DeviceName")).get("uuid"))
        device_name = sval(props.get("DeviceName"))
        if device_name.startswith("{"):
            dn = parse_json_object(device_name)
            device_name = sval(dn.get("name"))
        footprint_uuid = field_uuid(props.get("Footprint"))
        footprint_name = sval(props.get("FootprintName"))
        if footprint_name.startswith("{"):
            fp = parse_json_object(footprint_name)
            footprint_name = sval(fp.get("name"))
        pins: dict[str, str] = {}
        pin_names: dict[str, str] = {}
        raw_pins = comp.get("pinInfoMap") or {}
        if not isinstance(raw_pins, dict):
            issues.append(
                issue(
                    "net_invalid_pin_map",
                    f"{des}: pinInfoMap 不是对象",
                    designator=des,
                )
            )
            raw_pins = {}
        for pin_key, info in raw_pins.items():
            if not isinstance(info, dict):
                continue
            pin_number = sval(info.get("number")) or sval(pin_key)
            if sval(pin_key) and sval(info.get("number")) and sval(pin_key) != sval(info.get("number")):
                issues.append(
                    issue(
                        "net_pin_key_number_mismatch",
                        f"{des}: pinInfoMap 键 {pin_key} 与 number {info.get('number')} 不一致",
                        designator=des,
                        pin_key=str(pin_key),
                        pin_number=sval(info.get("number")),
                    )
                )
            pins[pin_number] = norm_net(info.get("net"))
            pin_names[pin_number] = sval(info.get("name"))
        parts[des] = {
            "designator": des,
            "key": unique_key,
            "unique_id": unique_attr or unique_key,
            "unique_id_attr": unique_attr,
            "device_uuid": device_uuid,
            "device_name": device_name,
            "footprint_uuid": footprint_uuid,
            "footprint_name": footprint_name,
            "pins": pins,
            "pin_names": pin_names,
        }
    return {
        "path": str(path),
        "project_id": meta.get("project_id", ""),
        "version": meta.get("version", ""),
        "parts": parts,
        "issues": issues,
        "component_count": len(parts),
    }


# ---------------------------------------------------------------------------
# Consistency checks
# ---------------------------------------------------------------------------

def compare_pcb_schematic(
    board: str, pcb: dict[str, Any], sch: dict[str, Any], stage: str
) -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    pcb_parts, sch_parts = pcb["parts"], sch["parts"]
    for des in sorted(set(pcb_parts) - set(sch_parts), key=natural_key):
        errors.append(
            issue(
                f"{stage}_pcb_missing_in_sch",
                f"{board}: PCB 位号 {des} 不在任何原理图页",
                board=board,
                designator=des,
            )
        )
    for des in sorted(set(sch_parts) - set(pcb_parts), key=natural_key):
        errors.append(
            issue(
                f"{stage}_sch_missing_in_pcb",
                f"{board}: 原理图位号 {des} 不在活动 PCB",
                board=board,
                designator=des,
                page=sch_parts[des].get("page"),
            )
        )
    for des in sorted(set(pcb_parts) & set(sch_parts), key=natural_key):
        p, s = pcb_parts[des], sch_parts[des]
        if p["device_uuid"] != s["device_uuid"]:
            errors.append(
                issue(
                    f"{stage}_device_uuid_mismatch",
                    f"{board}/{des}: PCB 器件UUID {p['device_uuid']} != 原理图器件UUID {s['device_uuid']}",
                    board=board,
                    designator=des,
                    pcb=p["device_uuid"],
                    sch=s["device_uuid"],
                    page=s.get("page"),
                )
            )
        p_name = p["binding_name"] or p["embedded_title"]
        s_name = s["binding_name"] or s["embedded_title"]
        if p_name and s_name and p_name != s_name:
            errors.append(
                issue(
                    f"{stage}_device_name_mismatch",
                    f"{board}/{des}: PCB 活动器件名 {p_name} != 原理图 {s_name}",
                    board=board,
                    designator=des,
                    pcb=p_name,
                    sch=s_name,
                    page=s.get("page"),
                )
            )
        if p["footprint_uuid"] != s["footprint_uuid"]:
            errors.append(
                issue(
                    f"{stage}_footprint_uuid_mismatch",
                    f"{board}/{des}: PCB 封装UUID {p['footprint_uuid']} != 原理图器件元数据封装UUID {s['footprint_uuid']}",
                    board=board,
                    designator=des,
                    pcb=p["footprint_uuid"],
                    sch=s["footprint_uuid"],
                    page=s.get("page"),
                )
            )
        if p["footprint_name"] and s["footprint_name"] and p["footprint_name"] != s["footprint_name"]:
            errors.append(
                issue(
                    f"{stage}_footprint_name_mismatch",
                    f"{board}/{des}: PCB 封装名 {p['footprint_name']} != 原理图 {s['footprint_name']}",
                    board=board,
                    designator=des,
                    pcb=p["footprint_name"],
                    sch=s["footprint_name"],
                    page=s.get("page"),
                )
            )
        if p["unique_id"] and s["unique_id"] and p["unique_id"] != s["unique_id"]:
            errors.append(
                issue(
                    f"{stage}_unique_id_mismatch",
                    f"{board}/{des}: PCB Unique ID {p['unique_id']} != 原理图 {s['unique_id']}",
                    board=board,
                    designator=des,
                    pcb=p["unique_id"],
                    sch=s["unique_id"],
                    page=s.get("page"),
                )
            )
    return errors


def compare_pcb_netlist(
    board: str,
    pcb: dict[str, Any],
    net: dict[str, Any],
    stage: str,
) -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    pcb_parts, net_parts = pcb["parts"], net["parts"]
    for des in sorted(set(pcb_parts) - set(net_parts), key=natural_key):
        errors.append(
            issue(
                f"{stage}_pcb_missing_in_netlist",
                f"{board}: PCB 位号 {des} 不在网表",
                board=board,
                designator=des,
            )
        )
    for des in sorted(set(net_parts) - set(pcb_parts), key=natural_key):
        errors.append(
            issue(
                f"{stage}_netlist_extra_designator",
                f"{board}: 网表位号 {des} 不在 PCB",
                board=board,
                designator=des,
            )
        )
    for des in sorted(set(pcb_parts) & set(net_parts), key=natural_key):
        p, n = pcb_parts[des], net_parts[des]
        if p["device_uuid"] != n["device_uuid"]:
            errors.append(
                issue(
                    f"{stage}_netlist_device_uuid_mismatch",
                    f"{board}/{des}: PCB 器件UUID {p['device_uuid']} != 网表 {n['device_uuid']}",
                    board=board,
                    designator=des,
                    pcb=p["device_uuid"],
                    netlist=n["device_uuid"],
                )
            )
        p_name = p["binding_name"] or p["embedded_title"]
        if p_name and n["device_name"] and p_name != n["device_name"]:
            errors.append(
                issue(
                    f"{stage}_netlist_device_name_mismatch",
                    f"{board}/{des}: PCB 器件名 {p_name} != 网表 DeviceName {n['device_name']}",
                    board=board,
                    designator=des,
                    pcb=p_name,
                    netlist=n["device_name"],
                )
            )
        if p["footprint_uuid"] != n["footprint_uuid"]:
            errors.append(
                issue(
                    f"{stage}_netlist_footprint_uuid_mismatch",
                    f"{board}/{des}: PCB 封装UUID {p['footprint_uuid']} != 网表 {n['footprint_uuid']}",
                    board=board,
                    designator=des,
                    pcb=p["footprint_uuid"],
                    netlist=n["footprint_uuid"],
                )
            )
        if p["footprint_name"] and n["footprint_name"] and p["footprint_name"] != n["footprint_name"]:
            errors.append(
                issue(
                    f"{stage}_netlist_footprint_name_mismatch",
                    f"{board}/{des}: PCB 封装名 {p['footprint_name']} != 网表 {n['footprint_name']}",
                    board=board,
                    designator=des,
                    pcb=p["footprint_name"],
                    netlist=n["footprint_name"],
                )
            )
        if p["unique_id"] and n["unique_id_attr"] and p["unique_id"] != n["unique_id_attr"]:
            errors.append(
                issue(
                    f"{stage}_netlist_unique_id_mismatch",
                    f"{board}/{des}: PCB Unique ID {p['unique_id']} != 网表 {n['unique_id_attr']}",
                    board=board,
                    designator=des,
                    pcb=p["unique_id"],
                    netlist=n["unique_id_attr"],
                )
            )
        # 以物理焊盘逐一核对网表引脚网络，同号多焊盘不会被字典覆盖。
        pcb_pins = set(p["pads_by_pin"])
        net_pins = set(n["pins"])
        for pin in sorted(pcb_pins - net_pins, key=natural_key):
            errors.append(
                issue(
                    f"{stage}_netlist_missing_pin",
                    f"{board}/{des}.{pin}: PCB 有焊盘但网表无此引脚",
                    board=board,
                    designator=des,
                    pin=pin,
                    pcb_nets=sorted(set(p["pin_net_lists"].get(pin, []))),
                )
            )
        for pin in sorted(net_pins - pcb_pins, key=natural_key):
            errors.append(
                issue(
                    f"{stage}_netlist_extra_pin",
                    f"{board}/{des}.{pin}: 网表有引脚但 PCB 无此焊盘",
                    board=board,
                    designator=des,
                    pin=pin,
                    netlist_net=n["pins"].get(pin, ""),
                )
            )
        for pin in sorted(pcb_pins & net_pins, key=natural_key):
            expected = norm_net(n["pins"].get(pin))
            recs = p["pads_by_pin"].get(pin, [])
            if not recs:
                errors.append(
                    issue(
                        f"{stage}_pcb_missing_pad_record",
                        f"{board}/{des}.{pin}: PCB 无 PAD_NET 记录",
                        board=board,
                        designator=des,
                        pin=pin,
                        netlist_net=expected,
                    )
                )
                continue
            for rec in recs:
                actual = norm_net(rec["net"])
                if actual != expected:
                    errors.append(
                        issue(
                            f"{stage}_pad_net_mismatch",
                            f"{board}/{des}.{pin}: PCB 焊盘(element {rec['element']}) 网络 {display_net(actual)} != 网表 {display_net(expected)}",
                            board=board,
                            designator=des,
                            pin=pin,
                            element=rec["element"],
                            pcb_net=actual,
                            netlist_net=expected,
                        )
                    )
    return errors


def compare_netlist_schematic(
    board: str,
    net: dict[str, Any],
    sch: dict[str, Any],
    stage: str,
) -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    net_parts, sch_parts = net["parts"], sch["parts"]
    for des in sorted(set(net_parts) - set(sch_parts), key=natural_key):
        errors.append(
            issue(
                f"{stage}_netlist_missing_in_sch",
                f"{board}: 网表位号 {des} 不在任何原理图页",
                board=board,
                designator=des,
            )
        )
    for des in sorted(set(sch_parts) - set(net_parts), key=natural_key):
        errors.append(
            issue(
                f"{stage}_sch_missing_in_netlist",
                f"{board}: 原理图位号 {des} 不在网表",
                board=board,
                designator=des,
                page=sch_parts[des].get("page"),
            )
        )
    for des in sorted(set(net_parts) & set(sch_parts), key=natural_key):
        n, s = net_parts[des], sch_parts[des]
        if n["device_uuid"] != s["device_uuid"]:
            errors.append(
                issue(
                    f"{stage}_netlist_sch_device_uuid_mismatch",
                    f"{board}/{des}: 网表器件UUID {n['device_uuid']} != 原理图 {s['device_uuid']}",
                    board=board,
                    designator=des,
                    netlist=n["device_uuid"],
                    sch=s["device_uuid"],
                    page=s.get("page"),
                )
            )
        if n["footprint_uuid"] != s["footprint_uuid"]:
            errors.append(
                issue(
                    f"{stage}_netlist_sch_footprint_uuid_mismatch",
                    f"{board}/{des}: 网表封装UUID {n['footprint_uuid']} != 原理图 {s['footprint_uuid']}",
                    board=board,
                    designator=des,
                    netlist=n["footprint_uuid"],
                    sch=s["footprint_uuid"],
                    page=s.get("page"),
                )
            )
        if n["footprint_name"] and s["footprint_name"] and n["footprint_name"] != s["footprint_name"]:
            errors.append(
                issue(
                    f"{stage}_netlist_sch_footprint_name_mismatch",
                    f"{board}/{des}: 网表封装名 {n['footprint_name']} != 原理图 {s['footprint_name']}",
                    board=board,
                    designator=des,
                    netlist=n["footprint_name"],
                    sch=s["footprint_name"],
                    page=s.get("page"),
                )
            )
        if n["unique_id_attr"] and s["unique_id"] and n["unique_id_attr"] != s["unique_id"]:
            errors.append(
                issue(
                    f"{stage}_netlist_sch_unique_id_mismatch",
                    f"{board}/{des}: 网表 Unique ID {n['unique_id_attr']} != 原理图 {s['unique_id']}",
                    board=board,
                    designator=des,
                    netlist=n["unique_id_attr"],
                    sch=s["unique_id"],
                    page=s.get("page"),
                )
            )
    return errors


# ---------------------------------------------------------------------------
# Planned difference classification / diffs
# ---------------------------------------------------------------------------

def classify_pin_change(
    board: str, designator: str, pin: str, old_nets: list[str], new_nets: list[str]
) -> dict[str, Any]:
    """Return classification for one pin's physical pad net multiset change."""
    old_sorted = sorted(old_nets)
    new_sorted = sorted(new_nets)
    if old_sorted == new_sorted:
        return {"status": "unchanged"}
    if board == EXPECTED_BOARD and designator == EXPECTED_DES and pin in EXPECTED_PINS:
        rule = EXPECTED_PINS[pin]
        if rule["kind"] == "nc":
            ok = all(is_nc_net(v) for v in new_sorted)
        else:
            ok = all(norm_net(v) in rule["accepted"] for v in new_sorted)
        if ok:
            status = "allowed"
            literal_nc = rule["kind"] == "nc" and any(
                is_literal_nc_name(v) for v in new_sorted
            )
            return {
                "status": status,
                "target": rule["label"],
                "literal_named_nc": literal_nc,
                "old": old_sorted,
                "new": new_sorted,
            }
        # 若是多焊盘里一部分改对了、一部分还留旧网，明确标为多焊盘拆分。
        if len(new_sorted) > 1:
            reason = (
                f"多焊盘引脚网络被拆分/部分修改: {old_sorted} -> {new_sorted}，"
                f"期望全部为 {rule['label']}"
            )
        else:
            reason = (
                f"绿板 {EXPECTED_DES}.{pin} 只允许改为 {rule['label']}"
                f"（接受 {sorted(rule['accepted']) if rule['accepted'] else '真正的无网络/NC'}），"
                f"实际 {old_sorted} -> {new_sorted}"
            )
        return {"status": "unexpected", "reason": reason, "old": old_sorted, "new": new_sorted}
    reason = f"仅允许绿板 J_UART1 pin1/pin3/pin4 变化，但 {board}/{designator}.{pin} 网络变化: {old_sorted} -> {new_sorted}"
    if board == EXPECTED_BOARD and designator == EXPECTED_DES:
        reason = f"绿板 J_UART1 未计划的脚位 {pin} 网络变化: {old_sorted} -> {new_sorted}"
    return {"status": "unexpected", "reason": reason, "old": old_sorted, "new": new_sorted}


def _pad_net_multisets(part: dict[str, Any]) -> dict[str, list[str]]:
    return {
        pin: sorted(norm_net(v) for v in nets)
        for pin, nets in part["pin_net_lists"].items()
    }


def diff_pcb_parts(
    board: str,
    base_pcb: dict[str, Any],
    new_pcb: dict[str, Any],
    source: str,
) -> dict[str, Any]:
    """Compare active PCB parts; preserve all pads / multi-pad records."""
    changes: list[dict[str, Any]] = []
    unexpected: list[dict[str, Any]] = []
    base_parts, new_parts = base_pcb["parts"], new_pcb["parts"]
    for des in sorted(set(base_parts) - set(new_parts), key=natural_key):
        unexpected.append(
            issue(
                f"{source}_pcb_missing_designator",
                f"{board}: 相对基线缺少 PCB 活动位号 {des}",
                board=board,
                designator=des,
                source=source,
            )
        )
    for des in sorted(set(new_parts) - set(base_parts), key=natural_key):
        unexpected.append(
            issue(
                f"{source}_pcb_extra_designator",
                f"{board}: 相对基线新增 PCB 活动位号 {des}",
                board=board,
                designator=des,
                source=source,
            )
        )
    for des in sorted(set(base_parts) & set(new_parts), key=natural_key):
        b, f = base_parts[des], new_parts[des]
        for label, bval, fval in (
            ("器件UUID", b["device_uuid"], f["device_uuid"]),
            ("器件名", b["binding_name"], f["binding_name"]),
            ("封装UUID", b["footprint_uuid"], f["footprint_uuid"]),
            ("封装名", b["footprint_name"], f["footprint_name"]),
            ("Unique ID", b["unique_id"], f["unique_id"]),
        ):
            if bval != fval:
                unexpected.append(
                    issue(
                        f"{source}_pcb_metadata_change",
                        f"{board}/{des}: {label}变化 {bval or '?'} -> {fval or '?'}",
                        board=board,
                        designator=des,
                        field=label,
                        baseline=bval,
                        new=fval,
                        source=source,
                    )
                )
        # 逐焊盘编号集合与每个编号的物理焊盘数量（不依赖内部 component/element ID）。
        b_pads = _pad_net_multisets(b)
        f_pads = _pad_net_multisets(f)
        for pin in sorted(set(b_pads) | set(f_pads), key=natural_key):
            old_nets = b_pads.get(pin)
            new_nets = f_pads.get(pin)
            if old_nets is None or new_nets is None:
                # 焊盘/引脚集合变化：多焊盘/引脚丢失或新增。
                unexpected.append(
                    issue(
                        f"{source}_pcb_pad_set_change",
                        f"{board}/{des}.{pin}: 焊盘/引脚集合变化 "
                        f"(基线 {len(old_nets) if old_nets is not None else 0} 个 -> "
                        f"新 {len(new_nets) if new_nets is not None else 0} 个)",
                        board=board,
                        designator=des,
                        pin=pin,
                        baseline=old_nets,
                        new=new_nets,
                        source=source,
                    )
                )
                continue
            if len(old_nets) != len(new_nets):
                unexpected.append(
                    issue(
                        f"{source}_pcb_multi_pad_count_change",
                        f"{board}/{des}.{pin}: 多焊盘/焊盘数量变化 "
                        f"{len(old_nets)} -> {len(new_nets)} (基线 {old_nets} -> 新 {new_nets})",
                        board=board,
                        designator=des,
                        pin=pin,
                        baseline=old_nets,
                        new=new_nets,
                        source=source,
                    )
                )
                continue
            cls = classify_pin_change(board, des, pin, old_nets, new_nets)
            if cls["status"] == "unchanged":
                continue
            change = {
                "board": board,
                "designator": des,
                "pin": pin,
                "baseline": old_nets,
                "new": new_nets,
                "classification": cls["status"],
                "target": cls.get("target", ""),
                "source": source,
                "detail": cls,
            }
            if cls["status"] == "allowed":
                changes.append(change)
            else:
                unexpected.append(
                    issue(
                        f"{source}_pcb_unexpected_pin_change",
                        f"{board}/{des}.{pin}: {cls['reason']}",
                        board=board,
                        designator=des,
                        pin=pin,
                        baseline=old_nets,
                        new=new_nets,
                        source=source,
                    )
                )
    return {
        "changes": changes,
        "unexpected": unexpected,
        "net_membership_changes": diff_net_membership(
            base_parts, new_parts, source=source, board=board
        ),
    }


def diff_schematic_parts(
    board: str,
    base_sch: dict[str, Any],
    new_sch: dict[str, Any],
    source: str,
) -> list[dict[str, Any]]:
    unexpected: list[dict[str, Any]] = []
    b_parts, n_parts = base_sch["parts"], new_sch["parts"]
    for des in sorted(set(b_parts) - set(n_parts), key=natural_key):
        unexpected.append(
            issue(
                f"{source}_sch_missing_designator",
                f"{board}: 相对基线缺少原理图位号 {des}（基线页 {b_parts[des].get('page')}）",
                board=board,
                designator=des,
                source=source,
            )
        )
    for des in sorted(set(n_parts) - set(b_parts), key=natural_key):
        unexpected.append(
            issue(
                f"{source}_sch_extra_designator",
                f"{board}: 相对基线新增原理图位号 {des}（页 {n_parts[des].get('page')}）",
                board=board,
                designator=des,
                source=source,
            )
        )
    for des in sorted(set(b_parts) & set(n_parts), key=natural_key):
        b, n = b_parts[des], n_parts[des]
        for label, bval, nval in (
            ("器件UUID", b["device_uuid"], n["device_uuid"]),
            ("器件名", b["binding_name"], n["binding_name"]),
            ("封装UUID", b["footprint_uuid"], n["footprint_uuid"]),
            ("封装名", b["footprint_name"], n["footprint_name"]),
            ("Unique ID", b["unique_id"], n["unique_id"]),
            ("原理图页", b["page"], n["page"]),
        ):
            if bval != nval:
                unexpected.append(
                    issue(
                        f"{source}_sch_component_change",
                        f"{board}/{des}: 原理图{label}变化 {bval or '?'} -> {nval or '?'}",
                        board=board,
                        designator=des,
                        field=label,
                        baseline=bval,
                        new=nval,
                        source=source,
                    )
                )
    return unexpected


def diff_netlist_parts(
    board: str,
    base_net: dict[str, Any],
    new_net: dict[str, Any],
    source: str,
) -> dict[str, Any]:
    changes: list[dict[str, Any]] = []
    unexpected: list[dict[str, Any]] = []
    b_parts, n_parts = base_net["parts"], new_net["parts"]
    for des in sorted(set(b_parts) - set(n_parts), key=natural_key):
        unexpected.append(
            issue(
                f"{source}_netlist_missing_designator",
                f"{board}: 相对基线网表缺少位号 {des}",
                board=board,
                designator=des,
                source=source,
            )
        )
    for des in sorted(set(n_parts) - set(b_parts), key=natural_key):
        unexpected.append(
            issue(
                f"{source}_netlist_extra_designator",
                f"{board}: 相对基线网表新增位号 {des}",
                board=board,
                designator=des,
                source=source,
            )
        )
    for des in sorted(set(b_parts) & set(n_parts), key=natural_key):
        b, n = b_parts[des], n_parts[des]
        for label, bval, nval in (
            ("器件UUID", b["device_uuid"], n["device_uuid"]),
            ("器件名", b["device_name"], n["device_name"]),
            ("封装UUID", b["footprint_uuid"], n["footprint_uuid"]),
            ("封装名", b["footprint_name"], n["footprint_name"]),
            ("Unique ID", b["unique_id"], n["unique_id"]),
        ):
            if bval != nval:
                unexpected.append(
                    issue(
                        f"{source}_netlist_metadata_change",
                        f"{board}/{des}: 网表{label}变化 {bval or '?'} -> {nval or '?'}",
                        board=board,
                        designator=des,
                        field=label,
                        baseline=bval,
                        new=nval,
                        source=source,
                    )
                )
        b_pins, n_pins = b["pins"], n["pins"]
        for pin in sorted(set(b_pins) - set(n_pins), key=natural_key):
            unexpected.append(
                issue(
                    f"{source}_netlist_pin_missing",
                    f"{board}/{des}.{pin}: 网表相对基线缺少引脚（基线网络 {display_net(b_pins.get(pin))}）",
                    board=board,
                    designator=des,
                    pin=pin,
                    baseline=b_pins.get(pin),
                    source=source,
                )
            )
        for pin in sorted(set(n_pins) - set(b_pins), key=natural_key):
            unexpected.append(
                issue(
                    f"{source}_netlist_pin_extra",
                    f"{board}/{des}.{pin}: 网表相对基线新增引脚（网络 {display_net(n_pins.get(pin))}）",
                    board=board,
                    designator=des,
                    pin=pin,
                    new=n_pins.get(pin),
                    source=source,
                )
            )
        for pin in sorted(set(b_pins) & set(n_pins), key=natural_key):
            old = norm_net(b_pins.get(pin))
            new = norm_net(n_pins.get(pin))
            if old == new:
                continue
            cls = classify_pin_change(board, des, pin, [old], [new])
            change = {
                "board": board,
                "designator": des,
                "pin": pin,
                "baseline": [old],
                "new": [new],
                "classification": cls["status"],
                "target": cls.get("target", ""),
                "source": source,
                "detail": cls,
            }
            if cls["status"] == "allowed":
                changes.append(change)
            else:
                unexpected.append(
                    issue(
                        f"{source}_netlist_unexpected_pin_change",
                        f"{board}/{des}.{pin}: {cls['reason']}",
                        board=board,
                        designator=des,
                        pin=pin,
                        baseline=old,
                        new=new,
                        source=source,
                    )
                )
    return {"changes": changes, "unexpected": unexpected}


def net_membership(parts: dict[str, Any]) -> dict[str, list[str]]:
    members: dict[str, list[str]] = defaultdict(list)
    for des, part in parts.items():
        for rec in part["pads"]:
            net = norm_net(rec["net"])
            if net:
                # 同号多焊盘每次物理焊盘都计入，保留多重集。
                members[net].append(f"{des}.{rec['pad']}")
    return {net: sorted(v, key=natural_key) for net, v in members.items()}


def diff_net_membership(
    base_parts: dict[str, Any],
    new_parts: dict[str, Any],
    source: str,
    board: str,
) -> list[dict[str, Any]]:
    base_m = net_membership(base_parts)
    new_m = net_membership(new_parts)
    out: list[dict[str, Any]] = []
    for net in sorted(set(base_m) | set(new_m), key=natural_key):
        b = base_m.get(net, [])
        n = new_m.get(net, [])
        if Counter(b) == Counter(n):
            continue
        removed = list((Counter(b) - Counter(n)).elements())
        added = list((Counter(n) - Counter(b)).elements())
        out.append(
            {
                "board": board,
                "net": net,
                "removed": sorted(removed, key=natural_key),
                "added": sorted(added, key=natural_key),
                "source": source,
            }
        )
    return out


# ---------------------------------------------------------------------------
# Connectivity / risk checks
# ---------------------------------------------------------------------------

def net_pin_members_from_pcb(parts: dict[str, Any], net: str) -> list[str]:
    if not net:
        return []
    members: list[str] = []
    for des, part in parts.items():
        for pin, recs in part["pads_by_pin"].items():
            for rec in recs:
                if norm_net(rec["net"]) == net:
                    members.append(f"{des}.{pin}")
    return sorted(members, key=natural_key)


def check_green_uart_connectivity(
    parts: dict[str, Any],
    label: str,
    baseline_parts: dict[str, Any] | None = None,
    is_final_netlist: bool = False,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return (high_risk_errors, warnings) for the planned UART change.

    parts: PCB parts-like dict with pin_nets (PCB) OR netlist parts converted via
    helper below. For simplicity this function accepts PCB parts and optional
    netlist pins via adapter before call.
    """
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    j = parts.get(EXPECTED_DES)
    u = parts.get("U1")
    if not j or not u:
        return errors, warnings
    j_nets = j.get("pin_nets", {})
    u_nets = u.get("pin_nets", {})
    base_j = baseline_parts.get(EXPECTED_DES, {}).get("pin_nets", {}) if baseline_parts else {}
    expected_mcu = {"30": "UART1_TX", "31": "UART1_RX"}
    for pin, expected_net in expected_mcu.items():
        actual = norm_net(u_nets.get(pin))
        if actual != expected_net:
            errors.append(
                issue(
                    "green_mcu_uart_net_changed",
                    f"绿板 U1.{pin} 应保持 {expected_net}，实际 {display_net(actual)}（{label}）；"
                    "引脚交换只能在连接器侧完成，不能改 MCU 网络",
                    designator="U1",
                    pin=pin,
                    expected=expected_net,
                    actual=actual,
                    stage=label,
                )
            )
    j1 = norm_net(j_nets.get("1"))
    j2 = norm_net(j_nets.get("2"))
    j3 = norm_net(j_nets.get("3"))
    j4 = norm_net(j_nets.get("4"))
    if is_literal_nc_name(j1):
        members = net_pin_members_from_pcb(parts, j1)
        if len(members) > 1:
            errors.append(
                issue(
                    "green_uart_pin1_literal_nc_net_shared",
                    f"绿板 J_UART1.1 网络名为 {j1} 但该网络连接了多个引脚 {members}，"
                    "不是真正的 NC，会造成意外短接/共网",
                    designator=EXPECTED_DES,
                    pin="1",
                    net=j1,
                    members=members,
                    stage=label,
                )
            )
        else:
            warnings.append(
                issue(
                    "green_uart_pin1_literal_nc_label",
                    f"绿板 J_UART1.1 使用了名为 {j1} 的网络而非空网络；"
                    "若它只连该脚，功能上等于未连接，但建议用真正的 No-Connect 标志并复核 ERC",
                    designator=EXPECTED_DES,
                    pin="1",
                    net=j1,
                    stage=label,
                )
            )
    # 只有实际改到目标 RX/TX 时才要求与 MCU 同网；基线未改时只提示计划尚未应用。
    if "3" in EXPECTED_PINS:
        rule3 = EXPECTED_PINS["3"]
        if j3 in rule3["accepted"] and j3 != norm_net(base_j.get("3")):
            if j3 != norm_net(u_nets.get("31")):
                errors.append(
                    issue(
                        "green_uart_pin3_not_connected_to_mcu_rx",
                        f"绿板 J_UART1.3 改为 {j3}，但未与 U1.31 (PA10/UART1_RX={display_net(u_nets.get('31'))}) 同网；"
                        "连接器 RX 与 MCU 断开，UART 无法通信",
                        designator=EXPECTED_DES,
                        pin="3",
                        net=j3,
                        mcu_pin="U1.31",
                        mcu_net=norm_net(u_nets.get("31")),
                        stage=label,
                    )
                )
        elif j3 in rule3["accepted"] and j3 == norm_net(base_j.get("3")):
            # 基线不可能命中，防御性处理
            pass
    if "4" in EXPECTED_PINS:
        rule4 = EXPECTED_PINS["4"]
        if j4 in rule4["accepted"] and j4 != norm_net(base_j.get("4")):
            if j4 != norm_net(u_nets.get("30")):
                errors.append(
                    issue(
                        "green_uart_pin4_not_connected_to_mcu_tx",
                        f"绿板 J_UART1.4 改为 {j4}，但未与 U1.30 (PA9/UART1_TX={display_net(u_nets.get('30'))}) 同网；"
                        "连接器 TX 与 MCU 断开，UART 无法通信",
                        designator=EXPECTED_DES,
                        pin="4",
                        net=j4,
                        mcu_pin="U1.30",
                        mcu_net=norm_net(u_nets.get("30")),
                        stage=label,
                    )
                )
    # 其它绿板 J_UART1 脚位（pin2）应保持。
    if baseline_parts:
        b2 = norm_net(base_j.get("2"))
        if j2 != b2:
            errors.append(
                issue(
                    "green_uart_pin2_changed",
                    f"绿板 J_UART1.2 应保持 {display_net(b2)}，实际 {display_net(j2)}（{label}）",
                    designator=EXPECTED_DES,
                    pin="2",
                    baseline=b2,
                    actual=j2,
                    stage=label,
                )
            )
    return errors, warnings


def netlist_parts_as_pcb_like(net: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for des, p in net["parts"].items():
        pads_by_pin: dict[str, list[dict[str, Any]]] = {}
        pin_nets: dict[str, str] = {}
        for pin, net_name in p["pins"].items():
            nets = [norm_net(net_name)]
            pin_nets[pin] = nets[0]
            pads_by_pin[pin] = [
                {"pad": pin, "element": None, "net": nets[0], "has_payload": True}
            ]
        out[des] = {
            "designator": des,
            "pins": p["pins"],
            "pin_nets": pin_nets,
            "pads_by_pin": pads_by_pin,
            "pads": [
                {"pad": pin, "element": None, "net": pin_nets[pin], "has_payload": True}
                for pin in sorted(pin_nets, key=natural_key)
            ],
        }
    return out


# ---------------------------------------------------------------------------
# Reporting helpers
# ---------------------------------------------------------------------------

def multi_pad_summary(parts: dict[str, Any]) -> dict[str, Any]:
    total_records = sum(len(p["pads"]) for p in parts.values())
    total_fp_pads = sum(len(p["footprint_pads"]) for p in parts.values())
    gt4 = sorted(
        [
            (des, len(p["pads"]))
            for des, p in parts.items()
            if len(p["pads"]) > 4
        ],
        key=lambda x: (-x[1], natural_key(x[0])),
    )
    same_num_multi: list[dict[str, Any]] = []
    split_or_count_mismatch: list[str] = []
    for des, p in sorted(parts.items(), key=lambda kv: natural_key(kv[0])):
        if p.get("multi_pad_pins"):
            same_num_multi.append(
                {
                    "designator": des,
                    "pins": p["multi_pad_pins"],
                    "nets": {
                        pin: p["pin_net_lists"].get(pin, [])
                        for pin in p["multi_pad_pins"]
                    },
                }
            )
        if len(p["pads"]) != len(p["footprint_pads"]):
            split_or_count_mismatch.append(des)
    return {
        "component_count": len(parts),
        "pad_records": total_records,
        "footprint_pads": total_fp_pads,
        "multi_pad_gt4": [{"designator": d, "pads": n} for d, n in gt4],
        "same_pin_multiple_pads": same_num_multi,
        "pad_record_vs_footprint_count_mismatch": split_or_count_mismatch,
        "same_pin_multiple_pad_count": sum(len(v["pins"]) for v in same_num_multi),
    }


def render_text(result: dict[str, Any]) -> str:
    lines: list[str] = []
    status = result["status"]
    mode = result["mode_effective"]
    lines.append(f"dscheck 独立只读复核 | 结果: {status} | 模式: {mode}")
    lines.append(
        f"读取: {result['usage']['files_read']} 文件, "
        f"{result['usage']['bytes_read']} 字节, "
        f"用时 {result['usage']['elapsed_s']:.3f}s; 仅标准库/无网络/无写入"
    )
    lines.append("")

    lines.append("[1] 基线自测: repo PCB/各页原理图 vs bd/gd/pd.sch (data.net)")
    for board in BOARD_ORDER:
        b = result["boards"].get(board, {})
        if b.get("baseline_error"):
            lines.append(f"  {board:6s} ERROR: {b['baseline_error']}")
            continue
        s = b.get("baseline_summary", {})
        ok = not b.get("baseline_errors")
        lines.append(
            f"  {board:6s} {'PASS' if ok else 'FAIL'}  "
            f"PCB位号={s.get('pcb_parts')} 原理图页/位号={s.get('sch_pages')}/{s.get('sch_parts')} "
            f"网表位号={s.get('net_parts')} 焊盘记录={s.get('pad_records')} "
            f"多焊盘(>4)={s.get('multi_pad_gt4')} 同号多焊盘={s.get('same_pin_multi')} "
            f"问题={len(b.get('baseline_errors', []))}"
        )
        for e in b.get("baseline_errors", [])[:10]:
            lines.append(f"    - {e.get('message', e)}")
        if len(b.get("baseline_errors", [])) > 10:
            lines.append(f"    ... 另有 {len(b.get('baseline_errors', [])) - 10} 条")
    lines.append("")

    lines.append("[2] 设计 design vs 基线 repo、最终 b/g/p.sch 核对")
    for board in BOARD_ORDER:
        b = result["boards"].get(board, {})
        lines.append(f"  {board}:")
        if b.get("design_error"):
            lines.append(f"    design ERROR: {b['design_error']}")
        else:
            de = b.get("design_errors", [])
            if de:
                lines.append(f"    design 一致性/解析问题 {len(de)} 条:")
                for e in de[:20]:
                    lines.append(f"      ! {e.get('message', e)}")
                if len(de) > 20:
                    lines.append(f"      ... 另有 {len(de) - 20} 条")
            du = b.get("design_unexpected", [])
            dc = b.get("design_allowed_changes", [])
            if du:
                lines.append(f"    design vs repo: 未预期差异 {len(du)} 条，允许变化 {len(dc)} 条")
            elif dc:
                lines.append(f"    design vs repo: 仅计划允许变化 {len(dc)} 条，无未预期差异")
            else:
                lines.append("    design vs repo: 静态一致，无差异")
            for e in du[:20]:
                lines.append(f"      ! {e.get('message', e)}")
            if len(du) > 20:
                lines.append(f"      ... 另有 {len(du) - 20} 条未预期差异")
            nb = b.get("net_changes", [])
            if nb:
                lines.append("    网络成员变化 (基线 PCB -> Rev E PCB):")
                for c in nb:
                    parts_txt: list[str] = []
                    if c["removed"]:
                        parts_txt.append("- " + ", ".join(c["removed"]))
                    if c["added"]:
                        parts_txt.append("+ " + ", ".join(c["added"]))
                    lines.append(f"      {c['net']}: " + "; ".join(parts_txt))
        if b.get("final_present"):
            fe = b.get("final_errors", [])
            if fe:
                lines.append(f"    最终网表核对: FAIL ({len(fe)} 条问题)")
                for e in fe[:20]:
                    lines.append(f"      ! {e.get('message', e)}")
                if len(fe) > 20:
                    lines.append(f"      ... 另有 {len(fe) - 20} 条")
            else:
                lines.append("    最终网表 vs Rev E PCB/原理图/基线: PASS，未预期差异 0")
            for e in b.get("final_unexpected", [])[:20]:
                lines.append(f"      ! {e.get('message', e)}")
        else:
            lines.append("    最终网表: 未提供（基线自测模式/待导出）")
    lines.append("")

    lines.append("[3] 绿板 J_UART1 计划与实测变化 (允许: pin1=NC, pin3=RX, pin4=TX)")
    green = result["boards"].get("green", {})
    rows = green.get("uart_rows", [])
    if rows:
        lines.append("  pin | 基线      | Rev E PCB | 最终网表  | 判定")
        for row in rows:
            lines.append(
                f"  {row['pin']:>3s} | {row['baseline']:<9s} | {row['design']:<9s} | "
                f"{row['final']:<9s} | {row['verdict']}"
            )
    else:
        lines.append("  无法生成（绿板数据缺失）")
    actual_final = green.get("actual_change_lines", [])
    if actual_final:
        lines.append("  实际变化:")
        for line in actual_final:
            lines.append(f"    - {line}")
    else:
        lines.append("  实际变化: 无（基线自测下 design 与 repo 仍一致，最终网表缺失）")
    net_changes = green.get("net_changes", [])
    if net_changes:
        lines.append("  受影响网络成员:")
        for c in net_changes:
            bits = []
            if c["removed"]:
                bits.append("移除 " + ", ".join(c["removed"]))
            if c["added"]:
                bits.append("加入 " + ", ".join(c["added"]))
            lines.append(f"    - {c['net']}: " + "; ".join(bits))
    lines.append("")

    lines.append("[4] 多焊盘/逐焊盘检查")
    for board in BOARD_ORDER:
        ms = result["multi_pad"].get(board)
        if not ms:
            continue
        lines.append(
            f"  {board}: 活动位号={ms['component_count']}, 物理焊盘记录={ms['pad_records']}, "
            f"封装PAD原语={ms['footprint_pads']}, >4焊盘位号={len(ms['multi_pad_gt4'])}, "
            f"同号多焊盘位号={len(ms['same_pin_multiple_pads'])}, "
            f"焊盘记录数!=封装PAD数位号={len(ms['pad_record_vs_footprint_count_mismatch'])}"
        )
        for item in ms["multi_pad_gt4"]:
            lines.append(f"    - 多焊盘位号: {item['designator']}({item['pads']} pads)")
        for item in ms["same_pin_multiple_pads"]:
            lines.append(
                f"    - 同号多焊盘: {item['designator']} pins={item['pins']} nets={item['nets']}"
            )
        if ms["pad_record_vs_footprint_count_mismatch"]:
            lines.append(
                "    - 焊盘记录/封装数量不一致: "
                + ", ".join(ms["pad_record_vs_footprint_count_mismatch"])
            )
        mp_issues = [
            e
            for e in result["all_pad_issues"]
            if e.get("board") == board
        ]
        for e in mp_issues[:10]:
            lines.append(f"    ! {e.get('message', e)}")
    lines.append("")

    lines.append("[5] 未预期差异")
    unexpected = result["unexpected"]
    if not unexpected:
        lines.append("  0 条")
    else:
        lines.append(f"  {len(unexpected)} 条:")
        for e in unexpected:
            lines.append(f"    - [{e.get('stage', e.get('source', '?'))}] {e.get('message', e)}")
    lines.append("")

    warnings = result["warnings"]
    if warnings:
        lines.append("[6] 警告")
        for w in warnings:
            lines.append(f"  - {w.get('message', w) if isinstance(w, dict) else w}")
        lines.append("")

    lines.append("[7] 最要紧的风险 / 限制")
    for risk in result["risks"]:
        lines.append(f"  - {risk}")
    lines.append("")
    lines.append(f"RESULT: {status} (exit {result['exit_code']})")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    started = time.perf_counter()
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    if hasattr(sys.stderr, "reconfigure"):
        try:
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser(
        description="独立只读复核三块机器人板 PCB/原理图/原生网表；不联网、不写文件。"
    )
    ap.add_argument("--repo", type=Path, default=Path("repo"), help="原版 Rev D 仓库目录 (默认 repo)")
    ap.add_argument("--design", type=Path, default=Path("design"), help="修改中的 Rev E 目录 (默认 design)")
    ap.add_argument(
        "--baseline-dir",
        type=Path,
        default=Path("."),
        help="基线 bd.sch/gd.sch/pd.sch 所在目录 (默认当前目录)",
    )
    ap.add_argument(
        "--final-dir",
        type=Path,
        default=None,
        help="最终 b.sch/g.sch/p.sch 所在目录 (默认同 --baseline-dir)",
    )
    ap.add_argument(
        "--mode",
        choices=("auto", "baseline", "final"),
        default="auto",
        help="auto: 有最终文件则核对最终，否则基线自测；baseline: 仅基线自测；final: 强制最终文件齐全",
    )
    ap.add_argument(
        "--require-final",
        action="store_true",
        help="要求 b.sch/g.sch/p.sch 必须存在且通过核对",
    )
    ap.add_argument("--json", action="store_true", help="输出 JSON（仅 stdout）")
    args = ap.parse_args(argv)

    repo_dir = args.repo.resolve()
    design_dir = args.design.resolve()
    baseline_dir = args.baseline_dir.resolve()
    final_dir = (args.final_dir if args.final_dir is not None else args.baseline_dir).resolve()
    reader = Reader()

    baseline_net_paths = {
        b: baseline_dir / BOARDS[b]["baseline_net"] for b in BOARD_ORDER
    }
    final_net_paths = {b: final_dir / BOARDS[b]["final_net"] for b in BOARD_ORDER}
    final_exists = {b: final_net_paths[b].is_file() for b in BOARD_ORDER}
    baseline_exists = {b: baseline_net_paths[b].is_file() for b in BOARD_ORDER}

    if args.mode == "baseline":
        mode_effective = "baseline"
    elif args.mode == "final":
        mode_effective = "final"
    else:
        if all(final_exists.values()):
            mode_effective = "final"
        elif not any(final_exists.values()):
            mode_effective = "baseline"
        else:
            mode_effective = "final-partial"

    result: dict[str, Any] = {
        "tool": "dscheck.py",
        "read_only": True,
        "network": False,
        "mode_requested": args.mode,
        "mode_effective": mode_effective,
        "inputs": {
            "repo": relpath(repo_dir),
            "design": relpath(design_dir),
            "baseline_dir": relpath(baseline_dir),
            "final_dir": relpath(final_dir),
            "baseline_nets": {
                b: {"path": relpath(baseline_net_paths[b]), "exists": baseline_exists[b]}
                for b in BOARD_ORDER
            },
            "final_nets": {
                b: {"path": relpath(final_net_paths[b]), "exists": final_exists[b]}
                for b in BOARD_ORDER
            },
        },
        "boards": {},
        "baseline_errors": [],
        "design_errors": [],
        "final_errors": [],
        "unexpected": [],
        "warnings": [],
        "allowed_changes": [],
        "multi_pad": {},
        "all_pad_issues": [],
        "risks": [],
        "usage": {},
        "status": "",
        "exit_code": 0,
    }

    if args.require_final and mode_effective == "baseline":
        result["final_errors"].append(
            issue(
                "final_netlists_required_but_absent",
                "要求最终 b.sch/g.sch/p.sch，但当前模式为 baseline（最终文件不全或未提供）",
            )
        )

    for board in BOARD_ORDER:
        cfg = BOARDS[board]
        bres: dict[str, Any] = {
            "board": board,
            "baseline_errors": [],
            "design_errors": [],
            "final_errors": [],
            "design_unexpected": [],
            "design_allowed_changes": [],
            "final_unexpected": [],
            "net_changes": [],
            "final_present": final_exists[board] and mode_effective != "baseline",
            "uart_rows": [],
        }
        result["boards"][board] = bres
        pcb_rel = cfg["pcb"]
        sch_rel = cfg["sch"]
        base_root = repo_dir / cfg["base"]
        design_root = design_dir / cfg["base"]

        # ---------------- Baseline self-test ----------------
        try:
            if not baseline_exists[board]:
                raise DsCheckError(f"基线网表不存在: {baseline_net_paths[board]}")
            pcb_b = parse_pcb(base_root / pcb_rel, reader)
            sch_b = parse_schematic_pages(base_root / sch_rel, reader)
            net_b = parse_netlist(baseline_net_paths[board], reader)
            b_errors: list[dict[str, Any]] = []
            for src, items in (
                ("repo_pcb", pcb_b["issues"]),
                ("repo_sch", sch_b["issues"]),
                ("baseline_net", net_b["issues"]),
            ):
                for it in items:
                    it = dict(it)
                    it.setdefault("stage", src)
                    it.setdefault("board", board)
                    b_errors.append(it)
            b_errors += compare_pcb_schematic(board, pcb_b, sch_b, "baseline")
            b_errors += compare_pcb_netlist(board, pcb_b, net_b, "baseline")
            bres["baseline_errors"] = b_errors
            result["baseline_errors"].extend(b_errors)
            ms_b = multi_pad_summary(pcb_b["parts"])
            result["multi_pad"][board] = ms_b
            for it in b_errors:
                if it.get("code", "").startswith(("pcb_", "baseline_")):
                    result["all_pad_issues"].append(it)
            bres["baseline_summary"] = {
                "pcb_parts": len(pcb_b["parts"]),
                "sch_pages": len(sch_b["pages"]),
                "sch_parts": len(sch_b["parts"]),
                "net_parts": len(net_b["parts"]),
                "pad_records": ms_b["pad_records"],
                "footprint_pads": ms_b["footprint_pads"],
                "multi_pad_gt4": len(ms_b["multi_pad_gt4"]),
                "same_pin_multi": ms_b["same_pin_multiple_pad_count"],
                "device_count": pcb_b["embedded_device_count"],
                "footprint_count": pcb_b["embedded_footprint_count"],
                "inactive_components": pcb_b["inactive_components"],
            }
            bres["_pcb_b"] = pcb_b
            bres["_sch_b"] = sch_b
            bres["_net_b"] = net_b
        except Exception as exc:  # noqa: BLE001 - report input errors cleanly
            msg = f"{board}: 基线解析/自测失败: {exc}"
            bres["baseline_error"] = msg
            err = issue("baseline_fatal", msg, board=board, stage="baseline")
            bres["baseline_errors"].append(err)
            result["baseline_errors"].append(err)
            continue

        # ---------------- Design static checks & diffs ----------------
        try:
            pcb_d = parse_pcb(design_root / pcb_rel, reader)
            sch_d = parse_schematic_pages(design_root / sch_rel, reader)
            d_errors: list[dict[str, Any]] = []
            for src, items in (("design_pcb", pcb_d["issues"]), ("design_sch", sch_d["issues"])):
                for it in items:
                    it = dict(it)
                    it.setdefault("stage", src)
                    it.setdefault("board", board)
                    d_errors.append(it)
            d_errors += compare_pcb_schematic(board, pcb_d, sch_d, "design")
            bres["design_errors"] = d_errors
            result["design_errors"].extend(d_errors)
            bres["_pcb_d"] = pcb_d
            bres["_sch_d"] = sch_d

            pcb_diff = diff_pcb_parts(board, pcb_b, pcb_d, "design_pcb")
            sch_diff = diff_schematic_parts(board, sch_b, sch_d, "design_sch")
            bres["design_allowed_changes"] = pcb_diff["changes"]
            bres["net_changes"] = pcb_diff["net_membership_changes"]
            result["allowed_changes"].extend(pcb_diff["changes"])
            for it in pcb_diff["unexpected"] + sch_diff:
                it = dict(it)
                it.setdefault("stage", it.get("code", "design_diff"))
                result["unexpected"].append(it)
            bres["design_unexpected"] = pcb_diff["unexpected"] + sch_diff
            # 未允许的 net 成员变化（防御性二次检查：即使逐焊盘差异已捕获）
            for nc in pcb_diff["net_membership_changes"]:
                allowed_keys = {f"{EXPECTED_DES}.{p}" for p in EXPECTED_PINS}
                for member in nc["removed"] + nc["added"]:
                    if member not in allowed_keys:
                        extra = issue(
                            "design_net_membership_unexpected",
                            f"{board}: 网络 {nc['net']} 成员变化涉及其它位号/焊盘: "
                            f"移除 {nc['removed']} 加入 {nc['added']}",
                            board=board,
                            net=nc["net"],
                            removed=nc["removed"],
                            added=nc["added"],
                            stage="design_pcb",
                        )
                        bres["design_unexpected"].append(extra)
                        result["unexpected"].append(extra)
            # 设计侧绿板 UART 连通性检查（只在确实改到 RX/TX 时报错）
            if board == EXPECTED_BOARD:
                ce, cw = check_green_uart_connectivity(
                    pcb_d["parts"], "design_pcb", pcb_b["parts"]
                )
                bres["design_errors"].extend(ce)
                result["design_errors"].extend(ce)
                for w in cw:
                    result["warnings"].append(w)
        except Exception as exc:  # noqa: BLE001
            msg = f"{board}: design 解析/一致性检查失败: {exc}"
            bres["design_error"] = msg
            err = issue("design_fatal", msg, board=board, stage="design")
            bres["design_errors"].append(err)
            result["design_errors"].append(err)
            pcb_d = None
            sch_d = None

        # ---------------- Final netlist checks ----------------
        final_active = mode_effective in ("final", "final-partial") and final_exists[board]
        if mode_effective in ("final", "final-partial") and not final_exists[board]:
            err = issue(
                "final_netlist_missing",
                f"{board}: 缺少最终网表 {relpath(final_net_paths[board])}",
                board=board,
                stage="final_net",
            )
            bres["final_errors"].append(err)
            result["final_errors"].append(err)
        if final_active:
            try:
                net_f = parse_netlist(final_net_paths[board], reader)
                f_errors: list[dict[str, Any]] = []
                for it in net_f["issues"]:
                    it = dict(it)
                    it.setdefault("stage", "final_net")
                    it.setdefault("board", board)
                    f_errors.append(it)
                if pcb_d is not None:
                    f_errors += compare_pcb_netlist(board, pcb_d, net_f, "final")
                if sch_d is not None:
                    f_errors += compare_netlist_schematic(board, net_f, sch_d, "final")
                if not net_f["project_id"]:
                    result["warnings"].append(
                        issue(
                            "final_netlist_missing_project_id",
                            f"{board}: 最终网表缺少 projectId",
                            board=board,
                        )
                    )
                elif net_b["project_id"] and net_f["project_id"] != net_b["project_id"]:
                    result["warnings"].append(
                        issue(
                            "final_netlist_project_id_changed",
                            f"{board}: 最终网表 projectId {net_f['project_id']} 与基线 {net_b['project_id']} 不同；"
                            "若非从同一工程导出请确认是否拿错文件",
                            board=board,
                            baseline=net_b["project_id"],
                            final=net_f["project_id"],
                        )
                    )
                nd = diff_netlist_parts(board, net_b, net_f, "final_net")
                bres["final_unexpected"] = nd["unexpected"]
                for it in nd["unexpected"]:
                    it = dict(it)
                    it.setdefault("stage", "final_net")
                    result["unexpected"].append(it)
                result["allowed_changes"].extend(nd["changes"])
                bres["_net_f"] = net_f
                bres["_final_changes"] = nd["changes"]
                bres["final_errors"] = f_errors
                result["final_errors"].extend(f_errors)
                if board == EXPECTED_BOARD:
                    ce, cw = check_green_uart_connectivity(
                        netlist_parts_as_pcb_like(net_f),
                        "final_net",
                        pcb_b["parts"],
                        is_final_netlist=True,
                    )
                    bres["final_errors"].extend(ce)
                    result["final_errors"].extend(ce)
                    for w in cw:
                        result["warnings"].append(w)
                else:
                    # 蓝/紫板不应有网表变化；diff 已报告任何变化
                    pass
            except Exception as exc:  # noqa: BLE001
                msg = f"{board}: 最终网表解析/核对失败: {exc}"
                bres["final_error"] = msg
                err = issue("final_fatal", msg, board=board, stage="final_net")
                bres["final_errors"].append(err)
                result["final_errors"].append(err)
        elif mode_effective == "baseline" and final_exists[board]:
            result["warnings"].append(
                issue(
                    "final_netlist_ignored_in_baseline_mode",
                    f"{board}: 存在 {relpath(final_net_paths[board])} 但 --mode baseline 下未核对",
                    board=board,
                )
            )

    # ---------------- Green UART actual changes table ----------------
    green = result["boards"].get("green", {})
    green_b = green.get("_pcb_b")
    green_d = green.get("_pcb_d")
    green_net_f = green.get("_net_f")
    if green_b:
        base_j = green_b["parts"].get(EXPECTED_DES, {})
        design_j = green_d["parts"].get(EXPECTED_DES, {}) if green_d else {}
        final_j = green_net_f["parts"].get(EXPECTED_DES, {}) if green_net_f else None

        def pin_nets_from_part(part: dict[str, Any] | None) -> dict[str, str]:
            if not part:
                return {}
            return {k: norm_net(v) for k, v in part.get("pin_nets", {}).items()}

        base_vals = pin_nets_from_part(base_j)
        design_vals = pin_nets_from_part(design_j) if design_j else {}
        final_vals = (
            {k: norm_net(v) for k, v in final_j.get("pins", {}).items()}
            if final_j is not None
            else None
        )
        actual_lines: list[str] = []
        for pin in sorted(set(base_vals) | set(design_vals) | set(final_vals or {}), key=natural_key):
            bval = base_vals.get(pin, "")
            dval = design_vals.get(pin, "") if green_d else None
            fval = final_vals.get(pin, "") if final_vals is not None else None
            if pin not in EXPECTED_PINS:
                # 非计划脚位若变化会在 unexpected 中；表格也列出便于看 pin2
                if dval is not None and dval != bval:
                    verdict = "未预期(FAIL)"
                elif fval is not None and fval != bval:
                    verdict = "未预期(FAIL)"
                else:
                    verdict = "不变"
            else:
                rule = EXPECTED_PINS[pin]
                ok_d = (
                    (is_nc_net(dval) if rule["kind"] == "nc" else dval in rule["accepted"])
                    if dval is not None and dval != bval
                    else False
                )
                d_changed = dval is not None and dval != bval
                f_changed = fval is not None and fval != bval
                ok_f = (
                    (is_nc_net(fval) if rule["kind"] == "nc" else fval in rule["accepted"])
                    if f_changed
                    else False
                )
                if dval is not None and fval is not None and dval != fval:
                    verdict = "PCB/网表不一致(FAIL)"
                elif d_changed and not ok_d:
                    verdict = "未预期(FAIL)"
                elif f_changed and not ok_f:
                    verdict = "未预期(FAIL)"
                elif d_changed and ok_d and fval is None:
                    verdict = "允许(设计已改,最终网表待导出)"
                elif f_changed and ok_f and (dval is None or dval == fval):
                    verdict = "允许(已核对)"
                elif fval is not None and not f_changed and not d_changed:
                    verdict = "未应用(WARN)"
                elif d_changed and ok_d and fval is not None and not f_changed:
                    verdict = "未应用(WARN)"
                elif not d_changed and fval is not None and f_changed and ok_f:
                    verdict = "PCB/网表不一致(FAIL)"
                elif not d_changed and not f_changed:
                    verdict = "未应用(基线自测)" if fval is None else "未应用(WARN)"
                else:
                    verdict = "允许(已核对)" if ok_d or ok_f else "未应用(基线自测)"
            row = {
                "pin": pin,
                "baseline": display_net(bval),
                "design": display_net(dval) if dval is not None else "缺",
                "final": display_net(fval) if fval is not None else "缺",
                "verdict": verdict,
            }
            green.setdefault("uart_rows", []).append(row)
        # 实际变化明細（设计 PCB + 最终网表去重），优先以最终网表为权威。
        aggregated: dict[tuple[Any, ...], dict[str, Any]] = {}
        for ch in result["allowed_changes"]:
            if ch["board"] != EXPECTED_BOARD or ch["designator"] != EXPECTED_DES:
                continue
            key = (
                ch["pin"],
                tuple(ch["baseline"]),
                tuple(ch["new"]),
                ch.get("target", ""),
            )
            aggregated.setdefault(key, {"sources": []})["sources"].append(ch["source"])
        for (pin, old_list, new_list, target), info in aggregated.items():
            old = "/".join(display_net(x) for x in old_list)
            new = "/".join(display_net(x) for x in new_list)
            sources = "+".join(dict.fromkeys(info["sources"]))
            actual_lines.append(
                f"绿板 J_UART1 pin{pin}: {old} -> {new} [{target} 允许, 来源 {sources}]"
            )
        for un in green.get("design_unexpected", []) + green.get("final_unexpected", []):
            if un.get("designator") == EXPECTED_DES:
                actual_lines.append(f"绿板 J_UART1 未预期: {un.get('message')}")
        green["actual_change_lines"] = actual_lines

    # ---------------- Global risk summary ----------------
    risks: list[str] = []
    if result["baseline_errors"]:
        risks.append(
            f"基线自测失败 {len(result['baseline_errors'])} 项：repo PCB/原理图与 bd/gd/pd.sch 或文件自身不一致，先修复输入/解析问题，不能据此判断 Rev E。"
        )
    if result["design_errors"]:
        risks.append(
            f"design 静态一致性失败 {len(result['design_errors'])} 项：Rev E PCB/原理图/器件UUID/封装/Unique ID/焊盘记录存在冲突（见上）。"
        )
    if result["final_errors"]:
        risks.append(
            f"最终核对失败 {len(result['final_errors'])} 项：最终网表与 Rev E PCB/原理图不匹配、缺少文件或连通性错误（见上）。"
        )
    if result["unexpected"]:
        risks.append(
            f"存在 {len(result['unexpected'])} 条未预期差异（含非绿板 J_UART1 pin1/3/4 或非允许目标）：必须修正并重新同步原理图-PCB-重新导出网表。"
        )
    final_all_present = all(final_exists.values()) and mode_effective != "baseline"
    if mode_effective == "baseline":
        missing_final = [BOARDS[b]["final_net"] for b in BOARD_ORDER if not final_exists[b]]
        risks.append(
            "当前仅有基线自测/设计静态对比"
            + (f"；缺少最终网表 {', '.join(missing_final)}" if missing_final else "")
            + "。最终 Rev E 网表尚未核对，不能把基线自测 PASS 当作 Rev E 验证通过。"
        )
    if green_d and green_b and not green.get("design_allowed_changes") and not green.get("net_changes"):
        risks.append(
            "design 当前与 repo 静态一致，尚未观察到计划的绿板 J_UART1 pin1=NC/pin3=RX/pin4=TX 修改；若准备投板需先在 design 完成修改并导出 b/g/p.sch。"
        )
    # 绿板 UART 专项风险
    green_links: list[str] = []
    if green_d:
        jd = green_d["parts"].get(EXPECTED_DES, {})
        jd_nets = jd.get("pin_nets", {})
        if norm_net(jd_nets.get("3")) in EXPECTED_PINS["3"]["accepted"] and norm_net(jd_nets.get("3")) != norm_net(green_b["parts"].get(EXPECTED_DES, {}).get("pin_nets", {}).get("3")):
            green_links.append(f"pin3={display_net(jd_nets.get('3'))}")
        if norm_net(jd_nets.get("4")) in EXPECTED_PINS["4"]["accepted"] and norm_net(jd_nets.get("4")) != norm_net(green_b["parts"].get(EXPECTED_DES, {}).get("pin_nets", {}).get("4")):
            green_links.append(f"pin4={display_net(jd_nets.get('4'))}")
        if is_nc_net(jd_nets.get("1")):
            green_links.append(f"pin1={display_net(jd_nets.get('1'))}")
    if green_links:
        risks.append(
            "绿板 J_UART1 已见允许变化 ("
            + ", ".join(green_links)
            + ")：重点复核 pin3 必须与 U1.31(PA10/UART1_RX) 同网、pin4 必须与 U1.30(PA9/UART1_TX) 同网；"
            "若用孤立的 RX/TX 标签会与 MCU 断开；pin1 必须是真正无网络/No-Connect，若使用名为 NC 的网络不得与其它脚共网。"
        )
    else:
        risks.append(
            "计划变更涉及绿板 J_UART1 pin1(3V3->NC)、pin3(UART1_TX->RX/UART1_RX)、pin4(UART1_RX->TX/UART1_TX)："
            "必须保证 pin3 与 U1.31(PA10/UART1_RX) 同网、pin4 与 U1.30(PA9/UART1_TX) 同网，且 U1/其它网络保持不变；"
            "若只改连接器标签为孤立 RX/TX 网会断开 MCU。"
        )
    risks.append(
        "多焊盘风险：J_UART1 为 4 个单焊盘；工具已按物理焊盘逐条核对 PAD_NET 与内嵌 FOOTPRINT PAD（同号多焊盘、缺记录、焊盘数变化都会报未预期）。"
        "基线三板同号多焊盘为 0；若最终改封装或只同步原理图未同步 PCB，可能只改到部分焊盘/网络。"
    )
    risks.append(
        "蓝板 J_UART1 pin1 仍为 5V；绿板 pin1 改 NC 可避免 5V 反灌/误接，但蓝板 pin1 仍带电，直通线/连接器 pin1 仍需保证不短路；"
        "pin3/pin4 交换后只解决直通 TX-TX，不增加隔离/保护，绿板无独立固件及逐路过流/短路/过温保护等 Rev D 系统风险不变。"
    )
    if final_all_present and not result["unexpected"] and not result["final_errors"]:
        # 若最终文件齐全但计划变更没出现，给明确警告
        missing_plan = [
            f"pin{p}"
            for p in ("1", "3", "4")
            if not any(
                ch["board"] == EXPECTED_BOARD and ch["designator"] == EXPECTED_DES and ch["pin"] == p
                for ch in result["allowed_changes"]
            )
        ]
        if missing_plan:
            w = issue(
                "planned_change_not_observed",
                f"最终网表已提供且自洽，但未观察到计划变更脚位: {', '.join(missing_plan)}（仍按允许差异之外处理为提示，不判失败；请确认是否尚未应用修改）",
                board=EXPECTED_BOARD,
            )
            result["warnings"].append(w)
            risks.append(
                "最终文件存在但计划变更未完整出现（" + ", ".join(missing_plan) + "）；请确认导出的确实是最新 Rev E。"
            )
    risks.append(
        "静态检查边界：不替代嘉立创 ERC/DRC、铜箔/间距/热/浪涌/EMC 与实板测试；最终 b/g/p.sch 必须来自最终工程 data.net，并与最终 PCB/原理图同时保存/重导制造文件。"
    )
    result["risks"] = risks

    # 将全局未预期与各板重复列表去重汇总
    # 各板列表已包含相同 issue 对象；result["unexpected"] 已是权威列表。
    result["all_pad_issues"] = []
    for it in (
        result["baseline_errors"]
        + result["design_errors"]
        + result["final_errors"]
        + result["unexpected"]
    ):
        code = it.get("code", "")
        if any(token in code for token in ("pad", "multi_pad", "footprint")):
            result["all_pad_issues"].append(it)

    failed = bool(
        result["baseline_errors"]
        or result["design_errors"]
        or result["final_errors"]
        or result["unexpected"]
    )
    if failed:
        status = "FAIL"
        exit_code = 1
    elif mode_effective == "baseline":
        status = "PASS_BASELINE_SELF_TEST"
        exit_code = 0
    else:
        status = "PASS"
        exit_code = 0
    result["status"] = status
    result["exit_code"] = exit_code
    elapsed = time.perf_counter() - started
    result["usage"] = {
        "files_read": reader.files,
        "bytes_read": reader.bytes,
        "elapsed_s": round(elapsed, 4),
        "read_paths": [relpath(Path(p)) for p in reader.paths],
    }

    # Remove heavy internal parse objects before JSON rendering; text renderer already uses board info only.
    for b in result["boards"].values():
        for key in ("_pcb_b", "_pcb_d", "_sch_b", "_sch_d", "_net_b", "_net_f", "_final_changes"):
            b.pop(key, None)

    if args.json:
        # Keep text-only uart_rows etc; all JSON serializable.
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(render_text(result))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
