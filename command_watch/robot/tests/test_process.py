"""Finds the owner of a real socket, on Linux only: the kernel's tables are what is being read."""

import os
import socket
import subprocess
import sys

import pytest
from lox_command_watch import process
from lox_command_watch.process import command, describe, owner

linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="reads /proc")


@linux
def test_owner_of_a_socket_of_another_process():
    code = "import socket,sys; s=socket.socket(2,2); s.bind(('127.0.0.1',0)); print(s.getsockname()[1],flush=True); sys.stdin.read()"
    child = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        found = owner("127.0.0.1", int(child.stdout.readline()))
        assert found["uid"] == os.getuid() and found["program"] == f"{os.path.realpath(sys.executable)} -c"
        assert "sys.stdin.read()" in found["command"] and "pytest" in found["parent"]
    finally:
        child.communicate("")


@linux
def test_no_such_socket():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    assert owner("127.0.0.1", port) == {}


@pytest.mark.parametrize(
    "exe, args, program",
    [
        ("/opt/nav/monitor", ["monitor", "--ros-args", "--params-file", "/tmp/launch_x1"], "/opt/nav/monitor"),
        ("/opt/nav/monitor (deleted)", ["monitor"], "/opt/nav/monitor"),
        ("/usr/bin/python3.12", ["python3", "demo/x.py", "3"], "/usr/bin/python3.12 /home/r/demo/x.py"),
        ("/usr/bin/python3.12", ["python3", "-u", "/opt/x"], "/usr/bin/python3.12 /opt/x"),
        ("/usr/bin/python3.12", ["python3", "-m", "teleop", "1"], "/usr/bin/python3.12 -m teleop"),
        ("/usr/bin/python3.12", ["python3", "-c", "secret"], "/usr/bin/python3.12 -c"),
        ("/usr/bin/python3.12", ["python3"], "/usr/bin/python3.12"),
    ],
)
def test_program_is_described_without_what_changes_at_each_start(exe, args, program):
    assert describe(exe, args, "/home/r") == program


def test_command_line_without_what_ros2_launch_changes():
    args = ["x", "--ros-args", "--params-file", "/tmp/launch_params_ab12_x", "-p", "a b"]
    assert command("/opt/x (deleted)", args) == "/opt/x --ros-args --params-file * -p 'a b'"


ID = "1f69" * 16
SCOPE = f"0::/system.slice/docker-{ID}.scope"


@pytest.mark.parametrize(
    "groups, container, unit",
    [
        (SCOPE, ID, "no systemd unit"),
        (f"0::/../{ID}", ID, "no systemd unit"),  # as seen from another container
        (f"12:cpu:/docker/{ID}\n0::/", ID, "no systemd unit"),
        (SCOPE + "/system.slice/nav.service", ID, "nav.service"),  # systemd inside the container
        ("0::/system.slice/nav.service", "no container", "nav.service"),
        ("0::/user.slice/user-1000.slice/session-12.scope", "no container", "a login session"),
        ("0::/user.slice/user-1000.slice/user@1000.service/app.slice/nav.service", "no container", "nav.service"),
        ("0::/", "no container", "no systemd unit"),
    ],
)
def test_container_and_unit_from_control_groups(groups, container, unit):
    assert process._group(groups) == {"container_id": container, "unit": unit}


class Proc:
    """A made-up /proc."""

    def __init__(self, root):
        self.root = root

    def add(self, pid, parent, exe, args, spaces, net="net:[1]", space="pid:[1]", groups="0::/", sockets=()):
        p = self.root / str(pid)
        (p / "ns").mkdir(parents=True)
        (p / "fd").mkdir()
        (p / "net").mkdir()
        for link, to in (("exe", exe), ("cwd", "/"), ("ns/net", net), ("ns/pid", space)):
            (p / link).symlink_to(to)
        for i, inode in enumerate(sockets):
            (p / "fd" / str(i)).symlink_to(f"socket:[{inode}]")
        (p / "cmdline").write_text("\0".join(args) + "\0")
        (p / "cgroup").write_text(groups)
        (p / "stat").write_text(f"{pid} (a) b) S {parent} " + "0 " * 17 + "4200 0 0")
        (p / "status").write_text(f"Name:\tx\nPPid:\t{parent}\nNSpid:\t{spaces}\n")
        return p


@linux  # the order of an address's bytes in the table
def test_a_program_in_another_container_and_a_copy_started_from_outside(tmp_path):
    proc, inside = Proc(tmp_path), {"net": "net:[2]", "space": "pid:[2]", "groups": SCOPE}
    proc.add(5, 1, "/usr/bin/containerd-shim-runc-v2", ["shim", "-id", ID], "5")
    init = proc.add(10, 5, "/sbin/docker-init", ["/sbin/docker-init", "--", "nav"], "10 1", **inside)
    proc.add(11, 10, "/opt/nav", ["nav", "-x"], "11 6", sockets=[77], **inside)
    proc.add(12, 5, "/opt/nav", ["nav", "-x"], "12 9", sockets=[78], **inside)
    (init / "net/fib_trie").write_text(
        "  |-- 172.18.0.0\n     /16 link UNICAST\n  |-- 172.18.0.3\n     /32 host LOCAL\n"
    )
    row = "  1: 00000000:{:04X} 00000000:0000 07 0:0 00:0 0 {} 0 {} 2 0 0\n"
    (init / "net/udp").write_text("head\n" + row.format(7411, 0, 77) + row.format(7413, 0, 78))
    real, copy = (owner("172.18.0.3", port, tmp_path, local=False) for port in (7411, 7413))
    assert real == {
        "uid": 0,
        "program": "/opt/nav",
        "command": "/opt/nav -x",
        "container_id": ID,
        "unit": "no systemd unit",
        "parent": "/sbin/docker-init -- nav",
        "parent_program": "/sbin/docker-init",
        "started": 4200,
    }
    assert copy == real | {"parent": "container runtime", "parent_program": "container runtime"}
    assert owner("172.18.0.4", 7411, tmp_path, local=False) == {}


def test_what_started_a_program(tmp_path):
    proc = Proc(tmp_path)
    proc.add(1, 0, "/usr/lib/systemd/systemd", ["/sbin/init", "--deserialize", "52"], "1")
    proc.add(20, 1, "/opt/nav", ["nav"], "20")
    proc.add(30, 1, "/usr/bin/bash", ["-bash"], "30")
    proc.add(31, 30, "/opt/nav", ["nav"], "31")
    main = proc.add(40, 0, "/opt/nav", ["nav"], "40 1", space="pid:[2]")
    assert process._parent(tmp_path / "20")["parent"] == "/usr/lib/systemd/systemd"
    assert process._parent(tmp_path / "31")["parent"] == "/usr/bin/bash"
    assert process._parent(main)["parent"] == "container start"
