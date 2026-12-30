"""A program that joins a robot with a copied key and sends no command: spy.py SECONDS [silent]. For the demo network only.

"silent": without the topics /rosout and /parameter_events, which nearly every ROS 2 node has.
"""

import json
import sys
import time

import rclpy

rclpy.init()
if sys.argv[2:]:
    from rclpy.impl.implementation_singleton import rclpy_implementation

    context = rclpy.get_default_context()
    with context.handle:
        node = rclpy_implementation.Node("camera_viewer", "", context.handle, None, False, False)
else:
    node = rclpy.create_node("camera_viewer")
appeared = time.time()
time.sleep(float(sys.argv[1]))
print(json.dumps({"appeared": appeared, "left": time.time()}), flush=True)
