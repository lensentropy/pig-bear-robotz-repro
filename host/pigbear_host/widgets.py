"""Custom QPainter widgets for the PigBear PyQt5 dashboard.

All painting is done with QPainter primitives only (no matplotlib / QtCharts
dependency): the occupancy map + path + DWA rollout, the attitude/suspension
indicator, the history curve and the metric tiles.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from PyQt5.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt5.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
)
from PyQt5.QtWidgets import QFrame, QLabel, QSizePolicy, QVBoxLayout, QWidget

from .navigation import GridMap, Point, Pose



class MapView(QWidget):
    """Occupancy grid with robot pose, odometry trail, A* path, DWA rollout and goal."""

    goalClicked = pyqtSignal(float, float)

    def __init__(self, grid_map: GridMap, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.grid_map = grid_map
        self.pose: Pose = (0.0, 0.0, 0.0)
        self.path: List[Point] = []
        self.trajectory: List[Pose] = []
        self.goal: Optional[Point] = None
        self.trail: List[Point] = []
        self.connected: bool = False
        self.mode: int = 0
        self.nav_status: str = "idle"
        self.v_est: float = 0.0
        self.w_est: float = 0.0
        self.commanded: Tuple[float, float] = (0.0, 0.0)
        self.estop: bool = False
        self.has_telemetry: bool = False
        self.setMinimumSize(500, 350)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setCursor(Qt.CrossCursor)
        self.setToolTip("左键单击地图空白处设置 A* 导航目标")

    def set_state(
        self,
        pose: Pose,
        path: Sequence[Point],
        trajectory: Sequence[Pose],
        goal: Optional[Point],
        trail: Sequence[Point],
        connected: bool,
        mode: int,
        nav_status: str,
        v_est: float,
        w_est: float,
        commanded: Tuple[float, float],
        estop: bool,
        has_telemetry: bool,
    ) -> None:
        self.pose = pose
        self.path = list(path)
        self.trajectory = list(trajectory)
        self.goal = goal
        self.trail = list(trail)
        self.connected = connected
        self.mode = mode
        self.nav_status = nav_status
        self.v_est = v_est
        self.w_est = w_est
        self.commanded = commanded
        self.estop = estop
        self.has_telemetry = has_telemetry
        self.update()

    def _transform(self):
        w, h = max(1, self.width()), max(1, self.height())
        margin_x, margin_top, margin_bottom = 46, 44, 46
        xmin, ymin, xmax, ymax = self.grid_map.bounds
        avail_w = w - margin_x - 16
        avail_h = h - margin_top - margin_bottom
        scale = min(avail_w / (xmax - xmin), avail_h / (ymax - ymin))
        ox = margin_x + (avail_w - (xmax - xmin) * scale) / 2.0
        oy = margin_top + (avail_h - (ymax - ymin) * scale) / 2.0

        def w2s(x: float, y: float) -> Tuple[float, float]:
            return (ox + (x - xmin) * scale, oy + (ymax - y) * scale)

        return w2s, scale, (ox, oy, xmin, ymin, xmax, ymax)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt override
        if event.button() != Qt.LeftButton:
            return super().mousePressEvent(event)
        w2s, scale, (ox, oy, xmin, ymin, xmax, ymax) = self._transform()
        px, py = event.x(), event.y()
        wx = xmin + (px - ox) / scale
        wy = ymax - (py - oy) / scale
        if xmin <= wx <= xmax and ymin <= wy <= ymax:
            self.goalClicked.emit(float(wx), float(wy))

    @staticmethod
    def _chip(painter: QPainter, x: float, y: float, text: str, color: QColor, font_px: int = 11) -> float:
        font = QFont("Microsoft YaHei UI", font_px)
        font.setPixelSize(font_px)
        painter.setFont(font)
        fm = QFontMetrics(font)
        tw = fm.horizontalAdvance(text)
        rect = QRectF(x, y, tw + 16, 22)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(18, 23, 28, 232))
        painter.drawRoundedRect(rect, 2, 2)
        painter.setPen(QPen(QColor(color.red(), color.green(), color.blue(), 145), 1))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(rect, 2, 2)
        painter.setPen(color)
        painter.drawText(rect, Qt.AlignCenter, text)
        return rect.width()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.fillRect(self.rect(), QColor("#12171c"))
        painter.setPen(QPen(QColor("#2a3239"), 1))
        gm = self.grid_map
        w2s, scale, (ox, oy, xmin, ymin, xmax, ymax) = self._transform()
        res = gm.resolution
        map_rect = QRectF(ox, oy, (xmax - xmin) * scale, (ymax - ymin) * scale)

        painter.fillRect(map_rect, QColor("#151b21"))
        cell = res * scale
        for gy in range(gm.height):
            row = gm.grid[gy]
            for gx in range(gm.width):
                if not row[gx]:
                    continue
                x0 = gm.origin_x + gx * res
                y0 = gm.origin_y + gy * res
                sx, sy = w2s(x0, y0 + res)
                border_cell = gx <= 1 or gy <= 1 or gx >= gm.width - 2 or gy >= gm.height - 2
                color = QColor("#232b33") if border_cell else QColor("#313d48")
                painter.fillRect(QRectF(sx + 0.35, sy + 0.35, cell - 0.7, cell - 0.7), color)
                if not border_cell:
                    painter.fillRect(QRectF(sx + 0.35, sy + 0.35, cell - 0.7, 1.0), QColor(150, 168, 184, 32))

        painter.setPen(QPen(QColor(140, 156, 172, 24), 1))
        first_x = int(math.ceil(xmin))
        for vx in range(first_x, int(math.floor(xmax)) + 1):
            sx, _ = w2s(vx, ymin)
            painter.drawLine(QPointF(sx, oy), QPointF(sx, oy + map_rect.height()))
        first_y = int(math.ceil(ymin))
        for vy in range(first_y, int(math.floor(ymax)) + 1):
            _, sy = w2s(xmin, vy)
            painter.drawLine(QPointF(ox, sy), QPointF(ox + map_rect.width(), sy))

        painter.setPen(QPen(QColor("#3b4752"), 1.0))
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(map_rect)

        axis_font = QFont("Segoe UI")
        axis_font.setPixelSize(10)
        painter.setFont(axis_font)
        painter.setPen(QColor("#7c8996"))
        for vx in range(int(math.ceil(xmin / 2.0)) * 2, int(xmax) + 1, 2):
            sx, _ = w2s(vx, ymin)
            painter.drawText(QRectF(sx - 20, oy + map_rect.height() + 3, 40, 16), Qt.AlignHCenter | Qt.AlignTop, f"{vx} m")
        for vy in range(int(math.ceil(ymin / 2.0)) * 2, int(ymax) + 1, 2):
            _, sy = w2s(xmin, vy)
            painter.drawText(QRectF(2, sy - 8, ox - 8, 16), Qt.AlignRight | Qt.AlignVCenter, f"{vy} m")

        if len(self.trail) >= 2:
            path = QPainterPath()
            x0, y0 = w2s(*self.trail[0])
            path.moveTo(x0, y0)
            for tx, ty in self.trail[1:]:
                sx, sy = w2s(tx, ty)
                path.lineTo(sx, sy)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(94, 168, 136, 150), 1.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawPath(path)

        if len(self.path) >= 1:
            pts = [QPointF(*w2s(px, py)) for px, py in self.path]
            rx, ry = w2s(self.pose[0], self.pose[1])
            pts = [QPointF(rx, ry)] + pts
            poly = QPolygonF(pts)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor("#4aa8be"), 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawPolyline(poly)
            painter.setBrush(QColor("#7cc1d1"))
            painter.setPen(Qt.NoPen)
            for px, py in self.path:
                sx, sy = w2s(px, py)
                painter.drawEllipse(QPointF(sx, sy), 2.2, 2.2)

        if len(self.trajectory) >= 2:
            pts = [QPointF(*w2s(px, py)) for px, py, _ in self.trajectory]
            poly = QPolygonF(pts)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor("#d4a24a"), 1.7, Qt.DashLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawPolyline(poly)
            end = pts[-1]
            painter.setPen(QPen(QColor("#d4a24a"), 1.3))
            painter.setBrush(QColor(212, 162, 74, 55))
            painter.drawEllipse(end, 4.5, 4.5)

        if self.goal is not None:
            gx, gy = w2s(self.goal[0], self.goal[1])
            painter.setBrush(QColor(94, 168, 136, 32))
            painter.setPen(QPen(QColor("#5ea888"), 1.6))
            painter.drawEllipse(QPointF(gx, gy), 8.0, 8.0)
            painter.drawLine(QPointF(gx - 12, gy), QPointF(gx + 12, gy))
            painter.drawLine(QPointF(gx, gy - 12), QPointF(gx, gy + 12))
            font = QFont("Microsoft YaHei UI")
            font.setPixelSize(10)
            painter.setFont(font)
            painter.setPen(QColor("#7fc4a4"))
            painter.drawText(QRectF(gx + 11, gy - 20, 80, 16), Qt.AlignLeft | Qt.AlignVCenter, "目标")

        rx, ry = w2s(self.pose[0], self.pose[1])
        theta = self.pose[2]
        painter.save()
        painter.translate(rx, ry)
        if self.estop:
            body_color = QColor("#8f3733")
            edge_color = QColor("#d06a63")
            arrow_color = QColor("#e7a19c")
        elif not self.connected or not self.has_telemetry:
            body_color = QColor("#3a444d")
            edge_color = QColor("#8995a0")
            arrow_color = QColor("#b9c2ca")
        else:
            body_color = QColor("#2d7285")
            edge_color = QColor("#74b8c9")
            arrow_color = QColor("#b9e0e8")
        painter.rotate(-math.degrees(theta))
        painter.setPen(QPen(arrow_color, 2.0, Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(QPointF(11, 0), QPointF(26, 0))
        arrow_head = QPolygonF([QPointF(31, 0), QPointF(23, -4.5), QPointF(23, 4.5)])
        painter.setPen(Qt.NoPen)
        painter.setBrush(arrow_color)
        painter.drawPolygon(arrow_head)
        painter.setBrush(QColor("#12171c"))
        painter.setPen(QPen(edge_color, 1.2))
        for wx, wy in ((8.5, 9.0), (8.5, -9.0), (-8.5, 9.0), (-8.5, -9.0)):
            painter.drawRoundedRect(QRectF(wx - 4.0, wy - 2.4, 8.0, 4.8), 1.2, 1.2)
        painter.setBrush(body_color)
        painter.setPen(QPen(edge_color, 1.4))
        painter.drawRoundedRect(QRectF(-11.0, -7.5, 22.0, 15.0), 4.0, 4.0)
        painter.setBrush(arrow_color)
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(QPointF(0, 0), 2.3, 2.3)
        painter.restore()

        if self.estop:
            mode_text, mode_color = "ESTOP 急停锁存", QColor("#dc766f")
        elif not self.connected:
            mode_text, mode_color = "未连接", QColor("#9aa6b2")
        elif self.mode == 2:
            mode_text, mode_color = "AUTO 自动导航", QColor("#69b8cb")
        elif self.mode == 1:
            mode_text, mode_color = "MANUAL 手动", QColor("#72b99a")
        else:
            mode_text, mode_color = "IDLE 待机", QColor("#c2cbd3")

        cx = 10.0
        cx += self._chip(painter, cx, 8.0, mode_text, mode_color) + 6.0
        nav_text = {
            "track": "DWA 循迹",
            "reached": "已到达目标",
            "no_path": "无可达路径",
            "stop": "DWA 安全停车",
            "start_in_collision": "起点碰撞",
            "goal_set": "计算路径…",
            "idle": "无导航目标",
            "invalid_goal": "目标无效",
        }.get(self.nav_status, self.nav_status)
        cx += self._chip(painter, cx, 8.0, f"A* + DWA · {nav_text}", QColor("#d4a24a")) + 6.0
        if self.connected:
            speed_text = f"里程计 v={self.v_est:+.2f} m/s  ω={self.w_est:+.2f} rad/s  |  指令 {self.commanded[0]:+.2f} m/s"
            chip_font = QFont("Microsoft YaHei UI")
            chip_font.setPixelSize(10)
            chip_w = QFontMetrics(chip_font).horizontalAdvance(speed_text) + 16
            self._chip(painter, self.width() - chip_w - 10.0, 8.0, speed_text, QColor("#8ab4c2"), 10)

        lx, ly = 12.0, self.height() - 14.0
        legend_font = QFont("Microsoft YaHei UI")
        legend_font.setPixelSize(10)
        painter.setFont(legend_font)
        items = [
            ("#4aa8be", "A* 全局路径"),
            ("#d4a24a", "DWA 预测轨迹"),
            ("#5ea888", "里程计轨迹 / 目标"),
            ("#7cc1d1", "机器人"),
        ]
        for color, text in items:
            painter.setPen(QPen(QColor(color), 1.8))
            painter.drawLine(QPointF(lx, ly), QPointF(lx + 16, ly))
            painter.setPen(QColor("#8b98a5"))
            painter.drawText(QPointF(lx + 21, ly + 3.5), text)
            lx += 22 + QFontMetrics(legend_font).horizontalAdvance(text) + 12

        if not self.connected or not self.has_telemetry:
            msg = "已断开连接 · 机器人由服务端 500 ms 看门狗保底" if not self.connected else "已连接，等待遥测…"
            font = QFont("Microsoft YaHei UI")
            font.setPixelSize(12)
            painter.setFont(font)
            fm = QFontMetrics(font)
            tw = fm.horizontalAdvance(msg)
            rect = QRectF((self.width() - tw - 32) / 2.0, map_rect.center().y() - 17, tw + 32, 34)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(18, 23, 28, 235))
            painter.setPen(QPen(QColor("#3a4651"), 1))
            painter.drawRoundedRect(rect, 2, 2)
            painter.setPen(QColor("#d9857f") if not self.connected else QColor("#8ab4c2"))
            painter.drawText(rect, Qt.AlignCenter, msg)



class SuspensionView(QWidget):
    """Artificial horizon (pitch/roll) + four live suspension height bars."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.heights: List[float] = [60.0, 60.0, 60.0, 60.0]
        self.targets: List[float] = [60.0, 60.0, 60.0, 60.0]
        self.pitch: float = 0.0
        self.roll: float = 0.0
        self.estop = False
        self.has_telemetry = False
        self.setMinimumHeight(132)
        self.setMaximumHeight(170)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)

    def set_state(
        self,
        heights: Sequence[float],
        targets: Sequence[float],
        pitch: float,
        roll: float,
        estop: bool,
        has_telemetry: bool,
    ) -> None:
        self.heights = list(heights)
        self.targets = list(targets)
        self.pitch = float(pitch)
        self.roll = float(roll)
        self.estop = estop
        self.has_telemetry = has_telemetry
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        painter.fillRect(self.rect(), QColor("#12171c"))
        painter.setPen(QPen(QColor("#2a3239"), 1))
        painter.drawRect(QRectF(0.5, 0.5, w - 1, h - 1))

        cx = min(w * 0.23, 88.0)
        cy = h * 0.42
        radius = min(h * 0.30, 37.0)
        circle = QRectF(cx - radius, cy - radius, 2 * radius, 2 * radius)
        clip = QPainterPath()
        clip.addEllipse(circle)
        painter.save()
        painter.setClipPath(clip)
        painter.fillRect(circle, QColor("#1c2830"))
        painter.translate(cx, cy + max(-28.0, min(28.0, self.pitch * 2.2)))
        painter.rotate(max(-35.0, min(35.0, self.roll)))
        big = radius * 3.0
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#263c49") if not self.estop else QColor("#5b302e"))
        painter.drawRect(QRectF(-big, -big - 18, 2 * big, big + 18))  # sky above horizon
        painter.setBrush(QColor("#3a342b"))
        painter.drawRect(QRectF(-big, 0, 2 * big, big))  # ground below horizon
        painter.setPen(QPen(QColor("#c8d0d6"), 1.4))
        painter.drawLine(QPointF(-big, 0), QPointF(big, 0))
        painter.setPen(QPen(QColor(210, 218, 224, 75), 1.0))
        for d in (-24.0, -12.0, 12.0, 24.0):
            half = radius * (0.34 if abs(d) > 15 else 0.2)
            painter.drawLine(QPointF(-half, d), QPointF(half, d))
        painter.restore()

        painter.setPen(QPen(QColor("#d4a24a"), 1.8, Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(QPointF(cx - radius * 0.48, cy), QPointF(cx - radius * 0.16, cy))
        painter.drawLine(QPointF(cx + radius * 0.16, cy), QPointF(cx + radius * 0.48, cy))
        painter.setBrush(QColor("#d4a24a"))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(QPointF(cx, cy), 2.2, 2.2)

        painter.setPen(QPen(QColor("#3e4a55"), 1.4))
        painter.setBrush(Qt.NoBrush)
        painter.drawEllipse(circle)

        font = QFont("Microsoft YaHei UI")
        font.setPixelSize(10)
        painter.setFont(font)
        painter.setPen(QColor("#8b98a5"))
        painter.drawText(QRectF(4, cy + radius + 4, cx * 2 - 8, 16), Qt.AlignHCenter | Qt.AlignTop, "车身姿态")
        font.setPixelSize(11)
        painter.setFont(font)
        painter.setPen(QColor("#dde3e8"))
        pitch_txt = f"{self.pitch:+.2f}°" if self.has_telemetry else "—"
        roll_txt = f"{self.roll:+.2f}°" if self.has_telemetry else "—"
        painter.drawText(
            QRectF(2, cy + radius + 20, cx * 2 - 4, 18),
            Qt.AlignHCenter | Qt.AlignTop,
            f"俯仰 {pitch_txt}   横滚 {roll_txt}",
        )

        x_start = cx * 2 + 8.0
        area_w = max(120.0, w - x_start - 6.0)
        n = 4
        spacing = area_w / n
        bar_w = 20.0
        top = 20.0
        bottom = h - 36.0
        span_mm = 130.0  # 0..130 mm visual range
        labels = ("FL", "FR", "RL", "RR")

        bar_font = QFont("Segoe UI")
        bar_font.setPixelSize(10)
        painter.setFont(bar_font)
        for i in range(n):
            bx = x_start + spacing * i + (spacing - bar_w) / 2.0
            track = QRectF(bx, top, bar_w, bottom - top)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#171d22"))
            painter.drawRoundedRect(track, 2, 2)
            painter.setPen(QPen(QColor("#36424c"), 1.0))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(track, 2, 2)
            for lim in (20.0, 120.0):
                ly = bottom - (lim / span_mm) * (bottom - top)
                painter.setPen(QPen(QColor(140, 152, 164, 85), 1.0, Qt.DotLine))
                painter.drawLine(QPointF(bx, ly), QPointF(bx + bar_w, ly))
            h_val = max(0.0, min(130.0, self.heights[i] if i < len(self.heights) else 0.0))
            fill_h = (h_val / span_mm) * (bottom - top)
            fill = QRectF(bx + 2.0, bottom - fill_h, bar_w - 4.0, fill_h)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#3f98ad") if self.has_telemetry else QColor("#3a444d"))
            painter.drawRoundedRect(fill, 1.5, 1.5)
            tgt = max(0.0, min(130.0, self.targets[i] if i < len(self.targets) else 60.0))
            ty = bottom - (tgt / span_mm) * (bottom - top)
            painter.setPen(QPen(QColor("#d4a24a"), 1.8))
            painter.drawLine(QPointF(bx - 3.0, ty), QPointF(bx + bar_w + 3.0, ty))
            painter.setPen(QColor("#8b98a5"))
            painter.drawText(QRectF(bx - 10, bottom + 3, bar_w + 20, 13), Qt.AlignHCenter | Qt.AlignTop, labels[i])
            painter.setPen(QColor("#dde3e8"))
            val_txt = f"{self.heights[i]:.1f}" if self.has_telemetry and i < len(self.heights) else "—"
            painter.drawText(QRectF(bx - 12, bottom + 15, bar_w + 24, 13), Qt.AlignHCenter | Qt.AlignTop, val_txt)

        painter.setPen(QPen(QColor("#d4a24a"), 1.8))
        painter.drawLine(QPointF(w - 86, 8), QPointF(w - 74, 8))
        bar_font.setPixelSize(9)
        painter.setFont(bar_font)
        painter.setPen(QColor("#8b98a5"))
        painter.drawText(QRectF(w - 70, 1, 70, 14), Qt.AlignLeft | Qt.AlignVCenter, "目标 · 高度mm")



class HistoryPlot(QWidget):
    """Lightweight live line chart drawn with QPainter."""

    METRICS: Dict[str, Dict[str, Any]] = {
        "gas": {"label": "MQ-2 气体", "unit": "ppm", "color": "#d4a24a", "digits": 1, "scale": 1.0},
        "temperature": {"label": "温度", "unit": "°C", "color": "#c96c62", "digits": 2, "scale": 1.0},
        "humidity": {"label": "湿度", "unit": "%RH", "color": "#5fa8c4", "digits": 1, "scale": 1.0},
        "battery": {"label": "电池电压", "unit": "V", "color": "#59a884", "digits": 2, "scale": 0.001},
        "tilt": {"label": "最大倾角", "unit": "°", "color": "#958dbb", "digits": 2, "scale": 1.0},
    }

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.metric = "gas"
        self.records: List[Mapping[str, Any]] = []
        self.setMinimumHeight(150)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_metric(self, key: str) -> None:
        if key in self.METRICS:
            self.metric = key
            self.update()

    def set_records(self, records: Sequence[Mapping[str, Any]], limit: int = 600) -> None:
        self.records = list(records[-limit:])
        self.update()

    def _extract(self, rec: Mapping[str, Any]) -> float:
        if self.metric == "tilt":
            return max(abs(float(rec.get("pitch_deg", 0.0))), abs(float(rec.get("roll_deg", 0.0))))
        key = "battery_mv" if self.metric == "battery" else f"{self.metric}_c" if self.metric == "temperature" else f"{self.metric}_ppm" if self.metric == "gas" else "humidity_pct"
        return float(rec.get(key, 0.0)) * float(self.METRICS[self.metric]["scale"])

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#12171c"))
        painter.drawRoundedRect(QRectF(0, 0, w, h), 2, 2)
        painter.setPen(QPen(QColor("#2a3239"), 1))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), 2, 2)

        meta = self.METRICS[self.metric]
        color = QColor(meta["color"])
        font = QFont("Microsoft YaHei UI")
        font.setPixelSize(10)
        painter.setFont(font)
        values = [self._extract(r) for r in self.records]
        if not values:
            painter.setPen(QColor("#7c8996"))
            painter.drawText(QRectF(0, 0, w, h), Qt.AlignCenter, "等待遥测数据…")
            return

        pad_l, pad_r, pad_t, pad_b = 50.0, 14.0, 30.0, 22.0
        pw, ph = max(10.0, w - pad_l - pad_r), max(10.0, h - pad_t - pad_b)
        vmin, vmax = min(values), max(values)
        if abs(vmax - vmin) < 1e-9:
            delta = max(abs(vmax) * 0.02, 0.5 if self.metric != "gas" else 5.0)
            lo, hi = vmin - delta, vmax + delta
        else:
            margin = (vmax - vmin) * 0.14
            lo, hi = vmin - margin, vmax + margin
        if self.metric in ("gas", "humidity", "battery", "tilt"):
            lo = max(0.0, lo)

        small = QFont("Segoe UI")
        small.setPixelSize(9)
        painter.setFont(small)
        for frac in (0.0, 0.5, 1.0):
            gy = pad_t + ph * (1.0 - frac)
            gval = lo + (hi - lo) * frac
            painter.setPen(QPen(QColor(140, 156, 172, 34), 1))
            painter.drawLine(QPointF(pad_l, gy), QPointF(w - pad_r, gy))
            painter.setPen(QColor("#7c8996"))
            painter.drawText(QRectF(2, gy - 7, pad_l - 6, 14), Qt.AlignRight | Qt.AlignVCenter, format(gval, ".3g"))

        n = len(values)
        denom = max(1, n - 1)

        def xy(i: int) -> QPointF:
            return QPointF(pad_l + pw * (i / denom), pad_t + ph * (1.0 - (values[i] - lo) / (hi - lo)))

        area = QPainterPath()
        area.moveTo(pad_l, pad_t + ph)
        for i in range(n):
            area.lineTo(xy(i))
        area.lineTo(xy(n - 1).x(), pad_t + ph)
        area.closeSubpath()
        fill_color = QColor(color)
        fill_color.setAlpha(26)
        painter.setPen(Qt.NoPen)
        painter.setBrush(fill_color)
        painter.drawPath(area)

        line = QPainterPath()
        line.moveTo(xy(0))
        for i in range(1, n):
            line.lineTo(xy(i))
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(color, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawPath(line)
        last = xy(n - 1)
        painter.setPen(QPen(QColor("#12171c"), 2))
        painter.setBrush(color)
        painter.drawEllipse(last, 3.2, 3.2)

        font.setPixelSize(11)
        painter.setFont(font)
        painter.setPen(QColor("#c9d2da"))
        painter.drawText(QRectF(pad_l, 0, 160, pad_t + 2), Qt.AlignLeft | Qt.AlignVCenter, meta["label"])
        latest_txt = f"{values[-1]:.{meta['digits']}f} {meta['unit']}"
        painter.setPen(color)
        painter.drawText(QRectF(w - 190, 0, 176, pad_t + 2), Qt.AlignRight | Qt.AlignVCenter, latest_txt)

        painter.setFont(small)
        painter.setPen(QColor("#7c8996"))
        painter.drawText(QRectF(pad_l, pad_t + ph + 3, 100, 14), Qt.AlignLeft | Qt.AlignTop, "起始")
        try:
            span = (int(self.records[-1].get("timestamp_ms", 0)) - int(self.records[0].get("timestamp_ms", 0))) / 1000.0
            span_txt = f"最近 {span:.1f} s · {n} 点"
        except (TypeError, ValueError):
            span_txt = f"最近 {n} 点"
        painter.drawText(QRectF(w - pad_r - 180, pad_t + ph + 3, 180, 14), Qt.AlignRight | Qt.AlignTop, span_txt)



class MetricTile(QFrame):
    """Small card: caption + value. ``alert`` ∈ {None, 'warning', 'error'}."""

    def __init__(self, caption: str, value: str = "—", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("tile")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 6)
        layout.setSpacing(1)
        self.key_label = QLabel(caption)
        self.key_label.setObjectName("tileKey")
        self.value_label = QLabel(value)
        self.value_label.setObjectName("tileValue")
        self.value_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.key_label)
        layout.addWidget(self.value_label)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self._alert: Optional[str] = None

    def set_value(self, text: str, alert: Optional[str] = None) -> None:
        self.value_label.setText(text)
        if alert != self._alert:
            self._alert = alert
            self.setProperty("alert", alert or "")
            self.style().unpolish(self)
            self.style().polish(self)
            self.value_label.style().unpolish(self.value_label)
            self.value_label.style().polish(self.value_label)


__all__ = ["MapView", "SuspensionView", "HistoryPlot", "MetricTile"]
