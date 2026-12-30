"""The watcher's decisions, with time and the ROS graph supplied by the test."""

from lox_command_watch.discovery import Origin
from lox_command_watch.engine import Endpoint, Engine
from lox_command_watch.identity import PROVEN, Security
from lox_command_watch.policy import parse_policy

OK = "/collision_monitor"


class Sim:
    """Polls every 0.1 s, with odometry, until told otherwise."""

    def __init__(self, count=1, origin=None, identity=None, security=None, more=None, **settings):
        self.e = Engine(
            parse_policy(
                {
                    "robot": "r1",
                    "approved_by": "Sam",
                    "topics": {"/cmd_vel": [{"node": OK, "count": count, "origin": origin, "identity": identity}]},
                    "motion": {"topic": "/odom"},
                    "settings": settings,
                }
            ),
            wall=lambda t: t,
            origin=lambda gid: self.origins.get(gid),
            security=security,
            **(more or {}),
        )
        self.origins, self.there = {}, []
        self.t, self.pubs, self.subs, self.speed, self.out = 100.0, {"ok1": OK}, 1, 0.0, []

    def run(self, seconds):
        start = len(self.out)
        for _ in range(round(seconds * 10)):
            self.t += 0.1
            if self.speed is not None:
                self.e.odometry(self.t, self.speed, 0.0)
            eps = [Endpoint(gid, name, "geometry_msgs/msg/Twist") for gid, name in self.pubs.items()]
            out = self.e.observe(self.t, {"/cmd_vel": (eps, self.subs)})
            self.there += [x for x in out if "present_at_start" in x]  # said once in every run
            self.out += [x for x in out if "present_at_start" not in x]
        return self.out[start:]

    def findings(self, seconds):
        return [x for x in self.run(seconds) if x["kind"] == "finding"]


def warm(**kw):
    s = Sim(**kw)
    s.run(2)
    return s


def events(found):
    return [(f["event"], f["rule"]) for f in found]


def test_approved_publisher_is_quiet_and_listed():
    s = warm()
    assert s.findings(60) == []
    status = s.e.status(s.t)
    assert status["state"] == "watching"
    assert [p["node"] for p in status["commanders"]["/cmd_vel"]] == [OK]


def test_rogue_raises_one_complete_finding_then_closes():
    s = warm()
    s.pubs["bad"] = "/ns/rogue"
    found = s.findings(30)
    assert events(found) == [("opened", "unapproved_publisher")]
    f = found[0]
    assert (f["robot"], f["topic"], f["publisher"]["node"], f["publisher"]["namespace"]) == (
        "r1",
        "/cmd_vel",
        "rogue",
        "/ns",
    )
    assert f["publisher"]["endpoints"][0]["id"] == "bad"
    assert f["motion"]["result"] == "not_seen" and f["approved_present"] == [OK]
    assert "caused" not in f["message"]
    del s.pubs["bad"]
    closed = s.findings(10)
    assert events(closed) == [("closed", "unapproved_publisher")]
    assert closed[0]["finding_id"] == f["finding_id"]


def test_motion_that_starts_later_is_reported_once():
    s = warm()
    s.pubs["bad"] = "/rogue"
    s.findings(1)
    s.speed = 0.2
    moved = s.findings(5)
    assert events(moved) == [("motion", "unapproved_publisher")]
    assert moved[0]["motion"]["result"] == "followed"
    assert 0.9 < moved[0]["motion"]["seconds_after_seen"] < 1.2
    assert "motion followed" in moved[0]["message"]
    s.speed = 0.0
    s.run(1)
    s.speed = 0.3
    assert s.findings(3) == []
    s.pubs.pop("bad")
    closed = s.findings(10)[0]
    assert closed["motion"]["result"] == "followed" and closed["motion"]["peak_linear_mps"] == 0.3


def test_robot_already_moving_is_not_called_followed():
    s = warm()
    s.speed = 0.2
    s.run(2)
    s.pubs["bad"] = "/rogue"
    found = s.findings(5)
    assert events(found) == [("opened", "unapproved_publisher")]
    assert found[0]["motion"]["result"] == "already_moving"


def test_motion_between_last_clean_look_and_detection_counts_as_followed():
    s = warm()
    s.pubs["bad"] = "/rogue"
    s.speed = 0.2
    f = s.findings(0.1)[0]
    assert f["motion"]["result"] == "followed" and " -" not in f["message"]


