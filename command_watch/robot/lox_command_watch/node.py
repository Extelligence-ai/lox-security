"""The ROS 2 side: reads the graph and odometry, and publishes findings. Never publishes commands."""

from __future__ import annotations

import json
import math
import os
import pathlib
import signal
import socket
import sys
import time

import rclpy
from nav_msgs.msg import Odometry
from rclpy.qos import qos_profile_sensor_data
from rclpy.signals import SignalHandlerOptions
from std_msgs.msg import String

from .alerts import from_env
from .containers import Docker
from .discovery import Discovery
from .engine import Endpoint, Engine
from .holders import Holders
from .identity import OFF, OPEN, Security
from .keys import scan
from .output import Output, for_others
from .policy import PolicyError, _full_name, propose
from .process import started
from .who import Gather, classify, render

EVENTS_TOPIC = "/lox/command_watch"
RELOAD_S = 30.0  # how often a signed list is checked again
_UNKNOWN = ("", "_NODE_NAME_UNKNOWN_", "_NODE_NAMESPACE_UNKNOWN_")


def _node(name, namespace):
    return None if name in _UNKNOWN or namespace in _UNKNOWN else namespace.rstrip("/") + "/" + name


def _endpoints(infos):
    return [Endpoint(bytes(i.endpoint_gid).hex(), _node(i.node_name, i.node_namespace), i.topic_type) for i in infos]


def _look(node, topic):
    return _endpoints(node.get_publishers_info_by_topic(topic)), node.count_subscribers(topic)


class _Everyone:
    """The programs on the graph, not only those that can command: one endpoint of each is enough.

    Every ROS 2 program publishes `ros_discovery_info`, and nearly every node `/rosout`, which has its name; those are read
    once a second. Only if a program announces itself with a key and is on neither, as with plain DDS, all topics are read,
    at most every five seconds. An announcement alone is no proof: it can be forged without a key, but such a program does
    not get onto the graph."""

    def __init__(self, node, discovery):
        self.node, self.discovery, self.found, self.rest, self.next, self.next_all = node, discovery, [], [], 0.0, 0.0

    def look(self, now):
        if now >= self.next:
            self.next = now + 1.0
            ask = self.node.get_publishers_info_by_topic
            self.found = _endpoints([*ask("/rosout"), *ask("ros_discovery_info", no_mangle=True)])
            known = {e.gid[:24] for e in self.found}
            if now >= self.next_all:
                missing = {p for p in self.discovery.programs if int(p[:2], 16) >= 0x80} - known
                self.next_all, self.rest = now + 5.0, self._all(missing) if missing else []
        return self.found + self.rest

    def _all(self, missing):
        found = {}
        for topic, _ in self.node.get_topic_names_and_types(no_demangle=True):
            for ask in (self.node.get_publishers_info_by_topic, self.node.get_subscriptions_info_by_topic):
                found.update({e.gid[:24]: e for e in _endpoints(ask(topic, no_mangle=True)) if e.gid[:24] in missing})
        return list(found.values())


def _key_warnings(security):
    if security.state == OFF:
        return []
    try:
        return scan(os.environ.get("ROS_SECURITY_KEYSTORE", ""))
    except OSError as exc:
        return [f"cannot look at the private keys: {exc.strerror}"]


def _say(text):
    """Names come from the network: keep control characters off the owner's terminal."""
    print("".join(c if c.isprintable() else "?" for c in text), file=sys.stderr, flush=True)


def _start(name, **options):
    """Our own signal handling: rclpy's would close ROS before the last message is sent."""
    stop = []
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.append(True))
    # Fast DDS reads one of these names depending on its version. The owner's own profile wins.
    profile = ("FASTDDS_DEFAULT_PROFILES_FILE", "FASTRTPS_DEFAULT_PROFILES_FILE")
    if not any(v in os.environ for v in profile):
        os.environ.update(dict.fromkeys(profile, str(pathlib.Path(__file__).with_name("fastdds.xml"))))
    # In a container on the robot's own network, Fast DDS thinks the robot is local and uses shared memory that the
    # container does not have: node names and odometry never arrive. UDP always works. The owner's own setting wins.
    os.environ.setdefault("FASTDDS_BUILTIN_TRANSPORTS", "UDPv4")
    try:
        rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
        return rclpy.create_node(name, **options), stop
    except Exception as exc:
        if os.environ.get("ROS_SECURITY_ENABLE") != "true":
            raise
        raise PolicyError(f"could not join with ROS 2 security on; check the enclave and its files: {exc}") from exc


