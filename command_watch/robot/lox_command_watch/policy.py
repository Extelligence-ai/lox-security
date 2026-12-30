"""The owner's approved list: read it strictly, and propose one without approving it."""

from __future__ import annotations

import ipaddress
import json
import math
import re
from dataclasses import dataclass, field

import yaml

from .identity import valid
from .process import LOGIN, NO_COMPOSE, NO_CONTAINER, NO_UNIT, RUNTIME

DEFAULTS = {
    "poll_s": 0.1,  # how often the ROS graph is read
    "clear_after_s": 5.0,  # gone this long before a finding closes
    "name_grace_s": 2.0,  # a new endpoint's node name can arrive after the endpoint
    "restart_grace_s": 30.0,  # must exceed the DDS lease (20 s by default in Fast DDS)
    "restart_window_s": 60.0,  # an approved name that comes back later than this is reported, with low confidence
    "origin_grace_s": 10.0,  # a program's announcement can arrive after its endpoint; they come every 3 to 8 s
    "shared_key_s": 5.0,  # two programs with one key ran together for this long: not a restart
    "settle_s": 3.0,  # publishers found this soon after the watcher's start were there before it
    "blind_after_s": 10.0,  # no listener on a command topic for this long
    "odometry_stale_s": 2.0,
    "linear_mps": 0.02,  # at or above either speed the robot counts as moving
    "angular_radps": 0.05,
}
_NAME = re.compile(r"(/[A-Za-z_][A-Za-z0-9_]*)+\Z")


class PolicyError(ValueError):
    """The approved list cannot be used; the watcher must not start."""


@dataclass(frozen=True)
class Policy:
    robot: str
    approved_by: str
    topics: dict  # topic -> {full node name: publishers allowed at once}
    motion_topic: str | None
    settings: dict
    origins: dict  # topic -> {full node name: Allowed}, only for names whose origin the owner approved
    identities: dict  # topic -> {full node name: enclave path or key ID}, the same for keys
    holders: dict = field(default_factory=dict)  # enclave path or key ID -> programs that may hold its key at once


@dataclass(frozen=True)
class Allowed:
    """Where an approved publisher may come from. None means that the owner did not say."""

    addresses: tuple | None = None  # "local" and networks
    program: str | None = None
    uid: int | None = None
    container: str | None = None  # its name
    compose: str | None = None  # project/service
    image: str | None = None  # sha256:...
    unit: str | None = None
    parent: str | None = None  # * stands for any text in these two
    command: str | None = None

    @property
    def needs_docker(self):
        return any((self.container, self.compose, self.image))

    def refuse(self, origin):
        """(what is wrong, why that is uncertain), or None if this origin is approved."""
        if not origin or not origin.where:
            return "without showing which address it comes from", "its announcements may have been lost"
        if self.addresses is not None and not any(self._covers(w) for w in origin.where):
            return f"from {origin.words()}, which is not where it was approved", ""
        for name, wanted, got in (
            ("program", self.program, origin.program),
            ("user", self.uid, origin.uid),
            ("compose service", self.compose, origin.compose),
            ("container", self.container, origin.container),
            ("image", self.image, origin.images),
            ("systemd unit", self.unit, origin.unit),
            ("parent process", self.parent, origin.parent),
            ("command line", self.command, origin.command),
        ):
            if wanted is not None and got is None:
                return (
                    f"from {origin.words()}, whose {name} cannot be seen",
                    f"the watcher could not look up the {name}",
                )
            if wanted is None:
                continue
            if name in ("parent process", "command line"):  # these can hold secrets
                if not _like(wanted, got):
                    return f"from {origin.words()}, whose {name} is not the approved one", ""
            elif got != wanted and not (name == "image" and wanted in got):
                return f"from {origin.words()}, but {name} {wanted} was approved", ""
        return None

    def _covers(self, where):
        if where == "local":
            return "local" in self.addresses
        return any(a != "local" and ipaddress.ip_address(where) in a for a in self.addresses)


def _like(pattern, text):
    return re.fullmatch(".*".join(map(re.escape, pattern.split("*"))), text, re.S) is not None


def _need(ok, message):
    if not ok:
        raise PolicyError(message)


def _keys(value, allowed, where):
    _need(isinstance(value, dict), f"{where} must be a mapping")
    extra = set(value) - set(allowed)
    _need(not extra, f"{where}: unknown key(s) {sorted(map(str, extra))}")


