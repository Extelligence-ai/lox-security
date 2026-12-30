"""Which program on this machine sent a packet, and who started it: from the kernel's own tables, not from what the
program says."""

from __future__ import annotations

import os
import pathlib
import re
import shlex
import socket
import struct

# These run someone else's file, which is what identifies the program.
_INTERPRETER = re.compile(r"(python|perl|ruby|node|bash|dash|sh|lua)[0-9.]*\Z")
_CONTAINER = re.compile(r"(?:^|[/-])([0-9a-f]{64})(?:\.scope)?(?=/|\Z)")
_RUNTIME = re.compile(r"(containerd-shim.*|conmon|runc|crun)\Z")
_LAUNCH_FILE = re.compile(r"/tmp/launch_params_\w+")  # noqa: S108 - ROS 2's launch makes a new one at each start
MAX_COMMAND = 2000
CONTAINER_START, RUNTIME = "container start", "container runtime"
NO_CONTAINER, NO_COMPOSE = "no container", "started without compose"
NO_UNIT, LOGIN = "no systemd unit", "a login session"


def owner(address, port, proc="/proc", local=True):
    """What is known about the socket that uses this address and port: {"uid", "program", "command", "parent",
    "parent_program", "unit", "container_id"}, or {} if there is none. With ``local`` false the address is another
    network namespace's, such as a container's.

    The user number of a local program needs no rights. The rest needs the same process namespace, and the same user or
    CAP_SYS_PTRACE.
    """
    proc = pathlib.Path(proc)
    table = proc if local else _namespace(address, proc)
    found = {}
    wanted = struct.unpack("=I", socket.inet_aton(address))[0]
    try:
        lines = (table / "net/udp").read_text().splitlines()[1:] if table else []
    except OSError:
        return {}
    for line in lines:
        part = line.split()
        at, at_port = (int(x, 16) for x in part[1].split(":"))
        if at_port == port and at in (wanted, 0):
            found[at] = int(part[7]), part[9]
    if not found:
        return {}
    uid, inode = found.get(wanted) or found[0]
    pid = _holder(f"socket:[{inode}]", proc)
    return {"uid": uid, **(_about(pid) if pid else {})}


def _processes(proc):
    return (p for p in proc.iterdir() if p.name.isdigit())


def _namespace(address, proc):
    """A process in the network namespace that has this address, or None if it cannot be seen."""
    seen = set()
    for pid in _processes(proc):
        try:
            space = os.readlink(pid / "ns/net")
            if space in seen:
                continue
            table = (pid / "net/fib_trie").read_text()
            seen.add(space)
        except OSError:
            continue
        # "|-- ADDRESS" and on the next line its kind; LOCAL means that the namespace has it itself.
        if re.search(rf"-- {re.escape(address)}\n\s+/32 host LOCAL", table):
            return pid
    return None


def _holder(link, proc):
    for pid in _processes(proc):
        try:
            if any(os.readlink(fd) == link for fd in os.scandir(pid / "fd")):
                return pid
        except OSError:
            continue  # not ours to look at, or gone
    return None


def _about(pid):
    try:
        exe, args = os.readlink(pid / "exe"), _args(pid)
        found = {"program": describe(exe, args, os.readlink(pid / "cwd")), "command": command(exe, args)}
        found.update(_group((pid / "cgroup").read_text()))
        found.update(_parent(pid))
        found["started"] = started(pid)
        return found
    except OSError:
        return {}


def started(pid):
    """When a process was started, in the kernel's clock ticks since boot."""
    try:
        return int((pathlib.Path(pid) / "stat").read_text().rsplit(")", 1)[1].split()[19])
    except (OSError, IndexError, ValueError):
        return None


def _args(pid):
    return [a.decode("utf-8", "replace") for a in (pid / "cmdline").read_bytes().rstrip(b"\0").split(b"\0")]


def _group(text):
    """The container and the systemd unit, from the process's control groups."""
    container, unit = NO_CONTAINER, NO_UNIT
    for line in text.splitlines():
        path = line.split(":", 2)[-1]
        if inside := _CONTAINER.search(path):
            container, path = inside[1], path[inside.end() :]
        if named := re.findall(r"[^/]+\.(?:service|scope)(?=/|\Z)", path):
            # A login's scope has a new number each time.
            unit = LOGIN if re.match(r"session-\w+\.scope", named[-1]) else named[-1]
    return {"container_id": container, "unit": unit}


def _parent(pid):
    """What started it. ``parent`` has all arguments, ``parent_program`` is for showing."""
    status = dict(x.split(":", 1) for x in (pid / "status").read_text().splitlines() if ":" in x)
    first = status.get("NSpid", "").split()[-1:] == ["1"]
    above = pid.with_name(status["PPid"].strip())
    try:
        if above.name == "0" or os.readlink(above / "ns/pid") != os.readlink(pid / "ns/pid"):
            started = CONTAINER_START if first else RUNTIME  # such as `docker exec`
            return {"parent": started, "parent_program": started}
        exe = os.readlink(above / "exe").removesuffix(" (deleted)")
        name = os.path.basename(exe)
        if _RUNTIME.match(name):  # its arguments have the container's ID
            started = CONTAINER_START if first else RUNTIME
            return {"parent": started, "parent_program": started}
        args = _args(above)
        shown = describe(exe, args, os.readlink(above / "cwd"))
        # systemd gets other arguments when it is updated
        return {"parent": exe if name == "systemd" else command(exe, args), "parent_program": shown}
    except OSError:
        # In a container of its own we can see that the parent is outside even without the rights to look at it.
        spaces = status.get("NSpid", "").split()
        if first and len(spaces) > 1:
            return {"parent": CONTAINER_START, "parent_program": CONTAINER_START}
        return {"parent": None, "parent_program": None}


def command(exe, args):
    """The whole command line, without what ROS 2 itself changes at each start."""
    text = shlex.join([exe.removesuffix(" (deleted)"), *args[1:]])
    return _LAUNCH_FILE.sub("*", text)[:MAX_COMMAND]


def describe(exe, args, cwd):
    """The program file, and for an interpreter also what it runs. Arguments that change at each start are left out."""
    exe = exe.removesuffix(" (deleted)")  # replaced by an update while running
    if not _INTERPRETER.match(os.path.basename(exe)):
        return exe
    args = [a for a in args[1:] if a]
    for i, arg in enumerate(args):
        if arg in ("-m", "-c"):
            return f"{exe} {arg} {args[i + 1] if arg == '-m' and i + 1 < len(args) else ''}".rstrip()
        if not arg.startswith("-"):
            return f"{exe} {os.path.normpath(os.path.join(cwd, arg))}"
    return exe
