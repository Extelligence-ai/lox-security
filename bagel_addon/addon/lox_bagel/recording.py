"""Commands and motion around a moment, read from a recording by Bagel's own MCAP reader."""

from __future__ import annotations

import itertools
import math
import os
import re
from pathlib import Path

from mcap.reader import make_reader

MAX_FILES, MAX_DEPTH = 500, 4
MAX_ROWS = 20_000  # per topic
MAX_PARTS = 8  # bursts of commands or periods of movement listed
MOVING_MPS, MOVING_RADPS = 0.02, 0.05  # Lox Command Watch's own defaults
_TOPIC = re.compile(r"[A-Za-z0-9_/]+\Z")
_SPEED = {  # message type without its package folder -> where its Twist is
    "geometry_msgs/Twist": "",
    "geometry_msgs/TwistStamped": "twist.",
}
ODOMETRY = "nav_msgs/Odometry"


class RecordingError(ValueError):
    """The question cannot be answered from the recordings. The message is ours, so it is safe to show."""


class Recordings:
    def __init__(self, folder: Path | None):
        self.folder = folder

    def files(self):
        """(MCAP files, whether the search was cut short). Links are not followed."""
        found = []
        for at, folders, names in os.walk(self.folder):
            if len(Path(at).relative_to(self.folder).parts) >= MAX_DEPTH:
                folders.clear()
            folders.sort()
            for name in sorted(names):
                path = Path(at, name)
                if name.endswith(".mcap") and path.is_file() and not path.is_symlink():
                    if len(found) == MAX_FILES:
                        return found, True
                    found.append(path)
        return found, False

    def named(self, name: str) -> Path:
        """A recording by the name we listed. Anything outside the folder is refused."""
        try:
            path = (self.folder / name).resolve(strict=True)
        except (OSError, ValueError, RuntimeError):
            path = None
        if not path or not path.is_relative_to(self.folder) or not path.is_file() or path.suffix != ".mcap":
            raise RecordingError("no .mcap recording with that name is in the configured recordings folder")
        return path

    def covering(self, moment: float) -> tuple:
        """(best recording for this moment or None, notes)."""
        files, cut = self.files()
        notes = [f"only the first {MAX_FILES} recordings were searched"] if cut else []
        spans, unreadable = [], 0
        for path in files:
            span = _span(path)
            if span:
                spans.append((*span, path))
            else:
                unreadable += 1
        if unreadable:
            notes.append(f"{unreadable} recording(s) are damaged, empty or still being written and were skipped")
        inside = [s for s in spans if s[0] <= moment <= s[1]]
        # The one with most room on its shorter side shows most of what happened before and after.
        return max(inside, key=lambda s: min(moment - s[0], s[1] - moment))[2] if inside else None, notes


def _span(path):
    try:
        with open(path, "rb") as stream:
            facts = make_reader(stream).get_summary().statistics
        return (facts.message_start_time / 1e9, facts.message_end_time / 1e9) if facts.message_count else None
    except Exception:  # any malformed file: the reader has no single error type
        return None


def _pick(topics, wanted, asked, usual):
    """The topic to read: the one asked for, else the usual name, else the first of a known type."""
    known = {name: kind for name, kind in topics.items() if kind in wanted and _TOPIC.match(name)}
    if asked:
        return asked if asked in known else None
    return usual if usual in known else min(known, default=None)


def _split(rows, gap, active):
    """Group consecutive active rows into (first, last) index pairs, breaking where time jumps by more than gap."""
    parts = []
    for i, row in enumerate(rows):
        if not active(row):
            continue
        if parts and parts[-1][1] == i - 1 and row[0] - rows[i - 1][0] <= gap:
            parts[-1][1] = i
        else:
            parts.append([i, i])
    return parts


def _still(row):
    return row[1] < MOVING_MPS and row[2] < MOVING_RADPS  # NaN is not still


def _peak(rows, column):
    return round(max((r[column] for r in rows if math.isfinite(r[column])), default=0.0), 3)


