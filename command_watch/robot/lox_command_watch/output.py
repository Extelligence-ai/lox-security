"""Where results go: events.jsonl, status.json and a publish callback. And the outside check."""

from __future__ import annotations

import json
import os
import pathlib

SCHEMA = "lox.command_watch.v1"


def for_others(event):
    """Without what stays on this machine: command lines, which can hold secrets."""
    return {k: v for k, v in event.items() if k != "local"}


class Output:
    def __init__(self, directory, publish, now):
        self.dir, self.publish, self.now = pathlib.Path(directory), publish, now
        self.dir.mkdir(parents=True, exist_ok=True)
        self.previous = _read(self.dir)  # what the last run left behind
        self.error = None

    def emit(self, event):
        """Append one event and publish it. A disk error is kept for the status, never swallowed."""
        text = json.dumps({"schema": SCHEMA, **event})
        self._disk(lambda: self._append(text))
        self.publish(json.dumps({"schema": SCHEMA, **for_others(event)}))

    def write_status(self, status):
        text = json.dumps({"schema": SCHEMA, "time_unix": self.now(), **status})
        self._disk(lambda: self._replace(text))
        self.publish(text)

    def _append(self, text):
        with open(self.dir / "events.jsonl", "a", encoding="utf-8") as f:
            f.write(text + "\n")
        self.error = None

    def _replace(self, text):
        tmp = self.dir / "status.json.tmp"
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, self.dir / "status.json")

    def _disk(self, write):
        try:
            write()
        except OSError as exc:
            self.error = f"cannot write to {self.dir}: {exc.strerror}"


def _read(directory):
    try:
        value = json.loads((pathlib.Path(directory) / "status.json").read_text(encoding="utf-8"))
        return value if isinstance(value, dict) and isinstance(value.get("time_unix"), (int, float)) else None
    except (OSError, ValueError):
        return None


def check(directory, max_age, now, ready=False):
    """(exit code, words): 0 watching, 1 degraded or starting, 2 blind, stopped, hung or never started.

    With ``ready``, 0 as soon as the watcher runs and has found what was there before it, also without a robot."""
    status = _read(directory)
    if status is None:
        return 2, "NOT WATCHING: no readable status"
    age, state = now - status["time_unix"], status.get("state")
    if not -1 <= age <= max_age:
        return 2, f"NOT WATCHING: last sign of life {age:.0f} s ago"
    if ready:
        return (0, "READY") if status.get("ready") else (1, "NOT READY")
    words = "; ".join([str(state).upper(), *status.get("reasons", [])])
    if status.get("names_note"):
        words += f"\nNote: {status['names_note']}"
    words += "".join(f"\nWarning: {w}" for w in status.get("key_warnings", []))
    return {"watching": 0, "degraded": 1, "starting": 1}.get(state, 2), words
