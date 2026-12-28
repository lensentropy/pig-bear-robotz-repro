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
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
)
from PyQt5.QtWidgets import QFrame, QLabel, QSizePolicy, QVBoxLayout, QWidget

from .navigation import GridMap, Point, Pose


# --------------------------------------------------------------------------- #
# Occupancy map / robot / path view
# --------------------------------------------------------------------------- #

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

    # -- state ----------------------------------------------------------- #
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

    # -- coordinate transform ------------------------------------------- #
    def _transform(self):
        w, h = max(1, self.width()), max(1, self.height())
        margin_x, margin_top, margin_bottom = 44, 42, 30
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

    # -- painting helpers ------------------------------------------------ #
    @staticmethod
    def _chip(painter: QPainter, x: float, y: float, text: str, color: QColor, font_px: int = 11) -> float:
        font = QFont("Microsoft YaHei UI", font_px)
        font.setPixelSize(font_px)
        painter.setFont(font)
        fm = QFontMetrics(font)
        tw = fm.horizontalAdvance(text)
        rect = QRectF(x, y, tw + 18, font_px + 10)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(8, 16, 30, 205))
        painter.drawRoundedRect(rect, 9, 9)
        painter.setPen(QPen(QColor(color.red(), color.green(), color.blue(), 190), 1))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(rect, 9, 9)
        painter.setPen(color)
        painter.drawText(rect, Qt.AlignCenter, text)
        return rect.width()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.fillRect(self.rect(), QColor("#0a1322"))
        gm = self.grid_map
        w2s, scale, (ox, oy, xmin, ymin, xmax, ymax) = self._transform()
        res = gm.resolution
        map_rect = QRectF(ox, oy, (xmax - xmin) * scale, (ymax - ymin) * scale)

        # Map background and occupied cells.
        painter.fillRect(map_rect, QColor("#0c192c"))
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
                color = QColor("#20344f") if border_cell else QColor("#2c4a6e")
                painter.fillRect(QRectF(sx + 0.35, sy + 0.35, cell - 0.7, cell - 0.7), color)
                if not border_cell:
                    painter.fillRect(QRectF(sx + 0.35, sy + 0.35, cell - 0.7, 1.2), QColor(120, 165, 210, 55))

        # Metre grid lines.
        painter.setPen(QPen(QColor(148, 178, 214, 22), 1))
        first_x = int(math.ceil(xmin))
        for vx in range(first_x, int(math.floor(xmax)) + 1):
            sx, _ = w2s(vx, ymin)
            painter.drawLine(QPointF(sx, oy), QPointF(sx, oy + map_rect.height()))
        first_y = int(math.ceil(ymin))
        for vy in range(first_y, int(math.floor(ymax)) + 1):
            _, sy = w2s(xmin, vy)
            painter.drawLine(QPointF(ox, sy), QPointF(ox + map_rect.width(), sy))

        painter.setPen(QPen(QColor("#3a587c"), 1.4))
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(map_rect)

        # Axis tick labels.
        axis_font = QFont("Segoe UI")
        axis_font.setPixelSize(10)
        painter.setFont(axis_font)
        painter.setPen(QColor("#738daa"))
        for vx in range(int(math.ceil(xmin / 2.0)) * 2, int(xmax) + 1, 2):
            sx, _ = w2s(vx, ymin)
            painter.drawText(QRectF(sx - 20, oy + map_rect.height() + 3, 40, 16), Qt.AlignHCenter | Qt.AlignTop, f"{vx} m")
        for vy in range(int(math.ceil(ymin / 2.0)) * 2, int(ymax) + 1, 2):
            _, sy = w2s(xmin, vy)
            painter.drawText(QRectF(2, sy - 8, ox - 8, 16), Qt.AlignRight | Qt.AlignVCenter, f"{vy} m")

        # Odometry trail.
        if len(self.trail) >= 2:
            path = QPainterPath()
            x0, y0 = w2s(*self.trail[0])
            path.moveTo(x0, y0)
            for tx, ty in self.trail[1:]:
                sx, sy = w2s(tx, ty)
                path.lineTo(sx, sy)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(52, 211, 153, 110), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawPath(path)

        # A* global path.
        if len(self.path) >= 1:
            pts = [QPointF(*w2s(px, py)) for px, py in self.path]
            # Connect current robot position to the first waypoint for readability.
            rx, ry = w2s(self.pose[0], self.pose[1])
            pts = [QPointF(rx, ry)] + pts
            poly = QPolygonF(pts)
            painter.setBrush(Qt.NoBrush)
            glow = QPen(QColor(34, 211, 238, 65), 8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            painter.setPen(glow)
            painter.drawPolyline(poly)
            painter.setPen(QPen(QColor("#22d3ee"), 2.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawPolyline(poly)
            painter.setBrush(QColor("#67e8f9"))
            painter.setPen(Qt.NoPen)
            for px, py in self.path:
                sx, sy = w2s(px, py)
                painter.drawEllipse(QPointF(sx, sy), 3.0, 3.0)

        # DWA predicted rollout.
        if len(self.trajectory) >= 2:
            pts = [QPointF(*w2s(px, py)) for px, py, _ in self.trajectory]
            poly = QPolygonF(pts)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor("#fbbf24"), 2.2, Qt.DashLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawPolyline(poly)
            end = pts[-1]
            painter.setPen(QPen(QColor("#fbbf24"), 1.5))
            painter.setBrush(QColor(251, 191, 36, 70))
            painter.drawEllipse(end, 5.5, 5.5)

        # Goal marker.
        if self.goal is not None:
            gx, gy = w2s(self.goal[0], self.goal[1])
            painter.setBrush(QColor(52, 211, 153, 45))
            painter.setPen(QPen(QColor("#34d399"), 2.0))
            painter.drawEllipse(QPointF(gx, gy), 9.0, 9.0)
            painter.drawLine(QPointF(gx - 13, gy), QPointF(gx + 13, gy))
            painter.drawLine(QPointF(gx, gy - 13), QPointF(gx, gy + 13))
            font = QFont("Microsoft YaHei UI")
            font.setPixelSize(11)
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QColor("#6ee7b7"))
            painter.drawText(QRectF(gx + 11, gy - 22, 80, 18), Qt.AlignLeft | Qt.AlignVCenter, "目标")

        # Robot body, wheels and heading arrow.
        rx, ry = w2s(self.pose[0], self.pose[1])
        theta = self.pose[2]
        painter.save()
        painter.translate(rx, ry)
        painter.setPen(Qt.NoPen)
        if self.estop:
            glow_color = QColor(248, 113, 113, 65)
            body_color = QColor("#7f1d1d")
            edge_color = QColor("#f87171")
            arrow_color = QColor("#fca5a5")
        elif not self.connected or not self.has_telemetry:
            glow_color = QColor(148, 163, 184, 45)
            body_color = QColor("#334155")
            edge_color = QColor("#94a3b8")
            arrow_color = QColor("#cbd5e1")
        else:
            glow_color = QColor(34, 211, 238, 55)
            body_color = QColor("#0e7490")
            edge_color = QColor("#67e8f9")
            arrow_color = QColor("#a5f3fc")
        painter.setBrush(glow_color)
        painter.drawEllipse(QPointF(0, 0), 22.0, 22.0)
        painter.rotate(-math.degrees(theta))
        # heading arrow
        painter.setPen(QPen(arrow_color, 2.4, Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(QPointF(12, 0), QPointF(29, 0))
        arrow_head = QPolygonF([QPointF(34, 0), QPointF(25, -5), QPointF(25, 5)])
        painter.setPen(Qt.NoPen)
        painter.setBrush(arrow_color)
        painter.drawPolygon(arrow_head)
        # four wheels (FL, FR are +x; left is +y in robot frame -> screen up before rotation)
        painter.setBrush(QColor("#0f172a"))
        painter.setPen(QPen(edge_color, 1.2))
        for wx, wy in ((8.5, 9.0), (8.5, -9.0), (-8.5, 9.0), (-8.5, -9.0)):
            painter.drawRoundedRect(QRectF(wx - 4.0, wy - 2.4, 8.0, 4.8), 1.2, 1.2)
        # chassis
        painter.setBrush(body_color)
        painter.setPen(QPen(edge_color, 1.4))
        painter.drawRoundedRect(QRectF(-11.0, -7.5, 22.0, 15.0), 4.0, 4.0)
        painter.setBrush(arrow_color)
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(QPointF(0, 0), 2.3, 2.3)
        painter.restore()

        # Top overlay chips.
        if self.estop:
            mode_text, mode_color = "ESTOP 急停锁存", QColor("#f87171")
        elif not self.connected:
            mode_text, mode_color = "未连接", QColor("#94a3b8")
        elif self.mode == 2:
            mode_text, mode_color = "AUTO 自动导航", QColor("#22d3ee")
        elif self.mode == 1:
            mode_text, mode_color = "MANUAL 手动", QColor("#34d399")
        else:
            mode_text, mode_color = "IDLE 待机", QColor("#cbd5e1")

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
        cx += self._chip(painter, cx, 8.0, f"A* + DWA · {nav_text}", QColor("#fbbf24")) + 6.0
        if self.connected:
            speed_text = f"里程计 v={self.v_est:+.2f} m/s  ω={self.w_est:+.2f} rad/s  |  指令 {self.commanded[0]:+.2f} m/s"
            w_chip = self._chip(painter, self.width() - 330.0, 8.0, speed_text, QColor("#7dd3fc"), 10)

        # Legend bottom-left.
        lx, ly = 12.0, self.height() - 20.0
        legend_font = QFont("Microsoft YaHei UI")
        legend_font.setPixelSize(10)
        painter.setFont(legend_font)
        items = [
            ("#22d3ee", "A* 全局路径"),
            ("#fbbf24", "DWA 预测轨迹"),
            ("#34d399", "里程计轨迹 / 目标"),
            ("#67e8f9", "机器人"),
        ]
        for color, text in items:
            painter.setPen(QPen(QColor(color), 2.2))
            painter.drawLine(QPointF(lx, ly), QPointF(lx + 16, ly))
            painter.setPen(QColor("#93a9c1"))
            painter.drawText(QPointF(lx + 21, ly + 3.5), text)
            lx += 22 + QFontMetrics(legend_font).horizontalAdvance(text) + 12

        # Disconnected / no-telemetry overlay.
        if not self.connected or not self.has_telemetry:
            msg = "已断开连接 · 机器人由服务端 500 ms 看门狗保底" if not self.connected else "已连接，等待遥测…"
            font = QFont("Microsoft YaHei UI")
            font.setPixelSize(13)
            font.setBold(True)
            painter.setFont(font)
            fm = QFontMetrics(font)
            tw = fm.horizontalAdvance(msg)
            rect = QRectF((self.width() - tw - 36) / 2.0, map_rect.center().y() - 20, tw + 36, 40)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(8, 15, 28, 220))
            painter.drawRoundedRect(rect, 10, 10)
            painter.setPen(QColor("#f87171") if not self.connected else QColor("#93c5fd"))
            painter.drawText(rect, Qt.AlignCenter, msg)


# --------------------------------------------------------------------------- #
# Attitude horizon + four suspension bars
# --------------------------------------------------------------------------- #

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

        # ---- artificial horizon (left) ---------------------------------
        cx = min(w * 0.24, 92.0)
        cy = h * 0.44
        radius = min(h * 0.32, 40.0)
        circle = QRectF(cx - radius, cy - radius, 2 * radius, 2 * radius)
        clip = QPainterPath()
        clip.addEllipse(circle)
        painter.save()
        painter.setClipPath(clip)
        painter.fillRect(circle, QColor("#0b1c33"))
        painter.translate(cx, cy + max(-28.0, min(28.0, self.pitch * 2.2)))
        painter.rotate(max(-35.0, min(35.0, self.roll)))
        big = radius * 3.0
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#1d4ed8") if not self.estop else QColor("#7f1d1d"))
        painter.drawRect(QRectF(-big, -big - 18, 2 * big, big + 18))  # sky above horizon
        painter.setBrush(QColor("#3f3a2c"))
        painter.drawRect(QRectF(-big, 0, 2 * big, big))  # ground below horizon
        painter.setPen(QPen(QColor("#e2e8f0"), 1.6))
        painter.drawLine(QPointF(-big, 0), QPointF(big, 0))
        # pitch ladder lines
        painter.setPen(QPen(QColor(226, 232, 240, 90), 1.0))
        for d in (-24.0, -12.0, 12.0, 24.0):
            half = radius * (0.34 if abs(d) > 15 else 0.2)
            painter.drawLine(QPointF(-half, d), QPointF(half, d))
        painter.restore()

        # fixed robot reference symbol
        painter.setPen(QPen(QColor("#fbbf24"), 2.2, Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(QPointF(cx - radius * 0.48, cy), QPointF(cx - radius * 0.16, cy))
        painter.drawLine(QPointF(cx + radius * 0.16, cy), QPointF(cx + radius * 0.48, cy))
        painter.setBrush(QColor("#fbbf24"))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(QPointF(cx, cy), 2.6, 2.6)

        painter.setPen(QPen(QColor("#3a587c"), 1.6))
        painter.setBrush(Qt.NoBrush)
        painter.drawEllipse(circle)

        font = QFont("Microsoft YaHei UI")
        font.setPixelSize(10)
        painter.setFont(font)
        painter.setPen(QColor("#9fb4cc"))
        painter.drawText(QRectF(4, cy + radius + 4, cx * 2 - 8, 16), Qt.AlignHCenter | Qt.AlignTop, "车身姿态")
        font.setPixelSize(11)
        painter.setFont(font)
        painter.setPen(QColor("#e6edf7"))
        pitch_txt = f"{self.pitch:+.2f}°" if self.has_telemetry else "—"
        roll_txt = f"{self.roll:+.2f}°" if self.has_telemetry else "—"
        painter.drawText(
            QRectF(2, cy + radius + 20, cx * 2 - 4, 18),
            Qt.AlignHCenter | Qt.AlignTop,
            f"俯仰 {pitch_txt}   横滚 {roll_txt}",
        )

        # ---- four suspension bars (right) ------------------------------
        x_start = cx * 2 + 8.0
        area_w = max(120.0, w - x_start - 6.0)
        n = 4
        spacing = area_w / n
        bar_w = 20.0
        top = 14.0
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
            painter.setBrush(QColor("#0b1628"))
            painter.drawRoundedRect(track, 4, 4)
            painter.setPen(QPen(QColor("#28415f"), 1.0))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(track, 4, 4)
            # 20..120 mm safe band markers
            for lim in (20.0, 120.0):
                ly = bottom - (lim / span_mm) * (bottom - top)
                painter.setPen(QPen(QColor(148, 163, 184, 80), 1.0, Qt.DotLine))
                painter.drawLine(QPointF(bx, ly), QPointF(bx + bar_w, ly))
            h_val = max(0.0, min(130.0, self.heights[i] if i < len(self.heights) else 0.0))
            fill_h = (h_val / span_mm) * (bottom - top)
            fill = QRectF(bx + 2.0, bottom - fill_h, bar_w - 4.0, fill_h)
            grad = QLinearGradient(fill.topLeft(), fill.bottomLeft())
            grad.setColorAt(0.0, QColor("#22d3ee"))
            grad.setColorAt(1.0, QColor("#0e7490"))
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(grad) if self.has_telemetry else QColor("#334155"))
            painter.drawRoundedRect(fill, 2.5, 2.5)
            # target tick
            tgt = max(0.0, min(130.0, self.targets[i] if i < len(self.targets) else 60.0))
            ty = bottom - (tgt / span_mm) * (bottom - top)
            painter.setPen(QPen(QColor("#fbbf24"), 2.2))
            painter.drawLine(QPointF(bx - 3.0, ty), QPointF(bx + bar_w + 3.0, ty))
            # labels
            painter.setPen(QColor("#9fb4cc"))
            painter.drawText(QRectF(bx - 10, bottom + 3, bar_w + 20, 13), Qt.AlignHCenter | Qt.AlignTop, labels[i])
            painter.setPen(QColor("#e6edf7"))
            val_txt = f"{self.heights[i]:.1f}" if self.has_telemetry and i < len(self.heights) else "—"
            painter.drawText(QRectF(bx - 12, bottom + 15, bar_w + 24, 13), Qt.AlignHCenter | Qt.AlignTop, val_txt)

        # small target legend at top right
        painter.setPen(QPen(QColor("#fbbf24"), 2.0))
        painter.drawLine(QPointF(w - 86, 8), QPointF(w - 74, 8))
        bar_font.setPixelSize(9)
        painter.setFont(bar_font)
        painter.setPen(QColor("#9fb4cc"))
        painter.drawText(QRectF(w - 70, 1, 70, 14), Qt.AlignLeft | Qt.AlignVCenter, "目标 · 高度mm")


# --------------------------------------------------------------------------- #
# History curve
# --------------------------------------------------------------------------- #

class HistoryPlot(QWidget):
    """Lightweight live line chart drawn with QPainter."""

    METRICS: Dict[str, Dict[str, Any]] = {
        "gas": {"label": "MQ-2 气体", "unit": "ppm", "color": "#fbbf24", "digits": 1, "scale": 1.0},
        "temperature": {"label": "温度", "unit": "°C", "color": "#f87171", "digits": 2, "scale": 1.0},
        "humidity": {"label": "湿度", "unit": "%RH", "color": "#38bdf8", "digits": 1, "scale": 1.0},
        "battery": {"label": "电池电压", "unit": "V", "color": "#34d399", "digits": 2, "scale": 0.001},
        "tilt": {"label": "最大倾角", "unit": "°", "color": "#a78bfa", "digits": 2, "scale": 1.0},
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
        painter.setBrush(QColor("#0a1322"))
        painter.drawRoundedRect(QRectF(0, 0, w, h), 8, 8)
        painter.setPen(QPen(QColor("#1b2b42"), 1))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), 8, 8)

        meta = self.METRICS[self.metric]
        color = QColor(meta["color"])
        font = QFont("Microsoft YaHei UI")
        font.setPixelSize(10)
        painter.setFont(font)
        values = [self._extract(r) for r in self.records]
        if not values:
            painter.setPen(QColor("#6f89a6"))
            painter.drawText(QRectF(0, 0, w, h), Qt.AlignCenter, "等待遥测数据…")
            return

        pad_l, pad_r, pad_t, pad_b = 52.0, 16.0, 16.0, 22.0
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

        # grid lines & y labels
        small = QFont("Segoe UI")
        small.setPixelSize(9)
        painter.setFont(small)
        for frac in (0.0, 0.5, 1.0):
            gy = pad_t + ph * (1.0 - frac)
            gval = lo + (hi - lo) * frac
            painter.setPen(QPen(QColor(148, 178, 214, 26), 1))
            painter.drawLine(QPointF(pad_l, gy), QPointF(w - pad_r, gy))
            painter.setPen(QColor("#6f89a6"))
            painter.drawText(QRectF(2, gy - 7, pad_l - 6, 14), Qt.AlignRight | Qt.AlignVCenter, format(gval, ".3g"))

        n = len(values)
        denom = max(1, n - 1)

        def xy(i: int) -> QPointF:
            return QPointF(pad_l + pw * (i / denom), pad_t + ph * (1.0 - (values[i] - lo) / (hi - lo)))

        # area fill
        area = QPainterPath()
        area.moveTo(pad_l, pad_t + ph)
        for i in range(n):
            area.lineTo(xy(i))
        area.lineTo(xy(n - 1).x(), pad_t + ph)
        area.closeSubpath()
        grad = QLinearGradient(0, pad_t, 0, pad_t + ph)
        c_top = QColor(color)
        c_top.setAlpha(85)
        c_bottom = QColor(color)
        c_bottom.setAlpha(8)
        grad.setColorAt(0.0, c_top)
        grad.setColorAt(1.0, c_bottom)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(grad))
        painter.drawPath(area)

        line = QPainterPath()
        line.moveTo(xy(0))
        for i in range(1, n):
            line.lineTo(xy(i))
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(color, 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawPath(line)
        last = xy(n - 1)
        painter.setPen(QPen(QColor("#0a1322"), 2))
        painter.setBrush(color)
        painter.drawEllipse(last, 4.0, 4.0)

        # Header: metric label + latest value.
        font.setPixelSize(11)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor("#cfe0f5"))
        painter.drawText(QRectF(pad_l, 0, 160, pad_t + 2), Qt.AlignLeft | Qt.AlignVCenter, meta["label"])
        latest_txt = f"{values[-1]:.{meta['digits']}f} {meta['unit']}"
        painter.setPen(color)
        painter.drawText(QRectF(w - 190, 0, 176, pad_t + 2), Qt.AlignRight | Qt.AlignVCenter, latest_txt)

        # X labels
        painter.setFont(small)
        painter.setPen(QColor("#6f89a6"))
        painter.drawText(QRectF(pad_l, pad_t + ph + 3, 100, 14), Qt.AlignLeft | Qt.AlignTop, "起始")
        try:
            span = (int(self.records[-1].get("timestamp_ms", 0)) - int(self.records[0].get("timestamp_ms", 0))) / 1000.0
            span_txt = f"最近 {span:.1f} s · {n} 点"
        except (TypeError, ValueError):
            span_txt = f"最近 {n} 点"
        painter.drawText(QRectF(w - pad_r - 180, pad_t + ph + 3, 180, 14), Qt.AlignRight | Qt.AlignTop, span_txt)


# --------------------------------------------------------------------------- #
# Metric tile
# --------------------------------------------------------------------------- #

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
