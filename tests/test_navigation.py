"""Navigation tests: grid A* (no corner cutting, clearance) and DWA safety."""

from __future__ import annotations

import math
import random

import pytest

from pigbear_host.navigation import (
    DEFAULT_GOAL,
    DWAConfig,
    DWAPlanner,
    GridMap,
    NavigationController,
    astar,
    astar_cells,
    clearance_cells_for,
    clearance_to_obstacles,
    default_demo_map,
    nearest_free_cell,
    pose_is_free,
    simplify_path,
    trajectory_is_safe,
    wrap_angle,
)


# --------------------------------------------------------------------------- #
# A* global planner
# --------------------------------------------------------------------------- #

def test_astar_open_grid_uses_diagonals_and_returns_shortest_hop_count():
    gm = GridMap(width=6, height=5, resolution=1.0)
    cells = astar_cells(gm, (0, 0), (5, 4))
    assert cells is not None
    assert cells[0] == (0, 0) and cells[-1] == (5, 4)
    assert len(cells) == 6  # 4 diagonal steps + 1 orthogonal step
    for (ax, ay), (bx, by) in zip(cells, cells[1:]):
        assert max(abs(ax - bx), abs(ay - by)) == 1
    world_path = astar(gm, (0.5, 0.5), (5.5, 4.5))
    assert world_path is not None
    assert world_path[0] == pytest.approx((0.5, 0.5))
    assert world_path[-1] == pytest.approx((5.5, 4.5))


def test_astar_start_equals_goal_and_blocked_endpoints():
    gm = GridMap.from_ascii(
        [
            "#######",
            "#.....#",
            "#..#..#",
            "#.....#",
            "#######",
        ],
        resolution=1.0,
    )
    # world (1.5, 3.5) -> cell (1, 3); free
    assert astar_cells(gm, (1, 3), (1, 3)) == [(1, 3)]
    assert astar(gm, (1.5, 3.5), (1.5, 3.5), simplify=True) == [(1.5, 3.5)]
    # obstacle cells / out of bounds
    assert astar_cells(gm, (1, 3), (3, 2)) is None
    assert astar_cells(gm, (3, 2), (1, 3)) is None
    assert astar_cells(gm, (0, 0), (1, 3)) is None
    assert astar_cells(gm, (-1, 3), (1, 3)) is None
    assert astar(gm, (1.5, 3.5), (9.0, 9.0)) is None


def test_astar_goes_around_obstacles_without_crossing_them():
    gm = GridMap.from_ascii(
        [
            "#########",
            "#.......#",
            "#..###..#",
            "#..#.#..#",
            "#.......#",
            "#########",
        ],
        resolution=1.0,
    )
    cells = astar_cells(gm, (1, 1), (7, 4))
    assert cells is not None and cells[0] == (1, 1) and cells[-1] == (7, 4)
    for gx, gy in cells:
        assert not gm.is_occupied(gx, gy)
    for (ax, ay), (bx, by) in zip(cells, cells[1:]):
        assert max(abs(ax - bx), abs(ay - by)) == 1
        if ax != bx and ay != by:
            assert not gm.is_occupied(bx, ay) and not gm.is_occupied(ax, by), "diagonal corner cutting"
    # A wall directly between start and goal blocks the path completely.
    wall = GridMap(width=9, height=5, resolution=1.0)
    for gy in range(wall.height):
        wall.set_occupied(4, gy, True)
    assert astar_cells(wall, (0, 2), (8, 2)) is None
    assert astar(wall, (0.5, 2.5), (8.5, 2.5)) is None


def test_astar_forbids_corner_cutting_between_two_obstacles():
    # Obstacles at (1,0) and (0,1); start (0,0), goal (1,1).  The only direct
    # route would be a diagonal squeeze between two blocked orthogonal cells.
    gm = GridMap(
        width=3,
        height=3,
        resolution=1.0,
        grid=[
            [False, True, False],   # y=0: obstacle at (1,0)
            [True, False, False],   # y=1: obstacle at (0,1)
            [False, False, False],  # y=2
        ],
    )
    assert astar_cells(gm, (0, 0), (1, 1)) is None


