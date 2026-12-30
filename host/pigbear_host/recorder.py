from __future__ import annotations

import argparse
import errno
import csv
import json
import math
import socket
import sys
import time
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_REPO_ROOT = Path(__file__).resolve().parents[2]
for _path in (_REPO_ROOT, _REPO_ROOT / "host", _REPO_ROOT / "protocol"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

try:  # package import (python -m host.pigbear_host.recorder)
    from .alarms import (
        DEFAULT_THRESHOLDS,
        EVENT_LEVEL_NAMES,
        HostThresholds,
        active_alarms,
        event_label,
        fault_bit_labels,
        mode_label,
    )
except ImportError:  # direct script execution
    from pigbear_host.alarms import (  # type: ignore
        DEFAULT_THRESHOLDS,
        EVENT_LEVEL_NAMES,
        HostThresholds,
        active_alarms,
        event_label,
        fault_bit_labels,
        mode_label,
    )

import pigbear_protocol as proto

RAW_FILENAME = "raw.bin"
TELEMETRY_FILENAME = "telemetry.csv"
FRAMES_FILENAME = "frames.csv"
STATS_FILENAME = "stats.json"

TELEMETRY_COLUMNS = [
    "received_at",
    "recv_monotonic_s",
    "recv_offset_s",
    "raw_offset",
    "frame_len",
    "seq",
    "robot_timestamp_ms",
    "pitch_deg",
    "roll_deg",
    "yaw_rate_dps",
    "susp_fl_mm",
    "susp_fr_mm",
    "susp_rl_mm",
    "susp_rr_mm",
    "battery_mv",
    "temperature_c",
    "humidity_pct",
    "gas_ppm",
    "rpm_fl",
    "rpm_fr",
    "rpm_rl",
    "rpm_rr",
    "mode",
    "mode_name",
    "fault_flags",
    "link_rssi_dbm",
    "reserved",
    "alarm_sources",
]

FRAME_COLUMNS = [
    "received_at",
    "recv_monotonic_s",
    "recv_offset_s",
    "raw_offset",
    "frame_len",
    "msg_type",
    "msg_name",
    "seq",
    "detail",
]

_METRIC_GETTERS = [
    ("pitch_deg", lambda t: float(t.pitch_deg), 4),
    ("roll_deg", lambda t: float(t.roll_deg), 4),
    ("yaw_rate_dps", lambda t: float(t.yaw_rate_dps), 4),
    ("susp_fl_mm", lambda t: float(t.suspension_mm[0]), 4),
    ("susp_fr_mm", lambda t: float(t.suspension_mm[1]), 4),
    ("susp_rl_mm", lambda t: float(t.suspension_mm[2]), 4),
    ("susp_rr_mm", lambda t: float(t.suspension_mm[3]), 4),
    ("battery_mv", lambda t: float(t.battery_mv), 3),
    ("temperature_c", lambda t: float(t.temperature_c), 4),
    ("humidity_pct", lambda t: float(t.humidity_pct), 4),
    ("gas_ppm", lambda t: float(t.gas_ppm), 4),
    ("rpm_fl", lambda t: float(t.wheel_rpm[0]), 3),
    ("rpm_fr", lambda t: float(t.wheel_rpm[1]), 3),
    ("rpm_rl", lambda t: float(t.wheel_rpm[2]), 3),
    ("rpm_rr", lambda t: float(t.wheel_rpm[3]), 3),
    ("link_rssi_dbm", lambda t: float(t.link_rssi_dbm), 3),
]

_MAX_RECENT_EVENTS = 200

def _round(value: float, digits: int = 6) -> Optional[float]:
    if value is None or not math.isfinite(value):
        return None
    return round(float(value), digits)

def _iso_from_epoch(epoch: float) -> str:
    return datetime.fromtimestamp(float(epoch)).astimezone().isoformat(timespec="milliseconds")

def _msg_name(msg_type: int) -> str:
    try:
        return proto.MsgType(int(msg_type)).name
    except ValueError:
        return f"UNKNOWN_{int(msg_type):02X}"

def _frame_detail(frame: proto.Frame) -> str:
    try:
        msg = frame.decode()
    except Exception as exc:  # pragma: no cover - parser already validated
        return f"decode_error={exc}"
    if isinstance(msg, proto.Hello):
        return (
            f"fw={msg.fw_major}.{msg.fw_minor}.{msg.fw_patch};"
            f"caps=0x{int(msg.capabilities):04X};max_payload={msg.max_payload}"
        )
    if isinstance(msg, proto.Telemetry):
        return (
            f"robot_ts_ms={msg.timestamp_ms};mode={msg.mode};"
            f"fault_flags=0x{int(msg.fault_flags):02X}"
        )
    if isinstance(msg, proto.Heartbeat):
        return f"uptime_ms={msg.uptime_ms}"
    if isinstance(msg, proto.Ack):
        return f"acked_seq={msg.acked_seq};status={msg.status};detail={msg.detail}"
    if isinstance(msg, proto.Event):
        return f"level={msg.level};code=0x{int(msg.code):04X};value={msg.value}"
    if isinstance(msg, proto.Command):
        return f"mode_target={msg.mode_target};command_flags={msg.command_flags}"
    return ""

@dataclass(frozen=True)
class FrameRecord:
    """One validated frame as observed by the recorder."""

    received_at: str
    recv_monotonic_s: float
    recv_offset_s: float
    raw_offset: Optional[int]
    frame_len: int
    msg_type: int
    msg_name: str
    seq: int
    frame: proto.Frame
    message: Any

class TelemetryRecorder:
    def __init__(
        self,
        output_dir: Path,
        *,
        thresholds: Optional[HostThresholds] = None,
    ) -> None:
        self.output_dir = Path(output_dir)
        self.thresholds = thresholds or DEFAULT_THRESHOLDS

        self.parser = proto.StreamParser()
        self._started = False
        self._finished = False
        self._start_mono: Optional[float] = None
        self._start_epoch: Optional[float] = None
        self._source: Dict[str, Any] = {"mode": "synthetic"}
        self._last_rx_mono: Optional[float] = None
        self._first_rx_mono: Optional[float] = None
        self._raw_bytes = 0
        self._recv_chunks = 0
        self._frame_count = 0
        self._telemetry_count = 0
        self._search_buf = bytearray()
        self._search_base = 0

        self._raw_file = None
        self._telemetry_file = None
        self._frames_file = None
        self._telemetry_writer = None
        self._frames_writer = None

        self._type_stats: Dict[str, Dict[str, Any]] = {}
        self._observed_seq = set()
        self._last_seen = {}
        self._ordinal = 0
        self._metrics: Dict[str, Dict[str, Any]] = {}
        self._mode_counts: Dict[str, int] = {}
        self._fault_bit_counts: Dict[str, int] = {}
        self._fault_ever: set = set()
        self._last_fault_flags: Optional[int] = None
        self._event_counts: Dict[str, int] = {}
        self._event_level_counts: Dict[str, int] = {}
        self._recent_events: List[Dict[str, Any]] = []
        self._derived_counts: Dict[Tuple[str, str], Dict[str, Any]] = {}
        self._samples_with_alarms = 0
        self._error_samples = 0
        self._warning_samples = 0
        self._last_telemetry: Optional[Dict[str, Any]] = None
        self._hello: Optional[Dict[str, Any]] = None
        self._last_stats: Optional[Dict[str, Any]] = None

    def start(self, mono_time: Optional[float] = None, source: Optional[Dict[str, Any]] = None) -> "TelemetryRecorder":
        if self._started:
            return self
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self._start_mono = time.monotonic() if mono_time is None else float(mono_time)
        self._start_epoch = time.time()
        if source:
            self._source = dict(source)
        raw_path = self.output_dir / RAW_FILENAME
        self._raw_file = open(raw_path, "wb")
        self._telemetry_file = open(self.output_dir / TELEMETRY_FILENAME, "w", encoding="utf-8", newline="")
        self._telemetry_writer = csv.writer(self._telemetry_file)
        self._telemetry_writer.writerow(TELEMETRY_COLUMNS)
        self._frames_file = open(self.output_dir / FRAMES_FILENAME, "w", encoding="utf-8", newline="")
        self._frames_writer = csv.writer(self._frames_file)
        self._frames_writer.writerow(FRAME_COLUMNS)
        self._started = True
        return self

    def __enter__(self) -> "TelemetryRecorder":
        return self.start()

    def __exit__(self, exc_type, exc, tb) -> None:
        if not self._finished:
            self.finish(status="error" if exc is not None else "completed", error=str(exc) if exc else None)

    def feed(
        self,
        data: bytes,
        *,
        recv_mono: Optional[float] = None,
        wall_time: Optional[float] = None,
    ) -> List[FrameRecord]:
        """Consume one received byte chunk and return the frames parsed from it."""
        if self._finished:
            raise RuntimeError("recorder is already finished")
        if isinstance(data, (bytearray, memoryview)):
            data = bytes(data)
        if not isinstance(data, bytes):
            raise TypeError("feed expects bytes-like input")
        recv_mono = time.monotonic() if recv_mono is None else float(recv_mono)
        wall_epoch = time.time() if wall_time is None else float(wall_time)
        if not self._started:
            self.start(mono_time=recv_mono)
        if not data:
            return []
        assert self._raw_file is not None and self._telemetry_writer is not None and self._frames_writer is not None
        assert self._start_mono is not None

        self._raw_file.write(data)
        self._raw_file.flush()
        self._raw_bytes += len(data)
        self._recv_chunks += 1
        if self._first_rx_mono is None:
            self._first_rx_mono = recv_mono
        self._last_rx_mono = recv_mono

        frames = self.parser.feed(data)
        self._search_buf.extend(data)
        received_at = _iso_from_epoch(wall_epoch)
        offset_s = recv_mono - self._start_mono

        records: List[FrameRecord] = []
        for frame in frames:
            raw_offset = self._locate_raw_offset(frame.raw)
            self._frame_count += 1
            name = _msg_name(frame.msg_type)
            message: Any = None
            try:
                message = frame.decode()
            except proto.ProtocolError:  # pragma: no cover - StreamParser validates
                message = None
            record = FrameRecord(
                received_at=received_at,
                recv_monotonic_s=recv_mono,
                recv_offset_s=offset_s,
                raw_offset=raw_offset,
                frame_len=len(frame.raw),
                msg_type=int(frame.msg_type),
                msg_name=name,
                seq=int(frame.seq),
                frame=frame,
                message=message,
            )
            records.append(record)
            self._update_timing(name, frame.msg_type, recv_mono)
            self._update_sequence(name, frame.seq, offset_s)

            self._frames_writer.writerow(
                [
                    received_at,
                    f"{recv_mono:.6f}",
                    f"{offset_s:.6f}",
                    raw_offset if raw_offset is not None else "",
                    len(frame.raw),
                    int(frame.msg_type),
                    name,
                    int(frame.seq),
                    _frame_detail(frame),
                ]
            )
            if isinstance(message, proto.Telemetry):
                self._record_telemetry(
                    message,
                    received_at=received_at,
                    recv_mono=recv_mono,
                    offset_s=offset_s,
                    raw_offset=raw_offset,
                    record=record,
                )
            elif isinstance(message, proto.Event):
                self._record_event(message, received_at, offset_s, frame.seq)
            elif isinstance(message, proto.Hello):
                self._hello = {
                    "protocol_version": int(message.protocol_version),
                    "robot_class": int(message.robot_class),
                    "firmware": f"{message.fw_major}.{message.fw_minor}.{message.fw_patch}",
                    "capabilities": int(message.capabilities),
                    "max_payload": int(message.max_payload),
                    "seq": int(frame.seq),
                    "received_at": received_at,
                }
        return records

    def _locate_raw_offset(self, frame_raw: bytes) -> Optional[int]:
        idx = self._search_buf.find(frame_raw)
        if idx < 0:
            return None
        offset = self._search_base + idx
        del self._search_buf[: idx + len(frame_raw)]
        self._search_base += idx + len(frame_raw)
        return offset

    def _type_entry(self, name: str) -> Dict[str, Any]:
        entry = self._type_stats.get(name)
        if entry is None:
            entry = {
                "count": 0,
                "first": None,
                "last": None,
                "min_dt": None,
                "max_dt": None,
                "sum_dt": 0.0,
                "interval_count": 0,
                "last_seq": None,
                "duplicates": 0,
                "resets": 0,
                "gap_candidates": [],
            }
            self._type_stats[name] = entry
        return entry

    def _update_timing(self, name: str, msg_type: int, recv_mono: float) -> None:
        entry = self._type_entry(name)
        if entry["first"] is None:
            entry["first"] = recv_mono
        elif entry["last"] is not None:
            dt = recv_mono - entry["last"]
            entry["sum_dt"] += dt
            entry["interval_count"] += 1
            entry["min_dt"] = dt if entry["min_dt"] is None else min(entry["min_dt"], dt)
            entry["max_dt"] = dt if entry["max_dt"] is None else max(entry["max_dt"], dt)
        entry["last"] = recv_mono
        entry["count"] += 1
        entry["msg_type"] = int(msg_type)

    def _update_sequence(self, name: str, seq: int, offset_s: float) -> None:
        entry = self._type_entry(name)
        self._ordinal += 1
        if name == "HELLO" and self._ordinal > 1:
            for previous in self._type_stats.values():
                previous["last_seq"] = None
            entry["resets"] += 1
            self._last_seen.clear()
        last = entry["last_seq"]
        if last is not None:
            delta = (int(seq) - int(last)) & 0xff
            if delta == 0:
                entry["duplicates"] += 1
            elif delta > 1:
                start = entry["ordinal"]
                missing = [(last+i) & 0xff for i in range(1, delta)
                           if self._last_seen.get((last+i) & 0xff, -1) < start]
                if missing:
                    entry["gap_candidates"].append(dict(
                        after_seq=int(last), before_seq=int(seq), missing_seq=missing,
                        start=start, end=self._ordinal, recv_offset_s=_round(offset_s, 6)))
        entry["last_seq"] = int(seq)
        entry["ordinal"] = self._ordinal
        self._last_seen[int(seq)] = self._ordinal
        self._observed_seq.add(int(seq))

    def _record_telemetry(
        self,
        t: proto.Telemetry,
        *,
        received_at: str,
        recv_mono: float,
        offset_s: float,
        raw_offset: Optional[int],
        record: FrameRecord,
    ) -> None:
        self._telemetry_count += 1
        alarms = active_alarms(t, self.thresholds)
        if alarms:
            self._samples_with_alarms += 1
            if any(a.severity == "error" for a in alarms):
                self._error_samples += 1
            if any(a.severity == "warning" for a in alarms):
                self._warning_samples += 1
            for alarm in alarms:
                key = (alarm.severity, alarm.source)
                item = self._derived_counts.get(key)
                if item is None:
                    item = {
                        "severity": alarm.severity,
                        "source": alarm.source,
                        "label": alarm.label,
                        "count": 0,
                    }
                    self._derived_counts[key] = item
                item["count"] += 1

        mode_name = _mode_name(int(t.mode))
        self._mode_counts[mode_name] = self._mode_counts.get(mode_name, 0) + 1

        flags = int(t.fault_flags)
        self._last_fault_flags = flags
        for bit in range(8):
            if flags & (1 << bit):
                key = str(bit)
                self._fault_bit_counts[key] = self._fault_bit_counts.get(key, 0) + 1
                self._fault_ever.add(bit)

        for name, getter, _digits in _METRIC_GETTERS:
            value = float(getter(t))
            item = self._metrics.get(name)
            if item is None:
                item = {"count": 0, "min": value, "max": value, "sum": 0.0, "last": value}
                self._metrics[name] = item
            item["min"] = min(item["min"], value)
            item["max"] = max(item["max"], value)
            item["sum"] += value
            item["last"] = value
            item["count"] += 1

        self._last_telemetry = {
            "received_at": received_at,
            "seq": int(record.seq),
            "robot_timestamp_ms": int(t.timestamp_ms),
            "mode": int(t.mode),
            "mode_name": mode_label(t.mode),
            "fault_flags": flags,
            "pitch_deg": float(t.pitch_deg),
            "roll_deg": float(t.roll_deg),
            "yaw_rate_dps": float(t.yaw_rate_dps),
            "suspension_mm": [float(v) for v in t.suspension_mm],
            "battery_mv": int(t.battery_mv),
            "temperature_c": float(t.temperature_c),
            "humidity_pct": float(t.humidity_pct),
            "gas_ppm": float(t.gas_ppm),
            "wheel_rpm": [int(v) for v in t.wheel_rpm],
            "link_rssi_dbm": int(t.link_rssi_dbm),
        }

        assert self._telemetry_writer is not None
        self._telemetry_writer.writerow(
            [
                received_at,
                f"{recv_mono:.6f}",
                f"{offset_s:.6f}",
                raw_offset if raw_offset is not None else "",
                len(record.frame.raw),
                int(record.seq),
                int(t.timestamp_ms),
                t.pitch_deg,
                t.roll_deg,
                t.yaw_rate_dps,
                *t.suspension_mm,
                int(t.battery_mv),
                t.temperature_c,
                t.humidity_pct,
                t.gas_ppm,
                *t.wheel_rpm,
                int(t.mode),
                mode_label(t.mode),
                int(t.fault_flags),
                int(t.link_rssi_dbm),
                int(t.reserved),
                ";".join(f"{a.severity}:{a.source}" for a in alarms),
            ]
        )

    def _record_event(self, event: proto.Event, received_at: str, offset_s: float, seq: int) -> None:
        code = int(event.code)
        key = str(code)
        self._event_counts[key] = self._event_counts.get(key, 0) + 1
        level_name = EVENT_LEVEL_NAMES.get(int(event.level), f"level_{int(event.level)}")
        self._event_level_counts[level_name] = self._event_level_counts.get(level_name, 0) + 1
        if len(self._recent_events) < _MAX_RECENT_EVENTS:
            self._recent_events.append(
                {
                    "received_at": received_at,
                    "recv_offset_s": _round(offset_s, 6),
                    "seq": int(seq),
                    "level": int(event.level),
                    "level_name": level_name,
                    "code": code,
                    "code_hex": f"0x{code:04X}",
                    "label": event_label(code),
                    "value": int(event.value),
                }
            )

    def finish(
        self,
        *,
        status: str = "completed",
        error: Optional[str] = None,
        mono_time: Optional[float] = None,
        source: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        if self._finished and self._last_stats is not None:
            return self._last_stats
        if not self._started:
            self.start()
        assert self._start_mono is not None
        end_mono = time.monotonic() if mono_time is None else float(mono_time)
        if source:
            self._source.update(source)
        for handle in (self._raw_file, self._telemetry_file, self._frames_file):
            if handle is not None:
                try:
                    handle.flush()
                except OSError:
                    pass
                handle.close()
        self._raw_file = self._telemetry_file = self._frames_file = None
        self._finished = True
        duration_s = max(0.0, end_mono - self._start_mono)

        all_gaps: List[Tuple[float, str, Dict[str, Any]]] = []
        for name, entry in self._type_stats.items():
            for gap in entry["gap_candidates"]:
                all_gaps.append((float(gap["recv_offset_s"] or 0.0), name, gap))
        all_gaps.sort(key=lambda item: item[2]["end"])
        claimed_missing = {}
        loss_events: List[Dict[str, Any]] = []
        attributed_by_type: Dict[str, List[Dict[str, Any]]] = {}
        for _offset, name, gap in all_gaps:
            novel = [
                seq
                for seq in gap["missing_seq"]
                if claimed_missing.get(seq, -1) <= gap["start"]
            ]
            if not novel:
                continue
            claimed_missing.update(dict.fromkeys(novel, gap["end"]))
            event = {
                "message_type": name,
                "after_seq": gap["after_seq"],
                "before_seq": gap["before_seq"],
                "missing_seq": novel,
                "recv_offset_s": gap["recv_offset_s"],
            }
            loss_events.append(event)
            attributed_by_type.setdefault(name, []).append(event)
        by_type_seq: Dict[str, Dict[str, Any]] = {}
        for name, entry in sorted(self._type_stats.items()):
            events = attributed_by_type.get(name, [])
            by_type_seq[name] = {
                "last_seq": entry["last_seq"],
                "duplicates": entry["duplicates"],
                "resets": entry["resets"],
                "missing_frames": sum(len(event["missing_seq"]) for event in events),
                "loss_events": events,
            }
        loss_events.sort(key=lambda e: (e["recv_offset_s"] is None, e["recv_offset_s"] or 0.0))
        missing_total = sum(len(e["missing_seq"]) for e in loss_events)
        duplicates_total = sum(e["duplicates"] for e in self._type_stats.values())
        resets_total = sum(e["resets"] for e in self._type_stats.values())

        messages: Dict[str, Any] = {}
        all_names = [m.name for m in proto.MsgType]
        for name in all_names:
            entry = self._type_stats.get(name)
            if entry is None:
                messages[name] = {
                    "type": int(getattr(proto.MsgType, name)),
                    "count": 0,
                    "rate_hz": None,
                    "capture_rate_hz": None,
                    "mean_interval_s": None,
                    "min_interval_s": None,
                    "max_interval_s": None,
                    "first_recv_offset_s": None,
                    "last_recv_offset_s": None,
                    "sequence": {
                        "last_seq": None,
                        "duplicates": 0,
                        "resets": 0,
                        "missing_frames": 0,
                        "loss_events": [],
                    },
                }
                continue
            span = None
            if entry["first"] is not None and entry["last"] is not None:
                span = entry["last"] - entry["first"]
            interval_count = entry["interval_count"]
            rate_hz = None
            if span is not None and span > 0:
                rate_hz = _round((entry["count"] - 1) / span, 3)
            capture_rate = _round(entry["count"] / duration_s, 3) if duration_s > 0 else None
            messages[name] = {
                "type": int(entry.get("msg_type", getattr(proto.MsgType, name))),
                "count": int(entry["count"]),
                "rate_hz": rate_hz,
                "capture_rate_hz": capture_rate,
                "mean_interval_s": _round(entry["sum_dt"] / interval_count, 6) if interval_count else None,
                "min_interval_s": _round(entry["min_dt"], 6) if entry["min_dt"] is not None else None,
                "max_interval_s": _round(entry["max_dt"], 6) if entry["max_dt"] is not None else None,
                "first_recv_offset_s": _round(entry["first"] - self._start_mono, 6) if entry["first"] is not None else None,
                "last_recv_offset_s": _round(entry["last"] - self._start_mono, 6) if entry["last"] is not None else None,
                "sequence": by_type_seq.get(name, {
                    "last_seq": None,
                    "duplicates": 0,
                    "resets": 0,
                    "missing_frames": 0,
                    "loss_events": [],
                }),
            }

        amplitude: Dict[str, Any] = {}
        for name, _getter, digits in _METRIC_GETTERS:
            item = self._metrics.get(name)
            if item is None or item["count"] == 0:
                amplitude[name] = {"count": 0, "min": None, "max": None, "mean": None, "range": None, "last": None}
                continue
            amplitude[name] = {
                "count": int(item["count"]),
                "min": _round(item["min"], digits),
                "max": _round(item["max"], digits),
                "mean": _round(item["sum"] / item["count"], digits + 2),
                "range": _round(item["max"] - item["min"], digits),
                "last": _round(item["last"], digits),
            }

        events_by_code = []
        for key, count in sorted(self._event_counts.items(), key=lambda kv: int(kv[0])):
            code = int(key)
            events_by_code.append(
                {
                    "code": code,
                    "code_hex": f"0x{code:04X}",
                    "label": event_label(code),
                    "count": count,
                }
            )
        fault_bits = {
            "last_fault_flags": self._last_fault_flags,
            "last_labels": fault_bit_labels(self._last_fault_flags) if self._last_fault_flags is not None else [],
            "ever_set_bits": sorted(self._fault_ever),
            "ever_set_labels": sorted({label for bit in self._fault_ever for label in [fault_bit_labels(1 << bit)[0]]}),
            "samples_by_bit": dict(sorted(self._fault_bit_counts.items(), key=lambda kv: int(kv[0]))),
        }
        derived_list = sorted(
            self._derived_counts.values(),
            key=lambda a: (0 if a["severity"] == "error" else 1, a["source"]),
        )

        parser_stats = self.parser.stats.as_dict()
        parser_stats["errors"] = int(self.parser.stats.errors)
        parser_stats["pending_bytes"] = len(self.parser.pending_bytes)

        stats: Dict[str, Any] = {
            "schema": "pigbear-recorder-stats-v1",
            "status": status,
            "error": error,
            "source": dict(self._source),
            "capture": {
                "started_at": _iso_from_epoch(self._start_epoch if self._start_epoch is not None else time.time()),
                "finished_at": _iso_from_epoch(time.time()),
                "duration_s": _round(duration_s, 6),
                "recv_duration_s": _round(self._last_rx_mono - self._start_mono, 6)
                if self._last_rx_mono is not None
                else 0.0,
                "recv_chunks": int(self._recv_chunks),
                "raw_bytes": int(self._raw_bytes),
                "frames_valid": int(self._frame_count),
                "telemetry_rows": int(self._telemetry_count),
                "first_rx_monotonic_s": _round(self._first_rx_mono, 6),
                "last_rx_monotonic_s": _round(self._last_rx_mono, 6),
            },
            "read_only": {
                "is_read_only": True,
                "bytes_sent": 0,
                "tcp_writes": 0,
                "control_commands_sent": 0,
            },
            "parser": parser_stats,
            "sequence": {
                "tracked_frames": int(self._frame_count),
                "unique_observed_seq": len(self._observed_seq),
                "missing_frames": int(missing_total),
                "duplicates": int(duplicates_total),
                "resets": int(resets_total),
                "loss_events": loss_events,
                "by_message_type": by_type_seq,
                "note": (
                    "Estimated modulo-256 gaps between successive frames of each type. "
                    "Intervening types and overlapping gaps are deduplicated. HELLO resets "
                    "the baseline. Reordering and unsignaled resets are ambiguous."
                ),
            },
            "messages": messages,
            "telemetry": {
                "count": int(self._telemetry_count),
                "mode_counts": dict(sorted(self._mode_counts.items())),
                "amplitude": amplitude,
                "last": self._last_telemetry,
            },
            "alarms": {
                "telemetry_fault_flags": fault_bits,
                "events": {
                    "total": int(sum(self._event_counts.values())),
                    "by_level": dict(sorted(self._event_level_counts.items())),
                    "by_code": events_by_code,
                    "recent": self._recent_events,
                },
                "derived": {
                    "samples_evaluated": int(self._telemetry_count),
                    "samples_with_alarms": int(self._samples_with_alarms),
                    "error_samples": int(self._error_samples),
                    "warning_samples": int(self._warning_samples),
                    "by_alarm": derived_list,
                },
                "thresholds": asdict(self.thresholds),
            },
            "hello": self._hello,
            "files": {
                "raw": RAW_FILENAME,
                "telemetry_csv": TELEMETRY_FILENAME,
                "frames_csv": FRAMES_FILENAME,
                "stats_json": STATS_FILENAME,
            },
        }
        stats_path = self.output_dir / STATS_FILENAME
        with open(stats_path, "w", encoding="utf-8") as handle:
            json.dump(stats, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        self._last_stats = stats
        return stats

def _mode_name(mode: int) -> str:
    try:
        return proto.Mode(int(mode)).name
    except ValueError:
        return f"UNKNOWN_{int(mode)}"

def parse_raw_bytes(raw: bytes) -> Tuple[List[proto.Frame], proto.ParserStats]:
    """Parse a complete raw byte stream offline; returns (frames, parser stats)."""
    parser = proto.StreamParser()
    frames = parser.feed(raw)
    return frames, parser.stats

def reparse_raw_file(path: Path, chunk_size: int = 65536) -> Tuple[List[proto.Frame], proto.ParserStats]:
    """Re-parse an archived ``raw.bin`` in chunks, exactly like the live stream."""
    parser = proto.StreamParser()
    frames: List[proto.Frame] = []
    with open(Path(path), "rb") as handle:
        while True:
            chunk = handle.read(int(chunk_size))
            if not chunk:
                break
            frames.extend(parser.feed(chunk))
    return frames, parser.stats

def reparse_summary(path: Path) -> Dict[str, Any]:
    """Offline summary of a raw recording archive (used by ``--replay``)."""
    raw_path = Path(path)
    parser = proto.StreamParser()
    frames: List[proto.Frame] = []
    with open(raw_path, "rb") as handle:
        while True:
            chunk = handle.read(65536)
            if not chunk:
                break
            frames.extend(parser.feed(chunk))
    stats = parser.stats
    by_type: Dict[str, int] = {}
    telemetry_count = 0
    seqs: List[int] = []
    for frame in frames:
        name = _msg_name(frame.msg_type)
        by_type[name] = by_type.get(name, 0) + 1
        seqs.append(int(frame.seq))
        if frame.msg_type == int(proto.MsgType.TELEMETRY):
            telemetry_count += 1
    return {
        "raw_file": str(raw_path),
        "raw_bytes": raw_path.stat().st_size,
        "frames_valid": len(frames),
        "telemetry_count": telemetry_count,
        "by_type": by_type,
        "seqs": seqs,
        "parser": {**stats.as_dict(), "errors": int(stats.errors), "pending_bytes": len(parser.pending_bytes)},
    }

def record_tcp(
    host: str,
    port: int,
    output_dir: Path,
    *,
    seconds: Optional[float] = None,
    timeout: Optional[float] = None,
    connect_timeout: float = 3.0,
    idle_timeout: Optional[float] = None,
    thresholds: Optional[HostThresholds] = None,
    source_info: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    if not 0 <= int(port) <= 65535:
        raise ValueError("port must be in 0..65535")
    for label, value in (("seconds", seconds), ("timeout", timeout), ("connect_timeout", connect_timeout), ("idle_timeout", idle_timeout)):
        if value is not None and float(value) <= 0:
            raise ValueError(f"{label} must be positive")
    if connect_timeout <= 0:
        raise ValueError("connect_timeout must be positive")

    source: Dict[str, Any] = {
        "mode": "tcp",
        "host": str(host),
        "port": int(port),
        "seconds": seconds,
        "timeout": timeout,
        "connect_timeout": connect_timeout,
        "idle_timeout": idle_timeout,
    }
    if source_info:
        source.update(source_info)
    recorder = TelemetryRecorder(output_dir, thresholds=thresholds)
    recorder.start(source=source)

    overall_start = time.monotonic()
    overall_deadline = overall_start + float(timeout) if timeout is not None else None
    status = "completed"
    error: Optional[str] = None
    sock: Optional[socket.socket] = None
    try:
        connect_deadline = float(connect_timeout)
        if overall_deadline is not None:
            connect_deadline = min(connect_deadline, max(0.001, overall_deadline - time.monotonic()))

        until = time.monotonic() + connect_deadline
        for attempt in range(4):
            try:
                sock = socket.create_connection((str(host), int(port)),
                    timeout=max(0.001, until - time.monotonic()))
                break
            except OSError as exc:
                retryable = exc.errno in (errno.EADDRINUSE, errno.EADDRNOTAVAIL,
                                          errno.ECONNREFUSED, 10048, 10049, 10061)
                delay = .05 * 2**attempt
                if not retryable or attempt == 3 or time.monotonic()+delay >= until:
                    raise
                time.sleep(delay)
        connected_mono = time.monotonic()
        capture_deadline = connected_mono + float(seconds) if seconds is not None else None
        idle_deadline: Optional[float] = None
        while True:
            now = time.monotonic()
            if overall_deadline is not None and now >= overall_deadline:
                status = "timeout"
                break
            if capture_deadline is not None and now >= capture_deadline:
                status = "seconds_elapsed"
                break
            if idle_deadline is not None and now >= idle_deadline:
                status = "idle_timeout"
                break
            deadlines = [d for d in (overall_deadline, capture_deadline, idle_deadline) if d is not None]
            wait = 0.1
            if deadlines:
                wait = max(0.0, min(wait, min(deadlines) - now))
            try:
                sock.settimeout(max(0.001, wait))
                data = sock.recv(4096)
            except socket.timeout:
                continue
            except OSError as exc:
                status = "read_error"
                error = str(exc)
                break
            if not data:
                status = "peer_closed"
                break
            recorder.feed(data)
            if idle_timeout is not None:
                idle_deadline = time.monotonic() + float(idle_timeout)
    except (OSError, TimeoutError) as exc:
        status = "connect_failed" if sock is None else "read_error"
        error = str(exc)
    except KeyboardInterrupt:
        status = "interrupted"
        error = "interrupted by user"
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

    return recorder.finish(status=status, error=error)

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m host.pigbear_host.recorder",
        description="PigBear Link v1 read-only telemetry recorder (TCP / in-process simulator / offline replay).",
    )
    parser.add_argument("--host", default="127.0.0.1", help="simulator/host TCP address (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=proto.DEFAULT_TCP_PORT, help="TCP port (default 8765)")
    parser.add_argument("--out", default=None, help="output directory (default recordings/recording-<timestamp>)")
    parser.add_argument("--seconds", type=float, default=None, help="capture duration after connect (seconds)")
    parser.add_argument("--timeout", type=float, default=None, help="overall timeout including connect (seconds)")
    parser.add_argument("--connect-timeout", type=float, default=3.0, help="TCP connect timeout (seconds, default 3)")
    parser.add_argument("--idle-timeout", type=float, default=None, help="stop after this long without received bytes")
    parser.add_argument("--sim", action="store_true", help="start an in-process RobotServer on an ephemeral loopback port")
    parser.add_argument("--scenario", default="normal", help="simulator scenario when --sim is used (default normal)")
    parser.add_argument("--seed", type=int, default=42, help="simulator seed when --sim is used (default 42)")
    parser.add_argument("--replay", metavar="RAW_BIN", default=None, help="offline re-parse a raw.bin archive and print JSON summary")
    parser.add_argument("--quiet", action="store_true", help="suppress the one-line capture summary")
    return parser

def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.replay:
        summary = reparse_summary(Path(args.replay))
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0
    for label, value in (("seconds", args.seconds), ("timeout", args.timeout), ("connect_timeout", args.connect_timeout), ("idle_timeout", args.idle_timeout)):
        if value is not None and value <= 0:
            print(f"[recorder] {label} must be positive", file=sys.stderr)
            return 2

    out_dir = Path(args.out) if args.out else Path("recordings") / ("recording-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
    server = None
    host, port = args.host, int(args.port)
    source_info: Dict[str, Any] = {}
    try:
        if args.sim:
            from sim.server import RobotServer

            server = RobotServer(host="127.0.0.1", port=0, scenario=args.scenario, seed=args.seed)
            server.start()
            host, port = "127.0.0.1", int(server.port)
            source_info = {"sim": True, "scenario": args.scenario, "seed": args.seed}
        stats = record_tcp(
            host,
            port,
            out_dir,
            seconds=args.seconds,
            timeout=args.timeout,
            connect_timeout=args.connect_timeout,
            idle_timeout=args.idle_timeout,
            source_info=source_info,
        )
    finally:
        if server is not None:
            server.stop()

    if not args.quiet:
        print(
            f"[recorder] status={stats['status']} out={out_dir} raw_bytes={stats['capture']['raw_bytes']} "
            f"frames={stats['capture']['frames_valid']} telemetry={stats['telemetry']['count']} "
            f"missing_frames={stats['sequence']['missing_frames']} bytes_sent={stats['read_only']['bytes_sent']}",
            flush=True,
        )
    if stats["status"] == "interrupted":
        return 130
    return 0 if stats["status"] != "connect_failed" else 2

if __name__ == "__main__":
    sys.exit(main())
