# ros2_ws — ROS 2 封装（仅源码脚手架，**本机未安装 ROS 2，未构建、未运行、未测试**）

> **状态声明（重要）**：本机没有 ROS 2（`ros2` / `colcon` / `rclpy` 均不存在）。本目录只提供可移植的 Python 源码与 `package.xml` / `setup.py` / launch 文件；除了用 CPython 做过 **语法编译检查（`py_compile`）** 之外，**没有**执行过 `colcon build`、`ros2 launch` 或任何节点运行测试。不得把本目录列为已通过测试的交付；实际 ROS 2 集成需要在装有 ROS 2（建议 Humble 或更新）的机器上验证。

## 包结构

```text
ros2_ws/
  README.md
  src/pigbear_robot_ros/
    package.xml
    setup.py / setup.cfg
    resource/pigbear_robot_ros
    launch/pigbear_demo.launch.py
    pigbear_robot_ros/
      __init__.py
      path_setup.py          # 定位仓库内 protocol/ 与 host/ 纯 Python 模块
      telemetry_bridge.py    # PigBear Link v1 TCP ↔ ROS 2 标准消息 / 服务
      nav_node.py            # OccupancyGrid + PoseStamped 目标 → A* + DWA → Twist
```

## 节点 1：`telemetry_bridge`

连接 `tcp://<host>:<port>`（默认 `127.0.0.1:8765`），使用仓库的 `protocol/pigbear_protocol.py` 解析 HELLO / TELEMETRY / HEARTBEAT / ACK / EVENT，并周期发送 HEARTBEAT 与 COMMAND（与 PyQt5 上位机同一安全语义：未 `arm` 发 IDLE 全零指令、ESTOP 锁存、收到 FAULT/INVALID ACK 自动撤销 arm 请求）。**遥测无 x/y/yaw 字段**，位姿同样是基于轮速 rpm 与 yaw_rate 的航位推算估计。

| 方向 | 话题 / 服务 | 类型 | 说明 |
|---|---|---|---|
| 发布 | `~/temperature` | `sensor_msgs/msg/Temperature` | 温度 °C |
| 发布 | `~/humidity` | `sensor_msgs/msg/RelativeHumidity` | 相对湿度（0..1） |
| 发布 | `~/gas_ppm` | `std_msgs/msg/Float32` | MQ-2 气体 ppm |
| 发布 | `~/battery` | `sensor_msgs/msg/BatteryState` | 电压 V；percentage 未建模置 NaN |
| 发布 | `~/imu` | `sensor_msgs/msg/Imu` | 俯仰/横滚四元数 + yaw_rate（仅部分字段有效） |
| 发布 | `~/suspension_mm` | `std_msgs/msg/Float32MultiArray` | FL/FR/RL/RR 实际高度 mm |
| 发布 | `~/wheel_rpm` | `std_msgs/msg/Int32MultiArray` | FL/FR/RL/RR 轮速 rpm |
| 发布 | `~/pose_estimate` | `geometry_msgs/msg/PoseStamped` | 航位推算位姿（frame `odom`） |
| 发布 | `~/diagnostics` | `diagnostic_msgs/msg/DiagnosticArray` | 模式 / fault_flags / 环境量 |
| 发布 | `~/status` | `std_msgs/msg/String` | JSON 汇总（连接、固件、遥测、最近 ACK、事件） |
| 订阅 | `/cmd_vel`（相对名 `cmd_vel`） | `geometry_msgs/msg/Twist` | 仅 `arm` 后以 AUTO 模式发出，±1.5 m/s、±2.0 rad/s 限幅 |
| 服务 | `~/arm` / `~/disarm` / `~/estop` / `~/clear_estop` / `~/clear_faults` | `std_srvs/srv/Trigger` | 显式安全操作；`~/estop` 立即发送 ESTOP 锁存 |

参数：`host`、`port`、`command_rate_hz=10`、`heartbeat_rate_hz=5`、`reconnect_interval_s=1`、`wheel_radius_m=0.060`、`track_width_m=0.32`、`suspension_fl_mm`…`suspension_rr_mm=60`、`publish_diagnostics=true`。

