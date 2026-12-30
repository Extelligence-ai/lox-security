"""Decides what to report. No ROS, files or clock here: the caller supplies time and the graph."""

from __future__ import annotations

import uuid
from collections import namedtuple
from dataclasses import dataclass, field

MAX_OPEN = 100
UNAPPROVED, UNIDENTIFIED, DUPLICATE = "unapproved_publisher", "unidentified_publisher", "duplicate_approved_name"
_LEFT = "left_unnamed"  # reported as UNIDENTIFIED with low confidence; apart, so it can never hide a confirmed one
_WHY_LOW = (
    "it could be a stranger that left within about a second, or an approved node's replacement that died right "
    "after a crash"
)

# name is the full node name, or None while DDS has not told us which node owns the endpoint
Endpoint = namedtuple("Endpoint", "gid name type")


@dataclass
class _Seen:
    """A publisher endpoint currently on the graph."""

    first: float
    at: float  # the same moment as a timestamp, fixed now so a clock step cannot rewrite it
    clean: float | None  # last look at the topic without it; None if it was there from the first look
    type: str
    name: str | None = None


@dataclass
class _Finding:
    rule: str
    topic: str
    name: str | None
    first: float
    at: float
    clean: float
    type: str
    last: float
    confidence: str = "high"
    endpoints: dict = field(default_factory=dict)  # gid -> first-seen timestamp
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    motion: str = "not_seen"
    onset: float | None = None
    onset_at: float | None = None
    peak: tuple = (0.0, 0.0)
    unobserved: bool = False


