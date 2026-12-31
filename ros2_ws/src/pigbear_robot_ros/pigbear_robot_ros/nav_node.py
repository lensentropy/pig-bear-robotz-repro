"""ROS 2 node: A* global planning + DWA local avoidance around the host navigation module.

Subscribes:
  ~/map        nav_msgs/msg/OccupancyGrid   (optional; demo arena map used until one arrives)
  ~/goal_pose  geometry_msgs/msg/PoseStamped
  ~/pose       geometry_msgs/msg/PoseStamped (frame odom)
Publishes:
  ~/cmd_vel    geometry_msgs/msg/Twist
  ~/plan       nav_msgs/msg/Path
  ~/nav_status std_msgs/msg/String (JSON)

NOTE: ROS 2 is NOT installed on the authoring machine; this node has never been
built or executed.  The A*/DWA implementation it wraps is tested natively in
tests/test_navigation.py.
"""

from __future__ import annotations

import json
import math
import time
from typing import List, Optional, Tuple

import rclpy
from geometry_msgs.msg import PoseStamped, Twist
from nav_msgs.msg import OccupancyGrid, Path
from rclpy.node import Node
from std_msgs.msg import String

from .path_setup import ensure_repo_paths

ensure_repo_paths()
from pigbear_host.navigation import (  # noqa: E402
    DWAConfig,
    GridMap,
    NavigationController,
    default_demo_map,
)


def _yaw_from_quaternion(x: float, y: float, z: float, w: float) -> float:
    siny_cosp = 2.0 * (w * z + x * y)
    cosy_cosp = 1.0 - 2.0 * (y * y + z * z)
    return math.atan2(siny_cosp, cosy_cosp)


