"""Two programs with one key: caught when both are alive, quiet when one replaced the other."""

import pytest
from lox_command_watch.discovery import Origin
from lox_command_watch.engine import Endpoint, Engine
from lox_command_watch.identity import OPEN, PROVEN, Security
from lox_command_watch.policy import PolicyError, load_policy, parse_policy, propose

NAV, CAMERA = "ae597208aab1", "9a3509db63b6"  # /nav and /rogue; the second has no name here
LIST = {
    "robot": "r1",
    "approved_by": "Sam",
    "topics": {"/cmd_vel": [{"node": "/nav", "identity": "/nav"}, {"node": "/teleop", "identity": "/teleop"}]},
}


class Sim:
    """Programs that announce themselves every 3 s while they run, and stay listed for 20 s after they were killed."""

    def __init__(self, state=PROVEN, **more):
        self.t, self.running, self.killed, self.origins, self.commands = 100.0, {}, {}, {}, {"nav1"}
        security = Security({})
        security.state, security.why = state, "x"
        security.know(["/nav"])
        self.e = Engine(parse_policy(LIST | more), lambda t: t, self.origins.get, security)

    def start(self, name, key=NAV, node="/nav", **origin):
        gid = key + name.encode().hex().ljust(20, "0")
        self.running[name] = [Endpoint(gid, node, "t"), self.t]
        if origin.pop("announces", True):
            self.origins[gid] = Origin(**{"where": {"local"}, **origin})

    def kill(self, name):
        self.killed[name] = (self.running.pop(name)[0], self.t + 20)

    def run(self, seconds):
        out = []
        for _ in range(round(seconds * 10)):
            self.t += 0.1
            for endpoint, last in self.running.values():
                origin = self.origins.get(endpoint.gid)
                if origin and (self.t - last) % 3 < 0.1:
                    origin.heard = self.t
            there = {n: e for n, (e, _) in self.running.items()} | {
                n: e for n, (e, until) in self.killed.items() if until > self.t
            }
            topic = [e for n, e in there.items() if n in self.commands]
            out += self.e.observe(self.t, {"/cmd_vel": (topic, 1)}, list(there.values()))
        return [x for x in out if x.get("rule") == "shared_identity" or "shared_key" in x]


def test_a_copied_key_is_reported_even_if_its_program_commands_nothing():
    s = Sim(holders={"/nav": 1})
    s.start("nav1")
    s.run(30)
    s.start("spy", node="/camera_viewer", where={"10.0.0.9"})
    began = s.t
    (found,) = s.run(20)
    assert (found["event"], found["confidence"], found["topic"]) == ("opened", "high", "/cmd_vel")
    assert found["time_unix"] - began < 9
    assert "2 running programs hold the key of /nav, and 1 may" in found["message"]
    assert found["publisher"]["node"] == "camera_viewer" and "10.0.0.9" in found["message"]
    assert found["shared_key"]["allowed"] == 1 and len(found["shared_key"]["programs"]) == 2
    (shared,) = s.e.status(s.t)["shared_keys"]
    assert [p["node"] for p in shared["programs"]] == ["/nav", "/camera_viewer"]
    s.kill("spy")
    (closed,) = s.run(30)
    assert closed["event"] == "closed" and "no longer shared" in closed["message"]
    assert s.e.status(s.t)["shared_keys"] == []


@pytest.mark.parametrize("pause", [0.0, 1.0, 10.0])
def test_restarts_and_crash_loops_are_quiet(pause):
    s = Sim(holders={"/nav": 1})
    s.commands = {f"nav{i}" for i in range(30)}
    for i in range(30):
        s.start(f"nav{i}")
        assert s.run(1 + i % 7) == []
        s.kill(f"nav{i}")
        assert s.run(pause) == []
    s.start("last")
    assert s.run(60) == []


def test_a_crash_loop_does_not_hide_two_that_run():
    s = Sim(holders={"/nav": 1})
    s.start("nav1")
    s.start("thief")
    found = []
    for i in range(8):
        s.start(f"loop{i}")
        found += s.run(2)
        s.kill(f"loop{i}")
    assert [f["event"] for f in found] == ["opened"]


