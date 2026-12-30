"""The owner's approved list: read it strictly, and propose one without approving it."""

from __future__ import annotations

import ipaddress
import json
import math
import re
from dataclasses import dataclass

import yaml

from .identity import valid

DEFAULTS = {
    "poll_s": 0.1,  # how often the ROS graph is read
    "clear_after_s": 5.0,  # gone this long before a finding closes
    "name_grace_s": 2.0,  # a new endpoint's node name can arrive after the endpoint
    "restart_grace_s": 30.0,  # must exceed the DDS lease (20 s by default in Fast DDS)
    "restart_window_s": 60.0,  # an approved name that comes back later than this is reported, with low confidence
    "origin_grace_s": 10.0,  # a program's announcement can arrive after its endpoint; they come every 3 to 8 s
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


@dataclass(frozen=True)
class Allowed:
    """Where an approved publisher may come from. None means that the owner did not say."""

    addresses: tuple | None = None  # "local" and networks
    program: str | None = None
    uid: int | None = None

    def refuse(self, origin):
        """(what is wrong, why that is uncertain), or None if this origin is approved."""
        if not origin or not origin.where:
            return "without showing which address it comes from", "its announcements may have been lost"
        if self.addresses is not None and not any(self._covers(w) for w in origin.where):
            return f"from {origin.words()}, which is not where it was approved", ""
        for name, wanted, got in (("program", self.program, origin.program), ("user", self.uid, origin.uid)):
            if wanted is not None and got is None:
                return (
                    f"from {origin.words()}, whose {name} cannot be seen",
                    f"the watcher could not look up the {name}",
                )
            if wanted is not None and got != wanted:
                return f"from {origin.words()}, but {name} {wanted} was approved", ""
        return None

    def _covers(self, where):
        if where == "local":
            return "local" in self.addresses
        return any(a != "local" and ipaddress.ip_address(where) in a for a in self.addresses)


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
    _keys(raw, ("address", "program", "uid"), where)
    _need(raw, f"{where}: say at least one of address, program and uid")
    addresses = raw.get("address")
    if addresses is not None:
        listed = addresses if isinstance(addresses, list) else [addresses]
        _need(listed and all(isinstance(a, str) for a in listed), f"{where}: address must be text or a list of text")
        try:
            addresses = tuple(a if a == "local" else ipaddress.IPv4Network(a) for a in listed)
        except ValueError as exc:
            raise PolicyError(f"{where}: address must be local, an IPv4 address or a network: {exc}") from exc
    program, uid = raw.get("program"), raw.get("uid")
    _need(program is None or (isinstance(program, str) and program.strip()), f"{where}: program must be text")
    _need(uid is None or (type(uid) is int and uid >= 0), f"{where}: uid must be a user number")
    return Allowed(addresses, program, uid)


def parse_policy(raw) -> Policy:
    _keys(raw, ("robot", "approved_by", "topics", "motion", "settings"), "approved list")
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
    settings = raw.get("settings") or {}
    _keys(settings, DEFAULTS, "settings")
    for key, value in settings.items():
        _need(type(value) in (int, float) and math.isfinite(value) and value > 0, f"settings: {key} must be above 0")
    return Policy(
        raw["robot"].strip(), raw["approved_by"].strip(), topics, motion, {**DEFAULTS, **settings}, origins, identities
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
    addresses, notes = set(), []
    for o in found:
        for where in o.where:
            if where == "local" or not o.network:
                addresses.add(where)
            else:
                addresses.add(o.network)
                notes = [
                    f"      # a container at {where}. Its address can change, so its whole network is proposed; give it"
                ]
                notes += ["      # a fixed address and put that here, or any container on that network can pass for it"]
    lines = [*notes, "      origin:", f"        address: {json.dumps(sorted(addresses))}"]
    if addresses == {"local"}:  # "local" is this machine
        programs, uids = {o.program for o in found}, {o.uid for o in found}
        if len(programs) == 1 and None not in programs:
            lines.append(f"        program: {json.dumps(programs.pop())}")
        if len(uids) == 1 and None not in uids:
            lines.append(f"        uid: {uids.pop()}")
    return lines


def _propose_identity(names):
    if len(names) != 1 or None in names:
        return ["      # used by programs with different keys, or without one: no identity proposed; find out why"]
    return [f"      identity: {json.dumps(names[0])}"]


def propose(robot, seen, motion_topic, origins=None, identities=None) -> str:
    """YAML for the owner to review. ``seen`` is topic -> {full node name: most seen at once}; ``origins`` is
    topic -> {full node name: [discovery.Origin]}; ``identities`` is topic -> {full node name: [enclave or key ID]}, only
    with ROS 2 security on."""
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
    if motion_topic:
        lines += ["motion:", f"  topic: {motion_topic}"]
    return "\n".join(lines) + "\n"