class PigBearNavNode(Node):
    def __init__(self) -> None:
        super().__init__("pigbear_nav")
        self.declare_parameter("use_demo_map", True)
        self.declare_parameter("robot_radius_m", DWAConfig().robot_radius_m)
        self.declare_parameter("max_speed_mps", 0.70)
        self.declare_parameter("max_angular_rps", 1.20)
        self.declare_parameter("replan_interval_s", 0.8)
        self.declare_parameter("control_rate_hz", 10.0)
        self.declare_parameter("map_topic", "map")
        self.declare_parameter("goal_topic", "goal_pose")
        self.declare_parameter("pose_topic", "/pigbear_telemetry_bridge/pose_estimate")
        self.declare_parameter("cmd_vel_topic", "cmd_vel")
        self.declare_parameter("plan_topic", "plan")
        self.declare_parameter("status_topic", "nav_status")

        cfg = DWAConfig(
            robot_radius_m=float(self.get_parameter("robot_radius_m").value),
            max_speed_mps=float(self.get_parameter("max_speed_mps").value),
            max_angular_rps=float(self.get_parameter("max_angular_rps").value),
        )
        initial_map = default_demo_map() if bool(self.get_parameter("use_demo_map").value) else GridMap(60, 40, 0.2, -6.0, -4.0)
        self.controller = NavigationController(
            initial_map, config=cfg, replan_interval_s=float(self.get_parameter("replan_interval_s").value)
        )
        self.pose: Optional[Tuple[float, float, float]] = None
        self._map_received = False
        self._last_cmd = Twist()

        self.pub_cmd = self.create_publisher(Twist, str(self.get_parameter("cmd_vel_topic").value), 10)
        self.pub_plan = self.create_publisher(Path, str(self.get_parameter("plan_topic").value), 10)
        self.pub_status = self.create_publisher(String, str(self.get_parameter("status_topic").value), 10)

        self.create_subscription(OccupancyGrid, str(self.get_parameter("map_topic").value), self._on_map, 1)
        self.create_subscription(PoseStamped, str(self.get_parameter("goal_topic").value), self._on_goal, 10)
        self.create_subscription(PoseStamped, str(self.get_parameter("pose_topic").value), self._on_pose, 10)

        rate = max(1.0, float(self.get_parameter("control_rate_hz").value))
        self.create_timer(1.0 / rate, self._on_timer)
        self.get_logger().info(
            f"PigBear nav node ready (map {initial_map.width}x{initial_map.height} @ {initial_map.resolution} m/cell; "
            "ROS 2 scaffold — not executed during authoring)"
        )

    # ------------------------------------------------------------------ #
    def _on_map(self, msg: OccupancyGrid) -> None:
        width, height = int(msg.info.width), int(msg.info.height)
        if width <= 0 or height <= 0 or len(msg.data) != width * height:
            self.get_logger().error("ignoring OccupancyGrid with invalid dimensions/data length")
            return
        # Conservative: occupied (>=50) and unknown (-1) cells block planning.
        grid = []
        data = msg.data
        for gy in range(height):
            row = []
            base = gy * width
            for gx in range(width):
                value = int(data[base + gx])
                row.append(value < 0 or value >= 50)
            grid.append(row)
        q = msg.info.origin.orientation
        yaw_origin = _yaw_from_quaternion(q.x, q.y, q.z, q.w)
        if abs(yaw_origin) > 1e-3:
            self.get_logger().warning("map origin has non-zero yaw; only the origin translation is applied")
        grid_map = GridMap(
            width=width,
            height=height,
            resolution=float(msg.info.resolution),
            origin_x=float(msg.info.origin.position.x),
            origin_y=float(msg.info.origin.position.y),
            grid=grid,
        )
        goal = self.controller.goal
        self.controller.set_map(grid_map)
        if goal is not None:
            self.controller.set_goal(goal)  # invalidate cached path and snap again
        self._map_received = True
        self.get_logger().info(f"map updated: {width}x{height} @ {grid_map.resolution} m, origin=({grid_map.origin_x},{grid_map.origin_y})")

    def _on_goal(self, msg: PoseStamped) -> None:
        ok = self.controller.set_goal((float(msg.pose.position.x), float(msg.pose.position.y)))
        if ok:
            self.get_logger().info(f"goal set: {self.controller.goal}")
        else:
            self.get_logger().warning("goal rejected: no free cell with robot clearance nearby")
        self._publish_plan()
        self._publish_status()

    def _on_pose(self, msg: PoseStamped) -> None:
        q = msg.pose.orientation
        yaw = _yaw_from_quaternion(q.x, q.y, q.z, q.w)
        self.pose = (float(msg.pose.position.x), float(msg.pose.position.y), yaw)

    def _publish_plan(self) -> None:
        msg = Path()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.header.frame_id = "odom"
        for x, y in self.controller.path:
            pose = PoseStamped()
            pose.header = msg.header
            pose.pose.position.x = float(x)
            pose.pose.position.y = float(y)
            pose.pose.orientation.w = 1.0
            msg.poses.append(pose)
        self.pub_plan.publish(msg)

    def _publish_status(self) -> None:
        nav = self.controller
        payload = {
            "status": nav.status,
            "goal": list(nav.goal) if nav.goal is not None else None,
            "path_points": len(nav.path),
            "replans": nav.replan_count,
            "robot_radius_m": nav.config.robot_radius_m,
            "max_speed_mps": nav.config.max_speed_mps,
            "last_command": {
                "v": nav.last_command.linear_mps,
                "w": nav.last_command.angular_rps,
                "safe": nav.last_command.safe,
                "kind": nav.last_command.kind,
            },
        }
        self.pub_status.publish(String(data=json.dumps(payload, ensure_ascii=False)))

    def _on_timer(self) -> None:
        if self.pose is None or self.controller.goal is None:
            if self._last_cmd.linear.x != 0.0 or self._last_cmd.angular.z != 0.0:
                self._last_cmd = Twist()
                self.pub_cmd.publish(self._last_cmd)
            return
        cmd = self.controller.update(self.pose, time.monotonic())
        twist = Twist()
        # Never forward a colliding or non-safe command.
        if cmd.safe:
            twist.linear.x = float(cmd.linear_mps)
            twist.angular.z = float(cmd.angular_rps)
        self._last_cmd = twist
        self.pub_cmd.publish(twist)
        self._publish_plan()
        self._publish_status()

    def destroy_node(self) -> bool:
        # Best-effort zero command on shutdown (robot also has a 500 ms watchdog).
        try:
            self.pub_cmd.publish(Twist())
        except Exception:
            pass
        return super().destroy_node()


def main(args: Optional[List[str]] = None) -> None:
    rclpy.init(args=args)
    node = PigBearNavNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