def _tell_systemd(text):
    """systemd's own protocol (sd_notify), for Type=notify and WatchdogSec. Does nothing without systemd."""
    where = os.environ.get("NOTIFY_SOCKET")
    if where:
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
                s.sendto(text.encode(), "\0" + where[1:] if where[0] == "@" else where)
        except OSError:
            pass  # systemd then restarts us, which is what it is for


def watch(policy, directory, signed=None, first=False):
    """``signed``: (the release that the list is from, warnings, how to read it again)."""
    release, stale, reload = signed or (None, [], None)
    identities = {i for names in policy.identities.values() for i in names.values()}
    security = Security(os.environ).know(identities)
    if identities and security.state == OFF:
        raise PolicyError("the list approves identities, but ROS 2 security is off here, so none can be checked")
    unkeyed = sorted({n for t, names in policy.topics.items() for n in names if n not in policy.identities.get(t, {})})
    names_note = security.words()
    if security.state != OFF and unkeyed:
        names_note += f"; the approved list has no identity for {', '.join(unkeyed)}, so there only the name is checked"
    node, stop = _start("lox_command_watch")
    pub = node.create_publisher(String, EVENTS_TOPIC, 100)
    out = Output(directory, lambda text: pub.publish(String(data=text)), time.time)
    alerts, alerts_failing = from_env(os.environ), False
    docker = Docker()
    discovery = Discovery(os.environ.get("ROS_DOMAIN_ID"), docker)
    needs_docker = any(a.needs_docker for names in policy.origins.values() for a in names.values())
    last = out.previous
    known = {g for by_name in (last or {}).get("commanders", {}).values() for p in by_name for g in p["endpoints"]}
    began = started("/proc/self")
    engine = Engine(
        policy, lambda t: time.time() - (time.monotonic() - t), discovery.origin, security, first, known, began
    )

    everyone = _Everyone(node, discovery) if security.state != OFF else None
    key_warnings = _key_warnings(security)

    def on_odometry(msg):
        v, w = msg.twist.twist.linear, msg.twist.twist.angular
        engine.odometry(time.monotonic(), math.hypot(v.x, v.y), abs(w.z))

    if policy.motion_topic:
        node.create_subscription(Odometry, policy.motion_topic, on_odometry, qos_profile_sensor_data)

    def lifecycle(state, message, **more):
        out.emit(
            {
                "kind": "health",
                "robot": policy.robot,
                "time_unix": time.time(),
                "state": state,
                "reasons": [message],
                **more,
            }
        )
        _say(f"{policy.robot}: {message}")

    def report_status(now):
        status = engine.status(now)
        if out.error:
            status["reasons"] = status["reasons"] + [out.error]
            status["state"] = "degraded" if status["state"] == "watching" else status["state"]
            _say(f"{policy.robot}: {out.error}")
        status["names"], status["names_note"] = security.state, names_note
        if identities and security.state == OPEN:
            status["reasons"] = status["reasons"] + [f"approved identities are not proven: {security.why}"]
            status["state"] = "degraded" if status["state"] == "watching" else status["state"]
        if policy.origins and (discovery.error or not discovery.programs):
            problem = discovery.error or "no DDS announcement heard"
            status["reasons"] = status["reasons"] + [f"cannot see where publishers come from: {problem}"]
            status["state"] = "degraded" if status["state"] == "watching" else status["state"]
        if needs_docker and docker.error:
            status["reasons"] = status["reasons"] + [f"cannot see containers, which the list approves: {docker.error}"]
            status["state"] = "degraded" if status["state"] == "watching" else status["state"]
        status["list"] = {"approved_by": policy.approved_by, "signed": bool(release), **(release or {})}
        if stale:
            status["reasons"] = status["reasons"] + stale
            status["state"] = "degraded" if status["state"] == "watching" else status["state"]
        status["sight"] = discovery.sight()
        if security.state != OFF:
            status["key_warnings"] = key_warnings
        status["origins"] = discovery.error or ("heard" if discovery.programs else "no DDS announcement heard")
        status["alerts"], problem = alerts.status(), alerts.problem()
        if problem:
            status["reasons"] = status["reasons"] + [problem]
            status["state"] = "degraded" if status["state"] == "watching" else status["state"]
        out.write_status(status)

    def alerts_changed(state, message):
        out.emit(
            {"kind": "alerts", "robot": policy.robot, "time_unix": time.time(), "state": state, "message": message}
        )
        _say(f"{policy.robot}: {message}")

    gap = (
        {}
        if last is None
        else {"not_watching_since_unix": last["time_unix"], "previous_stop_was_clean": last.get("state") == "stopped"}
    )
    by = f", signed in release {release['release_id']} (sequence {release['sequence']})" if release else ""
    lifecycle("starting", f"watcher started, list approved by {policy.approved_by}{by}", **gap)
    _say(f"{policy.robot}: {names_note}")
    for warning in key_warnings:
        _say(f"{policy.robot}: warning: {warning}")
    if alerts.on:
        _say(f"{policy.robot}: alerts are on for findings: {', '.join(alerts.events)}")
    next_look = next_status = 0.0
    next_reload, told_ready = time.monotonic() + RELOAD_S, False
    failure = "watcher failed"
    try:
        while not stop:
            rclpy.spin_once(node, timeout_sec=max(0.0, min(next_look - time.monotonic(), 0.1)))
            now = time.monotonic()
            if now < next_look:
                continue
            next_look = now + policy.settings["poll_s"]
            discovery.look()
            events = engine.observe(
                now, {t: _look(node, t) for t in policy.topics}, everyone.look(now) if everyone else ()
            )
            for event in events:
                out.emit(event)  # the local record first
                alerts.offer(for_others(event))
                _say(
                    event.get("message") or "; ".join([f"{policy.robot}: {event['state'].upper()}", *event["reasons"]])
                )
                report_status(now)  # after each one: a Bagel event rule needs a non-match in between
            problem = alerts.problem()
            if bool(problem) != alerts_failing:
                alerts_failing = bool(problem)
                lost = alerts.status()["undelivered"]
                alerts_changed(
                    *(
                        ("failing", problem)
                        if problem
                        else ("working", f"alerts are working again; {lost} not delivered since the start")
                    )
                )
            if events or now >= next_status:
                next_status = now + 1.0
                _tell_systemd("WATCHDOG=1")
                if engine.ready(now) and not told_ready:
                    told_ready = True
                    _tell_systemd("READY=1")
                if now >= next_reload:
                    next_reload, key_warnings = now + RELOAD_S, _key_warnings(security)
                    try:
                        if reload:
                            again, stale = reload()[1:]
                            if again["sha256"] != release["sha256"]:
                                stale = ["another list has been signed and accepted: restart the watcher to use it"]
                    except PolicyError as exc:
                        stale = [f"the list in use is no longer the signed one: {exc}"]
                if not events:
                    report_status(now)
        failure = None
    except Exception as exc:
        failure = f"watcher failed: {type(exc).__name__}: {exc}"
        raise
    finally:
        _tell_systemd("STOPPING=1")
        message = failure or "watcher stopped: nobody is watching this robot"
        lifecycle("stopped", message)
        out.write_status(
            {
                "kind": "status",
                "robot": policy.robot,
                "state": "failed" if failure else "stopped",
                "reasons": [message],
                "commanders": engine.status(time.monotonic())["commanders"],
            }
        )
        waiting = alerts.close(2.0)
        if waiting:
            alerts_changed("failing", f"{waiting} alert(s) were still waiting when the watcher stopped")
        time.sleep(0.2)  # let DDS send it
        node.destroy_node()
        rclpy.try_shutdown()
    return 0


