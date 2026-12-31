from __future__ import annotations

import math

import numpy as np
import pytest

from docking import (
    CameraIntrinsics,
    DockingEKF,
    FusionConfig,
    UwbObservation,
    VisionObservation,
    project_tag_corners,
    replay_trajectory,
    solve_tag_pose,
)
from docking.replay import ranges_from_position

QUIET_CFG = FusionConfig(init_vel_std_mps=0.2, process_accel_std_mps2=0.3)


def _init_ekf(x: float = 0.01, y: float = 0.0) -> DockingEKF:
    ekf = DockingEKF(config=QUIET_CFG)
    ekf.update_vision(0.0, x, y)
    ekf.update_uwb(0.0, ranges_from_position((x, y)))
    return ekf


def test_out_of_order_observations_are_rejected_without_mutation():
    ekf = DockingEKF(config=QUIET_CFG)
    ekf.update_vision(1.0, 0.01, 0.0)
    ekf.update_uwb(1.0, ranges_from_position((0.01, 0.0)))
    x0, p0, t0 = ekf.x.copy(), ekf.P.copy(), ekf.time_s
    inliers0 = ekf.last_uwb_inliers

    rep_v = ekf.update_vision(0.9, 0.5, 0.5)
    assert rep_v.accepted == 0 and rep_v.rejected == 1
    rep_u = ekf.update_uwb(0.95, ranges_from_position((0.5, 0.5)))
    assert rep_u.accepted == 0 and rep_u.rejected == 4
    assert ekf.time_s == t0
    assert np.allclose(ekf.x, x0) and np.allclose(ekf.P, p0)
    assert ekf.last_uwb_inliers == inliers0

    ekf.predict(t0 - 5e-10)
    assert ekf.time_s == t0
    assert ekf.update_vision(1.05, 0.01, 0.0).accepted == 1


@pytest.mark.parametrize("bad_t", [float("nan"), float("inf"), "bad", None])
def test_nonfinite_or_malformed_timestamps_are_rejected(bad_t):
    ekf = DockingEKF(config=QUIET_CFG)
    assert ekf.update_vision(bad_t, 0.0, 0.0).rejected == 1
    assert ekf.update_uwb(bad_t, ranges_from_position((0.0, 0.0))).rejected == 4
    assert not ekf.initialized and ekf.time_s is None
    assert ekf.vision_rejected == 1 and ekf.uwb_rejected == 4


@pytest.mark.parametrize(
    "xy",
    [(None, 0.0), ("bad", 0.0), (float("nan"), 0.0), (float("inf"), 0.0)],
)
def test_malformed_vision_payload_is_rejected_without_state_change(xy):
    ekf = _init_ekf()
    x0, p0, t0 = ekf.x.copy(), ekf.P.copy(), ekf.time_s
    rep = ekf.update_vision(0.05, *xy)
    assert rep.accepted == 0 and rep.rejected == 1
    assert ekf.time_s == t0
    assert np.allclose(ekf.x, x0) and np.allclose(ekf.P, p0)
    assert ekf.consecutive_vision_rejects == 1


@pytest.mark.parametrize(
    "bad_ranges",
    [
        None,
        [1.0, 2.0],
        "bad",
        {"A0": "bad", "A1": float("nan"), "A2": float("inf"), "A3": -1.0},
        {"A0": 10**400},
    ],
)
def test_malformed_uwb_payload_is_rejected_without_state_change(bad_ranges):
    ekf = _init_ekf()
    x0, p0, t0 = ekf.x.copy(), ekf.P.copy(), ekf.time_s
    rep = ekf.update_uwb(0.05, bad_ranges)
    assert rep.accepted == 0 and rep.rejected >= 1
    assert ekf.time_s == t0
    assert np.allclose(ekf.x, x0) and np.allclose(ekf.P, p0)
    assert np.all(np.isfinite(ekf.x)) and np.all(np.isfinite(ekf.P))


@pytest.mark.parametrize("bad_std", [0.0, -1.0, float("nan"), float("inf"), "bad"])
def test_invalid_std_still_raises_without_side_effects(bad_std):
    ekf = _init_ekf()
    x0, t0 = ekf.x.copy(), ekf.time_s
    with pytest.raises(ValueError):
        ekf.update_vision(0.05, 0.01, 0.0, bad_std)
    with pytest.raises(ValueError):
        ekf.update_uwb(0.05, ranges_from_position((0.01, 0.0)), bad_std)
    assert ekf.time_s == t0 and np.allclose(ekf.x, x0)


