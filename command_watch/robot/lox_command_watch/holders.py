"""How many running programs hold each key. No ROS or clock here: the caller supplies time and the graph.

A key that two programs hold at the same moment is shared by the owner, or copied by somebody. A restart must not look
like that: after a crash DDS still lists the old program until its lease ends. But a dead program no longer announces
itself, so two programs count as running together only when each was still announcing after the other had appeared.
"""

from __future__ import annotations

from dataclasses import dataclass

from .identity import key_id


@dataclass
class Program:
    gid: str  # one of its endpoints
    first: float
    clean: float | None  # last look without it; None if it was there from the first look
    type: str
    name: str | None


class Holders:
    def __init__(self, origin):
        self.origin, self.programs, self.looked = origin, {}, None

    def see(self, now, endpoints):
        """``endpoints``: whatever the graph shows now of programs, on any topic."""
        there = set()
        for e in endpoints:
            if int(e.gid[:2], 16) < 0x80:
                continue  # it showed no key
            there.add(e.gid[:24])
            p = self.programs.setdefault(e.gid[:24], Program(e.gid, now, self.looked, e.type, e.name))
            p.name = p.name or e.name
        for gone in self.programs.keys() - there:
            del self.programs[gone]
        self.looked = now

    def together(self, now, seconds, silent_s):
        """key ID -> the programs that ran at the same time for at least ``seconds``, oldest first; the largest such
        group. Where a program's announcements cannot be heard, being listed for ``silent_s`` counts instead."""
        by_key = {}
        for p in self.programs.values():
            by_key.setdefault(key_id(p.gid), {}).setdefault(self._process(p), []).append(p)
        found = {}
        for key, processes in by_key.items():
            spans = [
                (min(p.first for p in ps), max(self._alive(p, now, seconds, silent_s) for p in ps), ps[0])
                for ps in processes.values()
            ]
            groups = [[s for s in spans if s[0] <= at and s[1] >= at + seconds] for at, _, _ in spans]
            most = max(groups, key=len) or spans[:1]  # one that has not been heard again yet is still one
            found[key] = [p for _, _, p in sorted(most, key=lambda s: s[0])]
        return found

    def _alive(self, p, now, seconds, silent_s):
        """The last moment at which it certainly ran."""
        origin = self.origin(p.gid)
        return origin.heard if origin and origin.heard is not None else now - silent_s + seconds

    def _process(self, p):
        """One process can join twice, with the same key; that is one holder."""
        o = self.origin(p.gid)
        return (o.started, o.program, o.command, o.container_id) if o and o.started is not None else p.gid
