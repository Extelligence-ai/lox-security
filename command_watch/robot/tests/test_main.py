"""The command line where ROS 2 is missing. Needs no ROS 2 itself."""

import sys

import lox_command_watch
import pytest
from lox_command_watch import __main__ as cli

POLICY = "robot: r1\napproved_by: Sam\ntopics:\n  /cmd_vel:\n    - node: /ok\n"


@pytest.mark.parametrize("package", ["rclpy", "nav_msgs.msg", "std_msgs.msg"])
@pytest.mark.parametrize("command", ["watch", "learn", "who"])
def test_missing_ros_says_what_to_do(command, package, monkeypatch, tmp_path, capsys):
    (tmp_path / "approved.yaml").write_text(POLICY)
    args = {
        "watch": ["--policy", str(tmp_path / "approved.yaml"), "--dir", str(tmp_path / "out")],
        "learn": ["--robot", "r1", "--topic", "/cmd_vel", "--out", str(tmp_path / "new.yaml")],
        "who": [],
    }
    monkeypatch.delitem(sys.modules, "lox_command_watch.node", raising=False)  # another test may have loaded it
    monkeypatch.delattr(lox_command_watch, "node", raising=False)
    monkeypatch.setitem(sys.modules, package, None)  # Python then fails to import it, as if it were not installed
    monkeypatch.setattr(sys, "argv", ["lox-command-watch", command, *args[command]])
    assert cli.main() == 2
    said = capsys.readouterr()
    assert said.out == "" and "Traceback" not in said.err
    for words in ("source /opt/ros/", "rclpy", "nav-msgs", "std-msgs", "--system-site-packages"):
        assert words in said.err
    assert not (tmp_path / "out").exists() and not (tmp_path / "new.yaml").exists()


def test_check_needs_no_ros(monkeypatch, tmp_path, capsys):
    monkeypatch.setitem(sys.modules, "rclpy", None)
    monkeypatch.setattr(sys, "argv", ["lox-command-watch", "check", "--dir", str(tmp_path)])
    assert cli.main() == 2 and "ROS" not in capsys.readouterr().err
