"""Where each DDS program announces itself from, and whether it said goodbye. Listens only; sends nothing.

ROS 2's Python client gives a publisher's endpoint ID but not its address. Every DDS program announces itself to the
network by multicast (OMG DDSI-RTPS, "SPDP"), in the clear even with DDS security on. The first 12 bytes of the
endpoint ID are the program's ID in those announcements. The sender's address comes from the network, not from the
program, so it is harder to forge than a name; the format has no signature, so it is not proof.
"""

from __future__ import annotations

import array
import fcntl
import functools
import ipaddress
import pathlib
import queue
import socket
import struct
import threading
import time
from dataclasses import dataclass, field

from .process import NO_COMPOSE, NO_CONTAINER, owner

GROUP = "239.255.0.1"
LOCAL = "local"  # one of this machine's own addresses
MAX_PROGRAMS = 1000
MAX_PACKETS = 500  # per look, so that a flood cannot stop the watcher
MAX_WAITING, MAX_TRIES = 200, 5
_ANNOUNCER = bytes.fromhex("000100c2")  # the writer of participant announcements
_DATA, _END, _STATUS_INFO = 0x15, 1, 0x71


@dataclass
class Origin:
    """What the network showed about one DDS program."""

    where: set = field(default_factory=set)  # sender addresses, with this machine's own written as LOCAL
    network: str | None = None  # the container network the address belongs to, if we can tell
    goodbye: bool = False  # it announced that it was leaving
    heard: float | None = None  # when it last announced that it is there (monotonic)
    # The rest only for programs on this machine, also in containers. None: we could not see it.
    uid: int | None = None
    program: str | None = None  # its file
    command: str | None = None  # with all arguments; these can hold secrets, so they are kept off the network
    unit: str | None = None  # systemd's
    parent: str | None = None  # what started it, with all arguments, and in words that can be shown
    parent_program: str | None = None
    container_id: str | None = None
    container: str | None = None  # its name
    images: tuple | None = None
    compose: str | None = None  # project/service
    started: int | None = None  # when, in the kernel's clock ticks
    pending: set = field(default_factory=set)  # sender addresses that are being looked up
    tries: int = 0

    def words(self):
        """Where it comes from, for a person."""
        if not self.where:
            return "an unknown address"
        text = " and ".join("this machine" if w == LOCAL else w for w in sorted(self.where))
        about = [f"program {self.program}"] if self.program else []
        about += [f"user {self.uid}"] if self.uid is not None else []
        if self.contained:
            made = f" of compose service {self.compose}" if self.compose not in (None, NO_COMPOSE) else ""
            about.append(f"container {self.container or self.container_id[:12]}{made}")
        elif self.container_id and self.unit:
            about.append(self.unit)
        about += [f"started by {self.parent_program}"] if self.parent_program else []
        return text + (f" ({', '.join(about)})" if about else "")

    def record(self):
        """For everyone: without the command lines."""
        inside = {"id": self.container_id, "name": self.container, "compose": self.compose, "images": self.images}
        return {
            "addresses": sorted(self.where),
            "program": self.program,
            "uid": self.uid,
            "container": inside if self.contained else None,
            "unit": self.unit,
            "started_by": self.parent_program,
        }

    @property
    def contained(self):
        return self.container_id not in (None, NO_CONTAINER)

    @property
    def complete(self):
        return None not in (self.program, self.parent, self.container)


def parse(packet):
    """(program ID in hex, it is leaving) for a DDS program's announcement, else None. Input is not trusted."""
    try:
        if packet[:4] != b"RTPS":
            return None
        at = 20
        while at + 4 <= len(packet):
            kind, flags = packet[at], packet[at + 1]
            end = "<" if flags & 1 else ">"
            size = struct.unpack_from(end + "H", packet, at + 2)[0] or len(packet) - at - 4
            body, at = packet[at + 4 : at + 4 + size], at + 4 + size
            if kind == _DATA and body[8:12] == _ANNOUNCER:
                info = 0
                if flags & 2:  # inline parameters
                    p = 4 + struct.unpack_from(end + "H", body, 2)[0]
                    while (head := struct.unpack_from(end + "HH", body, p))[0] != _END:
                        if head[0] == _STATUS_INFO:
                            info = body[p + 7]
                        p += 4 + head[1]
                return packet[8:20].hex(), bool(info & 3)  # disposed or unregistered
    except (struct.error, IndexError):
        pass
    return None