def test_motion_after_the_publisher_left_is_not_blamed_on_it():
    s = warm()
    s.pubs["bad"] = "/rogue"
    s.run(1)
    del s.pubs["bad"]
    s.run(2)
    s.speed = 0.2
    found = s.findings(10)
    assert events(found) == [("closed", "unapproved_publisher")]
    assert found[0]["motion"]["result"] == "not_seen"


def test_no_odometry_means_unknown_and_degraded():
    s = warm()
    s.speed = None
    s.run(5)
    s.pubs["bad"] = "/rogue"
    assert s.findings(1)[0]["motion"]["result"] == "unknown"
    assert s.e.status(s.t)["state"] == "degraded"


def test_odometry_returning_while_moving_is_not_called_followed():
    s = warm()
    s.speed = None
    s.pubs["bad"] = "/rogue"
    s.run(5)
    s.speed = 0.2
    assert s.findings(2) == []


def test_flapping_rogue_stays_one_finding():
    s = warm()
    found = []
    for i in range(20):
        s.pubs[f"bad{i}"] = "/rogue"
        found += s.findings(1)
        del s.pubs[f"bad{i}"]
        found += s.findings(1)
    assert events(found) == [("opened", "unapproved_publisher")]
    assert len(s.findings(10)[0]["publisher"]["endpoints"]) <= 20


def test_clean_and_crash_restarts_are_quiet():
    s = warm()
    s.pubs = {}
    assert s.findings(3) == []
    s.pubs = {"g0": OK}
    ghosts = []
    found = []
    for i in range(1, 30):  # killed every 3 s; each old endpoint lingers for 20 s
        s.pubs[f"g{i}"] = OK
        ghosts.append((s.t + 20, f"g{i - 1}"))
        for _ in range(30):
            found += s.findings(0.1)
            for g in [g for g in ghosts if g[0] <= s.t]:
                s.pubs.pop(g[1])
                ghosts.remove(g)
    assert found == []


def test_duplicate_of_an_approved_name():
    s = warm()
    s.run(40)
    s.pubs["fake"] = OK
    assert s.findings(29) == []
    f = s.findings(2)
    assert events(f) == [("opened", "duplicate_approved_name")]
    assert {e["id"] for e in f[0]["publisher"]["endpoints"]} == {"ok1", "fake"}
    del s.pubs["fake"]
    assert events(s.findings(10)) == [("closed", "duplicate_approved_name")]


def test_count_allows_that_many():
    s = warm(count=2)
    s.pubs["ok2"] = OK
    assert s.findings(60) == []


def test_name_that_arrives_late_is_quiet_but_one_that_never_does_is_not():
    s = warm()
    s.pubs = {"new": None}
    assert s.findings(1) == []
    s.pubs = {"new": OK}
    assert s.findings(5) == []
    s.pubs = {"new": None}  # name withdrawn during shutdown: keep the last one known
    assert s.findings(5) == []
    s.pubs = {"new": OK, "raw": None}
    assert events(s.findings(5)) == [("opened", "unidentified_publisher")]


def test_no_listener_is_blind_and_holds_findings_open():
    s = warm()
    s.pubs["bad"] = "/rogue"
    s.run(1)
    s.pubs, s.subs = {}, 0
    out = s.run(30)
    assert [x["state"] for x in out if x["kind"] == "health"] == ["blind"]
    assert [x for x in out if x["kind"] == "finding"] == []
    s.pubs, s.subs = {"ok1": OK}, 1
    out = s.run(10)
    assert [x["state"] for x in out if x["kind"] == "health"] == ["watching"]
    assert events([x for x in out if x["kind"] == "finding"]) == [("closed", "unapproved_publisher")]


def test_blind_from_the_start_is_reported():
    s = Sim()
    s.pubs, s.subs = {}, 0
    out = s.run(15)
    assert [x["state"] for x in out] == ["blind"]
    assert "/cmd_vel" in out[0]["reasons"][0]


def test_flood_is_capped_and_counted():
    s = warm()
    s.pubs.update({f"b{i}": f"/rogue_{i}" for i in range(150)})
    out = s.run(2)
    assert len([x for x in out if x["kind"] == "finding"]) == 100
    health = [x for x in out if x["kind"] == "health"]
    assert [h["state"] for h in health] == ["degraded"]
    assert s.e.status(s.t)["suppressed"] == 50


