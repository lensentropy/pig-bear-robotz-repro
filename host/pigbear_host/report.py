"""CSV history export and self-contained HTML inspection report generation."""

from __future__ import annotations

import csv
import html
import math
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Union

CSV_COLUMNS: List[str] = [
    "wall_time",
    "host_monotonic_s",
    "timestamp_ms",
    "mode",
    "mode_name",
    "armed",
    "x_m",
    "y_m",
    "yaw_rad",
    "yaw_deg",
    "pitch_deg",
    "roll_deg",
    "yaw_rate_dps",
    "susp_fl_mm",
    "susp_fr_mm",
    "susp_rl_mm",
    "susp_rr_mm",
    "battery_mv",
    "battery_v",
    "temperature_c",
    "humidity_pct",
    "gas_ppm",
    "rpm_fl",
    "rpm_fr",
    "rpm_rl",
    "rpm_rr",
    "fault_flags",
    "est_v_mps",
    "est_w_rps",
    "cmd_v_mps",
    "cmd_w_rps",
    "nav_status",
]


def export_csv(records: Iterable[Mapping[str, Any]], path: Union[str, Path], columns: Sequence[str] = CSV_COLUMNS) -> Path:
    """Write telemetry history records to *path* as UTF-8 CSV (with BOM for Excel)."""
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(columns), extrasaction="ignore")
        writer.writeheader()
        count = 0
        for record in records:
            writer.writerow({key: record.get(key, "") for key in columns})
            count += 1
    return out


# --------------------------------------------------------------------------- #
# HTML report helpers
# --------------------------------------------------------------------------- #

def _ev_field(ev: Any, key: str, default: Any = "") -> Any:
    if isinstance(ev, Mapping):
        return ev.get(key, default)
    return getattr(ev, key, default)


def _fmt(value: Any, digits: int = 2) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    if math.isnan(number):
        return "—"
    return f"{number:.{digits}f}"


def _svg_chart(
    records: Sequence[Mapping[str, Any]],
    key: str,
    title: str,
    unit: str,
    color: str,
    scale: float = 1.0,
    digits: int = 1,
) -> str:
    """Small self-contained inline SVG line chart for one telemetry record key."""
    width, height = 560, 168
    pad_l, pad_r, pad_t, pad_b = 52, 14, 20, 26
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b
    values: List[float] = []
    for rec in records:
        try:
            values.append(float(rec.get(key, 0.0)) * scale)
        except (TypeError, ValueError):
            values.append(0.0)
    escaped_title = html.escape(title)
    if not values:
        return (
            f'<div class="chart"><div class="chart-title">{escaped_title}</div>'
            f'<div class="empty">暂无采样数据</div></div>'
        )
    vmin, vmax = min(values), max(values)
    if abs(vmax - vmin) < 1e-9:
        delta = max(abs(vmax) * 0.02, 1.0)
        lo, hi = vmin - delta, vmax + delta
    else:
        margin = (vmax - vmin) * 0.12
        lo, hi = vmin - margin, vmax + margin
    n = len(values)
    denom_x = max(1, n - 1)

    def xpix(i: int) -> float:
        return pad_l + plot_w * (i / denom_x)

    def ypix(v: float) -> float:
        return pad_t + plot_h * (1.0 - (v - lo) / (hi - lo))

    pts = [(xpix(i), ypix(v)) for i, v in enumerate(values)]
    polyline = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    area = f"{pad_l:.1f},{pad_t + plot_h:.1f} " + polyline + f" {xpix(n - 1):.1f},{pad_t + plot_h:.1f}"

    # Horizontal grid lines & y labels.
    grid_parts: List[str] = []
    for frac in (0.0, 0.5, 1.0):
        gy = pad_t + plot_h * (1.0 - frac)
        gval = lo + (hi - lo) * frac
        grid_parts.append(
            f'<line x1="{pad_l}" y1="{gy:.1f}" x2="{width - pad_r}" y2="{gy:.1f}" stroke="#d9dee7" stroke-width="1"/>'
            f'<text x="{pad_l - 6}" y="{gy + 4:.1f}" text-anchor="end" font-size="10" fill="#64748b">{html.escape(format(gval, ".3g"))}</text>'
        )

    # X axis labels: duration based on robot timestamps if available, else sample index.
    duration_text = f"{n} 个采样点"
    try:
        ts0 = float(records[0].get("timestamp_ms", 0)) / 1000.0
        ts1 = float(records[-1].get("timestamp_ms", 0)) / 1000.0
        if ts1 >= ts0:
            duration_text = f"时长 {ts1 - ts0:.1f} s"
    except (TypeError, ValueError):
        pass
    latest = values[-1]
    return (
        f'<div class="chart"><div class="chart-title">{escaped_title} '
        f'<span class="chart-now">当前 {html.escape(_fmt(latest, digits))} {html.escape(unit)}</span></div>'
        f'<svg viewBox="0 0 {width} {height}" width="100%" height="{height}" role="img" aria-label="{escaped_title}">'
        + "".join(grid_parts)
        + f'<polygon points="{area}" fill="{color}" opacity="0.12"/>'
        + f'<polyline points="{polyline}" fill="none" stroke="{color}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>'
        + f'<circle cx="{pts[-1][0]:.1f}" cy="{pts[-1][1]:.1f}" r="3.2" fill="{color}"/>'
        + f'<text x="{pad_l}" y="{height - 7}" font-size="10" fill="#64748b">起始</text>'
        + f'<text x="{width - pad_r}" y="{height - 7}" text-anchor="end" font-size="10" fill="#64748b">{html.escape(duration_text)}</text>'
        + "</svg></div>"
    )