def _full_name(value, where):
    _need(isinstance(value, str) and _NAME.match(value), f"{where}: {value!r} is not a full ROS name like /cmd_vel")
    return value


def _origin(raw, where):
    texts = ("program", "container", "compose", "image", "unit", "parent", "command")
    _keys(raw, ("address", "uid", *texts), where)
    _need(raw, f"{where}: say at least one of address, uid, {', '.join(texts)}")
    addresses = raw.get("address")
    if addresses is not None:
        listed = addresses if isinstance(addresses, list) else [addresses]
        _need(listed and all(isinstance(a, str) for a in listed), f"{where}: address must be text or a list of text")
        try:
            addresses = tuple(a if a == "local" else ipaddress.IPv4Network(a) for a in listed)
        except ValueError as exc:
            raise PolicyError(f"{where}: address must be local, an IPv4 address or a network: {exc}") from exc
    uid, said = raw.get("uid"), {t: raw.get(t) for t in texts}
    for name, value in said.items():
        _need(value is None or (isinstance(value, str) and value.strip()), f"{where}: {name} must be text")
    _need(uid is None or (type(uid) is int and uid >= 0), f"{where}: uid must be a user number")
    if said["image"]:  # also as a release writes it, name@sha256:...
        said["image"] = said["image"].split("@")[-1]
        _need(re.fullmatch(r"sha256:[0-9a-f]{64}", said["image"]), f"{where}: image must be a digest, sha256:...")
    return Allowed(addresses, uid=uid, **said)


def parse_policy(raw) -> Policy:
    _keys(raw, ("robot", "approved_by", "topics", "motion", "settings", "holders"), "approved list")
    for key in ("robot", "approved_by"):
        _need(
            isinstance(raw.get(key), str) and raw[key].strip(),
            f"{key} is empty" + (": review the list, then put your name there" if key == "approved_by" else ""),
        )
    _need(isinstance(raw.get("topics"), dict) and raw["topics"], "topics: list at least one command topic")
    topics, origins, identities = {}, {}, {}
    for topic, entries in raw["topics"].items():
        approved = topics[_full_name(topic, "topics")] = {}
        _need(isinstance(entries, list), f"{topic}: must be a list (use [] for nobody)")
        for entry in entries:
            _keys(entry, ("node", "count", "origin", "identity"), topic)
            node, count = _full_name(entry.get("node"), topic), entry.get("count", 1)
            _need(type(count) is int and count > 0, f"{topic} {node}: count must be a whole number above 0")
            _need(node not in approved, f"{topic}: {node} is listed twice")
            approved[node] = count
            if entry.get("origin") is not None:
                origins.setdefault(topic, {})[node] = _origin(entry["origin"], f"{topic} {node} origin")
            identity = entry.get("identity")
            if identity is not None:
                _need(
                    isinstance(identity, str) and valid(identity),
                    f"{topic} {node}: identity must be the path of an enclave, like /nav, or a key ID from `learn`",
                )
                identities.setdefault(topic, {})[node] = identity
    motion = None
    if raw.get("motion") is not None:
        _keys(raw["motion"], ("topic",), "motion")
        motion = _full_name(raw["motion"].get("topic"), "motion")
    holders = raw.get("holders") or {}
    _need(isinstance(holders, dict), "holders must be a mapping")
    for identity, count in holders.items():
        _need(
            isinstance(identity, str) and valid(identity),
            f"holders: {identity!r} is not the path of an enclave, like /nav, or a key ID from `learn`",
        )
        _need(type(count) is int and count > 0, f"holders {identity}: must be a whole number above 0")
    settings = raw.get("settings") or {}
    _keys(settings, DEFAULTS, "settings")
    for key, value in settings.items():
        _need(type(value) in (int, float) and math.isfinite(value) and value > 0, f"settings: {key} must be above 0")
    return Policy(
        raw["robot"].strip(),
        raw["approved_by"].strip(),
        topics,
        motion,
        {**DEFAULTS, **settings},
        origins,
        identities,
        holders,
    )


def load_policy(path) -> Policy:
    try:
        with open(path, encoding="utf-8") as f:
            return parse_policy(yaml.safe_load(f))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise PolicyError(f"cannot read {path}: {exc}") from exc
    except PolicyError as exc:
        raise PolicyError(f"{path}: {exc}") from exc


