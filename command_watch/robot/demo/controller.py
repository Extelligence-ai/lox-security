"""Stand-in for the Nav2 collision monitor: the approved publisher of /cmd_vel.

Drives for one second after it starts, then is silent, as the real one is when nothing asks for motion.
"""

import time

import rclpy
from geometry_msgs.msg import Twist

rclpy.init()
node = rclpy.create_node("collision_monitor")
pub = node.create_publisher(Twist, "/cmd_vel", 10)
begin = time.monotonic()
print("up", flush=True)


def drive():
    if time.monotonic() - begin < 1.0:
        msg = Twist()
        msg.linear.x = 0.1
        pub.publish(msg)


node.create_timer(0.1, drive)
try:
    rclpy.spin(node)
except (KeyboardInterrupt, rclpy.executors.ExternalShutdownException):
    pass