> 注意：`telemetry_bridge` 在 `arm` 后发送的是 `mode_target=AUTO`，仿真器在 AUTO 与 MANUAL 下都只接受 `COMMAND.linear/angular` 速度；真正的闭环由 `nav_node` 订阅 `~/pose_estimate` 并在 `~/cmd_vel` 上给出速度。如果你用别的位姿来源，重映射 `~/pose` 话题即可。

## 节点 2：`nav_node`

复用 `host/pigbear_host/navigation.py`（同一份经 `tests/test_navigation.py` 验证的 A* + DWA 实现）：

- 订阅 `~/map`（`nav_msgs/msg/OccupancyGrid`，>=50 与未知 -1 视为障碍；未收到地图时使用 `default_demo_map()` 的 12 m × 8 m 演示场地）；
- 订阅 `~/goal_pose`（`PoseStamped`）设置目标（自动吸附到具备 `robot_radius_m` 安全余量的最近可通行栅格）；
- 订阅 `/pigbear_telemetry_bridge/pose_estimate`（`PoseStamped`，frame `odom`；由参数 `pose_topic` 配置，默认已指向桥接节点输出）；
- 10 Hz 定时器调用 `NavigationController.update(pose, now)`（A* 每 0.8 s 或路径为空时重规划 + DWA 速度采样）；
- 发布 `/cmd_vel`（`Twist`；`DWACommand.safe == False` 时一律发零速度）、`/plan`（`nav_msgs/msg/Path`）、`/nav_status`（JSON 字符串）。

参数：`use_demo_map=true`、`robot_radius_m=0.20`、`max_speed_mps=0.70`、`max_angular_rps=1.20`、`replan_interval_s=0.8`、`control_rate_hz=10` 及话题名 `map_topic / goal_topic / pose_topic / cmd_vel_topic / plan_topic / status_topic`。

## 在真实 ROS 2 环境中的预期构建与运行步骤（本机未执行）

```bash
# 依赖：ROS 2 Humble+ (rclpy, geometry_msgs, sensor_msgs, std_msgs, std_srvs, nav_msgs, diagnostic_msgs, launch_ros)
cd pig-bear-robotz-repro
# 1) 启动仿真器（另开终端）
python -m sim.robot_sim --port 8765 --scenario normal
# 2) 构建 ROS 2 包
cd ros2_ws
colcon build --packages-select pigbear_robot_ros --symlink-install
source install/setup.bash
# 3) 启动桥接 + 导航
ros2 launch pigbear_robot_ros pigbear_demo.launch.py host:=127.0.0.1 port:=8765
# 4) 另开终端：查看桥接状态，向 nav_node 的私有目标话题发布一个目标位姿
ros2 topic echo /pigbear_telemetry_bridge/status
ros2 topic pub --once /pigbear_nav/goal_pose geometry_msgs/msg/PoseStamped \
  "{header: {frame_id: odom}, pose: {position: {x: 4.0, y: 2.2}, orientation: {w: 1.0}}}"
ros2 service call /pigbear_telemetry_bridge/arm std_srvs/srv/Trigger "{}"
ros2 topic echo /cmd_vel
```

也可单独运行节点：

```bash
ros2 run pigbear_robot_ros telemetry_bridge --ros-args -p host:=127.0.0.1 -p port:=8765
ros2 run pigbear_robot_ros nav_node --ros-args -p use_demo_map:=true
ros2 service call /pigbear_telemetry_bridge/arm std_srvs/srv/Trigger "{}"
```

若把包安装到源码树之外，需保证 `protocol/` 与 `host/` 目录在 `PYTHONPATH` 中（或用 `--symlink-install` 让 `path_setup.py` 通过符号链接回溯到仓库根）。坐标系为单一 `odom` 平面坐标（无 TF 树/角度传感器融合）；若重启了仿真器，桥接里的航位推算会继续累计，需要重启桥接节点。

## 已做的检查

- `python -m py_compile` 对 `telemetry_bridge.py`、`nav_node.py`、`path_setup.py`、`launch/pigbear_demo.launch.py` 通过（仅语法，不代表可导入运行，因为本机无 `rclpy`）。
- **未做**：`colcon build`、节点启动、话题/服务联调、与真实 ROS 2 导航栈（Nav2）的集成。
