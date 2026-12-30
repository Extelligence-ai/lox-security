"""The owner's approved list: read it strictly, and propose one without approving it."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass

import yaml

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


def parse_policy(raw) -> Policy:
    _keys(raw, ("robot", "approved_by", "topics", "motion", "settings"), "approved list")
    for key in ("robot", "approved_by"):
        _need(
            isinstance(raw.get(key), str) and raw[key].strip(),
            f"{key} is empty" + (": review the list, then put your name there" if key == "approved_by" else ""),
        )
    _need(isinstance(raw.get("topics"), dict) and raw["topics"], "topics: list at least one command topic")
    topics = {}
    for topic, entries in raw["topics"].items():
        approved = topics[_full_name(topic, "topics")] = {}
        _need(isinstance(entries, list), f"{topic}: must be a list (use [] for nobody)")
        for entry in entries:
            _keys(entry, ("node", "count"), topic)
            node, count = _full_name(entry.get("node"), topic), entry.get("count", 1)
            _need(type(count) is int and count > 0, f"{topic} {node}: count must be a whole number above 0")
            _need(node not in approved, f"{topic}: {node} is listed twice")
            approved[node] = count
    motion = None
    if raw.get("motion") is not None:
        _keys(raw["motion"], ("topic",), "motion")
        motion = _full_name(raw["motion"].get("topic"), "motion")
    settings = raw.get("settings") or {}
    _keys(settings, DEFAULTS, "settings")
    for key, value in settings.items():
        _need(type(value) in (int, float) and math.isfinite(value) and value > 0, f"settings: {key} must be above 0")
    return Policy(raw["robot"].strip(), raw["approved_by"].strip(), topics, motion, {**DEFAULTS, **settings})


def load_policy(path) -> Policy:
    try:
        with open(path, encoding="utf-8") as f:
            return parse_policy(yaml.safe_load(f))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise PolicyError(f"cannot read {path}: {exc}") from exc
    except PolicyError as exc:
        raise PolicyError(f"{path}: {exc}") from exc


def propose(robot, seen, motion_topic) -> str:
    """YAML for the owner to review. ``seen`` is topic -> {full node name: most seen at once}."""
    lines = [
        "# PROPOSED by `learn`. This is what was publishing while it listened, not what should be.",
        "# If an intruder was present, it is in this list. Delete anything you do not recognise,",
        "# then put your name in approved_by. The watcher will not start until you do.",
        "# Node names can be forged: this list detects the unexpected, it does not prove identity.",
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
        if len(nodes) > len(good):
            lines.append(f"  # {len(nodes) - len(good)} publisher(s) on {topic} had no valid node name; left out")
    if motion_topic:
        lines += ["motion:", f"  topic: {motion_topic}"]
    return "\n".join(lines) + "\n"