def test_a_clock_step_does_not_rewrite_history():
    s = warm()
    step = [0.0]
    s.e.wall = lambda t: t + step[0]
    s.pubs["bad"] = "/rogue"
    s.speed = 0.2
    first = s.findings(1)[0]
    step[0] = 500.0
    del s.pubs["bad"]
    last = s.findings(10)[0]
    assert last["first_seen_unix"] == first["first_seen_unix"]
    assert last["publisher"]["endpoints"] == first["publisher"]["endpoints"]
    assert last["motion"]["started_unix"] == first["motion"]["started_unix"]


def test_publisher_that_leaves_before_naming_itself_is_noted_while_an_approved_one_is_away():
    """An approved node can look like this while it shuts down (seen in measurements), so it is not a finding."""
    s = warm()
    del s.pubs["ok1"]
    s.pubs["fast"] = None
    s.run(1)
    del s.pubs["fast"]
    out = s.run(1)
    s.pubs["ok2"] = OK
    out += s.run(15)
    assert [(x["kind"], x["topic"], x["endpoint"]) for x in out] == [
        ("note", "/cmd_vel", "fast"),
        ("note", "/cmd_vel", "ok2"),  # and the restart itself
    ]


def test_unnamed_publisher_that_leaves_beside_every_approved_one_is_a_finding():
    """Seen on a loaded simulated TurtleBot3: a one-second rogue discovered 0.1 s before it left."""
    s = warm()
    s.pubs["fast"] = None
    s.run(0.1)
    del s.pubs["fast"]
    out = s.run(10)
    assert [(x["kind"], x["event"], x["rule"]) for x in out] == [
        ("finding", "opened", "unidentified_publisher"),
        ("finding", "closed", "unidentified_publisher"),
    ]
    assert out[0]["publisher"]["endpoints"][0]["id"] == "fast" and out[0]["approved_present"] == [OK]
    assert [x["confidence"] for x in out] == ["low", "low"]
    why = (
        "it could be a stranger that left within about a second, or an approved node's replacement that died right "
        "after a crash; no motion seen"
    )
    assert [x["message"] for x in out] == [
        f"r1: LOW CONFIDENCE: a publisher on /cmd_vel left before saying which node it is; {why}",
        f"r1: LOW CONFIDENCE: a publisher on /cmd_vel left before saying which node it is (report closed); {why}",
    ]


def test_every_other_finding_has_high_confidence():
    s = warm()
    s.run(40)
    s.pubs.update(bad="/rogue", raw=None, fake=OK)
    out = s.findings(35)
    s.pubs = {"ok1": OK}
    out += s.findings(10)
    assert {(x["rule"], x["confidence"]) for x in out} == {
        ("unapproved_publisher", "high"),
        ("unidentified_publisher", "high"),
        ("duplicate_approved_name", "high"),
    }
    assert len(out) == 6 and not any("CONFIDENCE" in x["message"] for x in out)


def test_low_confidence_finding_does_not_hide_a_confirmed_one_from_the_same_publisher():
    s = warm()
    s.pubs["raw"] = None
    s.run(0.5)
    del s.pubs["raw"]
    s.run(1)
    s.pubs["raw"] = None  # back, and this time it stays
    assert [(x["event"], x["confidence"]) for x in s.run(4)] == [("opened", "high")]


def test_every_approved_publisher_must_be_present_to_report_one_that_left_unnamed():
    s = warm(count=2)  # only one of the two is running, so the unnamed one may be the other
    s.pubs["fast"] = None
    s.run(0.5)
    del s.pubs["fast"]
    assert [x["kind"] for x in s.run(10)] == ["note"]


def test_known_false_alarm_when_a_crashed_nodes_new_copy_dies_unnamed_has_low_confidence():
    """KNOWN LIMIT: this raises a false alarm. The owner chose to keep it, marked as low confidence.

    A killed node stays on the graph until its DDS lease ends (about 20 s), so it still counts as present. If its new
    copy also dies before its name arrives, that looks exactly like a short-lived stranger.
    """
    s = warm()  # "ok1" is killed now, but its endpoint lingers
    s.pubs["copy"] = None
    s.run(0.8)
    del s.pubs["copy"]  # the new copy died within a second, never named
    s.pubs["copy2"] = OK  # the next one stays up
    out = s.run(18)
    del s.pubs["ok1"]  # the lease of the killed one ends
    out += s.run(40)
    assert [(x["event"], x["rule"], x["confidence"]) for x in out if x["kind"] == "finding"] == [
        ("opened", "unidentified_publisher", "low"),
        ("closed", "unidentified_publisher", "low"),
    ]
    assert "an approved node's replacement that died right after a crash" in out[0]["message"]


