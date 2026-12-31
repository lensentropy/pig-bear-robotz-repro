"""Grid A* global planning and Dynamic Window Approach (DWA) local avoidance.

Pure Python (no Qt, no numpy) so the same module is usable from the PyQt5
dashboard, headless tests and (as a source snapshot) the ROS 2 node.

Coordinate convention
---------------------
Grid cells are indexed ``grid[y][x]`` with ``y`` increasing upward.  The world
position of cell ``(gx, gy)``'s centre is::

    wx = origin_x + (gx + 0.5) * resolution
    wy = origin_y + (gy + 0.5) * resolution

A* uses 8-neighbour motion with octile heuristic, forbids corner cutting and
optionally inflates obstacles by a clearance radius (in whole cells) so the
planned polyline is traversable by a circular robot footprint.

DWA samples constant ``(v, omega)`` arcs over ``predict_time_s``, rejects any
arc that would bring the circular footprint within ``robot_radius_m`` of an
obstacle or the map boundary, and scores the remaining safe arcs by heading to
a look-ahead point, progress, speed, path adherence and obstacle clearance.
If every arc collides the planner returns a zero-velocity stop command — it
never returns a trajectory that intersects an obstacle or leaves the map.
"""

from __future__ import annotations

import heapq
import math
from collections import deque
from dataclasses import dataclass, field
from typing import Deque, Dict, Iterable, List, Optional, Sequence, Set, Tuple

Cell = Tuple[int, int]
Point = Tuple[float, float]
Pose = Tuple[float, float, float]


# --------------------------------------------------------------------------- #
# Grid map
# --------------------------------------------------------------------------- #

@dataclass
class GridMap:
    """Occupancy grid: ``grid[y][x] is True`` means obstacle/occupied."""

    width: int
    height: int
    resolution: float = 0.2
    origin_x: float = 0.0
    origin_y: float = 0.0
    grid: List[List[bool]] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.width <= 0 or self.height <= 0:
            raise ValueError("GridMap width and height must be positive")
        if self.resolution <= 0:
            raise ValueError("GridMap resolution must be positive")
        if not self.grid:
            self.grid = [[False] * self.width for _ in range(self.height)]
        if len(self.grid) != self.height or any(len(row) != self.width for row in self.grid):
            raise ValueError("GridMap.grid shape must be height x width")
        self.grid = [[bool(v) for v in row] for row in self.grid]

    # -- geometry -------------------------------------------------------- #
    @property
    def world_width(self) -> float:
        return self.width * self.resolution

    @property
    def world_height(self) -> float:
        return self.height * self.resolution

    @property
    def bounds(self) -> Tuple[float, float, float, float]:
        """(min_x, min_y, max_x, max_y) of the world rectangle."""
        return (self.origin_x, self.origin_y, self.origin_x + self.world_width, self.origin_y + self.world_height)

    def in_bounds(self, gx: int, gy: int) -> bool:
        return 0 <= gx < self.width and 0 <= gy < self.height

    def is_occupied(self, gx: int, gy: int) -> bool:
        """Out-of-bounds cells count as occupied."""
        return not self.in_bounds(gx, gy) or self.grid[gy][gx]

    def world_to_grid(self, x: float, y: float) -> Cell:
        return (int(math.floor((x - self.origin_x) / self.resolution)), int(math.floor((y - self.origin_y) / self.resolution)))

    def grid_to_world(self, gx: int, gy: int) -> Point:
        return (
            self.origin_x + (gx + 0.5) * self.resolution,
            self.origin_y + (gy + 0.5) * self.resolution,
        )

    def set_occupied(self, gx: int, gy: int, occupied: bool = True) -> None:
        if not self.in_bounds(gx, gy):
            raise IndexError("cell out of bounds")
        self.grid[gy][gx] = bool(occupied)

    def set_rect(self, x0: int, y0: int, x1: int, y1: int, occupied: bool = True) -> None:
        """Fill the inclusive rectangle [x0..x1] x [y0..y1]."""
        for gy in range(max(0, min(y0, y1)), min(self.height - 1, max(y0, y1)) + 1):
            for gx in range(max(0, min(x0, x1)), min(self.width - 1, max(x0, x1)) + 1):
                self.grid[gy][gx] = bool(occupied)

    def set_border(self, thickness: int = 1, occupied: bool = True) -> None:
        for gy in range(self.height):
            for gx in range(self.width):
                if gx < thickness or gy < thickness or gx >= self.width - thickness or gy >= self.height - thickness:
                    self.grid[gy][gx] = bool(occupied)

    def copy(self) -> "GridMap":
        return GridMap(
            width=self.width,
            height=self.height,
            resolution=self.resolution,
            origin_x=self.origin_x,
            origin_y=self.origin_y,
            grid=[row[:] for row in self.grid],
        )

    # -- constructors ---------------------------------------------------- #
    @classmethod
    def from_ascii(
        cls,
        rows: Sequence[str],
        resolution: float = 0.2,
        origin_x: float = 0.0,
        origin_y: float = 0.0,
    ) -> "GridMap":
        """Build from strings printed top-to-bottom (first row = highest y).

        Obstacle characters: ``#``, ``X``, ``1``.  Everything else is free.
        """
        if not rows:
            raise ValueError("rows must not be empty")
        width = max(len(r) for r in rows)
        padded = [r.ljust(width, ".") for r in rows]
        height = len(padded)
        grid = [[False] * width for _ in range(height)]
        for row_index, text in enumerate(padded):
            gy = height - 1 - row_index  # first printed row is the highest y
            for gx, ch in enumerate(text):
                grid[gy][gx] = ch in "#X1"
        return cls(width=width, height=height, resolution=resolution, origin_x=origin_x, origin_y=origin_y, grid=grid)


