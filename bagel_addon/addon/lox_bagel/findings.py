"""Reads what Lox wrote in its folder. Only five fixed file names, never a path from the caller."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from calendar import timegm
from dataclasses import dataclass, field
from pathlib import Path
from time import strptime

from .text import number

COMMAND_LOG, COMMAND_STATUS = "events.jsonl", "status.json"
RELEASE_LOG, RELEASE_CHECK = "findings.jsonl", "release_check.json"
RELEASE_TEXT = "release_check.txt"  # from lox-verify 0.1.0, which has no --json; read only without RELEASE_CHECK
FILES = (COMMAND_LOG, COMMAND_STATUS, RELEASE_LOG, RELEASE_CHECK, RELEASE_TEXT)
RESULT_SCHEMA = "lox.check_result.v1"
MAX_BYTES = 16 * 1024 * 1024  # read from the end of a log; the answer says when older lines were left out
STATUS_MAX_AGE_S = 5.0  # the watcher rewrites its status every second
_ID = re.compile(r"[0-9a-f]{32}\Z")
_RESULT = re.compile(r"(PASS|FAIL) (.*?): ([^:]*), [0-9.]+ s\Z")


@dataclass
class CommandFinding:
    id: str
    rule: str
    robot: str
    topic: str
    name: str | None
    first_seen: float
    last_event: str
    type: str
    motion: dict
    confidence: str  # "high", "low", or a value from a newer Lox
    endpoints: list
    approved_present: list
    times: dict = field(default_factory=dict)  # event -> when Lox reported it

    @property
    def low(self) -> bool:
        return self.confidence == "low"


@dataclass
class ReleaseFinding:
    id: str
    raw: dict
    first: float
    last: float
    count: int = 1


@dataclass
class CommandWatch:
    findings: list  # newest first
    status: dict | None
    status_age: float | None
    problems: list  # periods without a clear view: (time, state, reasons)
    since: float | None  # oldest line read
    notes: list

    @property
    def watching(self) -> bool:
        return (
            self.status is not None
            and -1 <= self.status_age <= STATUS_MAX_AGE_S
            and self.status.get("state") in ("watching", "degraded")
        )


@dataclass
class Release:
    findings: list  # newest first, repeated reports merged
    latest: list  # findings of the newest running check that reported any
    result: str | None  # PASS or FAIL
    name: str | None
    scope: str | None
    checked: float | None
    notes: list


def _read(folder: Path, name: str):
    """(text or None, when written, notes). Regular files only: no links, pipes or devices."""
    try:
        fd = os.open(folder / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None, None, [f"{name} is not in the Lox folder"]
    except OSError as error:
        return None, None, [f"{name} cannot be opened: {os.strerror(error.errno)}"]
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode):
            return None, None, [f"{name} is not a regular file, so it was not read"]
        notes = []
        if info.st_size > MAX_BYTES:
            stream.seek(info.st_size - MAX_BYTES)
            stream.readline()
            notes = [f"{name} is large: only its newest {MAX_BYTES >> 20} MiB were read, so older entries are missing"]
        return stream.read(MAX_BYTES).decode("utf-8", "replace"), info.st_mtime, notes


def _lines(folder, name):
    """(objects, notes); lines that are not JSON objects are counted, not hidden."""
    text, _, notes = _read(folder, name)
    good, bad = [], 0
    for line in (text or "").split("\n"):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except (ValueError, RecursionError):
            value = None
        if isinstance(value, dict):
            good.append(value)
        else:
            bad += 1
    if bad:
        notes.append(f"{bad} line(s) in {name} could not be read")
    return good, notes


def _text(value) -> str:
    return value if isinstance(value, str) else ""


def _list(value) -> list:
    return value if isinstance(value, list) else []


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def command_watch(folder: Path, now: float) -> CommandWatch:
    lines, notes = _lines(folder, COMMAND_LOG)
    found, problems, since, bad = {}, [], None, 0
    for line in lines:
        at = number(line.get("time_unix"))
        since = at if since is None else since
        if line.get("kind") == "health":
            gap = number(line.get("not_watching_since_unix"))
            if line.get("state") in ("blind", "degraded", "stopped", "failed"):
                problems.append((at, line["state"], _list(line.get("reasons"))))
            elif gap is not None:
                problems.append(
                    (gap, "not running", [f"the watcher started again {at - gap:.0f} s later"] if at else [])
                )
        if line.get("kind") != "finding":
            continue
        event, first = line.get("event"), number(line.get("first_seen_unix"))
        if (
            at is None
            or first is None
            or event not in ("opened", "motion", "closed")
            or not _ID.match(_text(line.get("finding_id")))
        ):
            bad += 1
            continue
        publisher = _dict(line.get("publisher"))
        node, namespace = _text(publisher.get("node")), _text(publisher.get("namespace"))
        old = found.get(line["finding_id"])
        found[line["finding_id"]] = CommandFinding(
            id=line["finding_id"],
            rule=_text(line.get("rule")),
            robot=_text(line.get("robot")),
            topic=_text(line.get("topic")),
            name=f"{namespace.rstrip('/')}/{node}" if node else None,
            first_seen=first,
            last_event=event,
            type=_text(publisher.get("type")),
            motion={**_dict(line.get("motion")), "result": _text(_dict(line.get("motion")).get("result"))},
            confidence=_text(line.get("confidence", "high")),  # older logs have none
            endpoints=_list(publisher.get("endpoints")),
            approved_present=_list(line.get("approved_present")),
            times={**(old.times if old else {}), event: at},
        )
    if bad:
        notes.append(f"{bad} finding(s) in {COMMAND_LOG} had missing or wrong values and were left out")
    text, _, more = _read(folder, COMMAND_STATUS)
    try:
        status = _dict(json.loads(text)) if text else None
    except (ValueError, RecursionError):
        status = None
        more.append(f"{COMMAND_STATUS} could not be read")
    written = number(status.get("time_unix")) if status else None
    if written is None:
        status = None
    return CommandWatch(
        sorted(found.values(), key=lambda f: f.first_seen, reverse=True),
        status,
        None if status is None else now - written,
        problems,
        since,
        notes + more,
    )


def _utc(value) -> float | None:
    try:
        return float(timegm(strptime(value, "%Y-%m-%dT%H:%M:%SZ")))
    except (TypeError, ValueError, OverflowError):
        return None


def _result(folder):
    """(PASS or FAIL or None, release, scope, when checked, notes)."""
    text, written, notes = _read(folder, RELEASE_CHECK)
    if text is None and not os.path.lexists(folder / RELEASE_CHECK) and (folder / RELEASE_TEXT).exists():
        text, written, notes = _read(folder, RELEASE_TEXT)
        match = _RESULT.match((text or "").split("\n")[0])
        if match:
            return match[1], match[2], match[3], written, notes
        name = RELEASE_TEXT
    else:
        name = RELEASE_CHECK
        try:
            got = _dict(json.loads(text or ""))
        except (ValueError, RecursionError):
            got = {}
        at = _utc(got.get("time"))
        if got and got.get("schema") != RESULT_SCHEMA:
            return None, None, None, None, [*notes, f"{name} was written by another version of lox-verify"]
        if got and got.get("check") != "running":
            return None, None, None, None, [*notes, f"{name} is about a delivered release, not of the running software"]
        if at is not None and got.get("result") in ("pass", "fail"):
            release = scope = None
            if got.get("release_id") is not None:
                release = f"{got['release_id']} (version {got.get('release_version')}, sequence {got.get('sequence')})"
                scope = f"{got.get('files')} files, {got.get('containers')} containers"
                if got.get("skipped_containers"):
                    scope += f", {got['skipped_containers']} running containers out of scope"
            return got["result"].upper(), release, scope or "content not checked", at, notes
    if text is not None:
        notes.append(f"{name} holds no result: the last check did not finish, or is running now")
    return None, None, None, None, notes


def release(folder: Path) -> Release:
    lines, notes = _lines(folder, RELEASE_LOG)
    found, bad = {}, 0
    for line in lines:
        at = _utc(line.get("time"))
        if (
            at is None
            or line.get("schema") != "lox.finding.v1"
            or line.get("check") not in ("verify", "running")
            or not _text(line.get("code"))
        ):
            bad += 1
            continue
        same = [line.get(k) for k in ("check", "robot_id", "code", "subject", "expected", "observed")]
        key = "release-" + hashlib.sha256(json.dumps(same).encode()).hexdigest()[:16]
        old = found.get(key)
        if old:
            old.count, old.first, old.last = old.count + 1, min(old.first, at), max(old.last, at)
            old.raw = line
        else:
            found[key] = ReleaseFinding(key, line, at, at)
    if bad:
        notes.append(f"{bad} entry(ies) in {RELEASE_LOG} were not Lox release findings and were left out")
    result, name, scope, checked, more = _result(folder)
    if result == "PASS":
        notes = [n for n in notes if "is not in the Lox folder" not in n]  # it is only made when something is wrong
    running = [f for f in found.values() if f.raw["check"] == "running"]
    newest = max((f.last for f in running), default=None)
    return Release(
        sorted(found.values(), key=lambda f: f.last, reverse=True),
        [f for f in running if f.last == newest],
        result,
        name,
        scope,
        checked,
        notes + more,
    )