class Engine:
    def __init__(self, policy, wall):
        """``wall`` turns the caller's monotonic time into the timestamp written out."""
        self.policy, self.s, self.wall = policy, policy.settings, wall
        self.seen = {t: {} for t in policy.topics}
        self.looked = {t: None for t in policy.topics}
        self.brief = {t: {} for t in policy.topics}  # left unnamed since the last look, beside every approved one
        self.heard = {}  # topic -> last time a listener was visible
        self.open = {}
        self.started = None
        self.suppressed = 0
        self.health = ("starting", [])
        self.odom_at = self.onset = self.onset_at = self.moving = None  # moving is None when unknown
        self.speed = (0.0, 0.0)

    def odometry(self, now, linear, angular):
        if self.odom_at is None or now - self.odom_at > self.s["odometry_stale_s"]:
            self.moving = None
        moving = not (linear < self.s["linear_mps"] and angular < self.s["angular_radps"])  # NaN counts as moving
        if moving and self.moving is False:
            self.onset, self.onset_at = now, self.wall(now)
        self.moving, self.odom_at, self.speed = moving, now, (linear, angular)
        for f in self.open.values():
            f.peak = (max(f.peak[0], linear), max(f.peak[1], angular))

    def observe(self, now, graph):
        """Take one look at the graph: topic -> (publisher endpoints, number of listeners)."""
        self.started = now if self.started is None else self.started
        out, active = [], {}
        for topic, (endpoints, listeners) in graph.items():
            if listeners:
                self.heard[topic] = now
            out += self._track(now, topic, endpoints)
            active.update(self._judge(now, topic))
        suppressed = 0
        for key, publishers in active.items():
            f = self.open.get(key)
            if f is None and len(self.open) >= MAX_OPEN:
                suppressed += 1
                continue
            opened = f is None
            if opened:
                f = self.open[key] = self._new(key, publishers, now)
            f.last = now
            f.endpoints.update({g: s.at for g, s in publishers.items()})
            if opened:
                self._motion(f, now)
                out.append(self._event("opened", f, now))
            elif self._motion(f, now):
                out.append(self._event("motion", f, now))
        self.suppressed = suppressed
        for key, f in list(self.open.items()):
            if key in active:
                continue
            if self.heard.get(f.topic) != now:
                f.last = max(f.last, now - self.s["poll_s"])  # we cannot see the robot, so we cannot say it left
            elif now - f.last >= self.s["clear_after_s"]:
                del self.open[key]
                out.append(self._event("closed", f, now))
        health = self._health(now)
        if health != self.health:
            self.health = health
            out.append(
                {
                    "kind": "health",
                    "robot": self.policy.robot,
                    "time_unix": self.wall(now),
                    "state": health[0],
                    "reasons": health[1],
                }
            )
        return out

    def status(self, now):
        commanders = {}
        for topic, seen in self.seen.items():
            by_name = {}
            for gid, s in seen.items():
                by_name.setdefault(s.name, []).append(gid)
            commanders[topic] = [
                {"node": n, "approved": n in self.policy.topics[topic], "endpoints": g}
                for n, g in sorted(by_name.items(), key=lambda x: x[0] or "")
            ]
        return {
            "kind": "status",
            "robot": self.policy.robot,
            "state": self.health[0],
            "reasons": self.health[1],
            "commanders": commanders,
            "moving": self.moving if self._odom_fresh(now) else None,
            "open_findings": [f.id for f in self.open.values()],
            "suppressed": self.suppressed,
        }

    def _track(self, now, topic, endpoints):
        """Update who is present. Returns a note for each publisher that left before we learnt its name.

        If every approved publisher is still here it is a low-confidence finding instead, through ``brief``. Otherwise
        it may be an approved node shutting down. Low, because a killed node still counts as here until its DDS lease
        ends, so a new copy that dies unnamed in that time looks the same as a stranger.
        """
        seen, notes, brief = self.seen[topic], [], self.brief[topic]
        brief.clear()
        for gone in seen.keys() - {e.gid for e in endpoints}:
            s = seen.pop(gone)
            if s.name is None and (UNIDENTIFIED, topic, gone) not in self.open:
                if s.clean is not None and self._all_present(topic, endpoints):
                    brief[gone] = s
                    continue
                notes.append(
                    {
                        "kind": "note",
                        "robot": self.policy.robot,
                        "topic": topic,
                        "endpoint": gone,
                        "time_unix": self.wall(now),
                        "first_seen_unix": s.at,
                        "message": f"{self.policy.robot}: a publisher on {topic} left before its node name was known",
                    }
                )
        for e in endpoints:
            s = seen.setdefault(e.gid, _Seen(now, self.wall(now), self.looked[topic], e.type))
            s.name = e.name or s.name  # a node shutting down can lose its name before its endpoint
        self.looked[topic] = now
        return notes

    def _all_present(self, topic, endpoints):
        """True when every approved publisher is on the graph now, under its own name."""
        seen, approved = self.seen[topic], self.policy.topics[topic]
        names = [e.name or (seen[e.gid].name if e.gid in seen else None) for e in endpoints]
        return bool(approved) and all(names.count(n) >= count for n, count in approved.items())

    def _judge(self, now, topic):
        """Publishers that break a rule now: (rule, topic, identity) -> {endpoint ID: publisher}."""
        bad, settled = {(_LEFT, topic, gid): {gid: s} for gid, s in self.brief[topic].items()}, {}
        for gid, s in self.seen[topic].items():
            age = now - s.first
            if s.name is None:
                if age >= self.s["name_grace_s"]:
                    bad[UNIDENTIFIED, topic, gid] = {gid: s}
            elif s.name not in self.policy.topics[topic]:
                bad.setdefault((UNAPPROVED, topic, s.name), {})[gid] = s
            elif age > self.s["restart_grace_s"]:
                settled.setdefault(s.name, {})[gid] = s
        for name, publishers in settled.items():
            if len(publishers) > self.policy.topics[topic][name]:
                bad[DUPLICATE, topic, name] = publishers
        return bad

    def _new(self, key, publishers, now):
        rule, topic, identity = key
        s = max(publishers.values(), key=lambda x: x.first)  # the newest is the news
        confidence, rule = ("low", UNIDENTIFIED) if rule == _LEFT else ("high", rule)
        return _Finding(
            rule,
            topic,
            None if rule == UNIDENTIFIED else identity,
            s.first,
            s.at,
            s.first if s.clean is None else s.clean,
            s.type,
            now,
            confidence,
            peak=self.speed if self.moving else (0.0, 0.0),
        )

    def _odom_fresh(self, now):
        return self.odom_at is not None and now - self.odom_at <= self.s["odometry_stale_s"]

    def _motion(self, f, now):
        """Update the finding's motion result; True when motion has just followed."""
        if f.motion == "followed":
            return False
        if self.onset is not None and self.onset > f.clean:
            f.motion, f.onset, f.onset_at = "followed", self.onset, self.onset_at
            return True
        if not self._odom_fresh(now):
            f.unobserved = True
        elif self.moving:
            f.motion = "already_moving"
        return False

    def _event(self, event, f, now):
        result = "unknown" if f.motion == "not_seen" and f.unobserved else f.motion
        motion = {"result": result, "peak_linear_mps": round(f.peak[0], 3), "peak_angular_radps": round(f.peak[1], 3)}
        words = {
            "followed": "motion followed",
            "already_moving": "the robot was already moving",
            "not_seen": "no motion seen",
            "unknown": "motion unknown (no fresh odometry)",
        }[result]
        low = f.confidence == "low"  # it has left already, so no motion will be added later
        if event == "opened" and result == "not_seen" and not low:
            words = "no motion yet"
        if f.onset is not None:
            motion["started_unix"] = f.onset_at
            motion["seconds_after_seen"] = round(f.onset - f.first, 3)
            delay = motion["seconds_after_seen"]  # negative: it moved the robot before we discovered it
            words += f", starting {abs(delay):.2f} s {'before' if delay < 0 else 'after'} the watcher first saw it"
        namespace, node = f.name.rsplit("/", 1) if f.name else (None, None)
        who = {
            UNAPPROVED: f"unapproved publisher {f.name}",
            UNIDENTIFIED: "a publisher that does not say which node it is",
            DUPLICATE: f"more publishers named {f.name} than approved (one may be an impostor)",
        }[f.rule]
        what = {"opened": "can command", "motion": "can command", "closed": "no longer seen on"}[event]
        message = f"{who} {what} {f.topic}; {words}"
        if low:
            message = (
                f"LOW CONFIDENCE: a publisher on {f.topic} left before saying which node it is"
                f"{' (report closed)' if event == 'closed' else ''}; {_WHY_LOW}; {words}"
            )
        return {
            "kind": "finding",
            "event": event,
            "finding_id": f.id,
            "robot": self.policy.robot,
            "topic": f.topic,
            "rule": f.rule,
            "confidence": f.confidence,
            "time_unix": self.wall(now),
            "first_seen_unix": f.at,
            "publisher": {
                "node": node,
                "namespace": namespace if namespace or not f.name else "/",
                "type": f.type,
                "endpoints": [{"id": g, "first_seen_unix": at} for g, at in f.endpoints.items()],
            },
            "approved_present": sorted(
                {s.name for s in self.seen[f.topic].values() if s.name in self.policy.topics[f.topic]}
            ),
            "motion": motion,
            "message": f"{self.policy.robot}: {message}",
        }

    def _health(self, now):
        limit, blind, degraded, waiting = self.s["blind_after_s"], [], [], False
        for topic in self.policy.topics:
            if now - self.heard.get(topic, self.started) > limit:
                blind.append(f"no node is listening on {topic}: wrong topic, ROS domain or network, or robot down")
            waiting |= topic not in self.heard
        if self.policy.motion_topic and not self._odom_fresh(now) and (self.odom_at or now - self.started > limit):
            degraded.append(f"no fresh odometry on {self.policy.motion_topic}: motion is unknown")
        if self.suppressed:
            degraded.append(f"more than {MAX_OPEN} findings open: further ones are only counted")
        state = "blind" if blind else "starting" if waiting else "degraded" if degraded else "watching"
        return state, blind + degraded