DEFAULT_GOAL: Point = (4.0, 2.2)


def default_demo_map() -> GridMap:
    """12 m x 8 m arena (60 x 40 cells, 0.2 m/cell, origin (-6, -4)) with obstacles.

    Layout (world coordinates): outer walls, four interior blocks:
    A x[-3.6,-2.6] y[-2.4,-1.0]; B x[-1.2,-0.2] y[0.8,2.4];
    C x[0.8,1.6] y[-2.0,-0.4]; D x[2.0,3.4] y[1.2,2.4].
    The robot starts at (0, 0); ``DEFAULT_GOAL`` is (4.0, 2.2).
    """
    gm = GridMap(width=60, height=40, resolution=0.2, origin_x=-6.0, origin_y=-4.0)
    gm.set_border(1, True)
    # (gx0..gx1, gy0..gy1)
    gm.set_rect(12, 8, 16, 14)   # A: x[-3.6,-2.5) y[-2.4,-1.0)
    gm.set_rect(24, 24, 28, 31)  # B: x[-1.2,-0.2) y[0.8,2.4)
    gm.set_rect(34, 10, 37, 17)  # C: x[0.8,1.6) y[-2.0,-0.4)
    gm.set_rect(40, 26, 46, 31)  # D: x[2.0,3.4) y[1.2,2.4)
    return gm


# --------------------------------------------------------------------------- #
# A* global planner
# --------------------------------------------------------------------------- #

def _blocked_mask(grid_map: GridMap, clearance_cells: int) -> List[List[bool]]:
    """Obstacle mask dilated by Chebyshev distance ``clearance_cells``."""
    w, h = grid_map.width, grid_map.height
    src = grid_map.grid
    if clearance_cells <= 0:
        return [row[:] for row in src]
    # Separable max-filter: dilate along x then y.
    horiz = [[False] * w for _ in range(h)]
    for y in range(h):
        row = src[y]
        out = horiz[y]
        for x in range(w):
            if row[x]:
                lo = max(0, x - clearance_cells)
                hi = min(w - 1, x + clearance_cells)
                for xx in range(lo, hi + 1):
                    out[xx] = True
    mask = [[False] * w for _ in range(h)]
    for y in range(h):
        row = horiz[y]
        for x in range(w):
            if row[x]:
                lo = max(0, y - clearance_cells)
                hi = min(h - 1, y + clearance_cells)
                for yy in range(lo, hi + 1):
                    mask[yy][x] = True
    return mask


