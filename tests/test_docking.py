from __future__ import annotations

import csv
import math
from pathlib import Path

import numpy as np
import pytest

from docking import (
    DEFAULT_ANCHORS,
    TAG_SIZE_M,
    CameraIntrinsics,
    DockingEKF,
    FusionConfig,
    ScenarioConfig,
    generate_scenario,
    project_tag_corners,
    replay_scenario,
    solve_tag_pose,
    write_results,
)
from docking.replay import RECORD_COLUMNS, STATS_COLUMNS, main as replay_main
from docking.replay import ranges_from_position

QUIET_CFG = FusionConfig(init_vel_std_mps=0.2, process_accel_std_mps2=0.3)
VISION_TIMEOUT_S = FusionConfig().vision_timeout_s

@pytest.fixture
def work_dir(tmp_path):
    return tmp_path

def _init_at(ekf: DockingEKF, time_s: float, x: float, y: float) -> None:
    ekf.update_vision(time_s, x, y)
    ekf.update_uwb(time_s, ranges_from_position((x, y)))

def test_apriltag_120mm_geometry_and_forward_left_axes():
    assert TAG_SIZE_M == pytest.approx(0.12)
    cam = CameraIntrinsics()
    truth = (0.42, -0.18)
    pixels = project_tag_corners(truth, 1.5, cam)
    pose = solve_tag_pose(pixels, cam)
    assert pose is not None
    assert pose.x_m == pytest.approx(truth[0], abs=1e-9)
    assert pose.y_m == pytest.approx(truth[1], abs=1e-9)
    assert pose.height_m == pytest.approx(1.5, abs=1e-9)
    assert pose.reprojection_rms_px < 1e-9

    far_pose = solve_tag_pose(project_tag_corners((0.0, 0.0), 2.0, cam), cam)
    assert far_pose is not None
    assert far_pose.height_m == pytest.approx(2.0, abs=1e-9)

    c0 = project_tag_corners((0.0, 0.2), 1.5, cam).mean(axis=0)
    c_forward = project_tag_corners((0.2, 0.2), 1.5, cam).mean(axis=0)
    c_left = project_tag_corners((0.0, 0.4), 1.5, cam).mean(axis=0)
    assert c_forward[1] > c0[1] + 20.0
    assert c_left[0] > c0[0] + 20.0
    assert solve_tag_pose(np.full((4, 2), np.nan), cam) is None

def test_vision_outlier_is_gated_and_recovery_resets_streak():
    ekf = DockingEKF(config=FusionConfig())
    rep = ekf.update_vision(0.0, 0.0, 0.0)
    assert rep.initialized and rep.accepted == 1
    rep_u = ekf.update_uwb(0.0, ranges_from_position((0.0, 0.0)))
    assert rep_u.accepted == 4 and rep_u.rejected == 0

    bad = ekf.update_vision(0.05, 3.0, -2.0)
    assert bad.accepted == 0 and bad.rejected == 1
    assert bad.nis and bad.nis[0] > ekf.config.vision_gate_chi2
    assert np.linalg.norm(ekf.position()) < 0.05
    assert ekf.consecutive_vision_rejects == 1
    assert ekf.vision_rejected == 1

    good = ekf.update_vision(0.10, 0.005, -0.005)
    assert good.accepted == 1
    assert ekf.consecutive_vision_rejects == 0

def test_uwb_outlier_gating_and_multilateration_initialization():
    ekf_only_uwb = DockingEKF()
    truth = (0.65, -0.35)
    rep = ekf_only_uwb.update_uwb(0.0, ranges_from_position(truth))
    assert rep.initialized and rep.accepted == 4 and rep.rejected == 0
    assert np.allclose(ekf_only_uwb.position(), truth, atol=1e-6)
    assert ekf_only_uwb.safety(0.0).can_descend is False  # no vision yet

    too_few = DockingEKF()
    rep2 = too_few.update_uwb(0.0, {"A0": 1.0, "A1": 1.0})
    assert not too_few.initialized and rep2.accepted == 0

    ekf = DockingEKF(config=QUIET_CFG)
    pos = (0.2, 0.1)
    _init_at(ekf, 0.0, *pos)
    bad_ranges = ranges_from_position(pos)
    bad_ranges["A1"] += 3.5
    rep_bad = ekf.update_uwb(0.05, bad_ranges)
    assert rep_bad.accepted == 3 and rep_bad.rejected == 1
    assert ekf.last_uwb_inliers == 3
    assert np.linalg.norm(ekf.position() - np.array(pos)) < 0.05
    status = ekf.safety(0.05)
    assert not status.can_descend and "off_center" in status.reasons

    rep_good = ekf.update_uwb(0.10, ranges_from_position(pos))
    assert rep_good.accepted == 4 and rep_good.rejected == 0
    assert ekf.uwb_rejected == 1