def test_crash_restart_whose_new_copy_is_named_before_it_dies_is_quiet():
    s = warm()
    s.pubs["copy"] = None
    s.run(0.3)
    s.pubs["copy"] = OK
    s.run(0.3)
    del s.pubs["copy"]
    assert s.findings(18) == []


def test_unidentified_finding_does_not_also_leave_a_note():
    s = warm()
    s.pubs["raw"] = None
    s.run(5)
    del s.pubs["raw"]
    assert [x["kind"] for x in s.run(10)] == ["finding"]


def restart(where, away=1.0, network=None, usual="10.0.0.5", goodbye=True, **settings):
    """The approved node leaves and a new publisher with its name comes from ``where``. Returns the simulation."""
    s = Sim(**settings)
    s.origins["ok1"] = Origin({usual}, network)
    s.run(5)
    s.origins["ok1"].goodbye = goodbye
    del s.pubs["ok1"]
    s.run(away)
    s.pubs["new"] = OK
    if where:
        s.origins["new"] = Origin({where}, network)
    return s


def test_restart_on_the_same_machine_is_only_noted():
    for goodbye, left in ((True, "said_goodbye"), (False, "went_silent")):
        s = restart("10.0.0.5", goodbye=goodbye)
        out = s.run(60)
        assert [x["kind"] for x in out] == ["note"]
        assert out[0]["replacement"] == {
            "addresses": ["10.0.0.5"],
            "usual_addresses": ["10.0.0.5"],
            "previous_endpoint": "ok1",
            "previous": left,
            "seconds_away": 1.1,
        }


def test_an_approved_name_that_moves_to_another_machine_is_reported_at_once():
    s = restart("10.0.0.9", goodbye=False)
    f = s.findings(0.1)
    assert events(f) == [("opened", "replaced_publisher")] and f[0]["confidence"] == "high"
    assert "low_confidence_reason" not in f[0]
    assert "from another address (10.0.0.9; before, 10.0.0.5)" in f[0]["message"]
    assert f[0]["replacement"]["previous"] == "went_silent"
    assert s.findings(60) == []  # one finding while it stays
    del s.pubs["new"]
    s.pubs["ok2"], s.origins["ok2"] = OK, Origin({"10.0.0.5"})
    assert events(s.findings(10)) == [("closed", "replaced_publisher")]  # the real one is not reported


def test_takeover_right_after_a_kill_while_the_killed_one_is_still_listed():
    s = warm()
    s.origins["ok1"] = Origin({"10.0.0.5"})
    s.run(5)
    s.pubs["new"], s.origins["new"] = OK, Origin({"10.0.0.9"})
    f = s.findings(1)
    assert events(f) == [("opened", "replaced_publisher")] and f[0]["confidence"] == "high"
    assert f[0]["replacement"]["previous"] == "is_still_listed"


def test_a_swap_inside_one_container_network_has_low_confidence():
    s = restart("10.0.0.9", network="10.0.0.0/28")
    f = s.findings(1)[0]
    assert (f["rule"], f["confidence"]) == ("replaced_publisher", "low")
    assert f["low_confidence_reason"] == "containers on one network can swap addresses when several restart"
    assert f["message"].startswith("r1: LOW CONFIDENCE: a new publisher named /collision_monitor, from another")


def test_a_late_return_has_low_confidence_unless_the_whole_robot_was_away():
    f = restart("10.0.0.5", away=90).findings(1)
    assert events(f) == [("opened", "replaced_publisher")] and f[0]["confidence"] == "low"
    assert "after the name was away for 90 s" in f[0]["message"]
    s = restart("10.0.0.5", away=0)
    s.pubs, s.subs = {}, 0
    s.run(90)
    s.pubs, s.subs = {"new": OK}, 1
    assert s.findings(30) == []


def test_a_late_return_from_another_machine_has_high_confidence():
    f = restart("10.0.0.9", away=90).findings(1)[0]
    assert f["confidence"] == "high" and "another address" in f["message"] and "away for 90 s" in f["message"]