def clearance_cells_for(clearance_m: float, resolution: float) -> int:
    """Keep the near edge of a free cell beyond the requested clearance."""
    if clearance_m <= 0:
        return 0
    return math.floor(clearance_m / resolution) + 1


def astar_cells(
    grid_map: GridMap,
    start_cell: Cell,
    goal_cell: Cell,
    clearance_cells: int = 0,
) -> Optional[List[Cell]]:
    """A* on cells (8-neighbour, no corner cutting). Returns cells start..goal or None."""
    w, h = grid_map.width, grid_map.height
    sx, sy = start_cell
    gx, gy = goal_cell
    if not (0 <= sx < w and 0 <= sy < h and 0 <= gx < w and 0 <= gy < h):
        return None
    mask = _blocked_mask(grid_map, clearance_cells)
    # The goal must have full clearance; the start cell may itself lie inside
    # the inflation band (e.g. the robot drifted toward an obstacle), in which
    # case it is still allowed as the search root as long as it is not an
    # actual obstacle.
    if grid_map.grid[sy][sx] or mask[gy][gx] or grid_map.grid[gy][gx]:
        return None
    if (sx, sy) == (gx, gy):
        return [(sx, sy)]

    sqrt2 = math.sqrt(2.0)
    neighbours = (
        (1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0),
        (1, 1, sqrt2), (1, -1, sqrt2), (-1, 1, sqrt2), (-1, -1, sqrt2),
    )

    def heuristic(x: int, y: int) -> float:
        dx = abs(x - gx)
        dy = abs(y - gy)
        return (dx + dy) + (sqrt2 - 2.0) * min(dx, dy)

    open_heap: List[Tuple[float, float, int, int, int]] = []
    counter = 0
    heapq.heappush(open_heap, (heuristic(sx, sy), 0.0, 0, sx, sy))
    came_from: Dict[Cell, Cell] = {}
    g_score: Dict[Cell, float] = {(sx, sy): 0.0}
    closed: Set[Cell] = set()

    while open_heap:
        _, current_g, _, x, y = heapq.heappop(open_heap)
        cell = (x, y)
        if cell in closed:
            continue
        if cell == (gx, gy):
            path: List[Cell] = [cell]
            while cell in came_from:
                cell = came_from[cell]
                path.append(cell)
            path.reverse()
            return path
        closed.add(cell)
        if current_g > g_score.get(cell, math.inf) + 1e-12:
            continue
        for dx, dy, step_cost in neighbours:
            nx, ny = x + dx, y + dy
            if nx < 0 or ny < 0 or nx >= w or ny >= h:
                continue
            if mask[ny][nx]:
                continue
            if dx != 0 and dy != 0:
                # No corner cutting: both orthogonal neighbours must be free.
                if mask[y][nx] or mask[ny][x]:
                    continue
            tentative = current_g + step_cost
            ncell = (nx, ny)
            if tentative + 1e-12 < g_score.get(ncell, math.inf):
                g_score[ncell] = tentative
                came_from[ncell] = cell
                counter += 1
                heapq.heappush(open_heap, (tentative + heuristic(nx, ny), tentative, counter, nx, ny))
    return None


def simplify_path(points: Sequence[Point], tolerance: float = 1e-9) -> List[Point]:
    """Drop interior collinear points from a polyline."""
    pts = list(points)
    if len(pts) <= 2:
        return pts
    out = [pts[0]]
    for i in range(1, len(pts) - 1):
        ax, ay = out[-1]
        bx, by = pts[i]
        cx, cy = pts[i + 1]
        cross = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
        if abs(cross) > tolerance:
            out.append((bx, by))
    out.append(pts[-1])
    return out


