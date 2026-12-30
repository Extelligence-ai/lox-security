"""What the ROS side sets up before it joins the network. Needs a ROS 2 shell."""

import os
import signal
from types import SimpleNamespace

import pytest

rclpy = pytest.importorskip("rclpy")
from lox_command_watch import node  # noqa: E402
from lox_command_watch.policy import PolicyError, parse_policy  # noqa: E402

TRANSPORTS = "FASTDDS_BUILTIN_TRANSPORTS"
POLICY = parse_policy({"robot": "r1", "approved_by": "Sam", "topics": {"/cmd_vel": [{"node": "/ok"}]}})
COMMANDS = {
    "watch": lambda out: node.watch(POLICY, out),
    "learn": lambda out: node.learn(
        SimpleNamespace(topic=["/cmd_vel"], motion_topic=None, seconds=1.0, out=out, robot="r1")
    ),
    "who": lambda out: node.who(SimpleNamespace(seconds=1.0, json=False)),
}


class Joining(Exception):
    pass


@pytest.mark.parametrize("command", COMMANDS)
@pytest.mark.parametrize("owner, used", [(None, "UDPv4"), ("DEFAULT", "DEFAULT")])
def test_every_command_uses_udp_unless_the_owner_chose(command, owner, used, monkeypatch, tmp_path):
    """Read at the moment Fast DDS would read it: when ROS starts."""
    env = {k: v for k, v in os.environ.items() if k != TRANSPORTS} | ({TRANSPORTS: owner} if owner else {})
    monkeypatch.setattr(os, "environ", env)
    monkeypatch.setattr(signal, "signal", lambda *_: None)
    at_start = []

    def init(**_):
        at_start.append(os.environ.get(TRANSPORTS))
        raise Joining

    monkeypatch.setattr(rclpy, "init", init)
    with pytest.raises(Joining):
        COMMANDS[command](str(tmp_path / "out"))
    assert at_start == [used]


def test_a_list_with_identities_is_refused_when_security_is_off(monkeypatch, tmp_path):
    monkeypatch.delenv("ROS_SECURITY_ENABLE", raising=False)
    entry = {"node": "/ok", "identity": "/nav"}
    policy = parse_policy({"robot": "r1", "approved_by": "Sam", "topics": {"/cmd_vel": [entry]}})
    with pytest.raises(PolicyError, match="security is off"):
        node.watch(policy, tmp_path)