def learn(args):
    for topic in [*args.topic, *([args.motion_topic] if args.motion_topic else [])]:
        _full_name(topic, "topic")
    node, stop = _start("lox_command_watch_learn")
    seen, listeners = {t: {} for t in args.topic}, dict.fromkeys(args.topic, 0)
    unnamed, names, origins, docker = {}, {}, {}, Docker()
    discovery = Discovery(os.environ.get("ROS_DOMAIN_ID"), docker)
    security, identities = Security(os.environ), {}
    own = "/" + (os.environ.get("ROS_SECURITY_ENCLAVE_OVERRIDE") or "/").strip("/")
    everyone, running, most = _Everyone(node, discovery), Holders(discovery.origin), {}
    end = time.monotonic() + args.seconds
    while not stop and time.monotonic() < end:
        rclpy.spin_once(node, timeout_sec=0.1)
        discovery.look()
        if security.state != OFF:
            now = time.monotonic()
            running.see(now, everyone.look(now))
            for key, programs in running.together(now, 0.0, 0.0).items():
                most[security.label(key)] = max(len(programs), most.get(security.label(key), 0))
        for topic in args.topic:
            endpoints, count = _look(node, topic)
            listeners[topic] = max(listeners[topic], count)
            now = {}
            for e in endpoints:
                names[e.gid] = e.name or names.get(e.gid)
                unnamed.setdefault(topic, set()).add(e.gid)
                if names[e.gid]:
                    now[names[e.gid]] = now.get(names[e.gid], 0) + 1
                    identities.setdefault(topic, {}).setdefault(names[e.gid], set()).add(security.name(e.gid))
                    if discovery.origin(e.gid):
                        origins.setdefault(topic, {}).setdefault(names[e.gid], {})[e.gid] = discovery.origin(e.gid)
            for name, n in now.items():
                seen[topic][name] = max(n, seen[topic].get(name, 0))
    node.destroy_node()
    rclpy.try_shutdown()
    if stop:
        raise PolicyError("learning was interrupted; nothing written")
    for topic, gids in unnamed.items():
        seen[topic].update({f"unnamed {g}": 1 for g in gids if not names[g]})
    deaf = [t for t in args.topic if not listeners[t]]
    if deaf:
        raise PolicyError(f"no node is listening on {', '.join(deaf)}: cannot see the robot, nothing written")
    try:
        with open(args.out, "x", encoding="utf-8") as f:
            where = {t: {n: list(found.values()) for n, found in by_name.items()} for t, by_name in origins.items()}
            keys = {t: {n: list(found) for n, found in by_name.items()} for t, by_name in identities.items()}
            if most.get(own) == 1:  # only us; `who` may use the watcher's key beside it
                del most[own]
            f.write(propose(args.robot, seen, args.motion_topic, where, None if security.state == OFF else keys, most))
    except OSError as exc:
        raise PolicyError(f"cannot write {args.out}: {exc.strerror}") from exc
    print(f"Proposal written to {args.out}. Nothing is approved: review it, then fill in approved_by.")
    print(f"Note: {security.words()}.")
    sight = discovery.sight()
    if sight["processes"] != "seen":
        print("Note: cannot see other programs' processes here, so how they were started is not proposed.")
    if docker.error:
        print(f"Note: containers cannot be identified: {docker.error}.")
    return 0