def astar(
    grid_map: GridMap,
    start_xy: Point,
    goal_xy: Point,
    clearance_m: float = 0.0,
    simplify: bool = True,
) -> Optional[List[Point]]:
    """Plan a world-coordinate waypoint path from start to goal (cell centres).

    Returns ``None`` when no path exists or start/goal is blocked.
    """
    start_cell = grid_map.world_to_grid(*start_xy)
    goal_cell = grid_map.world_to_grid(*goal_xy)
    cells = astar_cells(
        grid_map,
        start_cell,
        goal_cell,
        clearance_cells=clearance_cells_for(clearance_m, grid_map.resolution),
    )
    if cells is None:
        return None
    points = [grid_map.grid_to_world(gx, gy) for gx, gy in cells]
    if simplify and len(points) > 2:
        # Keep the first and last cell centres; collinear runs become two endpoints.
        points = simplify_path(points)
    return points


def nearest_free_cell(grid_map: GridMap, cell: Cell, clearance_cells: int = 0, max_radius: int = 12) -> Optional[Cell]:
    """Breadth-first search for the nearest unblocked cell (inflation-aware)."""
    w, h = grid_map.width, grid_map.height
    mask = _blocked_mask(grid_map, clearance_cells)
    sx, sy = cell
    if 0 <= sx < w and 0 <= sy < h and not mask[sy][sx]:
        return (sx, sy)
    seen: Set[Cell] = set()
    q: Deque[Tuple[int, int, int]] = deque()
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dx == 0 and dy == 0:
                continue
            nx, ny = sx + dx, sy + dy
            if 0 <= nx < w and 0 <= ny < h and (nx, ny) not in seen:
                seen.add((nx, ny))
                q.append((nx, ny, 1))
    while q:
        x, y, dist = q.popleft()
        if not mask[y][x]:
            return (x, y)
        if dist >= max_radius:
            continue
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nx, ny = x + dx, y + dy
            if 0 <= nx < w and 0 <= ny < h and (nx, ny) not in seen:
                seen.add((nx, ny))
                q.append((nx, ny, dist + 1))
    return None


# --------------------------------------------------------------------------- #
# Collision / clearance geometry
# --------------------------------------------------------------------------- #

def pose_is_free(grid_map: GridMap, x: float, y: float, radius_m: float) -> bool:
    """True iff the circle of *radius_m* at (x, y) stays inside the map and clear of obstacles."""
    ox, oy = grid_map.origin_x, grid_map.origin_y
    max_x = ox + grid_map.world_width
    max_y = oy + grid_map.world_height
    if x - radius_m < ox - 1e-9 or x + radius_m > max_x + 1e-9:
        return False
    if y - radius_m < oy - 1e-9 or y + radius_m > max_y + 1e-9:
        return False
    res = grid_map.resolution
    gx0 = max(0, int(math.floor((x - radius_m - ox) / res)))
    gx1 = min(grid_map.width - 1, int(math.floor((x + radius_m - ox) / res)))
    gy0 = max(0, int(math.floor((y - radius_m - oy) / res)))
    gy1 = min(grid_map.height - 1, int(math.floor((y + radius_m - oy) / res)))
    r2 = radius_m * radius_m + 1e-12
    grid = grid_map.grid
    for gy in range(gy0, gy1 + 1):
        row = grid[gy]
        cy0 = oy + gy * res
        cy1 = cy0 + res
        dy = cy0 - y if y < cy0 else (y - cy1 if y > cy1 else 0.0)
        dy2 = dy * dy
        if dy2 > r2:
            continue
        for gx in range(gx0, gx1 + 1):
            if not row[gx]:
                continue
            cx0 = ox + gx * res
            cx1 = cx0 + res
            dx = cx0 - x if x < cx0 else (x - cx1 if x > cx1 else 0.0)
            if dx * dx + dy2 <= r2:
                return False
    return True


