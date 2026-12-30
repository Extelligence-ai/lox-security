"""Finds the owner of a real socket, on Linux only: the kernel's tables are what is being read."""

import os
import socket
import subprocess
import sys

import pytest
from lox_command_watch.process import describe, owner

linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="reads /proc")


@linux
def test_owner_of_a_socket_of_another_process():
    code = "import socket,sys; s=socket.socket(2,2); s.bind(('127.0.0.1',0)); print(s.getsockname()[1],flush=True); sys.stdin.read()"
    child = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        uid, program = owner("127.0.0.1", int(child.stdout.readline()))
        assert uid == os.getuid() and program == f"{os.path.realpath(sys.executable)} -c"
    finally:
        child.communicate("")


@linux
def test_no_such_socket():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    assert owner("127.0.0.1", port) is None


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
    assert describe(exe, [a.encode() for a in args] + [b""], "/home/r") == program