class Discovery:
    """Keeps the origin of each DDS program heard on one ROS domain."""

    def __init__(self, domain, docker=None):
        self.programs, self.error, self.sock = {}, None, None
        self.joined, self.next_join = set(), 0.0
        self.docker, self.waiting = docker, queue.Queue(MAX_WAITING)
        threading.Thread(target=self._work, daemon=True).start()
        try:
            port = 7400 + 250 * int(domain or 0)
            self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.sock.bind((GROUP, port))
            self._join()
            self.sock.setblocking(False)
        except (OSError, ValueError, OverflowError) as exc:
            self.sock = None
            self.error = f"cannot listen for DDS announcements: {exc}"

    def _join(self):
        """On every interface, also on those that came up after us: at boot the network can be later."""
        self.next_join = time.monotonic() + 5.0
        now = {index for index, _ in socket.if_nameindex()}
        self.joined &= now
        for index in now - self.joined:
            try:
                member = struct.pack("4s4si", socket.inet_aton(GROUP), bytes(4), index)
                self.sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, member)
                self.joined.add(index)
            except OSError:
                continue  # this interface cannot do multicast, or not yet
        self.error = None if self.joined else "no network interface can receive multicast"

    def look(self):
        """Take in what has arrived since the last look."""
        if self.sock and time.monotonic() >= self.next_join:
            self._join()
        for _ in range(0 if self.error else MAX_PACKETS):
            try:
                packet, (address, port) = self.sock.recvfrom(65535)
            except OSError:  # nothing more, or a network error that the next look will meet again
                return
            self.heard(packet, address, port)

    def heard(self, packet, address, port):
        found = parse(packet)
        if found is None:
            return
        program, leaving = found
        origin = self.programs.pop(program, None) or Origin()
        self.programs[program] = origin  # now the newest
        if len(self.programs) > MAX_PROGRAMS:
            del self.programs[next(iter(self.programs))]
        origin.goodbye = leaving
        if not leaving:
            origin.heard = time.monotonic()
        where = LOCAL if is_local(address) else address
        if where not in origin.where and len(origin.where) < 16:
            origin.where.add(where)
            if where != LOCAL:
                origin.network = container_network(address)
        if not (origin.complete or leaving or address in origin.pending) and origin.tries < MAX_TRIES:
            origin.pending.add(address)
            origin.tries += 1
            try:  # not here: looking through every process and asking Docker cost time
                self.waiting.put_nowait((origin, address, port, where == LOCAL))
            except queue.Full:
                origin.pending.discard(address)

    def _work(self):
        while True:
            origin, address, *at = self.waiting.get()
            try:
                self._examine(origin, address, *at)
            except Exception:  # what is missing stays None, and is reported as not seen
                origin.container = None
            origin.pending.discard(address)

    def _examine(self, origin, address, port, local):
        for name, value in owner(address, port, local=local).items():
            setattr(origin, name, value)
        if origin.container_id is None and not local and self.docker:
            origin.container_id = self.docker.at(address)
        if origin.container_id == NO_CONTAINER:
            origin.container, origin.images, origin.compose = NO_CONTAINER, (NO_CONTAINER,), NO_CONTAINER
        elif origin.container_id and self.docker and (found := self.docker.about(origin.container_id)):
            origin.images, origin.compose = found["images"], found["compose"] or NO_COMPOSE
            origin.container = found["name"]

    def sight(self):
        """What the watcher can look up here, for the status."""
        tried = [o for o in list(self.programs.values()) if o.tries and not o.pending]
        return {
            "processes": "seen" if any(o.program for o in tried) else "not seen" if tried else "nothing to look up yet",
            "containers": "not asked" if not self.docker else self.docker.error or "seen",
        }

    def origin(self, gid):
        return self.programs.get(gid[:24])


def is_local(address):
    """Only an address of this machine can be bound."""
    if address.startswith("127."):
        return True
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.bind((address, 0))
            return True
        except OSError:
            return False


def container_network(address):
    """The container network this address is on, as far as this machine can tell; None for an ordinary network.

    Containers can swap addresses when they restart, machines with their own address normally do not.
    """
    ip = ipaddress.ip_address(address)
    for name, network in _networks():
        if ip in network:
            return str(network) if _for_containers(name) else None
    return None


def _networks(table="/proc/net/route"):
    """(interface, network) for each directly attached network, smallest first."""
    found = []
    try:
        lines = pathlib.Path(table).read_text().splitlines()[1:]
    except OSError:
        return found
    for line in lines:
        name, to, gateway, _, _, _, _, mask, *_ = line.split()
        if int(gateway, 16) == 0 and int(mask, 16):
            to, mask = (socket.inet_ntoa(struct.pack("=I", int(x, 16))) for x in (to, mask))
            found.append((name, ipaddress.ip_network(f"{to}/{mask}")))
    return sorted(found, key=lambda x: -x[1].prefixlen)


def _for_containers(name):
    """True inside a container on a bridge network, and for a bridge on the host that has only containers on it."""
    if _driver(name) == "veth":
        return True
    ports = pathlib.Path("/sys/class/net", name, "brif")
    if not ports.is_dir():
        return False
    ports = [p.name for p in ports.iterdir()]
    return bool(ports) and all(_driver(p) == "veth" for p in ports)


@functools.lru_cache(maxsize=256)
def _driver(name):
    """The kernel driver of an interface, as `ethtool -i` shows it."""
    info = array.array("B", struct.pack("=I", 3).ljust(196, b"\0"))  # ETHTOOL_GDRVINFO
    request = struct.pack("16sP", name.encode()[:15], info.buffer_info()[0]).ljust(40, b"\0")
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            fcntl.ioctl(s, 0x8946, request)  # SIOCETHTOOL
    except OSError:
        return ""
    return info.tobytes()[4:36].split(b"\0")[0].decode("ascii", "replace")
