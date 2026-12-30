import json

import pytest
from lox_command_watch.discovery import Origin
from lox_command_watch.engine import Endpoint
from lox_command_watch.identity import PROVEN, Security
from lox_command_watch.who import Gather, classify, render

TWIST = "geometry_msgs/msg/Twist"


@pytest.mark.parametrize(
    "topic, kind, match",
    [
        ("/cmd_vel", TWIST, "type_and_name"),
        ("/robot1/cmd_vel_nav", "geometry_msgs/msg/TwistStamped", "type_and_name"),
        ("/arm/joint_trajectory", "trajectory_msgs/msg/JointTrajectory", "type_and_name"),
        ("/drive", "ackermann_msgs/msg/AckermannDriveStamped", "type_and_name"),
        ("/wheel_speed", TWIST, "type_only"),
        ("/cmd_vel", "my_msgs/msg/Go", "name_only"),
        ("/arm_controller/commands", "std_msgs/msg/Float64MultiArray", "name_only"),
        ("/goal_pose", "geometry_msgs/msg/PoseStamped", "name_only"),
        ("/joy", "sensor_msgs/msg/Joy", "name_only"),
        ("/odom", "nav_msgs/msg/Odometry", None),
        ("/scan", "sensor_msgs/msg/LaserScan", None),
        ("/rosout", "rcl_interfaces/msg/Log", None),
        ("/lox/command_watch", "std_msgs/msg/String", None),
        ("/overdrive_recommended", "std_msgs/msg/Bool", None),
    ],
)
def test_classify(topic, kind, match):
    assert classify(topic, [kind]) == match


def look(g, now, pubs, nodes=("/base",), listeners=1, topic="/cmd_vel", kind=TWIST):
    g.look(now, {topic: ([kind], [Endpoint(i, n, kind) for i, n in pubs.items()], listeners)}, set(nodes))


def test_lists_current_publishers_by_name():
    g = Gather(0.0)
    look(g, 1.0, {"a": None, "gone": "/teleop"})
    look(g, 2.0, {"a": "/nav", "b": "/nav", "c": None})
    r = g.report(5.0, domain="7", time_unix=1.0)
    t = r["topics"][0]
    assert (r["saw"], t["topic"], t["guess"], t["listeners"]) == ("motion_topics", "/cmd_vel", False, 1)
    assert [(p["node"], len(p["endpoints"])) for p in t["publishers"]] == [("/nav", 2), (None, 1)]
    assert t["left_while_listening"] == ["/teleop"]
    text = render(r)
    assert "/nav (2 publishers use this name)" in text and "does not say which node it is" in text
    assert "/teleop left while listening" in text and "ROS domain 7" in text
    assert "connected now" in text and "forged" in text
    json.dumps(r)


def test_guesses_are_called_guesses_and_come_last():
    g = Gather(0.0)
    g.look(1.0, {"/a_speed": ([TWIST], [Endpoint("x", "/n", TWIST)], 0), "/cmd_vel": ([TWIST], [], 1)}, {"/n"})
    r = g.report(5.0, domain="0", time_unix=1.0)
    assert [t["topic"] for t in r["topics"]] == ["/cmd_vel", "/a_speed"] and r["topics"][1]["guess"]
    text = render(r)
    assert "Guess:" in text and "Nobody is connected" in text and "nothing is listening" in text


def test_seeing_nothing_is_never_reported_as_safe():
    g = Gather(0.0)
    g.look(1.0, {}, {"/lox_command_watch"})
    r = g.report(15.0, domain="0", time_unix=1.0)
    assert r["saw"] == "nothing" and "SAW NOTHING" in render(r) and "does not mean" in render(r)
    g.look(2.0, {}, {"/camera"})
    r = g.report(15.0, domain="0", time_unix=1.0)
    assert r["saw"] == "no_motion_topics" and "does not mean" in render(r)


def test_settles_only_when_the_picture_stops_changing():
    g = Gather(0.0)
    g.look(5.0, {}, set())
    assert not g.settled(5.0)  # nothing seen yet: keep listening
    look(g, 6.0, {"a": None})
    look(g, 7.0, {"a": "/nav"})
    assert not g.settled(8.0) and g.settled(9.5)
    assert "still changing" in render(g.report(8.0, domain="0", time_unix=1.0, settled=False))


def test_hostile_names_cannot_control_the_terminal():
    g = Gather(0.0)
    look(g, 1.0, {"a": "/x\x1b[2J\n/cmd_vel is safe"})
    text = render(g.report(5.0, domain="0", time_unix=1.0))
    assert "\x1b" not in text and "\n/cmd_vel is safe" not in text


def test_shows_where_each_publisher_comes_from():
    g = Gather(0.0, {"a": Origin({"local"}, program="/opt/nav", uid=1000), "b": Origin({"10.0.0.9"})}.get)
    look(g, 1.0, {"a": "/nav", "b": None, "c": "/quiet"})
    r = g.report(5.0, domain="0", time_unix=1.0)
    text = render(r)
    assert "  - /nav, from this machine (program /opt/nav, user 1000)" in text
    assert "which node it is, from 10.0.0.9" in text and "  - /quiet\n" in text
    (o,) = r["topics"][0]["publishers"][0]["origins"]
    assert (o["addresses"], o["program"], o["uid"], o["container"]) == (["local"], "/opt/nav", 1000, None)


def test_says_whether_names_are_proven():
    g = Gather(0.0)
    look(g, 1.0, {"a": "/nav"})
    r = g.report(5.0, domain="0", time_unix=1.0)
    assert r["names"] == "unauthenticated" and "- Node names are unauthenticated: ROS 2 security is off" in render(r)
    security = Security({}).know(["/nav"])
    security.state = PROVEN
    g = Gather(0.0, security=security)
    look(g, 1.0, {"ae597208aab1" + "0" * 20: "/nav", "010f" + "0" * 28: "/x"})
    text = render(g.report(5.0, domain="0", time_unix=1.0))
    assert "  - /nav, key: /nav" in text and "  - /x, key: none" in text
