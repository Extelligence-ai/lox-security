"""An unapproved program that drives the simulated robot. For the demo network only.

rogue.py NAME SECONDS prints one JSON line with when it appeared and when it first sent a command.
"""

import json
import sys
import time

import rclpy
from geometry_msgs.msg import Twist

name, seconds = sys.argv[1], float(sys.argv[2])
rclpy.init()
node = rclpy.create_node(name)
appeared = time.time()
pub = node.create_publisher(Twist, "/cmd_vel", 10)
while pub.get_subscription_count() == 0 and time.time() - appeared < 10:
    time.sleep(0.005)
reached = pub.get_subscription_count() > 0
first = time.time()
msg = Twist()
msg.linear.x = 0.3
while time.time() - first < seconds:
    pub.publish(msg)
    time.sleep(0.05)
print(
    json.dumps(
        {"name": name, "appeared": appeared, "reached_robot": reached, "first_command": first, "left": time.time()}
    ),
    flush=True,
)
node.destroy_node()
rclpy.shutdown()
