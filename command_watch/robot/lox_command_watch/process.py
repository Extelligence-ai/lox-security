"""Which program on this machine sent a packet: from the kernel's own tables, not from what the program says."""

from __future__ import annotations

import os
import pathlib
import re
import socket
import struct

# These run someone else's file, which is what identifies the program.
_INTERPRETER = re.compile(r"(python|perl|ruby|node|bash|dash|sh|lua)[0-9.]*\Z")


def owner(address, port, proc="/proc"):
    """(user number, program or None) of the socket that uses this local address and port; None if there is none.

    The user number needs no rights. The program needs the same process namespace, and the same user or
    CAP_SYS_PTRACE.
    """
    found = {}
    wanted = struct.unpack("=I", socket.inet_aton(address))[0]
    try:
        lines = pathlib.Path(proc, "net/udp").read_text().splitlines()[1:]
    except OSError:
        return None
    for line in lines:
        part = line.split()
        at, at_port = (int(x, 16) for x in part[1].split(":"))
        if at_port == port and at in (wanted, 0):
            found[at] = int(part[7]), part[9]
    if not found:
        return None
    uid, inode = found.get(wanted) or found[0]
    return uid, _program(inode, pathlib.Path(proc))


def _program(inode, proc):
    link = f"socket:[{inode}]"
    for pid in proc.iterdir():
        if not pid.name.isdigit():
            continue
        try:
            if any(os.readlink(fd) == link for fd in os.scandir(pid / "fd")):
                return describe(
                    os.readlink(pid / "exe"), (pid / "cmdline").read_bytes().split(b"\0"), os.readlink(pid / "cwd")
                )
        except OSError:
            continue  # not ours to look at, or gone
    return None


def describe(exe, args, cwd):
    """The program file, and for an interpreter also what it runs. Arguments that change at each start are left out."""
    exe = exe.removesuffix(" (deleted)")  # replaced by an update while running
    if not _INTERPRETER.match(os.path.basename(exe)):
        return exe
    args = [a.decode("utf-8", "replace") for a in args[1:] if a]
    for i, arg in enumerate(args):
        if arg in ("-m", "-c"):
            return f"{exe} {arg} {args[i + 1] if arg == '-m' and i + 1 < len(args) else ''}".rstrip()
        if not arg.startswith("-"):
            return f"{exe} {os.path.normpath(os.path.join(cwd, arg))}"
    return exe