def who(args):
    _say(f"Listening for {args.seconds:g} s, or up to {args.seconds * 3:g} s if discovery is slow...")
    node, stop = _start("lox_command_watch_who", enable_rosout=False, start_parameter_services=False)
    begin = now = time.monotonic()
    discovery = Discovery(os.environ.get("ROS_DOMAIN_ID"), Docker())
    seen = Gather(begin, discovery.origin, Security(os.environ))
    while not stop and (now - begin < args.seconds or not seen.settled(now)) and now - begin < args.seconds * 3:
        rclpy.spin_once(node, timeout_sec=0.1)
        discovery.look()
        topics = {t: (types, *_look(node, t)) for t, types in node.get_topic_names_and_types() if classify(t, types)}
        now = time.monotonic()
        seen.look(now, topics, {_node(*n) or "?" for n in node.get_node_names_and_namespaces()})
    node.destroy_node()
    rclpy.try_shutdown()
    if stop:
        print("Interrupted: no answer.", file=sys.stderr)
        return 2
    report = seen.report(now - begin, os.environ.get("ROS_DOMAIN_ID") or "0", time.time(), seen.settled(now))
    print(json.dumps(report, indent=2) if args.json else render(report))
    return {"motion_topics": 0, "no_motion_topics": 1, "nothing": 2}[report["saw"]]
