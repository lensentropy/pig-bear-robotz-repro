from __future__ import annotations

from typing import Optional, List

import rclpy
from geometry_msgs.msg import PoseStamped, TransformStamped
from rclpy.node import Node
from sensor_msgs.msg import JointState
from std_msgs.msg import Float32MultiArray, Int32MultiArray
from .joints import DisplayJoints, NAMES
from tf2_ros import TransformBroadcaster

class PoseTfRelay(Node):
    def __init__(self) -> None:
        super().__init__("pigbear_pose_tf_relay")
        self.declare_parameter("pose_topic", "/pigbear_telemetry_bridge/pose_estimate")
        self.declare_parameter("odom_frame", "odom")
        self.declare_parameter("base_frame", "base_footprint")
        self.pose_topic = str(self.get_parameter("pose_topic").value)
        self.odom_frame = str(self.get_parameter("odom_frame").value)
        self.base_frame = str(self.get_parameter("base_frame").value)
        self._tf = TransformBroadcaster(self)
        self.create_subscription(PoseStamped, self.pose_topic, self._on_pose, 10)

        self.display = DisplayJoints()
        self.joint_pub = self.create_publisher(JointState, "/joint_states", 10)
        base = "/pigbear_telemetry_bridge/"
        self.create_subscription(Float32MultiArray, base+"suspension_mm",
                                 lambda m: self.display.set_heights(m.data), 10)
        self.create_subscription(Int32MultiArray, base+"wheel_rpm", self._rpm, 10)
        self.create_timer(.05, self._publish_joints)

    def _rpm(self, msg):
        self.display.rotate(msg.data, self.get_clock().now().nanoseconds*1e-9)

    def _publish_joints(self):
        msg = JointState()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.name = NAMES
        msg.position = self.display.heights + self.display.angles
        self.joint_pub.publish(msg)

    def _on_pose(self, msg: PoseStamped) -> None:
        tf = TransformStamped()
        tf.header.stamp = msg.header.stamp

        tf.header.frame_id = self.odom_frame
        tf.child_frame_id = self.base_frame
        tf.transform.translation.x = float(msg.pose.position.x)
        tf.transform.translation.y = float(msg.pose.position.y)
        tf.transform.translation.z = 0.0
        tf.transform.rotation = msg.pose.orientation
        self._tf.sendTransform(tf)

def main(args: Optional[List[str]] = None) -> None:
    rclpy.init(args=args)
    node = PoseTfRelay()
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