def commands(rows, moment):
    """rows: (time, m/s, rad/s) sorted by time."""
    bursts = _split(rows, 0.5, lambda r: True)
    return {
        "messages_before": sum(r[0] < moment for r in rows),
        "messages_after": sum(r[0] >= moment for r in rows),
        "bursts": [
            {
                "from_s": round(rows[a][0] - moment, 2),
                "to_s": round(rows[b][0] - moment, 2),
                "messages": b - a + 1,
                "peak_mps": _peak(rows[a : b + 1], 1),
                "peak_radps": _peak(rows[a : b + 1], 2),
            }
            for a, b in bursts[:MAX_PARTS]
        ],
        "bursts_not_listed": max(0, len(bursts) - MAX_PARTS),
    }


def movement(rows, moment):
    """rows: (time, m/s, rad/s, x, y) sorted by time."""
    parts = _split(rows, 0.5, lambda r: not _still(r))
    before = [r for r in rows if r[0] < moment]

    def distance(some):
        steps = [math.hypot(b[3] - a[3], b[4] - a[4]) for a, b in itertools.pairwise(some)]
        return round(sum(s for s in steps if math.isfinite(s)), 2)

    return {
        "messages": len(rows),
        "moving_just_before": None if not before else not _still(before[-1]),
        "periods": [
            {
                "from_s": round(rows[a][0] - moment, 2),
                "to_s": round(rows[b][0] - moment, 2),
                "distance_m": distance(rows[a : b + 1]),
                "peak_mps": _peak(rows[a : b + 1], 1),
                "peak_radps": _peak(rows[a : b + 1], 2),
            }
            for a, b in parts[:MAX_PARTS]
        ],
        "periods_not_listed": max(0, len(parts) - MAX_PARTS),
    }


def around(path: Path, moment: float, before: float, after: float, command_topic=None, odometry_topic=None) -> dict:
    """What the recording holds from `before` seconds before the moment to `after` seconds after it."""
    from bagel_mcp.source.context import SourceContext

    span = _span(path)
    if not span:
        raise RecordingError("that recording is damaged, empty or still being written")
    start, end = moment - before, moment + after
    result = {"starts": span[0], "ends": span[1], "complete": span[0] <= start and end <= span[1], "cut": []}
    if span[1] < start or span[0] > end:
        raise RecordingError("that recording does not cover this moment")
    try:
        source = SourceContext.build(str(path))
        topics = {t["name"]: t["type"].replace("/msg/", "/") for t in source.factory.topic_information}

        def read(topic, fields):
            columns = ", ".join(f'"{topic}".{f}' for f in fields)
            relation = source.dataset.to_duckdb(source.factory, source.registry, [topic], start, end)
            rows = relation.project(f"timestamp_seconds, {columns}").fetchmany(MAX_ROWS + 1)
            if len(rows) > MAX_ROWS:
                result["cut"].append(topic)
            return sorted((t, *(math.nan if v is None else v for v in values)) for t, *values in rows[:MAX_ROWS])

        def speed(row):
            t, x, y, turn, *rest = row
            return (t, math.hypot(x, y), abs(turn), *rest)

        topic = _pick(topics, _SPEED, command_topic, "/cmd_vel")
        result["command_topic"] = topic
        if topic:
            at = _SPEED[topics[topic]]
            result["commands"] = commands(
                [speed(r) for r in read(topic, [f"{at}linear.x", f"{at}linear.y", f"{at}angular.z"])], moment
            )
        topic = _pick(topics, (ODOMETRY,), odometry_topic, "/odom")
        result["odometry_topic"] = topic
        if topic:
            result["movement"] = movement(
                [
                    speed(r)
                    for r in read(
                        topic,
                        [
                            "twist.twist.linear.x",
                            "twist.twist.linear.y",
                            "twist.twist.angular.z",
                            "pose.pose.position.x",
                            "pose.pose.position.y",
                        ],
                    )
                ],
                moment,
            )
    except Exception as error:  # Bagel's errors can quote the recording, so name only the kind
        raise RecordingError(f"Bagel could not read that recording ({type(error).__name__})") from None
    return result
