"""Real PyQt5 window tests (offscreen platform): live simulator, controls, export, screenshot."""

from __future__ import annotations

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PyQt5")

from PyQt5.QtCore import QPoint, Qt  # noqa: E402
from PyQt5.QtGui import QImage  # noqa: E402
from PyQt5.QtTest import QTest  # noqa: E402
from PyQt5.QtWidgets import QApplication  # noqa: E402

import pigbear_protocol as proto  # noqa: E402
from pigbear_host import gui as gui_module  # noqa: E402
from pigbear_host.gui import MainWindow  # noqa: E402
from pigbear_host.navigation import DEFAULT_GOAL, default_demo_map, trajectory_is_safe  # noqa: E402
from pigbear_host.report import CSV_COLUMNS  # noqa: E402
from pigbear_host.widgets import HistoryPlot, MapView, MetricTile, SuspensionView  # noqa: E402
from sim.server import RobotServer  # noqa: E402

@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication(["pytest-gui"])
    assert app is not None
    return app


def pump(ms: int = 50) -> None:
    QTest.qWait(ms)
    QApplication.processEvents()


def wait_gui(predicate, timeout: float = 4.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if predicate():
            return True
        QTest.qWait(35)
    QApplication.processEvents()
    return bool(predicate())


def alarm_texts(window: MainWindow):
    return [window.alarm_list.item(i).text() for i in range(window.alarm_list.count())]


def test_dashboard_static_widgets_and_initial_state(qapp):
    window = MainWindow()
    window.show()
    pump(80)
    try:
        assert "PIG-BEAR" in window.windowTitle()
        assert window.conn_pill.text() == "● 未连接"
        assert window.conn_pill.property("state") == "disconnected"
        assert window.client.connected is False and window.client.status == "disconnected"
        # Real widget types (not an HTML mock).
        assert isinstance(window.map_view, MapView)
        assert isinstance(window.suspension_view, SuspensionView)
        assert isinstance(window.history_plot, HistoryPlot)
        assert isinstance(window.tiles["gas"], MetricTile)
        assert window.map_view.width() > 300 and window.map_view.height() > 200
        assert window.map_view.grid_map.width == 60 and window.map_view.grid_map.height == 40
        assert window.client.navigation is not None
        # Controls required by the task exist with the protocol limits.
        assert [window.combo_mode.itemData(i) for i in range(window.combo_mode.count())] == [0, 1, 2]
        assert window.btn_arm.isEnabled() and window.btn_estop.isEnabled()
        assert window.btn_clear_estop.isEnabled() and window.btn_clear_faults.isEnabled()
        assert window.btn_connect_tcp.isEnabled() and window.btn_connect_serial.isEnabled()
        assert window.btn_disconnect.isEnabled() is False
        assert (window.lin_spin.minimum(), window.lin_spin.maximum()) == (-1.5, 1.5)
        assert (window.ang_spin.minimum(), window.ang_spin.maximum()) == (-2.0, 2.0)
        assert (window.pitch_spin.minimum(), window.pitch_spin.maximum()) == (-15.0, 15.0)
        assert (window.roll_spin.minimum(), window.roll_spin.maximum()) == (-15.0, 15.0)
        assert len(window.susp_spins) == 4
        for spin in window.susp_spins:
            assert (spin.minimum(), spin.maximum()) == (20.0, 120.0)
            assert spin.value() == pytest.approx(60.0)
        assert [window.susp_spins[i].toolTip() for i in range(4)]
        assert window.combo_history.count() == 5 and window.history_plot.metric == "gas"
        assert window.btn_export_csv.text() == "导出 CSV" and "HTML" in window.btn_export_html.text()
        assert window.tiles["temp"].value_label.text() == "—"
        assert window.history_table.rowCount() == 0
        assert window.alarm_list.count() >= 1 and "暂无" in window.alarm_list.item(0).text()
        # ARM while disconnected/IDLE must not arm.
        window.btn_arm.click()
        pump(80)
        assert window.client.arm_requested is False and not window.client.connected
        # Mode can be preselected while disconnected; host stays IDLE on the wire.
        window.combo_mode.setCurrentIndex(1)
        pump(60)
        assert window.client.mode_target == 1
        assert window.client.last_command is None  # nothing sent while disconnected
        cmd = window.client._build_command(monotonic_now := time.monotonic())
        assert cmd.mode_target == 0 and cmd.command_flags == 0 and cmd.linear_mps == 0.0
        assert all(v == 0.0 for v in cmd.suspension_target_mm)
        # Emergency stop while disconnected only updates local latch, no crash.
        window.btn_estop.click()
        pump(50)
        assert window.client.estop_latched is True
        window.btn_clear_estop.click()
        pump(60)
        assert window.client.estop_latched is False
    finally:
        window.close()
        pump(40)


def test_dashboard_live_sim_controls_export_and_screenshot(qapp, tmp_path, monkeypatch):
    server = RobotServer(host="127.0.0.1", port=0, scenario="demo", seed=42).start()
    window = MainWindow()
    window.resize(1520, 940)
    window.show()
    pump(120)
    try:
        # ---- connect via real button + TCP socket ----------------------
        window.host_edit.setText("127.0.0.1")
        window.port_edit.setText(str(server.port))
        window.btn_connect_tcp.click()
        assert wait_gui(lambda: window.client.connected and window.client.last_telemetry is not None and window.client.hello is not None, 3.0)
        pump(180)
        assert window.conn_pill.property("state") == "connected" and "已连接" in window.conn_pill.text()
        assert window.btn_disconnect.isEnabled() is True
        assert "v0.3.0" in window.lbl_fw.text() and "CAN" in window.lbl_caps.text()
        temp_text = window.tiles["temp"].value_label.text()
        assert temp_text != "—" and "°C" in temp_text
        assert window.tiles["humidity"].value_label.text() != "—"
        assert window.tiles["battery"].value_label.text().endswith("V")
        assert window.history_table.rowCount() >= 1
        assert window.btn_arm.text() == "ARM 使能"

        # ---- switch to MANUAL, edit controls, click ARM ---------------
        window.combo_mode.setCurrentIndex(1)
        pump(90)
        assert window.client.mode_target == 1
        window.btn_arm.click()
        assert wait_gui(lambda: window.client.is_robot_armed and window.client.last_telemetry.mode == 1, 2.0)
        assert window.btn_arm.property("active") == "true" and "已使能" in window.btn_arm.text()
        window.lin_spin.setValue(0.35)
        window.susp_spins[0].setValue(70.0)
        window.susp_spins[1].setValue(68.0)
        window.pitch_spin.setValue(1.5)
        pump(380)
        assert window.client.linear_setpoint == pytest.approx(0.35)
        assert window.client.suspension_targets_mm == pytest.approx([70.0, 68.0, 60.0, 60.0])
        assert window.client.pitch_target_deg == pytest.approx(1.5)
        assert len(window.client.records) >= 3
        x_after_manual = window.client.pose[0]
        assert x_after_manual > 0.04
        assert window.tiles["x"].value_label.text().startswith("+")

        # ---- AUTO + click on the map to set an A* goal ----------------
        window.combo_mode.setCurrentIndex(2)
        pump(90)
        assert window.client.mode_target == 2
        w2s, scale, _bounds = window.map_view._transform()
        gx, gy = w2s(*DEFAULT_GOAL)
        QTest.mouseClick(window.map_view, Qt.LeftButton, Qt.NoModifier, QPoint(int(round(gx)), int(round(gy))))
        pump(120)
        nav = window.client.navigation
        assert nav is not None and nav.goal is not None
        assert abs(nav.goal[0] - DEFAULT_GOAL[0]) <= 0.35 and abs(nav.goal[1] - DEFAULT_GOAL[1]) <= 0.35
        assert "导航目标" in window.statusBar().currentMessage()
        assert abs(nav.goal[0] - DEFAULT_GOAL[0]) < .04 and abs(nav.goal[1] - DEFAULT_GOAL[1]) < .04

        def live_ready():
            QApplication.processEvents()
            tel = window.client.last_telemetry
            if tel is None or window.client.nav_command is None:
                return False
            items = alarm_texts(window)
            return (
                tel.mode == int(proto.Mode.AUTO)
                and len(nav.path) >= 2
                and window.client.nav_command.safe
                and abs(window.client.nav_command.linear_mps) > 0.1
                and len(window.client.records) >= 10
                and any(("MQ-2" in s and "警告" in s) for s in items)
            )

        deadline = time.monotonic() + 6.5
        ready = False
        while time.monotonic() < deadline:
            if live_ready():
                ready = True
                break
            QTest.qWait(70)
        assert ready, (
            f"dashboard did not reach live state: status={window.client.status}, "
            f"nav={nav.status}, gas={window.client.last_telemetry.gas_ppm if window.client.last_telemetry else None}, "
            f"alarms={alarm_texts(window)}"
        )
        tel = window.client.last_telemetry
        assert 300.0 <= tel.gas_ppm < 600.0 and tel.fault_flags == 0
        assert window.client.nav_command is not None
        assert trajectory_is_safe(default_demo_map(), window.client.nav_command.trajectory, nav.config.robot_radius_m)
        assert window.client.pose[0] > x_after_manual + 0.15
        assert window.tiles["gas"].property("alert") == "warning"
        assert "°" in window.tiles["pitch"].value_label.text()
        assert window.tiles["rpm"].value_label.text().endswith("rpm")
        assert window.tiles["susp"].value_label.text().endswith("mm")
        assert any("MQ-2" in s for s in alarm_texts(window))
        assert any("已使能" in window.lbl_robot_state.text() or "AUTO" in window.lbl_robot_state.text() for _ in [0])

        # ---- history chart metric switch through real combo ------------
        window.combo_history.setCurrentIndex(1)
        pump(220)
        assert window.history_plot.metric == "temperature"
        assert len(window.history_plot.records) >= 5
        window.combo_history.setCurrentIndex(0)
        pump(220)
        assert window.history_plot.metric == "gas"

        # ---- export CSV / HTML through real buttons --------------------
        export_dir = tmp_path / "exports"
        export_dir.mkdir()

        class DummyFileDialog:
            target = ""

            @staticmethod
            def getSaveFileName(*args, **kwargs):
                return (DummyFileDialog.target, "文件 (*)")

        monkeypatch.setattr(gui_module, "QFileDialog", DummyFileDialog)
        csv_target = export_dir / "gui_history.csv"
        DummyFileDialog.target = str(csv_target)
        window.btn_export_csv.click()
        pump(120)
        assert csv_target.exists()
        with csv_target.open("r", encoding="utf-8-sig", newline="") as fh:
            csv_rows = list(__import__("csv").DictReader(fh))
        assert list(csv_rows[0].keys()) == CSV_COLUMNS
        assert len(csv_rows) >= 8
        assert "已导出 CSV" in window.statusBar().currentMessage()
        assert window.last_export_path == str(csv_target)

        html_target = export_dir / "gui_report.html"
        DummyFileDialog.target = str(html_target)
        window.btn_export_html.click()
        pump(120)
        assert html_target.exists()
        html_text = html_target.read_text(encoding="utf-8")
        assert "PIG-BEAR 巡检报告" in html_text and "<svg" in html_text and "MQ-2" in html_text
        assert str(server.port) in html_text
        assert "已导出 HTML 巡检报告" in window.statusBar().currentMessage()
        assert window.last_export_path == str(html_target)

        # ---- real screenshot of the live window (QWidget.grab) ---------
        pump(180)
        QApplication.processEvents()
        screenshot = tmp_path / "host_dashboard.png"
        pixmap = window.grab()
        assert not pixmap.isNull()
        assert pixmap.width() == window.width() >= 1400
        assert pixmap.height() >= 850
        assert pixmap.save(str(screenshot), "PNG") is True
        assert screenshot.exists() and screenshot.stat().st_size > 50000
        image = QImage(str(screenshot))
        assert not image.isNull() and image.width() == pixmap.width() and image.height() == pixmap.height()
        sampled_colors = {
            image.pixel(x, y)
            for x in range(8, image.width(), 47)
            for y in range(8, image.height(), 41)
        }
        assert len(sampled_colors) > 60, "screenshot looks blank/uniform"
        # The map widget itself is also a real rendered widget.
        map_image = window.map_view.grab().toImage()
        assert map_image.width() == window.map_view.width() and map_image.height() == window.map_view.height()
        assert len({map_image.pixel(x, y) for x in range(3, map_image.width(), 17) for y in range(3, map_image.height(), 13)}) > 10

        # ---- emergency stop button via real click ----------------------
        window.btn_estop.click()
        assert wait_gui(
            lambda: window.client.last_telemetry.mode == int(proto.Mode.ESTOP)
            and window.client.last_telemetry.wheel_rpm == [0, 0, 0, 0],
            2.0,
        )
        assert window.client.estop_latched is True
        assert wait_gui(lambda: "ESTOP" in window.lbl_robot_state.text() and window.btn_arm.property("active") == "false", 1.5)
        assert "急停" in window.statusBar().currentMessage()

        # ---- clear estop button; robot returns to IDLE & disarmed ------
        window.btn_clear_estop.click()
        assert wait_gui(
            lambda: window.client.last_telemetry.mode == int(proto.Mode.IDLE) and window.client.estop_latched is False,
            2.5,
        )
        pump(180)
        assert window.client.is_robot_armed is False
        assert "解除急停" in window.statusBar().currentMessage()

        # ---- disconnect button: UI clearly marks disconnected & safe ---
        window.btn_disconnect.click()
        pump(260)
        assert window.client.connected is False
        assert window.conn_pill.property("state") == "disconnected" and "未连接" in window.conn_pill.text()
        assert window.client.arm_requested is False
        assert window.btn_disconnect.isEnabled() is False
        assert "断开" in window.statusBar().currentMessage()
        assert wait_gui(lambda: server.robot.mode == int(proto.Mode.IDLE) and abs(server.robot.speed_mps) == 0.0, 1.0)
        assert wait_gui(lambda: any("连接已断开" in s for s in alarm_texts(window)), 1.5)
        # All controls remain usable after disconnect; export buttons still work.
        assert window.btn_connect_tcp.isEnabled() and window.btn_export_csv.isEnabled()
    finally:
        window.close()
        pump(60)
        server.stop()


def test_local_simulation_session(qapp, tmp_path):
    window = MainWindow()
    window.show()
    try:
        window.btn_simulate.click()
        assert wait_gui(lambda: window.client.telemetry is not None)
        sim = window._simulator
        assert sim.is_running and sim.host == "127.0.0.1"
        assert not window.btn_connect_serial.isEnabled() and not window.btn_simulate.isEnabled()
        window.btn_disconnect.click()
        assert not sim.is_running and window._simulator is None
        assert window.tiles["temp"].value_label.text() == "—"
        report = window.client.export_html_report(tmp_path / "session.html")
        assert "本机仿真" in report.read_text(encoding="utf8")
        window.btn_simulate.click()
        assert wait_gui(lambda: window.client.telemetry is not None)
        sim = window._simulator
    finally:
        window.close()
    assert not sim.is_running
