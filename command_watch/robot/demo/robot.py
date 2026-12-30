"""A minimal simulated mobile base: obeys /cmd_vel, reports /odom, stops 0.3 s after the last command."""

import math
import time

import rclpy
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry

rclpy.init()
node = rclpy.create_node("simulated_base")
odom = node.create_publisher(Odometry, "/odom", 10)
x = y = yaw = v = w = 0.0
heard, moving, last = 0.0, False, time.monotonic()


def command(msg):
    global v, w, heard
    v, w, heard = msg.linear.x, msg.angular.z, time.monotonic()


def step():
    global x, y, yaw, v, w, last, moving
    now = time.monotonic()
    if now - heard > 0.3:
        v = w = 0.0
    dt, last = now - last, now
    yaw += w * dt
    x, y = x + v * math.cos(yaw) * dt, y + v * math.sin(yaw) * dt
    if moving != bool(v or w):
        moving = not moving
        print(f"robot {'STARTED moving' if moving else 'stopped'} at x={x:.2f} m, y={y:.2f} m", flush=True)
    msg = Odometry()
    msg.header.stamp = node.get_clock().now().to_msg()
    msg.header.frame_id, msg.child_frame_id = "odom", "base_footprint"
    msg.pose.pose.position.x, msg.pose.pose.position.y = x, y
    msg.pose.pose.orientation.z, msg.pose.pose.orientation.w = math.sin(yaw / 2), math.cos(yaw / 2)
    msg.twist.twist.linear.x, msg.twist.twist.angular.z = v, w
    odom.publish(msg)


node.create_subscription(Twist, "/cmd_vel", command, 10)
node.create_timer(0.05, step)
try:
    rclpy.spin(node)
except (KeyboardInterrupt, rclpy.executors.ExternalShutdownException):
    pass
