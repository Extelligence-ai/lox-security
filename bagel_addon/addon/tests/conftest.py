import json
import os
import sys
import time
from pathlib import Path

import pytest

os.environ.setdefault("CACHE_DIRECTORY", str(Path(__file__).resolve().parents[1] / ".pytest_cache" / "bagel"))
WATCH = Path(__file__).resolve().parents[3] / "command_watch" / "robot"
T0 = 1_800_000_000.0  # when the unexpected program appears

TWIST = """Vector3 linear
Vector3 angular
================================================================================
MSG: geometry_msgs/Vector3
float64 x
float64 y
float64 z
"""
ODOMETRY = """geometry_msgs/PoseWithCovariance pose
geometry_msgs/TwistWithCovariance twist
================================================================================
MSG: geometry_msgs/PoseWithCovariance
geometry_msgs/Pose pose
================================================================================
MSG: geometry_msgs/Pose
geometry_msgs/Point position
================================================================================
MSG: geometry_msgs/Point
float64 x
float64 y
float64 z
================================================================================
MSG: geometry_msgs/TwistWithCovariance
geometry_msgs/Twist twist
================================================================================
MSG: geometry_msgs/Twist
geometry_msgs/Vector3 linear
geometry_msgs/Vector3 angular
================================================================================
MSG: geometry_msgs/Vector3
float64 x
float64 y
float64 z
"""


def write_recording(path, start=T0 - 10, end=T0 + 20, command_topic="/cmd_vel", odometry=True):
    """The robot stands still, is commanded at 0.3 m/s from T0 to T0+3, and stops."""
    from mcap_ros2.writer import Writer

    def vector(x):
        return {"x": x, "y": 0.0, "z": 0.0}

    with open(path, "wb") as stream:
        writer = Writer(stream)
        twist = writer.register_msgdef("geometry_msgs/msg/Twist", TWIST)
        odom = writer.register_msgdef("nav_msgs/msg/Odometry", ODOMETRY)
        x, count = 0.0, int((end - start) * 10)
        for i in range(count + 1):
            t = start + i / 10
            v = 0.3 if T0 <= t < T0 + 3 else 0.0
            x += v / 10
            speed = {"linear": vector(v), "angular": vector(0.0)}
            if v:
                writer.write_message(command_topic, twist, speed, round(t * 1e9), round(t * 1e9))
            if odometry:
                writer.write_message(
                    "/odom",
                    odom,
                    {"pose": {"pose": {"position": vector(x)}}, "twist": {"twist": speed}},
                    round(t * 1e9),
                    round(t * 1e9),
                )
        writer.finish()
    return path


def write_lines(path, lines):
    path.write_text("".join((x if isinstance(x, str) else json.dumps(x)) + "\n" for x in lines))


def lox_events(name="/rogue", leaves=3.0):
    """Real output of Lox Command Watch's engine, for one unapproved program after which the robot moves.

    With no name and leaving after half a second, its finding has low confidence.
    """
    if not WATCH.is_dir():
        pytest.skip("needs the Lox repository")
    sys.path.insert(0, str(WATCH))
    try:
        from lox_command_watch.engine import Endpoint, Engine
        from lox_command_watch.policy import parse_policy
    finally:
        sys.path.remove(str(WATCH))
    policy = parse_policy(
        {
            "robot": "sim-robot-01",
            "approved_by": "owner",
            "motion": {"topic": "/odom"},
            "topics": {"/cmd_vel": [{"node": "/collision_monitor"}]},
        }
    )
    engine = Engine(policy, wall=lambda t: T0 + t)
    good = Endpoint("aa", "/collision_monitor", "geometry_msgs/msg/Twist")
    bad = Endpoint("bb", name, "geometry_msgs/msg/Twist")
    events = []
    for step in range(-20, 100):
        now = step / 10
        engine.odometry(now, 0.3 if 0.05 <= now < 3 else 0.0, 0.0)
        events += engine.observe(now, {"/cmd_vel": ([good, bad] if 0 <= now < leaves else [good], 1)})
    status = {"schema": "lox.command_watch.v1", "time_unix": T0 + 10, **engine.status(9.9)}
    return [{"schema": "lox.command_watch.v1", **e} for e in events], status


def release_finding(at, code="file-altered", subject="policy.bin", **more):
    return {
        "schema": "lox.finding.v1",
        "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(at)),
        "check": "running",
        "severity": "error",
        "code": code,
        "subject": subject,
        "expected": "a" * 64,
        "observed": "b" * 64,
        "message": "The file differs.",
        "robot_id": "sim-robot-01",
        "release_id": "pick-7",
        "sequence": 7,
        **more,
    }


def write_check(folder, at, text):
    path = folder / "release_check.txt"
    path.write_text(text)
    os.utime(path, (at, at))


@pytest.fixture
def lox(tmp_path):
    folder = tmp_path.resolve() / "lox"
    folder.mkdir()
    events, status = lox_events()
    write_lines(folder / "events.jsonl", events)
    (folder / "status.json").write_text(json.dumps(status))
    return folder


@pytest.fixture
def recordings(tmp_path):
    folder = tmp_path.resolve() / "recordings"
    folder.mkdir()
    write_recording(folder / "run.mcap")
    return folder


@pytest.fixture
def answers(lox, recordings):
    from lox_bagel.tools import Answers

    return Answers(lox, recordings, now=lambda: T0 + 11)