def test_a_replacement_that_shows_no_address_has_low_confidence_after_a_while():
    s = restart(None)
    assert s.findings(9) == []
    f = s.findings(3)
    assert events(f) == [("opened", "replaced_publisher")] and f[0]["confidence"] == "low"


def test_the_usual_address_can_be_learnt_late_and_several_machines_can_share_a_name():
    s = warm(count=2)
    s.run(20)
    s.origins["ok1"] = Origin({"10.0.0.5"})  # its announcement was lost until now
    s.run(1)
    s.pubs["ok2"], s.origins["ok2"] = OK, Origin({"10.0.0.6"})
    assert s.findings(40) == []
    del s.pubs["ok2"]
    s.pubs["new"], s.origins["new"] = OK, Origin({"10.0.0.7"})
    assert events(s.findings(1)) == [("opened", "replaced_publisher")]


def test_machine_with_several_addresses_matches_by_any_of_them():
    s = restart("10.0.0.5")
    s.origins["new"].where.add("192.168.1.2")
    assert s.findings(30) == []


def killed_before_its_address_was_heard(old="ok1", new="new"):
    """The real one dies seconds after the watcher started, and a program on another machine takes its name."""
    s = Sim()
    s.pubs = {old: OK}
    s.run(2)
    s.pubs = {new: OK}
    s.origins[new] = Origin({"10.0.0.9"})
    return s


def test_a_taker_does_not_become_the_usual_one_unnoticed():
    """Found in a measurement under heavy load: the taker was only noted, and then the real one was reported."""
    s = killed_before_its_address_was_heard()
    f = s.findings(1)
    assert events(f) == [("opened", "replaced_publisher")] and f[0]["confidence"] == "low"
    assert f[0]["low_confidence_reason"] == "the first program of this name was gone before its address was known"
    s.pubs, s.origins["ok2"] = {"ok2": OK}, Origin({"10.0.0.5"})
    back = s.findings(1)  # we cannot know which of the two is the real one, so this is not high either
    assert [f["confidence"] for f in back] == [] or {f["confidence"] for f in back} == {"low"}


def test_an_early_restart_on_the_same_machine_is_quiet_with_fast_dds():
    s = killed_before_its_address_was_heard("010f32a71c00b057" + "0" * 16, "010f32a73a0027e2" + "0" * 16)
    s.pubs["010f32a71c00b057" + "0" * 16] = OK  # the killed one stays listed for a while
    assert s.findings(30) == []
    s.pubs, s.origins["bad"] = {"bad": OK}, Origin({"10.0.0.7"})
    assert [f["confidence"] for f in s.findings(1)] == ["high"]


def test_a_replacement_that_leaves_before_its_address_is_known_is_noted():
    s = restart(None)
    s.run(1)
    del s.pubs["new"]
    out = s.run(1)
    assert [x["kind"] for x in out] == ["note"] and "left before its address was known" in out[0]["message"]


def test_another_program_or_user_on_the_same_machine_is_reported():
    for change in ({"program": "/tmp/rogue"}, {"uid": 1001}):
        s = Sim()
        s.origins["ok1"] = Origin({"local"}, program="/opt/nav", uid=1000)
        s.run(5)
        s.pubs = {"new": OK}
        s.origins["new"] = Origin({"local"}, **({"program": "/opt/nav", "uid": 1000} | change))
        f = s.findings(1)
        assert events(f) == [("opened", "replaced_publisher")] and f[0]["confidence"] == "high"
        assert "the earlier one was from this machine (program /opt/nav, user 1000)" in f[0]["message"]
        assert f[0]["publisher"]["origin"]["addresses"] == ["local"]


HERE = {"address": ["local", "10.0.0.0/28"], "program": "/opt/nav", "uid": 1000}


def test_approved_origin_is_quiet_and_a_wrong_one_is_reported_even_from_the_start():
    for origin, words in (
        (Origin({"192.168.1.9"}), "from 192.168.1.9, which is not where it was approved"),
        (Origin({"local"}, program="/tmp/x", uid=1000), "but program /opt/nav was approved"),
        (Origin({"local"}, program="/opt/nav", uid=0), "but user 1000 was approved"),
    ):
        s = Sim(origin=HERE)
        s.origins["ok1"] = origin
        f = s.findings(30)
        assert events(f) == [("opened", "unapproved_origin")] and f[0]["confidence"] == "high"
        assert words in f[0]["message"]
        s.pubs, s.origins["ok2"] = {"ok2": OK}, Origin({"local"}, program="/opt/nav", uid=1000)
        assert events(s.findings(30)) == [("closed", "unapproved_origin")]  # the wrong one never became the usual one