def test_astar_clearance_inflation_keeps_waypoints_clear_of_obstacles():
    gm = default_demo_map()
    assert clearance_cells_for(0.2, gm.resolution) == 2
    assert clearance_cells_for(0.0, gm.resolution) == 0
    path = astar(gm, (0.0, 0.0), DEFAULT_GOAL, clearance_m=0.2)
    assert path is not None and len(path) >= 2
    for x, y in path:
        assert pose_is_free(gm, x, y, 0.2), f"waypoint {(x, y)} too close to an obstacle"
    # Sample along every simplified segment as well.
    for (ax, ay), (bx, by) in zip(path, path[1:]):
        for i in range(11):
            t = i / 10.0
            x, y = ax + (bx - ax) * t, ay + (by - ay) * t
            assert pose_is_free(gm, x, y, 0.2), f"segment point {(x, y)} collides"
    # Snap: a click inside an obstacle resolves to a nearby free cell.
    snapped = nearest_free_cell(gm, gm.world_to_grid(2.7, 1.8), clearance_cells=2)
    assert snapped is not None and not gm.grid[snapped[1]][snapped[0]]
    # Inflation also rejects planning *onto* a wall cell.
    assert astar(gm, (0.0, 0.0), (2.7, 1.8), clearance_m=0.2) is None


def test_simplify_path_removes_only_collinear_points():
    pts = [(0.0, 0.0), (1.0, 1.0), (2.0, 2.0), (3.0, 2.0), (4.0, 2.0), (5.0, 3.0)]
    out = simplify_path(pts)
    assert out == [(0.0, 0.0), (2.0, 2.0), (4.0, 2.0), (5.0, 3.0)]
    assert simplify_path([(0.0, 0.0)]) == [(0.0, 0.0)]
    assert simplify_path([(0.0, 0.0), (2.0, 0.0)]) == [(0.0, 0.0), (2.0, 0.0)]


# --------------------------------------------------------------------------- #
# Collision helpers
# --------------------------------------------------------------------------- #

def test_pose_is_free_and_clearance_geometry():
    gm = GridMap(width=10, height=10, resolution=0.2, origin_x=0.0, origin_y=0.0)  # 2 m x 2 m
    assert pose_is_free(gm, 1.0, 1.0, 0.2)
    assert pose_is_free(gm, 0.2, 0.2, 0.2)
    assert not pose_is_free(gm, 0.15, 1.0, 0.2)   # outside left boundary
    assert not pose_is_free(gm, 1.0, 1.9, 0.2)    # outside top boundary
    gm.set_occupied(5, 5, True)                   # cell x[1.0,1.2] y[1.0,1.2]
    assert not pose_is_free(gm, 1.1, 1.1, 0.2)
    assert not pose_is_free(gm, 0.85, 1.1, 0.2)   # touching the occupied cell
    assert pose_is_free(gm, 0.75, 1.1, 0.2)
    assert clearance_to_obstacles(gm, 0.75, 1.1, cap_m=0.8) == pytest.approx(0.25, abs=1e-9)
    assert clearance_to_obstacles(gm, 0.1, 0.1, cap_m=0.8) == pytest.approx(0.1, abs=1e-9)


def test_trajectory_is_safe_rejects_any_colliding_pose():
    gm = GridMap(width=10, height=10, resolution=0.2)
    gm.set_occupied(5, 5, True)
    good = [(0.3, 0.3, 0.0), (0.5, 0.3, 0.0)]
    bad = [(0.3, 0.3, 0.0), (1.1, 1.1, 0.0)]
    assert trajectory_is_safe(gm, good, 0.2)
    assert not trajectory_is_safe(gm, bad, 0.2)


# --------------------------------------------------------------------------- #
# DWA local planner
# --------------------------------------------------------------------------- #

def test_dwa_free_space_produces_safe_forward_command_toward_goal():
    gm = default_demo_map()
    planner = DWAPlanner(gm)
    cmd = planner.plan((0.0, 0.0, 0.0), DEFAULT_GOAL)
    assert cmd.safe is True
    assert cmd.kind == "track"
    assert cmd.linear_mps > 0.1
    assert abs(cmd.angular_rps) <= planner.config.max_angular_rps + 1e-9
    assert planner.config.goal_tolerance_m <= cmd.linear_mps <= planner.config.max_speed_mps + 1e-9
    assert len(cmd.trajectory) == int(round(planner.config.predict_time_s / planner.config.sim_dt_s)) + 1
    assert cmd.trajectory[0] == pytest.approx((0.0, 0.0, 0.0))
    assert trajectory_is_safe(gm, cmd.trajectory, planner.config.robot_radius_m)
    # It should have rotated toward the goal (+x, +y).
    assert cmd.angular_rps > 0.0


