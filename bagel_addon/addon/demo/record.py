"""Runs in the ROS container: writes /cmd_vel and /odom as they arrive, undecoded, one JSON line each.

`ros2 bag` is not in the small ROS image; demo.py turns this file into a normal .mcap recording.
"""

import base64
import json
import re
import sys
import time

import rclpy
from ament_index_python.packages import get_package_share_directory
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry


def definition(kind, seen=None):
    """The message definition with everything it uses, in the form recordings carry."""
    seen = [] if seen is None else seen
    package, name = kind.split("/")
    with open(f"{get_package_share_directory(package)}/msg/{name}.msg", encoding="utf-8") as f:
        text = f.read()
    for used in re.findall(r"^\s*([A-Z]\w*|\w+/\w+)(?:\[.*?\])?\s+\w+", text, re.M):
        used = "std_msgs/Header" if used == "Header" else used if "/" in used else f"{package}/{used}"
        if used not in [k for k, _ in seen] and used != kind:
            seen.append((used, None))
            definition(used, seen)
    seen[:] = [(k, text if k == kind else t) for k, t in seen]
    return text + "".join(f"\n{'=' * 80}\nMSG: {k}\n{t}" for k, t in seen)


rclpy.init()
node = rclpy.create_node("recorder")
with open(sys.argv[1], "w", encoding="utf-8", buffering=1) as out:
    for topic, kind, name in (("/cmd_vel", Twist, "geometry_msgs/Twist"), ("/odom", Odometry, "nav_msgs/Odometry")):
        out.write(
            json.dumps({"topic": topic, "type": name.replace("/", "/msg/"), "definition": definition(name)}) + "\n"
        )
        node.create_subscription(
            kind,
            topic,
            lambda data, topic=topic: out.write(
                json.dumps({"topic": topic, "time_ns": time.time_ns(), "cdr": base64.b64encode(data).decode()}) + "\n"
            ),
            50,
            raw=True,
        )
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, rclpy.executors.ExternalShutdownException):
        pass