def test_sensor_timeouts_hold_then_go_around():
    ekf = DockingEKF(config=QUIET_CFG)
    _init_at(ekf, 0.0, 0.01, 0.005)
    st0 = ekf.safety(0.0)
    assert st0.action == "DESCEND" and st0.can_descend and not st0.go_around

    st_hold = ekf.safety(0.6)  # both sensors older than 0.5 s, below 1.2 s
    assert st_hold.action == "HOLD"
    assert not st_hold.can_descend and not st_hold.go_around
    assert "vision_timeout" in st_hold.reasons
    assert "uwb_timeout" in st_hold.reasons

    st_go = ekf.safety(1.3)  # both lost beyond 1.2 s
    assert st_go.action == "GO_AROUND" and st_go.go_around
    assert not st_go.can_descend
    assert "vision_lost_go_around" in st_go.reasons
    assert "uwb_lost_go_around" in st_go.reasons

    ekf2 = DockingEKF(config=QUIET_CFG)
    _init_at(ekf2, 0.0, 0.0, 0.0)
    for k in range(1, 7):
        ekf2.update_vision(0.1 * k, 0.0, 0.0)
    st_uwb_lost = ekf2.safety(0.6)
    assert st_uwb_lost.action == "HOLD" and not st_uwb_lost.can_descend
    assert not st_uwb_lost.go_around and "uwb_timeout" in st_uwb_lost.reasons
    for k in range(7, 14):
        ekf2.update_vision(0.1 * k, 0.0, 0.0)
    st_uwb_go = ekf2.safety(1.3)
    assert st_uwb_go.action == "GO_AROUND" and st_uwb_go.go_around
    assert "uwb_lost_go_around" in st_uwb_go.reasons

def test_vision_reject_streak_blocks_descent_and_triggers_go_around():
    ekf = DockingEKF(config=QUIET_CFG)
    _init_at(ekf, 0.0, 0.01, 0.005)
    for i in range(1, 4):
        t = 0.02 * i
        rep = ekf.update_vision(t, 3.0, -2.0)
        assert rep.accepted == 0
    st3 = ekf.safety(0.06)
    assert ekf.consecutive_vision_rejects == 3
    assert st3.action == "HOLD" and not st3.can_descend
    assert "vision_outliers" in st3.reasons

    for i in range(4, 6):
        ekf.update_vision(0.02 * i, 3.0, -2.0)
    st5 = ekf.safety(0.10)
    assert ekf.consecutive_vision_rejects == 5
    assert st5.action == "GO_AROUND" and st5.go_around and not st5.can_descend
    assert "vision_outliers_go_around" in st5.reasons

    ekf.update_vision(0.12, 0.01, 0.005)
    ekf.update_uwb(0.12, ranges_from_position((0.01, 0.005)))
    st_ok = ekf.safety(0.12)
    assert ekf.consecutive_vision_rejects == 0
    assert st_ok.action == "DESCEND" and st_ok.can_descend and not st_ok.go_around