def build_html_report(
    records: Sequence[Mapping[str, Any]],
    events: Optional[Sequence[Any]] = None,
    client_info: Optional[Mapping[str, Any]] = None,
    path: Optional[Union[str, Path]] = None,
    generated_at: Optional[str] = None,
    active_alarms: Optional[Sequence[Any]] = None,
) -> str:
    """Build a self-contained HTML inspection report and optionally write it to *path*."""
    events = list(events or [])
    info: Dict[str, Any] = dict(client_info or {})
    active = list(active_alarms or [])
    generated_at = generated_at or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    recs = list(records)

    if recs:
        temps = [float(r.get("temperature_c", 0.0)) for r in recs]
        gases = [float(r.get("gas_ppm", 0.0)) for r in recs]
        batts = [float(r.get("battery_mv", 0.0)) for r in recs]
        hums = [float(r.get("humidity_pct", 0.0)) for r in recs]
        tilts = [max(abs(float(r.get("pitch_deg", 0.0))), abs(float(r.get("roll_deg", 0.0)))) for r in recs]
        max_temp, max_gas, min_batt, max_hum, max_tilt = max(temps), max(gases), min(batts), max(hums), max(tilts)
        first_ts = int(recs[0].get("timestamp_ms", 0) or 0)
        last_ts = int(recs[-1].get("timestamp_ms", 0) or 0)
        span_s = max(0.0, (last_ts - first_ts) / 1000.0)
        last = recs[-1]
    else:
        max_temp = max_gas = min_batt = max_hum = max_tilt = 0.0
        span_s = 0.0
        last = {}

    fw = info.get("firmware", "—")
    transport = info.get("transport", "—")
    err_count = sum(1 for e in events if str(_ev_field(e, "level", "info")) == "error")
    warn_count = sum(1 for e in events if str(_ev_field(e, "level", "info")) == "warning")

    # Event rows (most recent first, bounded).
    event_rows: List[str] = []
    for ev in reversed(events[-400:]):
        level = str(_ev_field(ev, "level", "info"))
        wall = str(_ev_field(ev, "wall_time", "—"))
        source = str(_ev_field(ev, "source", "robot"))
        label = str(_ev_field(ev, "label", "事件"))
        code = _ev_field(ev, "code", None)
        value = _ev_field(ev, "value", None)
        detail = str(_ev_field(ev, "detail", "") or "")
        code_text = "—" if code is None else f"0x{int(code):04X}"
        value_text = "—" if value is None else str(value)
        src_text = "机器人" if source == "robot" else "上位机"
        event_rows.append(
            f'<tr class="lv-{html.escape(level)}"><td class="mono">{html.escape(wall)}</td>'
            f'<td><span class="badge {html.escape(level)}">{html.escape(level.upper())}</span></td>'
            f'<td>{html.escape(src_text)}</td><td>{html.escape(label)}</td>'
            f'<td class="mono">{html.escape(code_text)}</td><td class="mono">{html.escape(value_text)}</td>'
            f'<td>{html.escape(detail)}</td></tr>'
        )
    event_html = (
        "".join(event_rows) if event_rows else '<tr><td colspan="7" class="empty">本次会话没有事件记录</td></tr>'
    )

    alarm_html_rows: List[str] = []
    for alarm in active:
        sev = getattr(alarm, "severity", "info")
        alarm_html_rows.append(
            f'<tr><td><span class="badge {html.escape(str(sev))}">{html.escape(str(sev).upper())}</span></td>'
            f'<td>{html.escape(str(getattr(alarm, "label", alarm)))}</td>'
            f'<td>{html.escape(str(getattr(alarm, "detail", "")))}</td></tr>'
        )
    active_html = (
        "".join(alarm_html_rows) if alarm_html_rows else '<tr><td colspan="3" class="empty">当前无活动告警</td></tr>'
    )

    susp = [_fmt(last.get(k, 0.0), 1) for k in ("susp_fl_mm", "susp_fr_mm", "susp_rl_mm", "susp_rr_mm")]
    rpm = [_fmt(last.get(k, 0.0), 0) for k in ("rpm_fl", "rpm_fr", "rpm_rl", "rpm_rr")]
    charts = "".join(
        [
            _svg_chart(recs, "temperature_c", "温度", "°C", "#ef4444", 1.0, 1),
            _svg_chart(recs, "gas_ppm", "MQ-2 可燃气体浓度", "ppm", "#f59e0b", 1.0, 1),
            _svg_chart(recs, "battery_mv", "电池电压", "V", "#22c55e", 0.001, 2),
            _svg_chart(recs, "humidity_pct", "湿度", "%RH", "#38bdf8", 1.0, 1),
        ]
    )

    doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>PIG-BEAR 巡检报告 · {html.escape(generated_at)}</title>