def test_an_older_list_does_not_say_how_many_so_confidence_is_low():
    s = Sim()
    s.start("nav1")
    s.start("other")
    (found,) = s.run(20)
    assert found["confidence"] == "low" and "does not say how many" in found["low_confidence_reason"]
    assert found["message"].startswith("r1: LOW CONFIDENCE") and found["shared_key"]["allowed"] is None


def test_the_owner_may_allow_more():
    s = Sim(holders={"/nav": 2})
    s.start("nav1")
    s.start("nav2")
    assert s.run(40) == [] and len(s.e.status(s.t)["shared_keys"]) == 1
    s.start("third")
    assert [f["confidence"] for f in s.run(20)] == ["high"]


def test_other_keys_are_noted_unless_the_list_has_them():
    s = Sim()
    s.start("a", CAMERA, "/a")
    s.start("b", CAMERA, "/b")
    (note,) = s.run(30)
    assert note["kind"] == "note" and "says nothing about this key" in note["message"]
    s = Sim(holders={f"key:{CAMERA}": 1})
    s.start("a", CAMERA, "/a")
    s.start("b", CAMERA, "/b")
    (found,) = s.run(30)
    assert found["confidence"] == "high" and found["topic"] is None and "can command" not in found["message"]


def test_one_process_that_joins_twice_is_one_holder():
    s = Sim(holders={"/nav": 1})
    one = {"program": "/nav", "command": "/nav", "container_id": "no container", "started": 5}
    s.start("nav1", **one)
    s.start("nav2", **one)
    assert s.run(40) == []
    s.start("nav3", **one | {"started": 6})
    assert len(s.run(20)) == 1


def test_a_look_up_that_is_not_done_is_waited_for():
    s = Sim(holders={"/nav": 1})
    s.start("nav1", pending={"127.0.0.1"})
    s.start("nav2")
    assert s.run(9) == []
    assert len(s.run(10)) == 1


def test_without_announcements_it_takes_longer():
    s = Sim(holders={"/nav": 1})
    s.start("nav1", announces=False)
    s.start("nav2", announces=False)
    assert s.run(28) == []
    assert len(s.run(5)) == 1


def test_programs_without_a_key_and_robots_without_security():
    s = Sim(holders={"/nav": 1})
    s.start("a", "010f00000000", "/a")
    s.start("b", "010f00000000", "/b")
    assert s.run(40) == []
    s = Sim(OPEN, holders={"/nav": 1})  # anybody could have made up these IDs
    s.start("a")
    s.start("b")
    (found,) = s.run(20)
    assert found["confidence"] == "low" and "not proven" in found["low_confidence_reason"]


def test_learning_never_counts_nobody():
    s = Sim()
    s.start("nav1")
    s.run(0.1)
    (gid,) = s.origins
    s.origins[gid].heard = s.t - 2  # announced before the graph showed it, and not since
    assert [len(p) for p in s.e.holders.together(s.t, 0.0, 0.0).values()] == [1]
    s.start("nav2")
    s.run(0.1)
    assert [len(p) for p in s.e.holders.together(s.t, 0.0, 0.0).values()] == [1]  # it may have replaced the first


def test_the_list(tmp_path):
    for bad in ([1], {"nav": 1}, {"/nav": 0}, {"/nav": True}, {3: 1}):
        with pytest.raises(PolicyError, match="holders"):
            parse_policy(LIST | {"holders": bad})
    assert parse_policy(LIST).holders == {}
    text = propose("r1", {"/cmd_vel": {"/nav": 1}}, None, {}, {"/cmd_vel": {"/nav": ["/nav"]}}, {"/nav": 1, "/": 3})
    (tmp_path / "p.yaml").write_text(text.replace('approved_by: ""', "approved_by: Sam"))
    assert load_policy(tmp_path / "p.yaml").holders == {"/nav": 1, "/": 3} and "shared: the key cannot" in text
