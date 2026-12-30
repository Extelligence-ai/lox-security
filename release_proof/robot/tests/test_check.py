import json
from datetime import timedelta

import pytest
from testkit import IMAGE_A, IMAGE_B, NOW, FakeEngine, container
from securesystemslib.signer import CryptoSigner

from lox_release_proof.verify import check, verify

APP = {"name": "app", "image": IMAGE_A}


@pytest.fixture
def running(robot, owner, bundle, files, artifacts):
    path = bundle(owner.release(files, containers=[APP]))
    assert verify(robot, path, None, manifest_only=True, accept=True, now=NOW).ok

    def go(*containers, now=NOW):
        return check(robot, artifacts, engine=FakeEngine(containers), now=now)

    return go


def codes(result):
    return [f["code"] for f in result.findings]


def test_match(running):
    assert running(container()).ok


def test_swapped_container(running):
    result = running(container(image=IMAGE_B))
    assert not result.ok and sorted(codes(result)) == ["container-not-approved", "container-not-running"]


def test_extra_container(running):
    assert codes(running(container(), container("miner", IMAGE_B))) == ["container-not-approved"]


def test_changed_command(running):
    assert codes(running(container(command=["/bin/sh", "-c", "evil"]))) == ["container-command-changed"]


def test_signed_command(robot, owner, bundle, files, artifacts):
    path = bundle(owner.release(files, containers=[{**APP, "command": ["/app", "--slow"]}]))
    assert verify(robot, path, None, manifest_only=True, accept=True, now=NOW).ok
    run = lambda c: check(robot, artifacts, engine=FakeEngine([c]), now=NOW)  # noqa: E731
    assert run(container(command=["/app", "--slow"])).ok
    assert codes(run(container())) == ["container-command-changed"]


def test_swapped_model(running, artifacts):
    (artifacts / "models/policy.bin").write_bytes(b"other")
    assert codes(running(container())) == ["file-altered"]


def test_out_of_scope_containers_are_counted(running, robot):
    config = json.loads(robot.config_path.read_text())
    robot.config_path.write_text(json.dumps({**config, "container_label": "fleet.app"}))
    result = running(container(labels={"fleet.app": "1"}), container("other", IMAGE_B))
    assert result.ok and result.skipped_containers == 1


def test_second_copy_of_an_approved_container(running):
    assert codes(running(container(), container("app-2"))) == ["container-duplicate"]


def test_one_image_with_two_signed_commands(robot, owner, bundle, files, artifacts):
    both = [{**APP, "name": "lidar", "command": ["/app", "lidar"]}, {**APP, "name": "arm", "command": ["/app", "arm"]}]
    assert verify(
        robot, bundle(owner.release(files, containers=both)), None, manifest_only=True, accept=True, now=NOW
    ).ok
    arm, lidar = container("x", command=["/app", "arm"]), container("y", command=["/app", "lidar"])
    go = lambda *c: codes(check(robot, artifacts, engine=FakeEngine(c), now=NOW))  # noqa: E731
    assert go(arm, lidar) == []
    assert go(arm) == ["container-not-running"]


def test_nothing_accepted(robot, artifacts):
    assert codes(check(robot, artifacts, engine=FakeEngine(), now=NOW)) == ["no-approved-release"]


def test_expired_in_use_is_reported_and_rest_still_checked(running):
    assert codes(running(container(image=IMAGE_B), now=NOW + timedelta(days=60)))[0] == "release-expired"
    assert "container-not-approved" in codes(running(container(image=IMAGE_B), now=NOW + timedelta(days=60)))


def test_edited_stored_release_is_caught(running, robot):
    state = json.loads(robot.state_path.read_text())
    state["accepted"]["signed"]["x-lox"]["containers"][0]["image"] = IMAGE_B
    robot.state_path.write_text(json.dumps(state))
    assert codes(running(container(image=IMAGE_B))) == ["release-altered"]


def test_key_revoked_after_acceptance(running, robot, owner, bundle, files):
    new = CryptoSigner.generate_ed25519()
    verify(robot, bundle(owner.release(files), owner.make_root([new], version=2)), None, manifest_only=True, now=NOW)
    assert codes(running(container())) == ["key-revoked"]


def test_engine_down_is_a_finding(running, robot, artifacts):
    class Down:
        def containers(self, label):
            raise RuntimeError("docker ps failed")

    result = check(robot, artifacts, engine=Down(), now=NOW)
    assert not result.ok and codes(result) == ["engine-unavailable"]


def test_finding_format(running):
    finding = running(container(image=IMAGE_B)).findings[0]
    assert set(finding) == {
        "schema",
        "time",
        "check",
        "severity",
        "code",
        "subject",
        "expected",
        "observed",
        "message",
        "robot_id",
        "release_id",
        "sequence",
    }
    assert finding["schema"] == "lox.finding.v1" and finding["check"] == "running"
    assert finding["release_id"] == "rel-1" and json.dumps(finding)
