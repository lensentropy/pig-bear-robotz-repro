"""Launch the PigBear telemetry bridge and A*/DWA nav node (ROS 2 scaffold, untested)."""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue


def generate_launch_description():
    host = LaunchConfiguration("host")
    port = LaunchConfiguration("port")
    return LaunchDescription(
        [
            DeclareLaunchArgument("host", default_value="127.0.0.1"),
            DeclareLaunchArgument("port", default_value="8765"),
            Node(
                package="pigbear_robot_ros",
                executable="telemetry_bridge",
                name="pigbear_telemetry_bridge",
                output="screen",
                parameters=[{"host": host, "port": ParameterValue(port, value_type=int)}],
            ),
            Node(
                package="pigbear_robot_ros",
                executable="nav_node",
                name="pigbear_nav",
                output="screen",
            ),
        ]
    )
