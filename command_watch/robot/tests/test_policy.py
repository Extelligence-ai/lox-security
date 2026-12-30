import pytest
import yaml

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
