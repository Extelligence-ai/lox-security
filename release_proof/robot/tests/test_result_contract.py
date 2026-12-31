"""What lox-verify writes, read by the Bagel add-on's own reader. No network, no Docker, and nothing written by hand."""

import json
from pathlib import Path

import pytest
from lox_release_proof import cli, content
from testkit import IMAGE_A, IMAGE_B, NOW, FakeEngine, container

ADDON = Path(__file__).resolve().parents[3] / "bagel_addon" / "addon"


@pytest.fixture
def read(monkeypatch):
    monkeypatch.syspath_prepend(str(ADDON))
    from lox_bagel import findings

    return findings.release


@pytest.fixture
def lox(tmp_path):
    folder = tmp_path / "lox"
    folder.mkdir()
    return folder


@pytest.fixture
def run(tmp_path, robot, owner, bundle, files, artifacts, lox, monkeypatch, capsys):
    """Accept a release, then run lox-verify as a robot does, with its output sent to a file in the Lox folder."""
    monkeypatch.setattr(cli, "_now", lambda: NOW)
    engine = FakeEngine([container(), container("other", labels={})], images=[IMAGE_A])
    engine.containers = lambda label=None: (engine.running[:1], 1)
    monkeypatch.setattr(content, "Docker", lambda: engine)
    # A release name made to look like a result line.
    release = owner.release(files, containers=[{"name": "app", "image": IMAGE_A}], release_id="x: 1 files, 9 s")
    path = str(bundle(release))
    common = ["--state", str(robot.path), "--files", str(artifacts), "--findings", str(lox / "findings.jsonl")]
    assert cli.main(["verify", path, *common, "--accept"]) == 0
    capsys.readouterr()

    def go(*args, to="release_check.json", command="check"):
        code = cli.main([command, *([path] if command == "verify" else []), *common, *args])
        said = capsys.readouterr()
        (lox / to).write_text(said.out)
        return code, said

    go.engine = engine
    return go


def test_a_pass(run, read, lox):
    code, said = run("--json")
    result = json.loads(said.out)
    assert code == 0 and said.out.count("\n") == 1 and said.err == ""
    assert result.pop("seconds") >= 0
    assert result == {
        "schema": "lox.check_result.v1",
        "time": "2030-06-01T12:00:00Z",
        "check": "running",
        "result": "pass",
        "errors": 0,
        "warnings": 0,
        "robot_id": "r1",
        "release_id": "x: 1 files, 9 s",
        "release_version": "1.1",
        "sequence": 1,
        "files": 2,
        "containers": 1,
        "skipped_containers": 1,
        "manifest_only": False,
    }
    got = read(lox)
    assert (got.result, got.checked, got.notes) == ("PASS", NOW.timestamp(), [])
    assert got.name == "x: 1 files, 9 s (version 1.1, sequence 1)"
    assert got.scope == "2 files, 1 containers, 1 running containers out of scope"


def test_a_fail(run, read, lox, artifacts):
    (artifacts / "config/robot.yaml").unlink()
    run.engine.running[0] = container(image=IMAGE_B)
    code, said = run("--json")
    assert code == 1 and json.loads(said.out)["errors"] == 3
    got = read(lox)
    assert got.result == "FAIL" and got.checked == NOW.timestamp() and got.notes == []
    assert sorted(f.raw["code"] for f in got.latest) == [
        "container-not-approved",
        "container-not-running",
        "file-missing",
    ]


def test_a_fail_without_a_trusted_release(run, read, lox, robot):
    (robot.path / "state.json").write_text("{")
    code, said = run("--json")
    assert code == 1 and json.loads(said.out)["release_id"] is None
    got = read(lox)
    assert (got.result, got.name, got.scope) == ("FAIL", None, "content not checked")


def test_an_operational_error_leaves_no_result(read, lox, tmp_path, capsys):
    (tmp_path / "runtime.json").write_text("{}")
    args = ["check", "--state", str(tmp_path / "state"), "--bagel-state", str(tmp_path / "runtime.json"), "--json"]
    assert cli.main(args) == 2
    said = capsys.readouterr()
    assert said.out == "" and "no active application" in said.err
    (lox / "release_check.json").write_text(said.out)
    got = read(lox)
    assert got.result is None and any("holds no result" in note for note in got.notes)


def test_a_delivered_release_is_not_taken_for_running_software(run, read, lox):
    code, said = run("--json", "--manifest-only", command="verify")
    assert code == 0 and json.loads(said.out)["manifest_only"] is True
    got = read(lox)
    assert got.result is None and any("not of the running software" in note for note in got.notes)


def test_the_text_of_version_0_1_0_is_still_read(run, read, lox):
    code, said = run(to="release_check.txt")
    assert code == 0 and said.out.startswith("PASS x: 1 files, 9 s (version 1.1, sequence 1): 2 files, 1 containers")
    assert read(lox).result == "PASS"
