"""Decides what to report. No ROS, files or clock here: the caller supplies time and the graph."""

from __future__ import annotations

import uuid
from collections import namedtuple
from dataclasses import dataclass, field

from .holders import Holders
from .identity import OFF, PROVEN, Security, key_id, key_id_of
from .process import NO_COMPOSE

MAX_OPEN = 100
UNAPPROVED, UNIDENTIFIED, DUPLICATE = "unapproved_publisher", "unidentified_publisher", "duplicate_approved_name"
REPLACED, ORIGIN, IDENTITY = "replaced_publisher", "unapproved_origin", "unapproved_identity"
PRESENT, SHARED = "present_at_start", "shared_identity"
_FIRST_GONE = "the first program of this name was gone before its address was known"
_FIRST_EARLY = "the first program of this name was there before the watcher, so it may have been the wrong one"
_WHY_PRESENT = "the robot's own software may have been started before the watcher"
_WHY_SHARED = "the list does not say how many programs may hold this key, so its owner may share it on purpose"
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
    before: tuple | None = None  # the last publisher of this name before it: (first seen, endpoint ID, name last seen)
    early: bool = False  # it was there before the watcher
    verdict: tuple | None = None  # is it approved here? () for yes, (rule, confidence, what, why unsure) for no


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
    what: str = ""
    unsure: str = ""  # why the confidence is low
    left: bool = False  # it had already left when it was reported
    evidence: dict | None = None
    origin: object = None  # discovery.Origin
    endpoints: dict = field(default_factory=dict)  # gid -> first-seen timestamp
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    motion: str = "not_seen"
    onset: float | None = None
    onset_at: float | None = None
    peak: tuple = (0.0, 0.0)
    unobserved: bool = False


def _same_machine_number(a, b):
    """Fast DDS puts a number made from the machine's addresses in bytes 2 and 3 of its IDs. It is the program's own
    word, so it is only used when the address of one of the two was never heard."""
    return a[:4] == "010f" and a[:8] == b[:8]


def _other(a, b, *names):
    """True when one of these is known for both and differs."""
    return any(None not in (x := getattr(a, n), y := getattr(b, n)) and x != y for n in names)


def _same_container(a, b):
    """A container keeps its compose service, or else its name and image, when it is restarted or made again."""
    if not (a.contained and b.contained) or None in (a.container, b.container):
        return False
    if NO_COMPOSE in (a.compose, b.compose):
        return (a.compose, a.container, a.images) == (b.compose, b.container, b.images)
    return a.compose == b.compose


def _change(new, old):
    """(what is different about how it runs, why that may be ordinary), or None."""
    words = f"from {new.words()} while the earlier one was from {old.words()}"
    if _other(new, old, "program", "uid", "compose") or (
        old.contained != new.contained and new.complete and old.complete
    ):
        return words, ""
    if _other(new, old, "images") or (new.compose == NO_COMPOSE and _other(new, old, "container")):
        return words, "it may be an update, or a container without a fixed name"
    if _other(new, old, "unit", "parent", "command"):
        return (
            f"{words}, or with other arguments",
            "it was started in another way, which its owner may have done by hand",
        )
    return None