def test_synthetic_clean_replay_and_csv(work_dir):
    cfg = ScenarioConfig(
        seed=11,
        duration_s=6.0,
        vision_dropout_s=None,
        vision_outlier_times_s=(),
        uwb_outlier_window_s=None,
    )
    scenario = generate_scenario(cfg)
    assert len(scenario.vision) > 100 and len(scenario.uwb) > 50
    result = replay_scenario(cfg, scenario_name="synthetic_clean_test")
    stats = result.stats
    assert stats["samples"] == len(result.records) == len(scenario.truth_times_s)
    assert stats["rmse_2d_m"] < 0.05
    assert stats["max_error_m"] < 0.15
    assert stats["vision_accepted"] == len(scenario.vision)
    assert stats["vision_rejected"] == 0
    assert stats["uwb_accepted"] == 4 * len(scenario.uwb)
    assert stats["uwb_rejected"] == 0
    assert result.records[0]["action"] == "HOLD"
    assert stats["descend_fraction"] < 1.0
    assert stats["go_around_events"] == 0
    assert all(math.isfinite(r["error_2d_m"]) for r in result.records)

    stats_path, traj_path = write_results(result, work_dir / "out")
    with stats_path.open(newline="", encoding="utf-8") as fh:
        stats_rows = list(csv.DictReader(fh))
    with traj_path.open(newline="", encoding="utf-8") as fh:
        traj_reader = csv.DictReader(fh)
        traj_columns = traj_reader.fieldnames
        traj_rows = list(traj_reader)
    assert list(stats_rows[0].keys()) == STATS_COLUMNS
    assert traj_columns == RECORD_COLUMNS
    assert len(traj_rows) == len(result.records)
    assert stats_rows[0]["scenario"] == "synthetic_clean_test"
    assert float(stats_rows[0]["rmse_2d_m"]) == pytest.approx(
        stats["rmse_2d_m"], rel=1e-5, abs=1e-6
    )
    assert float(stats_rows[0]["max_error_m"]) == pytest.approx(
        stats["max_error_m"], rel=1e-5, abs=1e-6
    )

def test_synthetic_fault_scenario_gating_and_safety(work_dir):
    cfg = ScenarioConfig(seed=7, duration_s=13.0)
    result = replay_scenario(cfg, scenario_name="synthetic_faults_test")
    stats = result.stats
    records = result.records
    assert stats["vision_rejected"] >= 1
    assert stats["uwb_rejected"] >= 1
    assert stats["go_around_events"] >= 1
    assert stats["rmse_2d_m"] < 0.08
    assert stats["max_error_m"] < 0.25
    assert all(not (r["go_around"] and r["can_descend"]) for r in records)

    by_time = {round(r["time_s"], 2): r for r in records}

    assert by_time[6.2]["uwb_inliers"] == 3
    assert by_time[6.2]["action"] == "HOLD"

    outlier_window = [r for r in records if 7.20 <= r["time_s"] <= 7.36]
    assert any(r["vision_rejects"] >= 1 for r in outlier_window)
    assert all(not r["go_around"] for r in outlier_window)

    hold = by_time[11.8]
    assert hold["action"] == "HOLD" and not hold["can_descend"]
    assert not hold["go_around"] and hold["vision_age_s"] > VISION_TIMEOUT_S
    go = by_time[12.3]
    assert go["action"] == "GO_AROUND" and go["go_around"] and not go["can_descend"]
    recovered = by_time[12.8]
    assert not recovered["go_around"] and recovered["vision_age_s"] < 0.05
    for r in records:
        if r["can_descend"]:
            assert math.hypot(r["est_x_m"], r["est_y_m"]) <= 0.03

    stats_path, traj_path = write_results(result, work_dir)
    assert stats_path.is_file() and traj_path.is_file()

def test_cli_writes_csv_outputs(work_dir):
    out_dir = work_dir / "cli"
    rc = replay_main(
        ["--out-dir", str(out_dir), "--duration", "3.0", "--seed", "3", "--clean"]
    )
    assert rc == 0
    stats_path = out_dir / "error_stats.csv"
    traj_path = out_dir / "trajectory.csv"
    assert stats_path.is_file() and traj_path.is_file()
    with stats_path.open(newline="", encoding="utf-8") as fh:
        row = next(csv.DictReader(fh))
    assert row["scenario"] == "synthetic_clean"
    assert math.isfinite(float(row["rmse_2d_m"]))
    assert float(row["go_around_events"]) == 0.0

def test_corrupt_initial_ranges_and_counter():
    e = DockingEKF()
    r = ranges_from_position((0.0, 0.0))
    r["A0"] += 2.0
    assert not e.update_uwb(0, r).initialized
    _init_at(e, .1, 0, 0)
    before = e.uwb_rejected
    r = ranges_from_position((0.0, 0.0))
    r["bad"] = -1
    assert e.update_uwb(.2, r).rejected == 1
    assert e.uwb_rejected == before + 1
    e.x[2] = .5
    assert "lateral_speed" in e.safety(.2).reasons