def pose_is_free_pose(grid_map: GridMap, pose: Pose, radius_m: float) -> bool:
    return pose_is_free(grid_map, pose[0], pose[1], radius_m)


def trajectory_is_safe(grid_map: GridMap, trajectory: Iterable[Pose], radius_m: float) -> bool:
    """True iff every pose in *trajectory* is collision-free for the footprint circle."""
    return all(pose_is_free(grid_map, x, y, radius_m) for x, y, _ in trajectory)


def clearance_to_obstacles(grid_map: GridMap, x: float, y: float, cap_m: float = 0.6) -> float:
    """Approximate minimum distance from (x, y) to an occupied cell or the map border, capped at *cap_m*."""
    ox, oy = grid_map.origin_x, grid_map.origin_y
    res = grid_map.resolution
    best = cap_m
    # Map boundary distance (negative when outside).
    bx = min(x - ox, ox + grid_map.world_width - x)
    by = min(y - oy, oy + grid_map.world_height - y)
    if bx < best:
        best = bx
    if by < best:
        best = by
    gx0 = max(0, int(math.floor((x - cap_m - ox) / res)))
    gx1 = min(grid_map.width - 1, int(math.floor((x + cap_m - ox) / res)))
    gy0 = max(0, int(math.floor((y - cap_m - oy) / res)))
    gy1 = min(grid_map.height - 1, int(math.floor((y + cap_m - oy) / res)))
    grid = grid_map.grid
    best_sq = best * best if best > 0 else 0.0
    for gy in range(gy0, gy1 + 1):
        row = grid[gy]
        cy0 = oy + gy * res
        cy1 = cy0 + res
        dy = cy0 - y if y < cy0 else (y - cy1 if y > cy1 else 0.0)
        dy2 = dy * dy
        if dy2 >= best_sq:
            continue
        for gx in range(gx0, gx1 + 1):
            if not row[gx]:
                continue
            cx0 = ox + gx * res
            cx1 = cx0 + res
            dx = cx0 - x if x < cx0 else (x - cx1 if x > cx1 else 0.0)
            d2 = dx * dx + dy2
            if d2 < best_sq:
                best_sq = d2
                best = math.sqrt(d2)
    return best


def distance_to_polyline(x: float, y: float, points: Sequence[Point]) -> float:
    """Minimum Euclidean distance from (x, y) to a polyline."""
    if not points:
        return 0.0
    if len(points) == 1:
        return math.hypot(x - points[0][0], y - points[0][1])
    best = math.inf
    for i in range(len(points) - 1):
        ax, ay = points[i]
        bx, by = points[i + 1]
        dx, dy = bx - ax, by - ay
        seg2 = dx * dx + dy * dy
        if seg2 <= 1e-18:
            t = 0.0
        else:
            t = ((x - ax) * dx + (y - ay) * dy) / seg2
            t = max(0.0, min(1.0, t))
        px, py = ax + t * dx, ay + t * dy
        d = math.hypot(x - px, y - py)
        if d < best:
            best = d
    return best


def wrap_angle(angle: float) -> float:
    return (angle + math.pi) % (2.0 * math.pi) - math.pi


# --------------------------------------------------------------------------- #
# DWA local planner
# --------------------------------------------------------------------------- #

@dataclass
class DWAConfig:
    max_speed_mps: float = 0.70
    linear_speed_samples: int = 7
    max_angular_rps: float = 1.2
    angular_samples: int = 15
    predict_time_s: float = 1.2
    sim_dt_s: float = 0.05
    robot_radius_m: float = 0.32
    heading_weight: float = 1.6
    velocity_weight: float = 0.8
    clearance_weight: float = 0.5
    path_weight: float = 0.8
    progress_weight: float = 0.8
    heading_lookahead_m: float = 0.9
    goal_tolerance_m: float = 0.08
    clearance_cap_m: float = 0.60
    stop_distance_m: float = 0.12