def test_dwa_rotates_in_place_when_goal_is_behind():
    gm = default_demo_map()
    planner = DWAPlanner(gm)
    cmd = planner.plan((0.0, 0.0, 0.0), (-2.0, 0.0))  # goal behind the robot
    assert cmd.safe is True
    assert trajectory_is_safe(gm, cmd.trajectory, planner.config.robot_radius_m)
    assert abs(cmd.angular_rps) > 0.2
    # The chosen rotation turns the robot toward the goal (|angle error| shrinks).
    x, y, th = cmd.trajectory[-1]
    err_after = abs(wrap_angle(math.atan2(0.0 - y, -2.0 - x) - th))
    assert err_after < math.pi


def test_dwa_returns_reached_command_at_goal():
    gm = default_demo_map()
    planner = DWAPlanner(gm)
    goal = (1.0, 1.0)
    cmd = planner.plan((1.05, 1.02, 0.3), goal)
    assert cmd.kind == "reached" and cmd.safe
    assert cmd.linear_mps == 0.0 and cmd.angular_rps == 0.0
    assert trajectory_is_safe(gm, cmd.trajectory, planner.config.robot_radius_m)


def test_dwa_wall_ahead_never_returns_colliding_trajectory():
    gm = GridMap(width=24, height=10, resolution=0.2, origin_x=0.0, origin_y=0.0)  # 4.8 m x 2.0 m
    gm.set_rect(12, 0, 13, 9, True)  # wall x in [2.4, 2.8], full height
    planner = DWAPlanner(gm)
    start = (1.90, 1.0, 0.0)
    goal = (3.6, 1.0)  # straight behind the wall
    for x in (1.0, 1.4, 1.7, 1.9):
        cmd = planner.plan((x, 1.0, 0.0), goal)
        assert cmd.safe is True, f"x={x}"
        assert cmd.trajectory, "safe command must include a rollout"
        assert trajectory_is_safe(gm, cmd.trajectory, planner.config.robot_radius_m), f"x={x}"
        # No trajectory pose may enter the wall's x-extent with footprint radius 0.2.
        assert max(px for px, _, _ in cmd.trajectory) + planner.config.robot_radius_m <= 2.4 + 1e-6


def test_dwa_boundary_is_never_crossed():
    gm = GridMap(width=10, height=10, resolution=0.2, origin_x=0.0, origin_y=0.0)  # 2 m x 2 m
    planner = DWAPlanner(gm, DWAConfig(robot_radius_m=.20))
    start = (0.21, 1.0, math.pi)  # facing the left boundary, 1 cm clearance from collision
    assert pose_is_free(gm, start[0], start[1], planner.config.robot_radius_m)
    cmd = planner.plan(start, (1.8, 1.0))
    assert cmd.safe is True
    assert cmd.trajectory and trajectory_is_safe(gm, cmd.trajectory, planner.config.robot_radius_m)
    for px, py, _ in cmd.trajectory:
        assert planner.config.robot_radius_m - 1e-9 <= px <= 2.0 - planner.config.robot_radius_m + 1e-9
        assert planner.config.robot_radius_m - 1e-9 <= py <= 2.0 - planner.config.robot_radius_m + 1e-9
    assert cmd.linear_mps < 1e-9  # cannot drive forward into the wall


def test_dwa_boxed_in_pose_only_allows_safe_zero_translation():
    gm = GridMap(width=5, height=5, resolution=0.5, origin_x=0.0, origin_y=0.0)
    for gy in range(5):
        for gx in range(5):
            if (gx, gy) != (2, 2):
                gm.set_occupied(gx, gy, True)
    planner = DWAPlanner(gm, DWAConfig(robot_radius_m=.20))
    assert not pose_is_free(gm, 0.1, 0.1, 0.2)  # obstacle cell
    start = (1.25, 1.25, 0.0)  # free cell centre; wall at 1.0 / 1.5 -> 0.25 m clearance
    assert pose_is_free(gm, start[0], start[1], planner.config.robot_radius_m)
    cmd = planner.plan(start, (4.0, 4.0))
    assert cmd.safe is True
    assert cmd.linear_mps == 0.0
    assert trajectory_is_safe(gm, cmd.trajectory, planner.config.robot_radius_m)


