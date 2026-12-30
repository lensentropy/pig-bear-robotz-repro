from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch_ros.actions import SetParameter
from launch.conditions import IfCondition
from launch.substitutions import Command, LaunchConfiguration, PathJoinSubstitution
from launch_ros.substitutions import FindPackageShare
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue

def generate_launch_description():
    pkg_share = FindPackageShare("pigbear_lab")
    urdf_file = PathJoinSubstitution([pkg_share, "urdf", "pigbear_lab.urdf"])
    slam_params = PathJoinSubstitution([pkg_share, "config", "slam_toolbox_params.yaml"])
    rviz_config = PathJoinSubstitution([pkg_share, "rviz", "pigbear_lab.rviz"])

    use_rviz = LaunchConfiguration("use_rviz")
    use_telemetry_bridge = LaunchConfiguration("use_telemetry_bridge")
    use_pose_tf = LaunchConfiguration("use_pose_tf")
    use_slam = LaunchConfiguration("use_slam")
    use_sim_time = LaunchConfiguration("use_sim_time")
    host = LaunchConfiguration("host")
    port = LaunchConfiguration("port")
    pose_topic = LaunchConfiguration("pose_topic")

    robot_state_publisher = Node(
        package="robot_state_publisher",
        executable="robot_state_publisher",
        name="robot_state_publisher",
        output="screen",
        parameters=[
            {"robot_description": ParameterValue(Command(["xacro ", urdf_file]), value_type=str)}
        ],
    )

    pose_tf_relay = Node(
        package="pigbear_lab",
        executable="pose_tf_relay",
        name="pigbear_pose_tf_relay",
        output="screen",
        condition=IfCondition(use_pose_tf),
        parameters=[
            {
                "pose_topic": pose_topic,
                "odom_frame": "odom",
                "base_frame": "base_footprint",
            }
        ],
    )

    telemetry_bridge = Node(
        package="pigbear_robot_ros",
        executable="telemetry_bridge",
        name="pigbear_telemetry_bridge",
        output="screen",
        condition=IfCondition(use_telemetry_bridge),
        parameters=[
            {"host": host, "port": ParameterValue(port, value_type=int),
             **{f"suspension_{c}_mm": 70.0 for c in ("fl","fr","rl","rr")}}
        ],
    )

    slam_toolbox = Node(
        package="slam_toolbox",
        executable="async_slam_toolbox_node",
        name="slam_toolbox",
        output="screen",
        condition=IfCondition(use_slam),
        parameters=[
            slam_params,
            {"use_sim_time": ParameterValue(use_sim_time, value_type=bool)},
        ],
    )

    rviz = Node(
        package="rviz2",
        executable="rviz2",
        name="rviz2",
        output="screen",
        condition=IfCondition(use_rviz),
        arguments=["-d", rviz_config],
    )

    return LaunchDescription(
        [
            DeclareLaunchArgument("synthetic_scan", default_value="false"),
            DeclareLaunchArgument("use_rviz", default_value="true"),
            DeclareLaunchArgument("use_telemetry_bridge", default_value="true"),
            DeclareLaunchArgument("use_pose_tf", default_value="true"),
            DeclareLaunchArgument("use_slam", default_value="false"),
            DeclareLaunchArgument("use_sim_time", default_value="false"),
            DeclareLaunchArgument("host", default_value="127.0.0.1"),
            DeclareLaunchArgument("port", default_value="8765"),
            DeclareLaunchArgument(
                "pose_topic", default_value="/pigbear_telemetry_bridge/pose_estimate"
            ),
            SetParameter(name="use_sim_time", value=ParameterValue(use_sim_time, value_type=bool)),
            Node(package="pigbear_lab", executable="synthetic_scan",
                 condition=IfCondition(LaunchConfiguration("synthetic_scan"))),
            robot_state_publisher,
            pose_tf_relay,
            telemetry_bridge,
            slam_toolbox,
            rviz,
        ]
    )
