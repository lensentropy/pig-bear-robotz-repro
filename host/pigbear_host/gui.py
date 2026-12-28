"""PyQt5 monitoring dashboard for the PigBear robot (real widgets, QPainter views).

Launch from the repository root::

    python -m host.pigbear_host
    # or:  set PYTHONPATH=host;protocol  &&  python -m pigbear_host
"""

from __future__ import annotations

import argparse
import math
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QColor, QFont, QPalette
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

import pigbear_protocol as proto

from .alarms import (
    DEFAULT_THRESHOLDS,
    describe_capabilities,
    event_label,
    mode_label,
)
from .client import RobotClient
from .navigation import DEFAULT_GOAL, NavigationController, default_demo_map
from .report import CSV_COLUMNS
from .widgets import HistoryPlot, MapView, MetricTile, SuspensionView

# Qt's offscreen / minimal platform plugins on Windows look for fonts in a
# Qt-bundled directory that conda's PyQt5 does not ship.  Point them at the
# system font directory when the caller has not chosen one.
if sys.platform == "win32" and "QT_QPA_FONTDIR" not in os.environ:
    _win_fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    if _win_fonts.is_dir():
        os.environ["QT_QPA_FONTDIR"] = str(_win_fonts)

QSS = """
QMainWindow, QWidget#root { background: #080f1c; }
QWidget { color: #dbe6f3; font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif; font-size: 12px; }
QLabel#appTitle { font-size: 21px; font-weight: 700; color: #f1f6fd; letter-spacing: 0.5px; }
QLabel#appSubtitle { font-size: 11px; color: #7f97b3; }
QLabel#sectionTitle { font-size: 12px; font-weight: 600; color: #c9d9ec; }
QLabel#hint { color: #7088a4; font-size: 11px; }
QLabel#fieldLabel { color: #8fa7c1; font-size: 11px; }
QLabel#connPill { border-radius: 13px; padding: 5px 14px; font-weight: 700; font-size: 12px;
                  background: #2a1a1f; color: #fca5a5; border: 1px solid #5b2a33; }
QLabel#connPill[state="connected"] { background: #0f2f2a; color: #6ee7b7; border: 1px solid #1f6f5c; }
QLabel#connPill[state="stale"] { background: #3a2c12; color: #fcd34d; border: 1px solid #7c5a18; }
QFrame#card { background: #0f1a2c; border: 1px solid #1d2c43; border-radius: 11px; }
QFrame#headerBar { background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #0e1c33, stop:0.55 #10233f, stop:1 #0d1a2e);
                   border: 1px solid #1d3352; border-radius: 13px; }
QGroupBox { background: #0f1a2c; border: 1px solid #1d2c43; border-radius: 11px; margin-top: 9px;
            padding: 13px 10px 9px 10px; font-weight: 600; color: #9fb6d0; }
QGroupBox::title { subcontrol-origin: margin; subcontrol-position: top left; left: 12px; padding: 0 5px;
                   color: #9fb6d0; font-size: 11px; letter-spacing: 0.3px; }
QFrame#tile { background: #0b1526; border: 1px solid #1a2a41; border-radius: 8px; }
QLabel#tileKey { color: #7890ab; font-size: 10px; }
QLabel#tileValue { color: #eaf2fc; font-size: 13px; font-weight: 700; }
QFrame#tile[alert="warning"] QLabel#tileValue { color: #fbbf24; }
QFrame#tile[alert="error"] QLabel#tileValue { color: #f87171; }
QLineEdit, QDoubleSpinBox, QComboBox { background: #0a1424; border: 1px solid #22344f; border-radius: 6px;
            padding: 3px 6px; color: #e6effa; selection-background-color: #0e7490; min-height: 21px; }
QLineEdit:focus, QDoubleSpinBox:focus, QComboBox:focus { border: 1px solid #22d3ee; }
QLineEdit:disabled, QDoubleSpinBox:disabled, QComboBox:disabled { color: #5d738d; background: #0c1524; }
QComboBox QAbstractItemView { background: #0f1c30; color: #e6effa; border: 1px solid #28405f;
            selection-background-color: #164e63; outline: 0; }
QComboBox::drop-down { border: none; width: 18px; }
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button { width: 14px; background: #16263d; border-left: 1px solid #22344f; }
QDoubleSpinBox::up-button:hover, QDoubleSpinBox::down-button:hover { background: #1e3a5a; }
QPushButton { background: #172841; border: 1px solid #2a4262; border-radius: 7px; padding: 5px 11px;
              color: #e2edf9; font-weight: 600; min-height: 22px; }
QPushButton:hover { background: #1f3552; border-color: #3b5f86; }
QPushButton:pressed { background: #102036; }
QPushButton:disabled { color: #58708a; background: #111c2d; border-color: #1a2a40; }
QPushButton#primaryButton { background: #0e7490; border: 1px solid #22d3ee; color: #ecfeff; }
QPushButton#primaryButton:hover { background: #0891b2; }
QPushButton#armButton { background: #12332c; border: 1px solid #1f6f5c; color: #6ee7b7; min-width: 88px; }
QPushButton#armButton:hover { background: #17473d; }
QPushButton#armButton[active="true"] { background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #10b981, stop:1 #047857);
                                       border: 1px solid #6ee7b7; color: #041b14; }
QPushButton#estopButton { background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #ef4444, stop:1 #991b1b);
              border: 1px solid #fca5a5; color: #ffffff; font-weight: 800; font-size: 13px; padding: 5px 10px; min-width: 82px; }
QPushButton#estopButton:hover { background: #dc2626; }
QPushButton#estopButton:pressed { background: #7f1d1d; }
QPushButton#smallButton { padding: 3px 8px; font-size: 11px; min-height: 18px; }
QPushButton#exportButton { background: #16263e; border: 1px solid #2f4a6c; padding: 5px 12px; }
QPushButton#exportButton:hover { background: #1e3554; border-color: #4b7aa6; }
QListWidget { background: #0a1424; border: 1px solid #1a2a41; border-radius: 8px; padding: 3px; outline: 0; font-size: 11px; }
QListWidget::item { padding: 4px 6px; border-bottom: 1px solid #132238; border-radius: 4px; }
QListWidget::item:selected { background: #16324c; color: #f1f6fd; }
QTableWidget { background: #0a1424; alternate-background-color: #0d192c; border: 1px solid #1a2a41;
               border-radius: 8px; gridline-color: #18273d; font-size: 11px; selection-background-color: #164e63; outline: 0; }
QHeaderView::section { background: #0f1c30; color: #8da5c0; border: none; border-bottom: 1px solid #22344f;
                       padding: 4px 4px; font-size: 10px; font-weight: 600; }
QTableWidget::item { padding: 2px 4px; }
QStatusBar { background: #080f1c; color: #7d95b1; font-size: 11px; border-top: 1px solid #16243a; }
QStatusBar::item { border: none; }
QToolTip { background: #0f1c30; color: #dbe6f3; border: 1px solid #2a4262; padding: 4px; }
"""