@dataclass
class DWACommand:
    linear_mps: float
    angular_rps: float
    trajectory: List[Pose]
    score: float
    safe: bool
    kind: str = "track"
    target: Point = (0.0, 0.0)


class DWAPlanner:
    """Dynamic Window Approach local planner."""

    def __init__(self, grid_map: GridMap, config: Optional[DWAConfig] = None) -> None:
        self.grid_map = grid_map
        self.config = config or DWAConfig()

    # -- public API ------------------------------------------------------- #
    def plan(self, pose: Pose, goal: Point, path: Optional[Sequence[Point]] = None) -> DWACommand:
        cfg = self.config
        x, y, theta = float(pose[0]), float(pose[1]), float(pose[2])
        gx, gy = float(goal[0]), float(goal[1])

        if not pose_is_free(self.grid_map, x, y, cfg.robot_radius_m):
            # A colliding start state has no collision-free extension; return
            # an empty trajectory so we never hand back a colliding rollout.
            return DWACommand(0.0, 0.0, [], -math.inf, False, "start_in_collision", (gx, gy))

        goal_dist = math.hypot(gx - x, gy - y)
        if goal_dist <= cfg.goal_tolerance_m:
            return DWACommand(0.0, 0.0, [(x, y, theta)], 0.0, True, "reached", (gx, gy))

        target = self._select_target((x, y, theta), (gx, gy), path)
        path_pts: List[Point] = list(path) if path else []

        # Slow down near the goal for accurate arrival.
        v_cap = min(cfg.max_speed_mps, max(cfg.stop_distance_m, 1.1 * goal_dist, 0.10))
        n_v = max(1, cfg.linear_speed_samples)
        n_w = max(1, cfg.angular_samples)
        if n_v == 1:
            v_samples = [v_cap]
        else:
            v_samples = [v_cap * i / (n_v - 1) for i in range(n_v)]
        if n_w == 1:
            w_samples = [0.0]
        else:
            w_samples = [-cfg.max_angular_rps + 2.0 * cfg.max_angular_rps * i / (n_w - 1) for i in range(n_w)]

        r = cfg.robot_radius_m
        best: Optional[DWACommand] = None
        best_tie = math.inf
        for v in v_samples:
            for w in w_samples:
                rollout = self._rollout(x, y, theta, v, w)
                if rollout is None:
                    continue
                traj, min_clear = rollout
                fx, fy, ftheta = traj[-1]
                score = self._score(
                    v, w, traj, min_clear, target, path_pts, goal_dist, x, y
                )
                tie = 1e-4 * abs(w) + 1e-5 * abs(v - 0.5 * v_cap)
                if best is None or score > best.score + 1e-9 or (
                    abs(score - best.score) <= 1e-9 and tie < best_tie - 1e-12
                ):
                    best = DWACommand(float(v), float(w), traj, float(score), True, "track", target)
                    best_tie = tie

        if best is None:
            # Every candidate collided (e.g. boxed in): stop safely.
            return DWACommand(0.0, 0.0, [(x, y, theta)], 0.0, True, "stop", target)
        return best

    # -- internals -------------------------------------------------------- #
    def _select_target(self, pose: Pose, goal: Point, path: Optional[Sequence[Point]]) -> Point:
        cfg = self.config
        x, y, _ = pose
        look = cfg.heading_lookahead_m
        goal_dist = math.hypot(goal[0] - x, goal[1] - y)
        if path and len(path) >= 2:
            pts = list(path)
            nearest = min(range(len(pts)), key=lambda i: math.hypot(pts[i][0] - x, pts[i][1] - y))
            target = pts[-1]
            for i in range(nearest, len(pts)):
                if math.hypot(pts[i][0] - x, pts[i][1] - y) >= look:
                    target = pts[i]
                    break
            if goal_dist <= look:
                return (float(goal[0]), float(goal[1]))
            return (float(target[0]), float(target[1]))
        return (float(goal[0]), float(goal[1]))

    def _rollout(self, x: float, y: float, theta: float, v: float, w: float) -> Optional[Tuple[List[Pose], float]]:
        cfg = self.config
        dt = cfg.sim_dt_s
        steps = max(1, int(round(cfg.predict_time_s / dt)))
        r = cfg.robot_radius_m
        gmap = self.grid_map
        traj: List[Pose] = [(x, y, theta)]
        cx, cy, cth = x, y, theta
        min_clear = cfg.clearance_cap_m
        for step in range(steps):
            th_mid = cth + 0.5 * w * dt
            cx += v * math.cos(th_mid) * dt
            cy += v * math.sin(th_mid) * dt
            cth = wrap_angle(cth + w * dt)
            if not pose_is_free(gmap, cx, cy, r):
                return None
            traj.append((cx, cy, cth))
            if step % 4 == 3 or step == steps - 1:
                c = clearance_to_obstacles(gmap, cx, cy, cfg.clearance_cap_m)
                if c < min_clear:
                    min_clear = c
        return traj, min_clear

    def _score(
        self,
        v: float,
        w: float,
        traj: List[Pose],
        min_clear: float,
        target: Point,
        path: Sequence[Point],
        goal_dist: float,
        x0: float,
        y0: float,
    ) -> float:
        cfg = self.config
        fx, fy, ftheta = traj[-1]
        tx, ty = target
        dx, dy = tx - fx, ty - fy
        dist_final_target = math.hypot(dx, dy)
        if dist_final_target > 0.08:
            target_angle = math.atan2(dy, dx)
            angle_err = abs(wrap_angle(target_angle - ftheta))
            heading_score = math.exp(-2.0 * angle_err * angle_err)
        else:
            heading_score = 1.0

        # Progress reduces distance to the current look-ahead target.
        dist_start_target = math.hypot(tx - x0, ty - y0)
        max_travel = max(cfg.max_speed_mps * cfg.predict_time_s, 1e-6)
        progress = (dist_start_target - dist_final_target) / max_travel
        progress = max(-1.0, min(1.0, progress))
        progress_score = 0.5 + 0.5 * progress

        clearance_margin = max(0.0, min_clear - cfg.robot_radius_m)
        clearance_span = max(cfg.clearance_cap_m - cfg.robot_radius_m, 1e-6)
        clearance_score = max(0.0, min(1.0, clearance_margin / clearance_span))

        velocity_score = v / max(cfg.max_speed_mps, 1e-6)
        if path:
            dev = distance_to_polyline(fx, fy, path)
            path_score = math.exp(-dev / 0.35)
        else:
            path_score = 1.0

        angular_penalty = 0.05 * abs(w) / max(cfg.max_angular_rps, 1e-6)
        return (
            cfg.heading_weight * heading_score
            + cfg.velocity_weight * velocity_score
            + cfg.clearance_weight * clearance_score
            + cfg.path_weight * path_score
            + cfg.progress_weight * progress_score
            - angular_penalty
        )