def test_an_origin_that_cannot_be_seen_has_low_confidence_until_it_is():
    s = Sim(origin=HERE)
    s.origins["ok1"] = Origin({"local"}, uid=1000)
    assert s.findings(9) == []
    f = s.findings(3)
    assert events(f) == [("opened", "unapproved_origin")] and f[0]["confidence"] == "low"
    assert f[0]["low_confidence_reason"] == "the watcher could not look up the program"
    s.origins["ok1"].program = "/opt/nav"
    assert events(s.findings(10)) == [("closed", "unapproved_origin")]
    s.origins["ok1"] = None
    s.pubs, s.origins["x"] = {"x": OK}, None
    assert "without showing which address" in s.findings(12)[0]["message"]


def test_an_approved_container_network_still_notices_a_swap():
    s = Sim(origin={"address": "10.0.0.0/28"})
    s.origins["ok1"] = Origin({"10.0.0.5"}, "10.0.0.0/28")
    s.run(5)
    s.pubs, s.origins["new"] = {"new": OK}, Origin({"10.0.0.6"}, "10.0.0.0/28")
    assert [(f["rule"], f["confidence"]) for f in s.findings(2)] == [("replaced_publisher", "low")]


NAV, OTHER = "ae597208aab1" + "0" * 20, "9a3509db63b6" + "0" * 20  # endpoint IDs with the keys of /nav and /rogue


def secured_sim(**more):
    security = Security({}).know(["/nav"])
    security.state = PROVEN
    s = Sim(identity="/nav", security=security, **more)
    s.pubs = {NAV: OK}
    return s


def test_the_approved_key_is_quiet_also_over_restarts():
    s = secured_sim()
    assert s.findings(5) == []
    s.pubs = {NAV[:-1] + "1": OK}
    out = s.run(20)
    assert [x["kind"] for x in out] == ["note"] and "it proved the approved key" in out[0]["message"]
    assert s.e.status(s.t)["commanders"]["/cmd_vel"][0]["identities"] == [{"enclave_or_key": "/nav", "proven": True}]


def test_an_approved_name_with_another_key_is_reported_at_once():
    for gid, words, shown in (
        (OTHER, "which holds the key of key:9a3509db63b6, while", "key:9a3509db63b6"),
        ("010f" + "0" * 28, "which showed no key, while the key of /nav was approved", None),
    ):
        s = secured_sim()
        s.run(5)
        s.pubs = {gid: OK}
        f = s.findings(0.1)
        assert events(f) == [("opened", "unapproved_identity")] and f[0]["confidence"] == "high"
        assert words in f[0]["message"] and f[0]["publisher"]["identity"]["enclave_or_key"] == shown
        s.pubs = {NAV: OK}
        assert events(s.findings(30)) == [("closed", "unapproved_identity")]


def test_findings_have_no_identity_without_security():
    s = warm()
    s.pubs["bad"] = "/rogue"
    assert "identity" not in s.findings(1)[0]["publisher"]
    assert "identities" not in s.e.status(s.t)["commanders"]["/cmd_vel"][0]


PLACE = {
    "uid": 0,
    "program": "/opt/nav",
    "command": "/opt/nav -x",
    "unit": "no systemd unit",
    "parent": "/sbin/docker-init -- nav",
    "parent_program": "/sbin/docker-init",
    "container_id": "a" * 64,
    "container": "nav-ctl-1",
    "images": ("sha256:1",),
    "compose": "nav/ctl",
}
NET = "172.18.0.0/16"


def place(where="172.18.0.3", **change):
    return Origin({where}, NET, **(PLACE | change))


def replaced_by(new, sim=None):
    """The real node is gone and one with this origin takes its name."""
    s = sim or Sim()
    s.origins = {"ok1": place(), "new": new}
    s.run(5)
    s.pubs = {"new": OK}
    return s.run(3)


def test_a_restart_in_the_same_place_is_noted_as_such_also_with_a_swapped_address():
    for new in (place(container_id="b" * 64), place("172.18.0.7", container_id="b" * 64, container="nav-ctl-2")):
        (note,) = replaced_by(new)
        assert note["kind"] == "note" and "the way it was started are the same" in note["message"]


