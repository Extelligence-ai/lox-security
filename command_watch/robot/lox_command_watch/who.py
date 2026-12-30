"""Who can move this robot right now? Picks the topics, keeps the picture and words the answer. No ROS here."""

from __future__ import annotations

import re

from .identity import OFF, Security

SCHEMA = "lox.command_watch.who.v1"
QUIET_S = 2.0  # the picture has settled when nothing has changed for this long

# Types made for commanding movement. Some also carry measurements, hence "guess" without a usual name.
_TYPES = {
    "geometry_msgs/msg/Twist",
    "geometry_msgs/msg/TwistStamped",
    "ackermann_msgs/msg/AckermannDrive",
    "ackermann_msgs/msg/AckermannDriveStamped",
    "control_msgs/msg/JointJog",
    "trajectory_msgs/msg/JointTrajectory",
    "trajectory_msgs/msg/MultiDOFJointTrajectory",
    "mavros_msgs/msg/PositionTarget",
    "mavros_msgs/msg/AttitudeTarget",
    "mavros_msgs/msg/OverrideRCIn",
    "px4_msgs/msg/TrajectorySetpoint",
    "px4_msgs/msg/VehicleCommand",
}
# Usual names, matched against the last part of the topic.
_NAMES = re.compile(
    r"(^|_)(cmd|commands?|setpoint|teleop|joint_trajectory)(_|$)|cmd_?vel|^(drive|joy|goal_pose)$", re.I
)
_WHY = {
    "type_and_name": "Movement command, by its type and usual name.",
    "type_only": "Guess: this type can carry movement commands, but the name is not a usual one. "
    "It may be a measurement.",
    "name_only": "Guess: the name suggests it can cause movement, but the type does not show that.",
}
LIMITS = [
    "This shows who is connected now, not everyone who could connect. Without ROS 2 security, any program that can "
    "reach this network can send commands.",
    "Names are whatever each program calls itself and can be forged.",
    "Topics are picked by message type and usual names, so one can be missed. Actions (such as navigation goals), "
    "services and routes outside ROS are not shown.",
    "A program that was found late can be missed, and one that crashed can stay listed for about 20 s.",
]


def classify(topic, types):
    if topic.startswith("/lox/"):
        return None
    kind, name = bool(_TYPES & set(types)), bool(_NAMES.search(topic.rsplit("/", 1)[-1]))
    return "type_and_name" if kind and name else "type_only" if kind else "name_only" if name else None


class Gather:
    """Collects looks at the graph until it stops changing."""

    def __init__(self, now, origin=lambda gid: None, security=None):
        self.security = security or Security({})
        self.origin = origin  # endpoint ID -> discovery.Origin or None
        self.changed, self.last = now, None
        self.names, self.topics, self.ever, self.nodes = {}, {}, {}, set()

    def look(self, now, topics, nodes):
        """``topics`` is topic -> (types, publisher endpoints, number of listeners)."""
        self.nodes = {n for n in nodes if not n.startswith("/lox_command_watch")}
        self.topics = topics
        for topic, (types, endpoints, _) in topics.items():
            self.ever.setdefault(topic, (types, set()))[1].update(e.gid for e in endpoints)
            for e in endpoints:
                self.names[e.gid] = e.name or self.names.get(e.gid)
        picture = (self.nodes, {t: ({(e.gid, self.names[e.gid]) for e in v[1]}, v[2]) for t, v in topics.items()})
        if picture != self.last:
            self.changed, self.last = now, picture

    def settled(self, now):
        return bool(self.nodes or self.topics) and now - self.changed >= QUIET_S

    def report(self, listened, domain, time_unix, settled=True):
        found = []
        for topic, (types, ever) in self.ever.items():
            types, endpoints, listeners = self.topics.get(topic, (types, [], 0))
            by_name = {}
            for e in endpoints:
                by_name.setdefault(self.names[e.gid], []).append(e.gid)
            left = {self.names[g] for g in ever - {e.gid for e in endpoints}} - {None, *by_name}
            match = classify(topic, types)
            found.append(
                {
                    "topic": topic,
                    "types": list(types),
                    "match": match,
                    "guess": match != "type_and_name",
                    "why": _WHY[match],
                    "listeners": listeners,
                    "publishers": [
                        {
                            "node": n,
                            "endpoints": sorted(g),
                            "origins": [o.record() if (o := self.origin(x)) else None for x in sorted(g)],
                            "keys": sorted({self.security.name(x) or "none" for x in g})
                            if self.security.state != OFF
                            else [],
                            "from": sorted({o.words() for x in g if (o := self.origin(x))}),
                        }
                        for n, g in sorted(by_name.items(), key=lambda x: (x[0] is None, x[0] or ""))
                    ],
                    "left_while_listening": sorted(left),
                }
            )
        found.sort(key=lambda t: (t["guess"], not t["publishers"], t["topic"]))
        saw = "motion_topics" if found else "no_motion_topics" if self.nodes else "nothing"
        return {
            "schema": SCHEMA,
            "time_unix": time_unix,
            "ros_domain_id": domain,
            "listened_s": round(listened, 1),
            "settled": settled,
            "saw": saw,
            "other_nodes": len(self.nodes),
            "names": self.security.state,
            "names_note": self.security.words(),
            "topics": found,
            "limits": LIMITS,
        }


def render(r):
    lines = [
        "Who can move this robot right now?",
        f"Listened for {r['listened_s']} s on ROS domain {r['ros_domain_id']}; other ROS nodes seen: "
        f"{r['other_nodes']}.",
        "",
    ]
    if r["saw"] == "nothing":
        lines += [
            "SAW NOTHING. This does not mean that nobody can move the robot: most likely this command cannot",
            "see it. Check that the robot is on, that this runs on the robot or its network, that ROS_DOMAIN_ID",
            "matches the robot's, and that both use the same ROS 2 release and DDS. A robot using ROS 2 security",
            "also looks like this. On a slow network try --seconds 20.",
            "",
        ]
    elif r["saw"] == "no_motion_topics":
        lines += [
            "Found ROS nodes, but no topic that looks like a movement command. This does not mean that nobody can",
            "move the robot: its command topic may have an unusual name and type, or was not found in time.",
            "",
        ]
    for t in r["topics"]:
        lines += [f"{t['topic']}  ({', '.join(t['types'])})", f"  {t['why']}"]
        for p in t["publishers"]:
            n = len(p["endpoints"])
            keys = f", key: {' and '.join(p['keys'])}" if p.get("keys") else ""
            came = f", from {' and from '.join(p['from'])}" if p.get("from") else ""
            came = keys + came
            if p["node"]:
                lines.append(f"  - {p['node']}" + (f" ({n} publishers use this name)" if n > 1 else "") + came)
            else:
                lines += ["  - a publisher that does not say which node it is" + came] * n
        if not t["publishers"]:
            lines.append("  Nobody is connected to send on this topic right now.")
        lines += [f"  {n} left while listening." for n in t["left_while_listening"]]
        if not t["listeners"]:
            lines.append("  As far as we can see nothing is listening, so commands here may have no effect.")
        lines.append("")
    if not r["settled"] and r["saw"] != "nothing":
        lines += [
            "INCOMPLETE: the picture was still changing when time ran out. Run again with a larger --seconds.",
            "",
        ]
    note = r["names_note"]
    lines += ["Keep in mind:", f"- {note[0].upper()}{note[1:]}.", *(f"- {x}" for x in r["limits"])]
    # Names come from the network: keep control characters off the terminal.
    return "\n".join("".join(c if c.isprintable() else "?" for c in line) for line in lines)