def test_overflowing_std_variance_and_extreme_ranges_do_not_corrupt_state():
    ekf = _init_ekf()
    x0 = ekf.x.copy()
    rep_v = ekf.update_vision(0.05, 0.01, 0.0, 1e200)
    assert rep_v.accepted == 0 and rep_v.rejected == 1
    huge = {a: 1e200 for a in ("A0", "A1", "A2", "A3")}
    rep_u = ekf.update_uwb(0.05, huge)
    assert rep_u.accepted == 0 and rep_u.rejected == 4
    assert np.allclose(ekf.x, x0)
    assert np.all(np.isfinite(ekf.x)) and np.all(np.isfinite(ekf.P))

    fresh = DockingEKF()
    rep = fresh.update_uwb(0.0, {"A0": 1e200, "A1": 1e200, "A2": 1e200})
    assert not fresh.initialized and rep.accepted == 0 and rep.rejected == 3


def test_mixed_invalid_uwb_ranges_initialize_from_three_good_anchors():
    ekf = DockingEKF()
    ranges = ranges_from_position((0.2, 0.1))
    ranges["A1"] = float("nan")
    rep = ekf.update_uwb(0.0, ranges)
    assert rep.initialized and rep.accepted == 3 and rep.rejected == 1
    assert np.allclose(ekf.position(), (0.2, 0.1), atol=1e-6)
    assert ekf.uwb_rejected == 1


def test_nan_state_degrades_safety_and_nonfinite_safety_time_raises():
    ekf = _init_ekf()
    ekf.P[0, 0] = float("nan")
    status = ekf.safety(0.0)
    assert status.action == "HOLD" and not status.can_descend
    assert "invalid_state" in status.reasons
    for bad_t in (float("nan"), float("inf"), -1.0):
        with pytest.raises(ValueError):
            ekf.safety(bad_t)
    with pytest.raises(ValueError):
        DockingEKF().predict(float("nan"))


def test_vision_geometry_rejects_bad_inputs_and_distorted_quads():
    cam = CameraIntrinsics()
    good = project_tag_corners((0.1, -0.05), 1.5, cam)
    assert solve_tag_pose(good, cam) is not None
    noisy = good + np.array([[0.3, -0.2], [-0.2, 0.1], [0.1, 0.3], [-0.3, -0.1]])
    assert solve_tag_pose(noisy, cam) is not None

    assert solve_tag_pose(None, cam) is None
    assert solve_tag_pose([[0, 0], [1, 0], [1, 1]], cam) is None
    assert solve_tag_pose([[0, 0], [0, 0], [0, 0], [0, 0]], cam) is None
    assert solve_tag_pose([[0, 0], [10, 0], [20, 0], [30, 0]], cam) is None
    assert solve_tag_pose([[0, 0], [100, 0], [0, 20], [100, 20]], cam) is None
    assert solve_tag_pose(good, CameraIntrinsics(fx=float("nan"))) is None
    assert solve_tag_pose(good, cam, tag_size_m=float("nan")) is None

    for kwargs in (
        {"height_m": float("nan")},
        {"height_m": 0.0},
        {"tag_size_m": float("inf")},
        {"camera": CameraIntrinsics(fy=0.0)},
    ):
        args = {"relative_xy": (0.0, 0.0), "height_m": 1.5}
        args.update(kwargs)
        with pytest.raises(ValueError):
            project_tag_corners(**args)


def test_replay_handles_unsorted_duplicate_and_invalid_time_observations():
    truth_t = np.array([0.0, 0.1, 0.2])
    truth_xy = np.full((3, 2), (0.01, 0.0))
    ranges = ranges_from_position((0.01, 0.0))
    vision = [
        VisionObservation(0.2, 0.01, 0.0, 0.03),
        VisionObservation(0.0, float("nan"), 0.0, 0.03),
        VisionObservation(float("nan"), 0.01, 0.0, 0.03),
        VisionObservation(0.0, 0.01, 0.0, 0.03),
    ]
    uwb = [
        UwbObservation(0.2, ranges),
        UwbObservation(0.1, ranges),
        UwbObservation(0.0, ranges),
    ]
    result = replay_trajectory(
        truth_t, truth_xy, vision, uwb, config=QUIET_CFG
    )
    stats = result.stats
    assert stats["samples"] == 3
    assert stats["vision_accepted"] == 2
    assert stats["vision_rejected"] == 2
    assert stats["uwb_rejected"] == 0
    assert all(math.isfinite(r["error_2d_m"]) for r in result.records)

    with pytest.raises(ValueError):
        replay_trajectory([0.0, 0.1], [[0.0, 0.0]], [], [])
    with pytest.raises(ValueError):
        replay_trajectory([0.0], [[0.0, float("nan")]], [], [])
    empty = replay_trajectory([], [], [], [])
    assert empty.stats["samples"] == 0
