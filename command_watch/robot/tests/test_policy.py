import pytest
import yaml
from lox_command_watch.discovery import Origin
from lox_command_watch.policy import PolicyError, load_policy, parse_policy, propose

GOOD = {
    "robot": "r1",
    "approved_by": "Sam",
    "topics": {"/cmd_vel": [{"node": "/collision_monitor"}]},
    "motion": {"topic": "/odom"},
}


def test_good_policy():
    p = parse_policy(GOOD)
    assert p.topics == {"/cmd_vel": {"/collision_monitor": 1}}
    assert p.motion_topic == "/odom" and p.settings["restart_grace_s"] == 30.0


@pytest.mark.parametrize(
    "change",
    [
        {"approved_by": ""},
        {"approved_by": None},
        {"approved_by": "  "},
        {"robot": ""},
        {"topics": {}},
        {"topics": {"cmd_vel": []}},
        {"topics": {"/cmd_vel": [{"node": "collision_monitor"}]}},
        {"topics": {"/cmd_vel": [{"node": "/a", "count": 0}]}},
        {"topics": {"/cmd_vel": [{"node": "/a", "cout": 2}]}},
        {"topics": {"/cmd_vel": [{"node": "/a"}, {"node": "/a"}]}},
        *(
            {"topics": {"/cmd_vel": [{"node": "/a", "origin": origin}]}}
            for origin in (
                {},
                "local",
                {"adress": "local"},
                {"address": "robot.local"},
                {"address": "10.0.0.1/8"},
                {"address": []},
                {"address": [7]},
                {"program": ""},
                {"uid": "root"},
                {"uid": True},
            )
        ),
        *({"topics": {"/cmd_vel": [{"node": "/a", "identity": i}]}} for i in ("nav", "CN=/nav", "", 7, "key:12")),
        {"tpoics": {}},
        {"settings": {"restart_grace_s": -1}},
        {"settings": {"restart_grace_s": float("nan")}},
        {"settings": {"nope": 1}},
        {"motion": {"topic": "odom"}},
    ],
)
def test_bad_policy_is_refused(change):
    with pytest.raises(PolicyError):
        parse_policy({**GOOD, **change})


def test_missing_or_broken_file_is_refused(tmp_path):
    with pytest.raises(PolicyError):
        load_policy(tmp_path / "none.yaml")
    (tmp_path / "bad.yaml").write_text("robot: [")
    with pytest.raises(PolicyError):
        load_policy(tmp_path / "bad.yaml")


def test_proposal_is_not_approved_until_the_owner_signs():
    text = propose("r1", {"/cmd_vel": {"/collision_monitor": 1, "/teleop": 2}}, "/odom")
    raw = yaml.safe_load(text)
    with pytest.raises(PolicyError, match="approved_by"):
        parse_policy(raw)
    raw["approved_by"] = "Sam"
    assert parse_policy(raw).topics["/cmd_vel"] == {"/collision_monitor": 1, "/teleop": 2}
    assert "2 at once" in text


def test_hostile_names_never_reach_the_proposal_as_entries():
    text = propose("r1", {"/cmd_vel": {"/ok": 1, "/x\napproved_by: evil": 1, "": 1}}, None)
    raw = yaml.safe_load(text)
    assert raw["approved_by"] == "" and raw["topics"] == {"/cmd_vel": [{"node": "/ok", "count": 1}]}
    assert "2 publisher(s)" in text


def test_origin_is_optional_and_proposed_from_what_was_seen():
    assert parse_policy(GOOD).origins == {}
    seen = {"/cmd_vel": {"/nav": 1, "/far": 1, "/box": 1, "/unseen": 1}}
    origins = {
        "/cmd_vel": {
            "/nav": [Origin({"local"}, program="/usr/bin/python3 /opt/a: #b", uid=1000)],
            "/far": [Origin({"192.168.1.9"})],
            "/box": [Origin({"172.18.0.3"}, "172.18.0.0/16")],
            "/unseen": [Origin()],
        }
    }
    text = propose("r1", seen, None, origins)
    raw = yaml.safe_load(text)
    assert {e["node"]: e.get("origin") for e in raw["topics"]["/cmd_vel"]} == {
        "/nav": {"address": ["local"], "program": "/usr/bin/python3 /opt/a: #b", "uid": 1000},
        "/far": {"address": ["192.168.1.9"]},
        "/box": {"address": ["172.18.0.0/16"]},
        "/unseen": None,
    }
    assert "a container at 172.18.0.3" in text and "its address was not seen" in text
    p = parse_policy(raw | {"approved_by": "Sam"})
    assert p.origins["/cmd_vel"]["/box"].refuse(Origin({"172.18.0.99"})) is None
    assert p.origins["/cmd_vel"]["/box"].refuse(Origin({"192.168.1.9"}))[1] == ""
    assert "/unseen" not in p.origins["/cmd_vel"]


def test_identity_is_optional_and_proposed_only_with_security():
    assert parse_policy(GOOD).identities == {}
    seen = {"/cmd_vel": {"/nav": 1, "/two": 1, "/none": 1, "/raw": 1}}
    keys = {"/cmd_vel": {"/nav": ["/nav"], "/two": ["/a", "/b"], "/none": [None], "/raw": ["key:ae597208aab1"]}}
    raw = yaml.safe_load(propose("r1", seen, None, {}, keys))
    assert {e["node"]: e.get("identity") for e in raw["topics"]["/cmd_vel"]} == {
        "/nav": "/nav",
        "/raw": "key:ae597208aab1",
        "/two": None,
        "/none": None,
    }
    p = parse_policy(raw | {"approved_by": "Sam"})
    assert p.identities == {"/cmd_vel": {"/nav": "/nav", "/raw": "key:ae597208aab1"}}
    assert "identity:" not in propose("r1", seen, None, {}, None)