<style>
  :root {{ color-scheme: light; }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; background: #fff; color: #0f172a; font-family: "Microsoft YaHei", "Segoe UI", Arial, sans-serif; }}
  .page {{ max-width: 1120px; margin: 0 auto; padding: 28px 24px 48px; }}
  header {{ border-bottom: 2px solid #254953; padding: 8px 0 18px; }}
  header h1 {{ margin: 0 0 6px; font-size: 26px; letter-spacing: 0.5px; }}
  header .sub {{ color: #496069; font-size: 13px; }}
  .cards {{ display: grid; grid-template-columns: repeat(6, 1fr); gap: 12px; margin: 18px 0; }}
  .card {{ background: #fff; border-radius: 2px; padding: 12px 14px; border: 1px solid #e2e8f0; }}
  .card .k {{ color: #64748b; font-size: 11px; }}
  .card .v {{ font-size: 19px; font-weight: 700; margin-top: 4px; color: #0f172a; }}
  section {{ background: #fff; border-radius: 2px; padding: 18px 20px; margin: 16px 0; border: 1px solid #e2e8f0; }}
  section h2 {{ margin: 0 0 12px; font-size: 16px; color: #0f172a; border-left: 4px solid #285e69; padding-left: 8px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12.5px; }}
  th {{ text-align: left; color: #64748b; font-weight: 600; padding: 6px 8px; border-bottom: 2px solid #e2e8f0; background: #f8fafc; }}
  td {{ padding: 6px 8px; border-bottom: 1px solid #eef2f7; vertical-align: top; }}
  .mono {{ font-family: Consolas, "Courier New", monospace; font-size: 12px; }}
  .badge {{ display: inline-block; border-radius: 2px; padding: 2px 8px; font-size: 10.5px; font-weight: 700; }}
  .badge.info {{ background: #e0f2fe; color: #0369a1; }}
  .badge.warning {{ background: #fef3c7; color: #b45309; }}
  .badge.error {{ background: #fee2e2; color: #b91c1c; }}
  .empty {{ color: #94a3b8; text-align: center; padding: 16px !important; }}
  .charts {{ display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }}
  .chart {{ border: 1px solid #e2e8f0; border-radius: 2px; padding: 10px 12px; background: #fbfdff; }}
  .chart-title {{ font-size: 12.5px; font-weight: 600; color: #334155; margin-bottom: 4px; }}
  .chart-now {{ float: right; color: #0f766e; font-weight: 600; }}
  .kv {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px 18px; font-size: 12.5px; }}
  .kv div span {{ color: #64748b; display: inline-block; min-width: 86px; }}
  .page {{ font-variant-numeric: tabular-nums; }}
  section {{ overflow-x: auto; }}
  @media (max-width: 950px) {{ .cards, .kv {{ grid-template-columns: repeat(2, 1fr); }} }}
  @media (max-width: 680px) {{ .charts, .kv {{ grid-template-columns: 1fr; }} .page {{ padding: 12px; }} }}
  @media print {{
    .page {{ padding: 0; }} section {{ overflow: visible; padding: 8px 0; border: none; }}
    .chart, .card, tr, .kv {{ break-inside: avoid; }} h2 {{ break-after: avoid; }}
    .cards {{ grid-template-columns: repeat(3, 1fr); }} td {{ overflow-wrap: anywhere; }}
  }}
</style>
</head>
<body>
<div class="page">
  <header>
    <h1>PIG-BEAR 巡检报告</h1>
    <div class="sub">生成时间：{html.escape(generated_at)} · 数据链路：{html.escape(str(transport))} · 固件：{html.escape(str(fw))}</div>
    <div class="sub">四轮差速 + 四路主动悬挂 · PigBear Link Protocol v1 · 样例数：{len(recs)}</div>
  </header>

  <div class="cards">
    <div class="card"><div class="k">采样点数</div><div class="v">{len(recs)}</div></div>
    <div class="card"><div class="k">记录跨度</div><div class="v">{span_s:.1f} s</div></div>
    <div class="card"><div class="k">最高温度</div><div class="v">{max_temp:.2f} °C</div></div>
    <div class="card"><div class="k">最高 MQ-2 气体</div><div class="v">{max_gas:.1f} ppm</div></div>
    <div class="card"><div class="k">最低电池</div><div class="v">{min_batt / 1000.0:.2f} V</div></div>
    <div class="card"><div class="k">峰值倾角</div><div class="v">{max_tilt:.2f}°</div></div>
  </div>

  <section>
    <h2>末帧与报警（错误 {err_count} · 警告 {warn_count}）</h2>
    <div class="kv">
      <div><span>末帧模式</span>{html.escape(str(last.get("mode_name", "—")))}</div>
      <div><span>位姿估计</span>x={_fmt(last.get("x_m", 0.0), 2)} m，y={_fmt(last.get("y_m", 0.0), 2)} m，yaw={_fmt(last.get("yaw_deg", 0.0), 1)}°</div>
      <div><span>俯仰 / 横滚</span>{_fmt(last.get("pitch_deg", 0.0), 2)}° / {_fmt(last.get("roll_deg", 0.0), 2)}°</div>
      <div><span>悬挂 FL/FR/RL/RR</span>{susp[0]} / {susp[1]} / {susp[2]} / {susp[3]} mm</div>
      <div><span>轮速 FL/FR/RL/RR</span>{rpm[0]} / {rpm[1]} / {rpm[2]} / {rpm[3]} rpm</div>
      <div><span>环境</span>{_fmt(last.get("temperature_c", 0.0), 2)} °C · {_fmt(last.get("humidity_pct", 0.0), 2)} %RH · {_fmt(last.get("gas_ppm", 0.0), 1)} ppm</div>
      <div><span>电池</span>{_fmt(last.get("battery_mv", 0), 0)} mV</div>
      <div><span>故障标志</span>0x{int(last.get("fault_flags", 0) or 0):02X}</div>
      <div><span>速度 / 角速度</span>{_fmt(last.get("est_v_mps", 0.0), 2)} m/s · {_fmt(last.get("est_w_rps", 0.0), 2)} rad/s</div>
    </div>
    <table style="margin-top:14px">
      <thead><tr><th style="width:86px">级别</th><th>告警</th><th>说明</th></tr></thead>
      <tbody>{active_html}</tbody>
    </table>
  </section>

  <section>
    <h2>遥测历史曲线</h2>
    <div class="charts">{charts}</div>
  </section>

  <section>
    <h2>事件与告警记录（{len(events)} 条）</h2>
    <table>
      <thead><tr><th>时间</th><th>级别</th><th>来源</th><th>事件</th><th>代码</th><th>触发值</th><th>说明</th></tr></thead>
      <tbody>{event_html}</tbody>
    </table>
  </section>

  <section>
    <h2>会话信息</h2>
    <div class="kv">
      <div><span>机器人类型</span>四轮差速 / 四路主动悬挂</div>
      <div><span>协议版本</span>PigBear Link Protocol v1</div>
      <div><span>总帧数 / 命令数</span>{html.escape(str(info.get("frames_rx", "—")))} / {html.escape(str(info.get("commands_sent", "—")))}</div>
      <div><span>链路状态</span>{html.escape(str(info.get("status", "—")))}</div>
      <div><span>导航目标</span>{html.escape(str(info.get("goal", "—")))}</div>
      <div><span>导航状态</span>{html.escape(str(info.get("nav_status", "—")))}</div>
    </div>
  </section>

</div>
</body>
</html>
"""
    if path is not None:
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(doc, encoding="utf-8")
    return doc


__all__ = ["CSV_COLUMNS", "export_csv", "build_html_report"]