def test_dwa_start_in_collision_returns_empty_non_safe_trajectory():
    gm = GridMap(width=8, height=8, resolution=0.2)
    gm.set_occupied(4, 4, True)
    planner = DWAPlanner(gm)
    cmd = planner.plan((0.9, 0.9, 0.0), (1.5, 1.5))
    assert cmd.safe is False and cmd.kind == "start_in_collision"
    assert cmd.linear_mps == 0.0 and cmd.angular_rps == 0.0
    assert cmd.trajectory == []
    assert trajectory_is_safe(gm, cmd.trajectory, 0.2)  # empty trajectory has no colliding pose


def test_dwa_never_returns_colliding_trajectory_on_random_maps():
    rng = random.Random(20241228)
    cfg = DWAConfig(max_speed_mps=0.6, linear_speed_samples=5, angular_samples=9, predict_time_s=0.8, sim_dt_s=0.05)
    tested = 0
    for map_index in range(18):
        gm = GridMap(width=16, height=16, resolution=0.3, origin_x=0.0, origin_y=0.0)
        for gy in range(gm.height):
            for gx in range(gm.width):
                if rng.random() < 0.2:
                    gm.set_occupied(gx, gy, True)
        planner = DWAPlanner(gm, cfg)
        starts = []
        for _ in range(40):
            x = rng.uniform(0.1, 4.7)
            y = rng.uniform(0.1, 4.7)
            if pose_is_free(gm, x, y, 0.35):
                starts.append((x, y, rng.uniform(-math.pi, math.pi)))
            if len(starts) >= 2:
                break
        for start in starts:
            goal = (rng.uniform(0.0, 4.8), rng.uniform(0.0, 4.8))
            cmd = planner.plan(start, goal)
            tested += 1
            assert trajectory_is_safe(gm, cmd.trajectory, cfg.robot_radius_m), (map_index, start, goal, cmd)
            if cmd.trajectory:
                assert cmd.trajectory[0] == pytest.approx(start)
            assert abs(cmd.linear_mps) <= cfg.max_speed_mps + 1e-9
            assert abs(cmd.angular_rps) <= cfg.max_angular_rps + 1e-9
            assert cmd.safe is True
    assert tested >= 20


# --------------------------------------------------------------------------- #
# Closed-loop NavigationController
# --------------------------------------------------------------------------- #

def test_controller_closed_loop_reaches_goal_on_demo_map():
    gm = default_demo_map()
    controller = NavigationController(gm, replan_interval_s=0.5)
    assert controller.set_goal(DEFAULT_GOAL)
    assert controller.goal is not None
    pose = [0.0, 0.0, 0.0]
    dt = 0.1
    min_clearance = 99.0
    max_path_points = 0
    max_path_length = 0.0
    cmd = None
    for step in range(240):
        cmd = controller.update(tuple(pose), step * dt)
        max_path_points = max(max_path_points, len(controller.path))
        max_path_length = max(max_path_length, controller.path_length())
        assert cmd.safe is True
        assert trajectory_is_safe(gm, cmd.trajectory, controller.config.robot_radius_m), f"step {step}"
        v, w = cmd.linear_mps, cmd.angular_rps
        pose[0] += v * math.cos(pose[2]) * dt
        pose[1] += v * math.sin(pose[2]) * dt
        pose[2] = wrap_angle(pose[2] + w * dt)
        assert pose_is_free(gm, pose[0], pose[1], controller.config.robot_radius_m), f"robot collided at step {step}: {pose}"
        min_clearance = min(min_clearance, clearance_to_obstacles(gm, pose[0], pose[1], 0.6))
        if controller.status == "reached":
            break
    assert controller.status == "reached", f"did not reach goal; pose={pose}, status={controller.status}"
    assert step <= 160
    dist = math.hypot(pose[0] - controller.goal[0], pose[1] - controller.goal[1])
    assert dist <= controller.config.goal_tolerance_m + 0.05
    assert min_clearance > controller.config.robot_radius_m
    assert controller.replan_count >= 2
    assert len(controller.path) >= 2
    # The full route planned earlier was long (the final replan only covers the last cells).
    assert max_path_points >= 4 and max_path_length > 3.0
    for gx, gy in controller.path:
        assert pose_is_free(gm, gx, gy, controller.config.robot_radius_m)