def test_a_change_of_place_has_the_confidence_that_an_owner_could_not_explain_it():
    for change, confidence in (
        ({"compose": "x/rogue", "container": "x-rogue-1"}, "high"),
        ({"program": "/opt/evil"}, "high"),
        ({"container_id": "no container", "container": "no container", "compose": "no container"}, "high"),
        ({"images": ("sha256:2",)}, "low"),
        ({"parent": "container runtime", "parent_program": "container runtime"}, "low"),
        ({"command": "/opt/nav -y"}, "low"),
        ({"unit": "a login session"}, "low"),
    ):
        (f,) = replaced_by(place(**change))
        assert (f["rule"], f["confidence"]) == ("replaced_publisher", confidence), change
    (f,) = replaced_by(place("172.18.0.9", compose="x/rogue"))
    assert f["confidence"] == "high" and "of compose service x/rogue" in f["message"]
    (f,) = replaced_by(Origin({"172.18.0.9"}, NET))  # nothing can be looked up: as before
    assert f["confidence"] == "low" and "swap addresses" in f["message"]


def test_waits_for_the_look_up():
    s, new = Sim(), Origin({"172.18.0.3"}, NET, pending=True)
    assert replaced_by(new, s) == []
    vars(new).update(PLACE | {"compose": "x/rogue", "pending": False})
    assert events(s.findings(1)) == [("opened", "replaced_publisher")]


def test_an_approved_place_is_checked_at_once_and_command_lines_stay_here():
    approved = {k: PLACE[k] for k in ("compose", "parent", "command")}
    new = place(parent="container runtime", parent_program="container runtime", command="/opt/nav --token s3cret")
    f = next(x for x in replaced_by(new, Sim(origin=approved)) if x["kind"] == "finding")
    assert (f["rule"], f["confidence"]) == ("unapproved_origin", "high")
    assert "whose parent process is not the approved one" in f["message"]
    assert f["publisher"]["origin"]["started_by"] == "container runtime"
    assert f.pop("local") == {"command": "/opt/nav --token s3cret", "started_by": "container runtime"}
    assert "s3cret" not in str(f)


def test_says_who_was_there_before_the_watcher_and_when_the_robot_may_start():
    s = Sim()
    s.run(2)
    assert not s.there and not s.e.status(s.t)["ready"]
    s.run(20)
    (note,) = s.there
    assert note["present_at_start"] == {"/cmd_vel": [OK]} and note["kind"] == "note" and s.e.status(s.t)["ready"]
    s = Sim()
    s.pubs = {}
    s.run(4)
    s.pubs = {"ok1": OK}
    assert s.findings(20) == [] and s.there == []


def test_a_publisher_from_before_a_watcher_that_starts_first_is_a_low_finding():
    s = Sim(more={"first": True})
    (f,) = s.findings(60)
    assert (f["rule"], f["confidence"]) == ("present_at_start", "low") and "was already there" in f["message"]
    s.pubs = {}
    assert events(s.findings(10)) == [("closed", "present_at_start")]
    s.pubs = {"new": OK}
    assert s.findings(40) == []


def test_publishers_that_the_last_run_saw_or_that_hold_the_approved_key_are_not_reported():
    assert Sim(more={"first": True, "known": ["ok1"]}).findings(20) == []
    assert events(Sim(more={"first": True, "known": ["other"]}).findings(20)) == [("opened", "present_at_start")]
    assert secured_sim(more={"first": True}).findings(20) == []


def test_a_program_older_than_the_watcher_is_known_as_such_however_late_it_is_found():
    for started, found in ((99, ["present_at_start"]), (101, [])):
        s = Sim(more={"first": True, "began": 100})
        s.pubs, s.origins = {}, {"ok1": place(started=started)}
        s.run(10)
        s.pubs = {"ok1": OK}
        assert [f["rule"] for f in s.findings(20)] == found


def test_the_real_node_after_an_early_impostor_is_only_a_low_finding():
    s = Sim(more={"first": True})
    s.origins = {"ok1": place(program="/opt/evil"), "new": place()}
    s.run(20)
    s.pubs = {"new": OK}
    f = [x for x in s.findings(3) if x["event"] == "opened"]
    assert [(x["rule"], x["confidence"]) for x in f] == [("replaced_publisher", "low")]
    assert "may have been the wrong one" in f[0]["low_confidence_reason"]