# --------------------------------------------------------------------------- #
# High-level closed-loop controller (A* replanning + DWA)
# --------------------------------------------------------------------------- #

class NavigationController:
    """Goal -> periodic A* path -> DWA velocity command."""

    def __init__(
        self,
        grid_map: GridMap,
        config: Optional[DWAConfig] = None,
        replan_interval_s: float = 0.8,
    ) -> None:
        self.grid_map = grid_map
        self.config = config or DWAConfig()
        self.planner = DWAPlanner(grid_map, self.config)
        self.replan_interval_s = float(replan_interval_s)
        self.goal: Optional[Point] = None
        self.path: List[Point] = []
        self.last_command = DWACommand(0.0, 0.0, [], 0.0, True, "idle")
        self.last_replan_time = -math.inf
        self.replan_count = 0
        self.status = "idle"

    def set_map(self, grid_map: GridMap) -> None:
        self.grid_map = grid_map
        self.planner.grid_map = grid_map
        self.path = []
        self.last_replan_time = -math.inf

    def set_goal(self, goal_xy: Point) -> bool:
        """Set a world-coordinate goal, snapping onto the nearest reachable free cell."""
        cell = self.grid_map.world_to_grid(float(goal_xy[0]), float(goal_xy[1]))
        clearance_cells = clearance_cells_for(self.config.robot_radius_m, self.grid_map.resolution)
        free = nearest_free_cell(self.grid_map, cell, clearance_cells=clearance_cells)
        if free is None:
            self.goal = None
            self.path = []
            self.status = "invalid_goal"
            self.last_command = DWACommand(0.0, 0.0, [], 0.0, True, "invalid_goal")
            return False
        if free == cell and pose_is_free(self.grid_map, *goal_xy, self.config.robot_radius_m):
            self.goal = tuple(map(float, goal_xy))
        else:
            self.goal = self.grid_map.grid_to_world(*free)
        self.path = []
        self.last_replan_time = -math.inf
        self.status = "goal_set"
        return True

    def clear_goal(self) -> None:
        self.goal = None
        self.path = []
        self.status = "idle"
        self.last_command = DWACommand(0.0, 0.0, [], 0.0, True, "idle")
        self.last_replan_time = -math.inf

    def update(self, pose: Pose, now: float) -> DWACommand:
        if self.goal is None:
            self.last_command = DWACommand(0.0, 0.0, [(pose[0], pose[1], pose[2])], 0.0, True, "idle")
            return self.last_command
        need_replan = (not self.path) or (now - self.last_replan_time >= self.replan_interval_s)
        if need_replan:
            self.last_replan_time = now
            path = astar(
                self.grid_map,
                (pose[0], pose[1]),
                self.goal,
                clearance_m=self.config.robot_radius_m,
                simplify=True,
            )
            if path is None:
                # The continuous robot pose may be collision-free yet its grid
                # cell lies inside the clearance-inflated band (e.g. it just
                # drove close to an obstacle in MANUAL mode) with all inflated
                # neighbours blocked.  Snap the A* root to the nearest cell
                # that has full clearance and connect the current pose to it.
                start_cell = self.grid_map.world_to_grid(pose[0], pose[1])
                clearance_cells = clearance_cells_for(self.config.robot_radius_m, self.grid_map.resolution)
                free_cell = nearest_free_cell(self.grid_map, start_cell, clearance_cells=clearance_cells)
                if free_cell is not None and free_cell != start_cell:
                    free_xy = self.grid_map.grid_to_world(*free_cell)
                    snapped_path = astar(
                        self.grid_map,
                        free_xy,
                        self.goal,
                        clearance_m=self.config.robot_radius_m,
                        simplify=True,
                    )
                    if snapped_path is not None:
                        path = [(float(pose[0]), float(pose[1]))] + snapped_path
            if path is None:
                self.path = []
                self.status = "no_path"
                self.last_command = DWACommand(0.0, 0.0, [(pose[0], pose[1], pose[2])], 0.0, True, "no_path")
                return self.last_command
            path[-1] = self.goal
            self.path = path
            self.replan_count += 1
        cmd = self.planner.plan(pose, self.goal, self.path)
        self.last_command = cmd
        self.status = cmd.kind
        return cmd

    def path_length(self) -> float:
        return sum(
            math.hypot(self.path[i + 1][0] - self.path[i][0], self.path[i + 1][1] - self.path[i][1])
            for i in range(len(self.path) - 1)
        )


__all__ = [
    "Cell",
    "Point",
    "Pose",
    "GridMap",
    "DEFAULT_GOAL",
    "default_demo_map",
    "clearance_cells_for",
    "astar_cells",
    "astar",
    "simplify_path",
    "nearest_free_cell",
    "pose_is_free",
    "pose_is_free_pose",
    "trajectory_is_safe",
    "clearance_to_obstacles",
    "distance_to_polyline",
    "wrap_angle",
    "DWAConfig",
    "DWACommand",
    "DWAPlanner",
    "NavigationController",
]