def _repolish(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


class MainWindow(QMainWindow):
    """PIG-BEAR monitoring / control dashboard."""

    def __init__(self, client: Optional[RobotClient] = None, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("PIG-BEAR 监控上位机 · 四轮差速 + 四路主动悬挂")
        self.resize(1520, 940)
        self.setMinimumSize(1240, 800)
        app = QApplication.instance()
        if app is not None:
            app.setStyle("Fusion")
            app.setFont(QFont("Microsoft YaHei UI", 9))
            palette = app.palette()
            palette.setColor(QPalette.Window, QColor("#080f1c"))
            palette.setColor(QPalette.Base, QColor("#0a1424"))
            palette.setColor(QPalette.Text, QColor("#dbe6f3"))
            palette.setColor(QPalette.Button, QColor("#172841"))
            palette.setColor(QPalette.ButtonText, QColor("#e2edf9"))
            palette.setColor(QPalette.Highlight, QColor("#0e7490"))
            app.setPalette(palette)

        self.last_export_path: Optional[str] = None
        if client is None:
            client = RobotClient(navigation=NavigationController(default_demo_map()))
        self.client = client
        if self.client.navigation is None:
            self.client.navigation = NavigationController(default_demo_map())
        self._syncing = False
        self._prev_status: Optional[str] = None
        self._prev_estop_latched: bool = False
        self._last_slow_refresh = -1e9
        self._last_sig = None
        self._last_table_count = -1

        self._build_ui()
        self._connect_signals()
        self.setStyleSheet(QSS)
        self._refresh_ui(force_slow=True)

        self._timer = QTimer(self)
        self._timer.setInterval(30)
        self._timer.timeout.connect(self._on_timer)
        self._timer.start()

    # ------------------------------------------------------------------ #
    # UI construction
    # ------------------------------------------------------------------ #
    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(12, 10, 12, 6)
        outer.setSpacing(8)

        # ---- header ----------------------------------------------------
        header = QFrame()
        header.setObjectName("headerBar")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(18, 10, 18, 10)
        hl.setSpacing(12)
        titles = QVBoxLayout()
        titles.setSpacing(0)
        self.lbl_title = QLabel("PIG-BEAR 监控上位机")
        self.lbl_title.setObjectName("appTitle")
        self.lbl_subtitle = QLabel("四轮差速 × 四路主动悬挂 · PigBear Link Protocol v1 · 仿真 / 实机通用监控与导航闭环")
        self.lbl_subtitle.setObjectName("appSubtitle")
        titles.addWidget(self.lbl_title)
        titles.addWidget(self.lbl_subtitle)
        hl.addLayout(titles)
        hl.addStretch(1)
        info_box = QVBoxLayout()
        info_box.setSpacing(2)
        self.lbl_link_info = QLabel("固件 — · RX 0 帧 · 已发命令 0")
        self.lbl_link_info.setObjectName("hint")
        self.lbl_link_info.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        info_box.addWidget(self.lbl_link_info)
        pill_row = QHBoxLayout()
        pill_row.setSpacing(8)
        pill_row.addStretch(1)
        self.conn_pill = QLabel("● 未连接")
        self.conn_pill.setObjectName("connPill")
        self.conn_pill.setProperty("state", "disconnected")
        self.conn_pill.setAlignment(Qt.AlignCenter)
        pill_row.addWidget(self.conn_pill)
        info_box.addLayout(pill_row)
        hl.addLayout(info_box)
        outer.addWidget(header)

        # ---- connection bar -------------------------------------------
        conn_card = QFrame()
        conn_card.setObjectName("card")
        cl = QHBoxLayout(conn_card)
        cl.setContentsMargins(12, 7, 12, 7)
        cl.setSpacing(7)
        tcp_label = QLabel("TCP")
        tcp_label.setObjectName("sectionTitle")
        cl.addWidget(tcp_label)
        self.host_edit = QLineEdit("127.0.0.1")
        self.host_edit.setPlaceholderText("主机")
        self.host_edit.setFixedWidth(112)
        self.port_edit = QLineEdit("8765")
        self.port_edit.setPlaceholderText("端口")
        self.port_edit.setFixedWidth(58)
        cl.addWidget(self.host_edit)
        cl.addWidget(QLabel(":"))
        cl.addWidget(self.port_edit)
        self.btn_connect_tcp = QPushButton("连接 TCP")
        self.btn_connect_tcp.setObjectName("primaryButton")
        self.btn_connect_tcp.setToolTip("连接 tcp://主机:端口（默认 tcp://127.0.0.1:8765）")
        self.btn_disconnect = QPushButton("断开")
        self.btn_disconnect.setToolTip("断开链路；机器人由服务端断链保护与 500 ms 看门狗置为安全")
        cl.addWidget(self.btn_connect_tcp)
        cl.addWidget(self.btn_disconnect)

        sep1 = QFrame()
        sep1.setFrameShape(QFrame.VLine)
        sep1.setStyleSheet("color: #22344f;")
        cl.addWidget(sep1)

        serial_label = QLabel("串口")
        serial_label.setObjectName("sectionTitle")
        cl.addWidget(serial_label)
        self.serial_edit = QLineEdit("COM3")
        self.serial_edit.setPlaceholderText("COM3")
        self.serial_edit.setFixedWidth(70)
        self.baud_edit = QLineEdit("115200")
        self.baud_edit.setPlaceholderText("波特率")
        self.baud_edit.setFixedWidth(70)
        self.btn_connect_serial = QPushButton("连接串口")
        self.btn_connect_serial.setToolTip("通过 pyserial 打开串口（默认 115200 8N1），与 TCP 共用同一编解码")
        cl.addWidget(self.serial_edit)
        cl.addWidget(self.baud_edit)
        cl.addWidget(self.btn_connect_serial)
        cl.addStretch(1)
        self.btn_export_csv = QPushButton("导出 CSV")
        self.btn_export_csv.setObjectName("exportButton")
        self.btn_export_html = QPushButton("导出 HTML 报告")
        self.btn_export_html.setObjectName("exportButton")
        cl.addWidget(self.btn_export_csv)
        cl.addWidget(self.btn_export_html)
        outer.addWidget(conn_card)

        # ---- body: 3 columns ------------------------------------------
        body = QHBoxLayout()
        body.setSpacing(10)
        outer.addLayout(body, 1)

        # ================= LEFT: map + history chart ====================
        left_col = QVBoxLayout()
        left_col.setSpacing(9)
        body.addLayout(left_col, 1)

        map_card = QFrame()
        map_card.setObjectName("card")
        ml = QVBoxLayout(map_card)
        ml.setContentsMargins(11, 8, 11, 9)
        ml.setSpacing(5)
        mh = QHBoxLayout()
        mh.setSpacing(8)
        mtitle = QLabel("地图 · 位姿 · 路径规划")
        mtitle.setObjectName("sectionTitle")
        mh.addWidget(mtitle)
        mhint = QLabel("左键点击设置 A* 目标 · 位姿由轮速 / 偏航角速度航位推算")
        mhint.setObjectName("hint")
        mh.addWidget(mhint)
        mh.addStretch(1)
        self.btn_clear_goal = QPushButton("清除目标")
        self.btn_clear_goal.setObjectName("smallButton")
        mh.addWidget(self.btn_clear_goal)
        ml.addLayout(mh)
        self.map_view = MapView(self.client.navigation.grid_map)
        ml.addWidget(self.map_view, 1)
        left_col.addWidget(map_card, 5)

        history_card = QFrame()
        history_card.setObjectName("card")
        hcl = QVBoxLayout(history_card)
        hcl.setContentsMargins(11, 8, 11, 9)
        hcl.setSpacing(5)
        hh = QHBoxLayout()
        hh.setSpacing(8)
        htitle = QLabel("历史曲线")
        htitle.setObjectName("sectionTitle")
        hh.addWidget(htitle)
        hh.addStretch(1)
        hh.addWidget(QLabel("指标"))
        self.combo_history = QComboBox()
        self.combo_history.addItem("MQ-2 气体 (ppm)", "gas")
        self.combo_history.addItem("温度 (°C)", "temperature")
        self.combo_history.addItem("湿度 (%RH)", "humidity")
        self.combo_history.addItem("电池电压 (V)", "battery")
        self.combo_history.addItem("最大倾角 (°)", "tilt")
        self.combo_history.setFixedWidth(150)
        hh.addWidget(self.combo_history)
        hcl.addLayout(hh)
        self.history_plot = HistoryPlot()
        hcl.addWidget(self.history_plot, 1)
        history_card.setMinimumHeight(205)
        left_col.addWidget(history_card, 3)

        # ================= MIDDLE: controls + telemetry + attitude ======
        mid_wrap = QWidget()
        mid_wrap.setFixedWidth(438)
        mid_col = QVBoxLayout(mid_wrap)
        mid_col.setContentsMargins(0, 0, 0, 0)
        mid_col.setSpacing(8)
        body.addWidget(mid_wrap, 0)

        # -- control group --
        ctrl = QGroupBox("安全控制与运动指令")
        cg = QVBoxLayout(ctrl)
        cg.setContentsMargins(10, 10, 10, 8)
        cg.setSpacing(7)

        row1 = QHBoxLayout()
        row1.setSpacing(6)
        row1.addWidget(QLabel("模式"))
        self.combo_mode = QComboBox()
        self.combo_mode.addItem("IDLE 待机", 0)
        self.combo_mode.addItem("MANUAL 手动", 1)
        self.combo_mode.addItem("AUTO 自动", 2)
        self.combo_mode.setFixedWidth(122)
        row1.addWidget(self.combo_mode)
        self.btn_arm = QPushButton("ARM 使能")
        self.btn_arm.setObjectName("armButton")
        self.btn_arm.setProperty("active", "false")
        self.btn_arm.setToolTip("切换使能：ARM 位随每条 COMMAND 发送；未使能时机器人不动")
        self.btn_estop = QPushButton("急停 ESTOP")
        self.btn_estop.setObjectName("estopButton")
        self.btn_estop.setToolTip("立即发送 mode_target=ESTOP，机器人硬件/仿真器锁存急停")
        row1.addWidget(self.btn_arm)
        row1.addWidget(self.btn_estop)
        row1.addStretch(1)
        cg.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(6)
        self.btn_clear_estop = QPushButton("解除急停")
        self.btn_clear_estop.setObjectName("smallButton")
        self.btn_clear_estop.setToolTip("发送 clear_estop；解除后仍需重新 ARM")
        self.btn_clear_faults = QPushButton("清除故障")
        self.btn_clear_faults.setObjectName("smallButton")
        self.btn_clear_faults.setToolTip("发送 clear_faults；仍在持续的超限条件会立即重新锁存")
        row2.addWidget(self.btn_clear_estop)
        row2.addWidget(self.btn_clear_faults)
        row2.addStretch(1)
        self.lbl_robot_state = QLabel("机器人: —")
        self.lbl_robot_state.setObjectName("hint")
        row2.addWidget(self.lbl_robot_state)
        cg.addLayout(row2)

        row3 = QHBoxLayout()
        row3.setSpacing(6)
        lbl_v = QLabel("线速度")
        lbl_v.setObjectName("fieldLabel")
        self.lin_spin = QDoubleSpinBox()
        self.lin_spin.setRange(-1.5, 1.5)
        self.lin_spin.setDecimals(2)
        self.lin_spin.setSingleStep(0.05)
        self.lin_spin.setSuffix(" m/s")
        self.lin_spin.setValue(0.0)
        self.lin_spin.setToolTip("MANUAL 线速度设定（限幅 ±1.500 m/s）")
        lbl_w = QLabel("角速度")
        lbl_w.setObjectName("fieldLabel")
        self.ang_spin = QDoubleSpinBox()
        self.ang_spin.setRange(-2.0, 2.0)
        self.ang_spin.setDecimals(2)
        self.ang_spin.setSingleStep(0.1)
        self.ang_spin.setSuffix(" rad/s")
        self.ang_spin.setValue(0.0)
        self.ang_spin.setToolTip("MANUAL 角速度设定（逆时针为正，限幅 ±2.000 rad/s）")
        row3.addWidget(lbl_v)
        row3.addWidget(self.lin_spin, 1)
        row3.addWidget(lbl_w)
        row3.addWidget(self.ang_spin, 1)
        cg.addLayout(row3)

        row4 = QHBoxLayout()
        row4.setSpacing(6)
        lbl_pitch = QLabel("俯仰目标")
        lbl_pitch.setObjectName("fieldLabel")
        self.pitch_spin = QDoubleSpinBox()
        self.pitch_spin.setRange(-15.0, 15.0)
        self.pitch_spin.setDecimals(2)
        self.pitch_spin.setSingleStep(0.5)
        self.pitch_spin.setSuffix(" °")
        self.pitch_spin.setValue(0.0)
        self.pitch_spin.setToolTip("车身俯仰目标（正 = 车头抬高，限幅 ±15°）")
        lbl_roll = QLabel("横滚目标")
        lbl_roll.setObjectName("fieldLabel")
        self.roll_spin = QDoubleSpinBox()
        self.roll_spin.setRange(-15.0, 15.0)
        self.roll_spin.setDecimals(2)
        self.roll_spin.setSingleStep(0.5)
        self.roll_spin.setSuffix(" °")
        self.roll_spin.setValue(0.0)
        self.roll_spin.setToolTip("车身横滚目标（正 = 左侧抬高，限幅 ±15°）")
        row4.addWidget(lbl_pitch)
        row4.addWidget(self.pitch_spin, 1)
        row4.addWidget(lbl_roll)
        row4.addWidget(self.roll_spin, 1)
        cg.addLayout(row4)

        susp_label = QLabel("悬挂目标高度 (mm) · 范围 20.0 – 120.0")
        susp_label.setObjectName("fieldLabel")
        cg.addWidget(susp_label)
        susp_grid = QGridLayout()
        susp_grid.setHorizontalSpacing(6)
        susp_grid.setVerticalSpacing(3)
        self.susp_spins: List[QDoubleSpinBox] = []
        for i, name in enumerate(("FL 前左", "FR 前右", "RL 后左", "RR 后右")):
            cap = QLabel(name)
            cap.setObjectName("fieldLabel")
            cap.setAlignment(Qt.AlignHCenter)
            spin = QDoubleSpinBox()
            spin.setRange(20.0, 120.0)
            spin.setDecimals(1)
            spin.setSingleStep(1.0)
            spin.setSuffix(" mm")
            spin.setValue(60.0)
            spin.setToolTip(f"{name} 悬挂目标高度 (mm)")
            susp_grid.addWidget(cap, 0, i)
            susp_grid.addWidget(spin, 1, i)
            self.susp_spins.append(spin)
        cg.addLayout(susp_grid)
        mid_col.addWidget(ctrl)

        # -- telemetry tiles --
        tele = QGroupBox("遥测面板")
        tg = QGridLayout(tele)
        tg.setContentsMargins(9, 10, 9, 8)
        tg.setHorizontalSpacing(6)
        tg.setVerticalSpacing(6)
        self.tiles = {}
        tile_defs = [
            ("temp", "温度", 0, 0, 1, 1),
            ("humidity", "湿度", 0, 1, 1, 1),
            ("gas", "MQ-2 气体", 0, 2, 1, 1),
            ("battery", "电池", 1, 0, 1, 1),
            ("x", "位姿 X", 1, 1, 1, 1),
            ("y", "位姿 Y", 1, 2, 1, 1),
            ("yaw", "航向角 θ", 2, 0, 1, 1),
            ("pitch", "俯仰", 2, 1, 1, 1),
            ("roll", "横滚", 2, 2, 1, 1),
            ("rpm", "轮速 FL / FR / RL / RR", 3, 0, 1, 3),
            ("susp", "悬挂高度 FL / FR / RL / RR", 4, 0, 1, 3),
        ]
        for key, caption, r, c, rs, cs in tile_defs:
            tile = MetricTile(caption)
            self.tiles[key] = tile
            tg.addWidget(tile, r, c, rs, cs)
        for c in range(3):
            tg.setColumnStretch(c, 1)
        mid_col.addWidget(tele)

        # -- attitude / suspension view --
        att = QGroupBox("车身姿态与主动悬挂")
        al = QVBoxLayout(att)
        al.setContentsMargins(8, 10, 8, 6)
        self.suspension_view = SuspensionView()
        al.addWidget(self.suspension_view)
        mid_col.addWidget(att)
        mid_col.addStretch(1)

        # ================= RIGHT: alarms + history table + info =========
        right_wrap = QWidget()
        right_wrap.setFixedWidth(356)
        right_col = QVBoxLayout(right_wrap)
        right_col.setContentsMargins(0, 0, 0, 0)
        right_col.setSpacing(8)
        body.addWidget(right_wrap, 0)

        alarm_box = QGroupBox("报警与事件")
        ab = QVBoxLayout(alarm_box)
        ab.setContentsMargins(8, 10, 8, 8)
        self.alarm_list = QListWidget()
        self.alarm_list.setWordWrap(True)
        self.alarm_list.setMinimumHeight(210)
        ab.addWidget(self.alarm_list)
        right_col.addWidget(alarm_box, 1)

        hist_box = QGroupBox("历史记录（最近 8 条）")
        hb = QVBoxLayout(hist_box)
        hb.setContentsMargins(8, 10, 8, 8)
        self.history_table = QTableWidget(0, 8)
        self.history_table.setHorizontalHeaderLabels(["时间", "模式", "X", "Y", "温度", "气体", "电池", "故障"])
        self.history_table.verticalHeader().setVisible(False)
        self.history_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.history_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.history_table.setAlternatingRowColors(True)
        self.history_table.setShowGrid(False)
        self.history_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.history_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.history_table.verticalHeader().setDefaultSectionSize(22)
        self.history_table.setMinimumHeight(228)
        hb.addWidget(self.history_table)
        right_col.addWidget(hist_box, 0)

        info_card = QFrame()
        info_card.setObjectName("card")
        il = QVBoxLayout(info_card)
        il.setContentsMargins(11, 8, 11, 8)
        il.setSpacing(3)
        ititle = QLabel("固件与链路")
        ititle.setObjectName("sectionTitle")
        il.addWidget(ititle)
        self.lbl_fw = QLabel("固件：—")
        self.lbl_fw.setObjectName("hint")
        self.lbl_caps = QLabel("能力：—")
        self.lbl_caps.setObjectName("hint")
        self.lbl_stats = QLabel("RX 0 帧 · 已发命令 0 · 确认 0 · 解析错误 0")
        self.lbl_stats.setObjectName("hint")
        for lbl in (self.lbl_fw, self.lbl_caps, self.lbl_stats):
            lbl.setWordWrap(True)
            il.addWidget(lbl)
        right_col.addWidget(info_card, 0)

        self.statusBar().showMessage("就绪 — 请连接 TCP 或串口；仿真数据仅用于功能验证，不代表实机测试")

    def _connect_signals(self) -> None:
        self.btn_connect_tcp.clicked.connect(self._connect_tcp)
        self.btn_connect_serial.clicked.connect(self._connect_serial)
        self.btn_disconnect.clicked.connect(self._disconnect)
        self.btn_arm.clicked.connect(self._toggle_arm)
        self.btn_estop.clicked.connect(self._emergency_stop)
        self.btn_clear_estop.clicked.connect(self._clear_estop)
        self.btn_clear_faults.clicked.connect(self._clear_faults)
        self.combo_mode.currentIndexChanged.connect(self._mode_changed)
        self.lin_spin.valueChanged.connect(self._velocity_changed)
        self.ang_spin.valueChanged.connect(self._velocity_changed)
        self.pitch_spin.valueChanged.connect(self._attitude_changed)
        self.roll_spin.valueChanged.connect(self._attitude_changed)
        for i, spin in enumerate(self.susp_spins):
            spin.valueChanged.connect(lambda value, index=i: self._suspension_changed(index, value))
        self.map_view.goalClicked.connect(self._on_map_goal_clicked)
        self.btn_clear_goal.clicked.connect(self._clear_goal)
        self.combo_history.currentIndexChanged.connect(self._history_metric_changed)
        self.btn_export_csv.clicked.connect(self._export_csv)
        self.btn_export_html.clicked.connect(self._export_html)

    # ------------------------------------------------------------------ #
    # Timer / refresh
    # ------------------------------------------------------------------ #
    def _on_timer(self) -> None:
        try:
            if self.client.connected:
                self.client.tick()
        except Exception as exc:  # keep the GUI alive; surface the failure in the status bar
            self.statusBar().showMessage(f"控制循环异常：{exc}")
        self._refresh_ui()

    def _refresh_ui(self, force_slow: bool = False) -> None:
        client = self.client
        now = time.monotonic()
        tel = client.last_telemetry
        nav = client.navigation

        # ---- connection pill & link info ------------------------------
        if not client.connected:
            state, pill_text = "disconnected", "● 未连接"
        elif client.status == "link_stale":
            state, pill_text = "stale", "● 链路超时"
        else:
            state, pill_text = "connected", "● 已连接"
        if self.conn_pill.property("state") != state:
            self.conn_pill.setProperty("state", state)
            self.conn_pill.setText(pill_text)
            _repolish(self.conn_pill)
        self.btn_disconnect.setEnabled(client.connected)

        hello = client.hello
        if hello is not None:
            fw_text = f"v{hello.fw_major}.{hello.fw_minor}.{hello.fw_patch}"
        else:
            fw_text = "—"
        self.lbl_link_info.setText(
            f"固件 {fw_text} · RX {client.frames_rx} 帧 · 已发命令 {client.commands_sent} · 解析错误 {client.parser.stats.errors}"
        )
        self.lbl_fw.setText(f"固件：{fw_text} · 协议 v{hello.protocol_version if hello else '—'} · 链路 {client.transport_description}")
        self.lbl_caps.setText(f"能力：{describe_capabilities(hello.capabilities) if hello else '—'}")
        last_ack = client.last_ack
        ack_txt = "—"
        if last_ack is not None:
            ack_name = {0: "OK", 1: "BUSY", 2: "ESTOP_ACTIVE", 3: "INVALID", 4: "FAULT"}.get(int(last_ack.status), str(last_ack.status))
            ack_txt = f"{ack_name}(seq={last_ack.acked_seq}, detail=0x{last_ack.detail & 0xFF:02X})"
        self.lbl_stats.setText(
            f"RX {client.frames_rx} · 命令 {client.commands_sent} · 最近 ACK {ack_txt} · 重同步/错误 {client.parser.stats.errors}"
        )

        # ---- ARM button & robot state ---------------------------------
        active = bool(client.arm_requested or client.is_robot_armed)
        arm_text = "已使能 ✓" if active else "ARM 使能"
        want_active = "true" if active else "false"
        if self.btn_arm.property("active") != want_active:
            self.btn_arm.setProperty("active", want_active)
            _repolish(self.btn_arm)
        if self.btn_arm.text() != arm_text:
            self.btn_arm.setText(arm_text)
            self.btn_arm.setEnabled(True)

        if tel is None:
            robot_text, robot_color = "机器人: —", "#7f97b3"
        else:
            mode = int(tel.mode)
            flags = int(tel.fault_flags)
            armed = mode in (1, 2)
            robot_text = f"机器人: {mode_label(mode).split()[0]} · {'已使能' if armed else '未使能'} · 故障 0x{flags:02X}"
            if mode == 3:
                robot_color = "#f87171"
            elif flags:
                robot_color = "#fbbf24"
            elif armed:
                robot_color = "#6ee7b7"
            else:
                robot_color = "#93a9c1"
        self.lbl_robot_state.setText(robot_text)
        self.lbl_robot_state.setStyleSheet(f"color: {robot_color}; font-size: 11px;")

        # ---- telemetry tiles ------------------------------------------
        if tel is None:
            for tile in self.tiles.values():
                tile.set_value("—", None)
            pitch_val = roll_val = 0.0
            heights = [0.0, 0.0, 0.0, 0.0]
        else:
            th = DEFAULT_THRESHOLDS

            def alert_hi(v, warn, err):
                return "error" if v >= err else ("warning" if v >= warn else None)

            def alert_lo(v, warn, err):
                return "error" if v <= err else ("warning" if v <= warn else None)

            self.tiles["temp"].set_value(f"{tel.temperature_c:.2f} °C", alert_hi(tel.temperature_c, th.temp_warning_c, th.temp_error_c))
            self.tiles["humidity"].set_value(f"{tel.humidity_pct:.1f} %", alert_hi(tel.humidity_pct, th.humidity_warning_pct, th.humidity_error_pct))
            self.tiles["gas"].set_value(f"{tel.gas_ppm:.1f} ppm", alert_hi(tel.gas_ppm, th.gas_warning_ppm, th.gas_error_ppm))
            self.tiles["battery"].set_value(f"{tel.battery_mv / 1000.0:.2f} V", alert_lo(tel.battery_mv, th.battery_warning_mv, th.battery_error_mv))
            self.tiles["x"].set_value(f"{client.pose[0]:+.2f} m")
            self.tiles["y"].set_value(f"{client.pose[1]:+.2f} m")
            self.tiles["yaw"].set_value(f"{math.degrees(client.pose[2]):+.1f}°")
            pitch_val, roll_val = float(tel.pitch_deg), float(tel.roll_deg)
            max_tilt = max(abs(pitch_val), abs(roll_val))
            self.tiles["pitch"].set_value(f"{pitch_val:+.2f}°", alert_hi(max_tilt, th.tilt_warning_deg, th.tilt_error_deg))
            self.tiles["roll"].set_value(f"{roll_val:+.2f}°", alert_hi(max_tilt, th.tilt_warning_deg, th.tilt_error_deg))
            rpms = tel.wheel_rpm
            self.tiles["rpm"].set_value(f"{rpms[0]:+d} / {rpms[1]:+d} / {rpms[2]:+d} / {rpms[3]:+d} rpm")
            heights = [float(h) for h in tel.suspension_mm]
            self.tiles["susp"].set_value(f"{heights[0]:.1f} / {heights[1]:.1f} / {heights[2]:.1f} / {heights[3]:.1f} mm")
            # sync target spin boxes from client (source of truth for values set programmatically)
            self._sync_targets_to_ui()

        # ---- suspension / attitude view --------------------------------
        estop_now = bool(client.estop_latched or (tel is not None and int(tel.mode) == 3))
        self.suspension_view.set_state(heights, client.suspension_targets_mm, pitch_val, roll_val, estop_now, tel is not None)

        # ---- map view ---------------------------------------------------
        auto_cmd_active = bool(client.mode_target == 2 and client.arm_requested and not estop_now)
        path = list(nav.path) if (auto_cmd_active and nav is not None) else []
        trajectory = []
        if auto_cmd_active and client.nav_command is not None:
            trajectory = list(client.nav_command.trajectory)
        trail = [(float(r["x_m"]), float(r["y_m"])) for r in client.records[-180:]]
        nav_status = nav.status if (auto_cmd_active and nav is not None) else "idle"
        self.map_view.set_state(
            pose=(client.pose[0], client.pose[1], client.pose[2]),
            path=path,
            trajectory=trajectory,
            goal=nav.goal if nav is not None else None,
            trail=trail,
            connected=client.connected,
            mode=int(tel.mode) if tel is not None else 0,
            nav_status=nav_status,
            v_est=client.estimated_speed,
            w_est=client.estimated_angular,
            commanded=client.commanded,
            estop=estop_now,
            has_telemetry=tel is not None,
        )

        # ---- slow refresh: history chart, alarms, table ----------------
        if force_slow or now - self._last_slow_refresh >= 0.15:
            self._last_slow_refresh = now
            self.history_plot.set_records(client.records, limit=600)
            self._refresh_alarms()
            self._refresh_table()
        elif len(client.records) != self._last_table_count:
            self._refresh_table()

        # ---- status bar messages on state transitions ------------------
        if client.status != self._prev_status:
            if client.status == "disconnected":
                self.statusBar().showMessage("已断开连接 — 上位机停止发送指令；机器人由服务端断链保护与 500 ms 看门狗保底停机")
            elif client.status == "link_stale":
                self.statusBar().showMessage("链路超时：超过 1.0 s 未收到机器人数据，已撤销使能请求，等待链路恢复")
            else:
                self.statusBar().showMessage(f"已连接 {client.transport_description} — 周期发送 HEARTBEAT 5 Hz / COMMAND 10 Hz")
            self._prev_status = client.status

    def _sync_targets_to_ui(self) -> None:
        """Mirror programmatic client setpoints into the spin boxes without feedback loops."""
        client = self.client
        if self._syncing:
            return
        self._syncing = True
        try:
            if abs(self.lin_spin.value() - client.linear_setpoint) > 1e-9:
                self.lin_spin.setValue(client.linear_setpoint)
            if abs(self.ang_spin.value() - client.angular_setpoint) > 1e-9:
                self.ang_spin.setValue(client.angular_setpoint)
            if abs(self.pitch_spin.value() - client.pitch_target_deg) > 1e-9:
                self.pitch_spin.setValue(client.pitch_target_deg)
            if abs(self.roll_spin.value() - client.roll_target_deg) > 1e-9:
                self.roll_spin.setValue(client.roll_target_deg)
            for spin, value in zip(self.susp_spins, client.suspension_targets_mm):
                if abs(spin.value() - value) > 1e-9:
                    spin.setValue(value)
            if client.mode_target in (0, 1, 2) and self.combo_mode.currentIndex() != client.mode_target:
                self.combo_mode.setCurrentIndex(client.mode_target)
        finally:
            self._syncing = False

    def _refresh_alarms(self) -> None:
        feed = self.client.alarm_feed(36)
        sig = tuple((e.wall_time, e.level, e.label) for e in feed)
        if sig == self._last_sig:
            return
        self._last_sig = sig
        self.alarm_list.clear()
        if not feed:
            item = QListWidgetItem("暂无报警与事件")
            item.setForeground(QColor("#657c97"))
            self.alarm_list.addItem(item)
            return
        colors = {"error": "#f87171", "warning": "#fbbf24", "info": "#93c5fd"}
        for entry in feed:
            if entry.wall_time == "当前":
                time_txt = "实时"
            else:
                time_txt = entry.wall_time.split("T")[-1][:8]
            detail = f" — {entry.detail}" if entry.detail else ""
            prefix = "▲ " if entry.level == "error" else ("● " if entry.level == "warning" else "· ")
            item = QListWidgetItem(f"{prefix}[{entry.level_zh}] {time_txt} {entry.label}{detail}")
            item.setForeground(QColor(colors.get(entry.level, "#93c5fd")))
            item.setToolTip(f"{entry.wall_time} | {entry.source} | {entry.label} {entry.detail}".strip())
            self.alarm_list.addItem(item)

    def _refresh_table(self) -> None:
        records = self.client.records
        self._last_table_count = len(records)
        recent = list(records[-8:])[::-1]
        self.history_table.setRowCount(len(recent))
        for row, rec in enumerate(recent):
            mode_short = str(rec.get("mode_name", "")).split()[0]
            values = [
                str(rec.get("wall_time", ""))[11:19],
                mode_short,
                f"{rec.get('x_m', 0.0):.2f}",
                f"{rec.get('y_m', 0.0):.2f}",
                f"{rec.get('temperature_c', 0.0):.1f}",
                f"{rec.get('gas_ppm', 0.0):.1f}",
                f"{rec.get('battery_v', 0.0):.2f}",
                f"{(rec.get('fault_flags', 0)):02X}",
            ]
            for col, text in enumerate(values):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignVCenter | (Qt.AlignLeft if col in (0, 1) else Qt.AlignRight))
                self.history_table.setItem(row, col, item)

    # ------------------------------------------------------------------ #
    # Connection slots
    # ------------------------------------------------------------------ #
    def _connect_tcp(self) -> None:
        host = self.host_edit.text().strip() or "127.0.0.1"
        try:
            port = int(self.port_edit.text().strip())
            if not 0 < port <= 65535:
                raise ValueError
        except ValueError:
            self.statusBar().showMessage("TCP 端口无效：请输入 1..65535 的整数")
            return
        self.statusBar().showMessage(f"正在连接 tcp://{host}:{port} …")
        QApplication.processEvents()
        ok = self.client.connect_tcp(host, port, timeout=1.5)
        if ok:
            self.statusBar().showMessage(f"已连接 tcp://{host}:{port} — 周期发送 HEARTBEAT / COMMAND")
        else:
            self.statusBar().showMessage(f"TCP 连接失败：{self.client.last_error or '未知错误'}")
        self._refresh_ui(force_slow=True)

    def _connect_serial(self) -> None:
        port = self.serial_edit.text().strip()
        if not port:
            self.statusBar().showMessage("请填写串口名（例如 COM3 或 /dev/ttyUSB0）")
            return
        try:
            baud = int(self.baud_edit.text().strip())
            if baud <= 0:
                raise ValueError
        except ValueError:
            self.statusBar().showMessage("波特率无效：请输入正整数（默认 115200）")
            return
        self.statusBar().showMessage(f"正在打开串口 {port} @ {baud} 8N1 …")
        QApplication.processEvents()
        ok = self.client.connect_serial(port, baud)
        if ok:
            self.statusBar().showMessage(f"已连接串口 {port} @ {baud} — 与 TCP 共用同一帧编解码")
        else:
            self.statusBar().showMessage(f"串口连接失败：{self.client.last_error or '未知错误'}")
        self._refresh_ui(force_slow=True)

    def _disconnect(self) -> None:
        self.client.disconnect("用户断开")
        self._refresh_ui(force_slow=True)

    # ------------------------------------------------------------------ #
    # Control slots
    # ------------------------------------------------------------------ #
    def _mode_changed(self, index: int) -> None:
        if self._syncing:
            return
        data = self.combo_mode.itemData(index)
        if data is None:
            return
        self.client.set_mode(int(data))
        names = {0: "IDLE 待机", 1: "MANUAL 手动", 2: "AUTO 自动"}
        msg = f"模式目标已切换为 {names.get(int(data), str(data))}"
        if int(data) == 0:
            msg += "（未使能，机器人不动）"
        elif not self.client.connected:
            msg += "（未连接，仅记录选择；ARM 需要连接）"
        self.statusBar().showMessage(msg)
        self._refresh_ui(force_slow=True)

    def _velocity_changed(self, _value: float = 0.0) -> None:
        if self._syncing:
            return
        self.client.set_manual_velocity(self.lin_spin.value(), self.ang_spin.value())

    def _attitude_changed(self, _value: float = 0.0) -> None:
        if self._syncing:
            return
        self.client.set_attitude_targets(self.pitch_spin.value(), self.roll_spin.value())

    def _suspension_changed(self, index: int, value: float) -> None:
        if self._syncing:
            return
        targets = list(self.client.suspension_targets_mm)
        targets[index] = float(value)
        self.client.set_suspension_targets(targets)

    def _toggle_arm(self) -> None:
        client = self.client
        if client.arm_requested or client.is_robot_armed:
            client.disarm()
            self.statusBar().showMessage("已撤销使能（ARM 位清除），机器人回到 IDLE")
        else:
            if not client.connected:
                self.statusBar().showMessage("未连接：无法 ARM 使能")
            elif client.mode_target == 0:
                self.statusBar().showMessage("请先选择 MANUAL 或 AUTO 模式，再点击 ARM 使能")
            elif client.estop_latched:
                self.statusBar().showMessage("急停锁存中：请先点击“解除急停”，再重新 ARM")
            else:
                client.request_arm()
                self.statusBar().showMessage("已发送带 ARM 位的 COMMAND，等待机器人 ACK 与遥测确认")
        self._refresh_ui(force_slow=True)

    def _emergency_stop(self) -> None:
        self.client.emergency_stop()
        self.statusBar().showMessage("已发送急停 ESTOP：机器人锁存急停并立即停止，需“解除急停”后重新 ARM")
        self._refresh_ui(force_slow=True)

    def _clear_estop(self) -> None:
        self.client.clear_estop()
        self.statusBar().showMessage("已发送解除急停 clear_estop：机器人回到 IDLE 且未使能，需重新 ARM")
        self._refresh_ui(force_slow=True)

    def _clear_faults(self) -> None:
        self.client.request_clear_faults()
        self.statusBar().showMessage("已发送 clear_faults：锁存故障被清除（持续中的超限条件会立即重新锁存）")
        self._refresh_ui(force_slow=True)

    def _on_map_goal_clicked(self, x: float, y: float) -> None:
        nav = self.client.navigation
        if nav is None:
            return
        ok = self.client.set_goal(x, y)
        if ok and nav.goal is not None:
            self.statusBar().showMessage(
                f"导航目标 ({x:.2f}, {y:.2f}) m → 栅格中心 ({nav.goal[0]:.2f}, {nav.goal[1]:.2f}) m；"
                "切换 AUTO 模式并 ARM 后由 A* + DWA 闭环控制"
            )
        else:
            self.statusBar().showMessage(f"目标 ({x:.2f}, {y:.2f}) m 不可用：附近没有具备安全余量的可通行栅格")
        self._refresh_ui(force_slow=True)

    def _clear_goal(self) -> None:
        self.client.clear_goal()
        self.statusBar().showMessage("已清除导航目标与 A* 路径")
        self._refresh_ui(force_slow=True)

    def _history_metric_changed(self, index: int) -> None:
        key = self.combo_history.itemData(index)
        if key:
            self.history_plot.set_metric(str(key))
        self._refresh_ui(force_slow=True)

    # ------------------------------------------------------------------ #
    # Export slots
    # ------------------------------------------------------------------ #
    def _default_export_path(self, suffix: str) -> str:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        return str(Path.cwd() / f"pigbear_{'report' if suffix == '.html' else 'history'}_{stamp}{suffix}")

    def _export_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "导出遥测历史 CSV", self._default_export_path(".csv"), "CSV 文件 (*.csv)")
        if not path:
            return
        if not path.lower().endswith(".csv"):
            path += ".csv"
        try:
            out = self.client.export_csv(path)
            self.last_export_path = str(out)
            self.statusBar().showMessage(f"已导出 CSV：{out.name}（{len(self.client.records)} 条采样）")
        except Exception as exc:
            self.statusBar().showMessage(f"导出 CSV 失败：{exc}")

    def _export_html(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "导出 HTML 巡检报告", self._default_export_path(".html"), "HTML 文件 (*.html)")
        if not path:
            return
        if not path.lower().endswith(".html"):
            path += ".html"
        try:
            out = self.client.export_html_report(path)
            self.last_export_path = str(out)
            self.statusBar().showMessage(f"已导出 HTML 巡检报告：{out.name}（{len(self.client.records)} 条采样，{len(self.client.events)} 条事件）")
        except Exception as exc:
            self.statusBar().showMessage(f"导出 HTML 报告失败：{exc}")

    # ------------------------------------------------------------------ #
    # Window lifecycle
    # ------------------------------------------------------------------ #
    def closeEvent(self, event) -> None:  # noqa: N802
        try:
            self._timer.stop()
        except Exception:
            pass
        try:
            self.client.disconnect("上位机关闭")
        except Exception:
            pass
        super().closeEvent(event)


# --------------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------------- #

def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pigbear_host", description="PigBear PyQt5 monitoring host")
    parser.add_argument("--host", default="127.0.0.1", help="TCP host to prefill / auto-connect (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=proto.DEFAULT_TCP_PORT, help="TCP port (default 8765)")
    parser.add_argument("--serial", default=None, help="serial port to prefill, e.g. COM3")
    parser.add_argument("--baud", type=int, default=115200, help="serial baudrate (default 115200)")
    parser.add_argument("--connect", action="store_true", help="automatically connect TCP on startup")
    parser.add_argument("--connect-serial", action="store_true", help="automatically connect serial on startup")
    args, qt_args = parser.parse_known_args(argv)

    app = QApplication(sys.argv[:1] + qt_args)
    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei UI", 9))
    window = MainWindow()
    window.host_edit.setText(args.host)
    window.port_edit.setText(str(args.port))
    if args.serial:
        window.serial_edit.setText(args.serial)
    window.baud_edit.setText(str(args.baud))
    window.show()
    if args.connect:
        QTimer.singleShot(120, window._connect_tcp)
    if args.connect_serial:
        QTimer.singleShot(120, window._connect_serial)
    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())
