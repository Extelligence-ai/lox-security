"""Command Watch's approved list as part of a signed release. Here, because this suite has the signing libraries."""

import sys
from datetime import timedelta
from pathlib import Path

import pytest
from lox_release_proof.verify import verify
from testkit import NOW, Owner

sys.path.append(str(Path(__file__).parents[3] / "command_watch/robot"))
from lox_command_watch.policy import PolicyError
from lox_command_watch.signed import PATH, load_signed

LIST = b"robot: r1\napproved_by: Sam\ntopics:\n  /cmd_vel: [{node: /nav}]\n"


@pytest.fixture
def accept(robot, owner, bundle, tmp_path):
    """The robot accepts a release; gives the list's path on the robot and the trust state."""

    def go(files=None, **release):
        path = bundle(owner.release({PATH: LIST} if files is None else files, **release))
        assert verify(robot, path, None, manifest_only=True, accept=True, now=NOW).ok
        (tmp_path / "approved.yaml").write_bytes(LIST)
        return tmp_path / "approved.yaml", robot.path

    return go


def test_a_signed_list_is_accepted_and_says_which_release_it_is_from(accept):
    policy, release, stale = load_signed(*accept(), now=NOW)
    assert policy.topics == {"/cmd_vel": {"/nav": 1}} and stale == []
    assert (release["release_id"], release["sequence"]) == ("rel-1", 1)


@pytest.mark.parametrize(
    "files, change, words",
    [
        (None, LIST.replace(b"/nav", b"/bad"), "is not the list that was signed"),
        (None, LIST + b"#", "is not the list that was signed"),
        ({"approved.yaml": LIST}, LIST, "has no file command-watch/approved.yaml"),
        ({PATH: b"robot: r1"}, b"robot: r1", "approved_by is empty"),
        ({PATH: b"a: [\xff"}, b"a: [\xff", "cannot read"),
    ],
)
def test_any_other_list_is_refused(accept, files, change, words):
    path, state = accept(files)
    path.write_bytes(change)
    with pytest.raises(PolicyError, match=words):
        load_signed(path, state, now=NOW)


def test_a_robot_without_a_release_or_with_a_changed_one_has_no_signed_list(accept, robot, tmp_path):
    (tmp_path / "a.yaml").write_bytes(LIST)
    for state in (robot.path, tmp_path / "none"):
        with pytest.raises(PolicyError, match="cannot be trusted"):
            load_signed(tmp_path / "a.yaml", state, now=NOW)
    path, state = accept()
    saved = robot.state_path.read_text()
    robot.state_path.write_text(saved.replace("rel-1", "rel-2"))
    with pytest.raises(PolicyError, match="release-altered"):
        load_signed(path, state, now=NOW)


def test_an_expired_release_or_a_wrong_clock_only_gives_a_warning(accept):
    path, state = accept()
    assert "clock-untrusted" in load_signed(path, state, now=NOW - timedelta(days=9))[2][0]
    policy, _, stale = load_signed(path, state, now=NOW + timedelta(days=40))
    assert policy.robot == "r1" and "release-expired" in stale[0]


def test_a_list_signed_by_somebody_else_never_becomes_the_accepted_one(accept, robot, bundle):
    path, state = accept()
    forged = LIST.replace(b"/nav", b"/bad")
    assert not verify(robot, bundle(Owner().release({PATH: forged}, sequence=2)), None, accept=True, now=NOW).ok
    path.write_bytes(forged)
    with pytest.raises(PolicyError, match="is not the list that was signed"):
        load_signed(path, state, now=NOW)