def test_controller_replan_interval_and_no_path():
    gm = GridMap(width=9, height=5, resolution=1.0)
    for gy in range(gm.height):
        gm.set_occupied(4, gy, True)  # full-height wall
    controller = NavigationController(gm, replan_interval_s=0.8)
    assert controller.set_goal((7.5, 2.5))
    assert controller.goal is not None
    cmd = controller.update((1.5, 2.5, 0.0), 0.0)
    assert cmd.kind == "no_path" and cmd.safe is True
    assert cmd.linear_mps == 0.0 and cmd.angular_rps == 0.0
    assert controller.path == [] and controller.status == "no_path"
    # A reachable goal on an open grid replans only when the interval has elapsed.
    open_map = GridMap(width=10, height=8, resolution=1.0)
    c2 = NavigationController(open_map, replan_interval_s=0.8)
    assert c2.set_goal((8.5, 6.5))
    first = c2.update((1.5, 1.5, 0.0), 0.0)
    assert first.safe and c2.replan_count == 1 and c2.path
    c2.update((1.5, 1.5, 0.0), 0.3)
    assert c2.replan_count == 1
    c2.update((1.5, 1.5, 0.0), 0.9)
    assert c2.replan_count == 2
    c2.clear_goal()
    idle = c2.update((1.5, 1.5, 0.0), 1.0)
    assert idle.kind == "idle" and idle.linear_mps == 0.0 and idle.angular_rps == 0.0


def test_controller_invalid_goal_and_goal_snapping():
    gm = GridMap(width=30, height=30, resolution=0.2)
    for gy in range(30):
        for gx in range(30):
            gm.set_occupied(gx, gy, True)
    gm.set_occupied(1, 1, False)
    controller = NavigationController(gm)
    assert controller.set_goal((5.9, 5.9)) is False
    assert controller.goal is None and controller.status == "invalid_goal"
    assert controller.update((0.3, 0.3, 0.0), 0.0).kind == "idle"

    demo = default_demo_map()
    c2 = NavigationController(demo)
    # Click inside obstacle D; controller snaps to a nearby free cell.
    assert c2.set_goal((2.7, 1.8)) is True
    assert c2.goal is not None
    assert pose_is_free(demo, c2.goal[0], c2.goal[1], c2.config.robot_radius_m)


def test_controller_replans_when_pose_cell_is_inside_inflated_obstacle_band():
    # Robot drove in MANUAL close to obstacle C (cell centre clearance band) but
    # its continuous pose still clears the footprint.  A* from the raw
    # pose cell used to fail because all inflated neighbours were blocked.
    gm = default_demo_map()
    controller = NavigationController(gm, replan_interval_s=0.5)
    assert controller.set_goal(DEFAULT_GOAL)
    for pose in [(0.70, 0.06, 0.20), (0.74, 0.07, 0.10), (0.78, 0.10, 0.0)]:
        assert pose_is_free(gm, pose[0], pose[1], controller.config.robot_radius_m)
        controller.path = []
        controller.last_replan_time = -math.inf
        cmd = controller.update(pose, 0.0)
        assert cmd.kind == "track" and cmd.safe, (pose, cmd.kind)
        assert len(controller.path) >= 2
        assert math.hypot(controller.path[0][0] - pose[0], controller.path[0][1] - pose[1]) < 0.4
        assert trajectory_is_safe(gm, cmd.trajectory, controller.config.robot_radius_m)


def test_chassis_radius_and_unsnapped_target():
    nav = NavigationController(default_demo_map())
    assert nav.config.robot_radius_m >= math.hypot(.24, .18)
    assert nav.config.goal_tolerance_m <= .1
    assert nav.set_goal(DEFAULT_GOAL)
    assert nav.goal == DEFAULT_GOAL
    assert nav.update((0., 0., 0.), 0.).safe
    assert nav.path[-1] == DEFAULT_GOAL