class Engine:
    def __init__(self, policy, wall, origin=lambda gid: None, security=None, first=False, known=(), began=None):
        """``wall`` turns the caller's monotonic time into the timestamp written out. ``origin`` gives the
        discovery.Origin of an endpoint ID, or None. ``security`` says whether keys are proven.

        ``first``: the owner starts the robot's software after the watcher, so nothing should be there yet, except the
        endpoint IDs in ``known``, which the last run saw. ``began`` is when the watcher was started, in the kernel's
        clock ticks."""
        self.first, self.known, self.began, self.told = first, set(known), began, False
        self.security = security or Security({})
        self.policy, self.s, self.wall, self.origin = policy, policy.settings, wall, origin
        self.seen = {t: {} for t in policy.topics}
        self.looked = {t: None for t in policy.topics}
        self.brief = {t: {} for t in policy.topics}  # left unnamed since the last look, beside every approved one
        self.usual = {t: {} for t in policy.topics}  # approved name -> the origins it was first seen from
        self.doubted = {}  # (topic, name) whose usual origin may be an impostor's -> why
        self.latest = {
            t: {} for t in policy.topics
        }  # approved name -> its newest (first seen, endpoint ID), and when the name was last seen
        self.holders, self.shared = Holders(origin), {}  # and key ID -> the programs that share it, as last looked
        self.deaf = {}  # topic -> last time no listener was visible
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

    def observe(self, now, graph, others=()):
        """Take one look at the graph: topic -> (publisher endpoints, number of listeners). ``others``: endpoints of
        programs on any other topic, to find out who holds a key."""
        self.started = now if self.started is None else self.started
        out, active = [], {}
        for topic, (endpoints, listeners) in graph.items():
            if listeners:
                self.heard[topic] = now
            else:
                self.deaf[topic] = now
            out += self._track(now, topic, endpoints)
            active.update(self._judge(now, topic))
        if self.security.state != OFF:
            self.holders.see(now, [*(e for endpoints, _ in graph.values() for e in endpoints), *others])
            shared, notes = self._sharing(now)
            active.update(shared)
            out += notes
        if self.ready(now) and not self.told:
            self.told = True
            out += self._already_there(now)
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
            if f.topic and self.heard.get(f.topic) != now:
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

    def ready(self, now):
        """True once whatever was there before the watcher has been found: only then should the robot's software start."""
        return self.started is not None and now - self.started >= self.s["settle_s"]

    def _already_there(self, now):
        there = {
            t: sorted({s.name or "one without a name" for s in seen.values() if s.early})
            for t, seen in self.seen.items()
        }
        there = {t: names for t, names in there.items() if names}
        if not there:
            return []
        words = "; ".join(f"{', '.join(names)} on {t}" for t, names in there.items())
        return [
            {
                "kind": "note",
                "robot": self.policy.robot,
                "time_unix": self.wall(now),
                "present_at_start": there,
                "message": f"{self.policy.robot}: already there when the watcher started: {words}. The watcher did not "
                "see them come, so it knows only as much about them as the approved list says",
            }
        ]

    def _sharing(self, now):
        """Keys that more programs hold than may: findings for the keys in the list, notes for all others."""
        together = self.holders.together(now, self.s["shared_key_s"], self.s["restart_grace_s"])
        bad, notes, before, self.shared = {}, [], self.shared, {}
        for key, programs in together.items():
            looking = (o for p in programs if now - p.first < self.s["origin_grace_s"] and (o := self.origin(p.gid)))
            if len(programs) < 2 or any(o.pending for o in looking):
                continue  # two that turn out to be one process are one holder
            self.shared[key] = programs
            allowed, said, topic = self._may_hold(key)
            if allowed is not None and len(programs) <= allowed:
                continue
            who = " and ".join(self._program_words(p) for p in programs[-3:])
            what = f"{len(programs)} running programs hold the key of {self.security.label(key)}"
            if allowed is None:
                if key not in before:
                    words = f"{what}: {who}. The list says nothing about this key"
                    notes.append(self._note(now, None, programs[-1].gid, None, words, shared_key=self._shared(key)))
                continue
            what += f", and {allowed} may" if said else ""
            unsure = "" if said else _WHY_SHARED
            if self.security.state != PROVEN:
                unsure = "; ".join(x for x in (unsure, "keys are not proven here") if x)
            confidence = "low" if unsure else "high"
            p = programs[-1]  # the newest is the news
            verdict = (SHARED, confidence, f"{what}: {who}", unsure)
            s = _Seen(p.first, self.wall(p.first), p.clean, p.type, p.name, verdict=verdict)
            bad[SHARED, topic, key, confidence] = {p.gid: s}
        return bad, notes

    def _may_hold(self, key):
        """(programs that may hold this key or None if the list does not know it, whether the list says that number,
        a command topic for which the key is approved)."""
        said = max((n for i, n in self.policy.holders.items() if key_id_of(i) == key), default=None)
        nodes, topic = {}, None
        for t, names in self.policy.identities.items():
            for name in (n for n, i in names.items() if key_id_of(i) == key):
                nodes[name] = max(nodes.get(name, 0), self.policy.topics[t][name])
                topic = topic or t
        return said or sum(nodes.values()) or None, said is not None, topic

    def _program_words(self, p):
        origin = self.origin(p.gid)
        return f"{p.name or 'one without a node name'} from {origin.words() if origin else 'an unknown address'}"

    def _shared(self, key):
        allowed, said, _ = self._may_hold(key)
        return {
            "enclave_or_key": self.security.label(key),
            "allowed": allowed if said else None,
            "programs": [
                {
                    "node": p.name,
                    "endpoint": p.gid,
                    "first_seen_unix": self.wall(p.first),
                    "origin": o.record() if (o := self.origin(p.gid)) else None,
                }
                for p in self.shared[key]
            ],
        }

    def status(self, now):
        commanders = {}
        for topic, seen in self.seen.items():
            by_name = {}
            for gid, s in seen.items():
                by_name.setdefault(s.name, []).append(gid)
            commanders[topic] = [
                {
                    "node": n,
                    "approved": n in self.policy.topics[topic],
                    "endpoints": g,
                    "origins": [o.record() if (o := self.origin(x)) else None for x in g],
                    **({} if self.security.state == OFF else {"identities": [self.security.record(x) for x in g]}),
                }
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
            "ready": self.ready(now),
            **({"shared_keys": [self._shared(k) for k in sorted(self.shared)]} if self.security.state != OFF else {}),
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
            if s.name in self.policy.topics[topic] and s.verdict is None and s.before:
                notes.append(self._note(now, topic, gone, s, f"{s.name} on {topic} left before its address was known"))
            if s.name is None and (UNIDENTIFIED, topic, gone, "high") not in self.open:
                if s.clean is not None and self._all_present(topic, endpoints):
                    brief[gone] = s
                    continue
                notes.append(
                    self._note(now, topic, gone, s, f"a publisher on {topic} left before its node name was known")
                )
        for e in endpoints:
            s = seen.setdefault(e.gid, _Seen(now, self.wall(now), self.looked[topic], e.type))
            origin = self.origin(e.gid)
            before_us = origin and None not in (origin.started, self.began) and origin.started < self.began
            s.early = s.early or bool(before_us) or s.first - self.started < self.s["settle_s"]
            if e.name and not s.name:
                s.before = self.latest[topic].get(e.name)
            s.name = e.name or s.name  # a node shutting down can lose its name before its endpoint
        for gid, s in seen.items():
            if s.name in self.policy.topics[topic]:
                usual, origin = self.usual[topic].setdefault(s.name, []), self.origin(gid)
                if s.verdict is None or s.verdict[:2] == (ORIGIN, "low"):  # what was missing may have arrived
                    self._compare(now, topic, gid, s, notes)
                if not usual and s.verdict == () and origin and origin.where:  # heard late
                    usual.append(origin)
                    if s.before:
                        self.doubted[topic, s.name] = _FIRST_GONE
                newest = max((s.first, gid), self.latest[topic].get(s.name, (s.first, gid)))
                self.latest[topic][s.name] = (*newest[:2], now)
        self.looked[topic] = now
        return notes

    def _all_present(self, topic, endpoints):
        """True when every approved publisher is on the graph now, under its own name."""
        seen, approved = self.seen[topic], self.policy.topics[topic]
        names = [e.name or (seen[e.gid].name if e.gid in seen else None) for e in endpoints]
        return bool(approved) and all(names.count(n) >= count for n, count in approved.items())

    def _compare(self, now, topic, gid, s, notes):
        """Decide once whether a publisher with an approved name comes from where the owner approved it, and if so,
        whether it looks like an ordinary restart of the last one.

        A name is all that DDS lets us compare without security, so this uses what surrounds it: which machine it
        comes from and how long the name was away. Anything one of the owner's own restarts can also do is "low".
        """
        approved = self.policy.identities.get(topic, {}).get(s.name)
        if approved and key_id(gid) != key_id_of(approved):
            holds = self.security.name(gid)
            holds = f"which holds the key of {holds}" if holds else "which showed no key"
            s.verdict = (IDENTITY, "high", f"{holds}, while the key of {approved} was approved", "")
            return
        origin, usual = self.origin(gid), self.usual[topic][s.name]
        where = origin.where if origin else set()
        if (not where or origin.pending) and now - s.first < self.s["origin_grace_s"]:
            return  # its announcement may still arrive, or it is being looked up
        allowed = self.policy.origins.get(topic, {}).get(s.name)
        wrong = allowed and allowed.refuse(origin)
        if wrong and wrong[1] and now - s.first < self.s["origin_grace_s"]:
            return  # the program may still be found
        if wrong:
            s.verdict = (ORIGIN, "low" if wrong[1] else "high", *wrong)
            return
        confidence, what, unsure = "low", [], []
        doubt = self.doubted.get((topic, s.name), _FIRST_GONE)
        known_place = (allowed and allowed.addresses) or (s.before and _same_machine_number(gid, s.before[1]))
        if where and not usual and s.before and not known_place:
            usual.append(origin)
            self.doubted[topic, s.name] = _FIRST_GONE
            what.append(f"from {', '.join(sorted(where))}, which cannot be compared with the earlier one")
            unsure.append(doubt)
        elif where and not (known := [u for u in usual if where & u.where or _same_container(origin, u)]):
            if len(usual) < self.policy.topics[topic][s.name]:
                usual.append(origin)
            else:
                before = " or ".join(sorted({", ".join(sorted(u.where)) for u in usual}))
                what.append(f"from another address ({', '.join(sorted(where))}; before, {before})")
                if all(_other(origin, u, "compose") for u in usual):
                    what[-1] += f", {origin.words()}"
                    confidence = "high"
                elif origin.network and any(origin.network == u.network for u in usual):
                    unsure.append("containers on one network can swap addresses when several restart")
                elif (topic, s.name) in self.doubted:
                    unsure.append(doubt)
                else:
                    confidence = "high"
        elif where and usual and all(changes := [_change(origin, u) for u in known]):
            words, ordinary = min(changes, key=lambda c: c[1] == "")
            what.append(words)
            if ordinary or (topic, s.name) in self.doubted:
                unsure.append(ordinary or doubt)
            else:
                confidence = "high"
        elif not where and usual and s.before:
            what.append("without showing which address it comes from, as the earlier one did")
            unsure.append("its announcements may have been lost")
        away = s.first - s.before[2] if s.before else 0.0
        if away > self.s["restart_window_s"] and self.deaf.get(topic, -1.0) < s.before[2]:
            what.append(f"after the name was away for {away:.0f} s")
            unsure.append("the approved program may just have been started again later than usual")
        unsure = "; ".join(unsure) if confidence == "low" else ""
        s.verdict = (REPLACED, confidence, " and ".join(what), unsure) if what else ()
        if s.before and not what:
            left = self._how_it_left(topic, s)
            proven = approved and self.security.state == PROVEN
            words = (
                f"{s.name} on {topic} was replaced in what looks like an ordinary restart (the earlier one "
                f"{left.replace('_', ' ')}); "
                + (
                    "it proved the approved key"
                    if proven
                    else "its program, container and the way it was started are the same"
                    if origin and origin.complete
                    else "a program on the same machine that took its name would look the same"
                )
            )
            notes.append(self._note(now, topic, gid, s, words, replacement=self._evidence(topic, gid, s)))

    def _note(self, now, topic, gid, s, words, **more):
        return {
            "kind": "note",
            "robot": self.policy.robot,
            "topic": topic,
            "endpoint": gid,
            "time_unix": self.wall(now),
            "first_seen_unix": s.at if s else self.wall(now),
            **more,
            "message": f"{self.policy.robot}: {words}",
        }

    def _how_it_left(self, topic, s):
        old = self.origin(s.before[1])
        if old and old.goodbye:
            return "said_goodbye"
        if s.before[1] in self.seen[topic]:
            return "is_still_listed"  # running, or killed and its DDS lease has not ended
        return "went_silent" if old else "left_unobserved"

    def _evidence(self, topic, gid, s):
        origin = self.origin(gid)
        return {
            "addresses": sorted(origin.where) if origin else [],
            "usual_addresses": sorted({w for u in self.usual[topic].get(s.name, []) for w in u.where}),
            "previous_endpoint": s.before[1] if s.before else None,
            "previous": self._how_it_left(topic, s) if s.before else None,
            "seconds_away": round(max(0.0, s.first - s.before[2]), 1) if s.before else None,
        }

    def _judge(self, now, topic):
        """Publishers that break a rule now: (rule, topic, identity, confidence) -> {endpoint ID: publisher}.

        Confidence is part of the key so that a low one can never hide a high one.
        """
        bad, settled = {(UNIDENTIFIED, topic, gid, "low"): {gid: s} for gid, s in self.brief[topic].items()}, {}
        for gid, s in self.seen[topic].items():
            age = now - s.first
            if s.name is None:
                if age >= self.s["name_grace_s"]:
                    bad[UNIDENTIFIED, topic, gid, "high"] = {gid: s}
            elif s.name not in self.policy.topics[topic]:
                bad.setdefault((UNAPPROVED, topic, s.name, "high"), {})[gid] = s
                continue
            if s.verdict and s.name in self.policy.topics[topic]:
                bad.setdefault((s.verdict[0], topic, s.name, s.verdict[1]), {})[gid] = s
            if self.first and s.early and gid not in self.known and self.ready(now) and not self._proven(topic, gid, s):
                bad.setdefault((PRESENT, topic, s.name, "low"), {})[gid] = s
                self.doubted.setdefault((topic, s.name), _FIRST_EARLY)
            if s.name and age > self.s["restart_grace_s"]:
                settled.setdefault(s.name, {})[gid] = s
        for name, publishers in settled.items():
            if len(publishers) > self.policy.topics[topic][name]:
                bad[DUPLICATE, topic, name, "high"] = publishers
        return bad

    def _proven(self, topic, gid, s):
        """It holds the approved key, so when it came does not matter."""
        approved = self.policy.identities.get(topic, {}).get(s.name)
        return bool(approved) and self.security.state == PROVEN and key_id(gid) == key_id_of(approved)

    def _new(self, key, publishers, now):
        rule, topic, identity, confidence = key
        gid, s = max(publishers.items(), key=lambda x: x[1].first)  # the newest is the news
        left = rule == UNIDENTIFIED and confidence == "low"
        what, unsure = s.verdict[2:] if rule in (REPLACED, ORIGIN, IDENTITY, SHARED) else ("", _WHY_LOW if left else "")
        if rule == PRESENT:
            what, unsure = "which was already there when the watcher started", _WHY_PRESENT
        return _Finding(
            rule,
            topic,
            None if rule == UNIDENTIFIED else s.name if rule == SHARED else identity,
            s.first,
            s.at,
            s.first if s.clean is None else s.clean,
            s.type,
            now,
            confidence,
            what,
            unsure,
            left,
            self._evidence(topic, gid, s) if rule == REPLACED else self._shared(identity) if rule == SHARED else None,
            self.origin(gid),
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
        if event == "opened" and result == "not_seen" and not f.left:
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
            REPLACED: f"a new publisher named {f.name}, {f.what},",
            ORIGIN: f"a publisher named {f.name}, {f.what},",
            IDENTITY: f"a publisher named {f.name}, {f.what},",
            PRESENT: f"a publisher named {f.name}, {f.what},",
            SHARED: f.what,
        }[f.rule]
        what = {"opened": "can command", "motion": "can command", "closed": "no longer seen on"}[event]
        message = f"{who} {what} {f.topic}; {words}"
        if f.left:
            closed = " (report closed)" if event == "closed" else ""
            message = f"a publisher on {f.topic} left before saying which node it is{closed}; {f.unsure}; {words}"
        elif f.rule in (REPLACED, ORIGIN, IDENTITY, PRESENT):
            doubt = f.unsure or ("an ordinary restart does not look like this" if f.rule == REPLACED else "")
            message = f"{who} {what} {f.topic}; {doubt + '; ' if doubt else ''}{words}"
        elif f.rule == SHARED:
            use = "is no longer shared" if event == "closed" else "may have been copied"
            can = f", and can command {f.topic}" if f.topic and event != "closed" else ""
            message = f"{who}; the key {use}{can}; {f.unsure + '; ' if f.unsure else ''}{words}"
        if f.confidence == "low":
            message = f"LOW CONFIDENCE: {message}"
        found = {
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
                {s.name for s in self.seen.get(f.topic, {}).values() if s.name in self.policy.topics[f.topic]}
            ),
            "motion": motion,
            "message": f"{self.policy.robot}: {message}",
        }
        if f.origin:
            found["publisher"]["origin"] = f.origin.record()
            if f.origin.command:
                found["local"] = {"command": f.origin.command, "started_by": f.origin.parent}
        if self.security.state != OFF:
            newest = max(f.endpoints, key=f.endpoints.get)
            found["publisher"]["identity"] = self.security.record(newest)
        if f.unsure:
            found["low_confidence_reason"] = f.unsure
        if f.evidence:
            found["shared_key" if f.rule == SHARED else "replacement"] = f.evidence
        return found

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