def _propose_origin(found):
    """The origin lines for one node. ``found`` is every discovery.Origin seen under its name."""
    found = [o for o in found if o.where]
    if not found:
        return ["      # its address was not seen: no origin to check"]
    addresses, notes, extra = set(), [], _propose_start(found)
    for o in found:
        for where in o.where:
            if where == "local" or not o.network:
                addresses.add(where)
            else:
                addresses.add(o.network)
                notes = [f"      # a container at {where}. Its address can change, so its whole network is proposed"]
                if not any(x.startswith(("compose:", "container:")) for x in extra):
                    notes[0] += "; give it"
                    notes += [
                        "      # a fixed address and put that here, or any container on that network can pass for it"
                    ]
    lines = [*notes, "      origin:", f"        address: {json.dumps(sorted(addresses))}"]
    return lines + [f"        {x}" for x in extra]


def _propose_start(found):
    """What is the same for all of them, of how the program was started."""

    def one(name):
        values = {getattr(o, name) for o in found}
        return None if len(values) > 1 else values.pop()

    lines = [f"program: {json.dumps(p)}"] if (p := one("program")) else []
    lines += [f"uid: {u}"] if (u := one("uid")) is not None else []
    container, compose, images = one("container"), one("compose"), one("images")
    if compose not in (None, NO_COMPOSE, NO_CONTAINER):
        lines.append(f"compose: {json.dumps(compose)}")
    elif container not in (None, NO_CONTAINER):
        lines.append(f"container: {json.dumps(container)}  # its name; Docker makes up a new one if you give none")
    if images and container != NO_CONTAINER:
        lines.append(f"image: {json.dumps(images[0])}")
    if (unit := one("unit")) not in (None, NO_UNIT, LOGIN):
        lines.append(f"unit: {json.dumps(unit)}")
    parent = one("parent")
    if unit == LOGIN or parent == RUNTIME:
        lines.append("# started by hand: a copy that somebody else starts by hand looks the same")
    if parent:
        lines.append(f"parent: {json.dumps(parent)}")
    if text := one("command"):
        lines.append(f"command: {json.dumps(text)}  # * stands for any text")
    return lines


def _propose_identity(names):
    if len(names) != 1 or None in names:
        return ["      # used by programs with different keys, or without one: no identity proposed; find out why"]
    return [f"      identity: {json.dumps(names[0])}"]


def propose(robot, seen, motion_topic, origins=None, identities=None, holders=None) -> str:
    """YAML for the owner to review. ``seen`` is topic -> {full node name: most seen at once}; ``origins`` is
    topic -> {full node name: [discovery.Origin]}; ``identities`` is topic -> {full node name: [enclave or key ID]}, only
    with ROS 2 security on; ``holders`` is enclave or key ID -> programs that held its key at once."""
    lines = [
        "# PROPOSED by `learn`. This is what was publishing while it listened, not what should be.",
        "# If an intruder was present, it is in this list. Delete anything you do not recognise,",
        "# then put your name in approved_by. The watcher will not start until you do.",
        "# Node names can be forged: "
        + (
            "this list detects the unexpected, it does not prove identity."
            if identities is None
            else "the key in `identity` is what is proven."
        ),
        f"robot: {json.dumps(robot)}",
        'approved_by: ""',
        "topics:",
    ]
    for topic, nodes in seen.items():
        good = {n: c for n, c in sorted(nodes.items()) if _NAME.match(n)}
        lines.append(f"  {topic}:" + ("" if good else " []  # nobody was publishing"))
        for node, count in good.items():
            note = f"  # {count} at once: check that is right, a restart also looks like this" if count > 1 else ""
            lines += [f"    - node: {node}", f"      count: {count}{note}"]
            if origins is not None:
                lines += _propose_origin(origins.get(topic, {}).get(node, []))
            if identities is not None:
                lines += _propose_identity(identities.get(topic, {}).get(node, []))
        if len(nodes) > len(good):
            lines.append(f"  # {len(nodes) - len(good)} publisher(s) on {topic} had no valid node name; left out")
    if holders:
        lines.append("holders:  # how many programs may hold each key at once; one more may have a copy of it")
        for identity, count in sorted(holders.items()):
            note = "  # shared: the key cannot tell these apart, better give each its own enclave" if count > 1 else ""
            lines.append(f"  {json.dumps(identity)}: {count}{note}")
    if motion_topic:
        lines += ["motion:", f"  topic: {motion_topic}"]
    return "\n".join(lines) + "\n"
