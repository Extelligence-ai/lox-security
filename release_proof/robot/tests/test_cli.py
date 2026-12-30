import json

import pytest
from testkit import container

from lox_release_proof import bagel, cli
from lox_release_proof.content import ContainerPath


def test_init_verify_accept_and_findings(tmp_path, owner, bundle, files, artifacts, capsys, monkeypatch):
    from testkit import NOW
    monkeypatch.setattr(cli, "_now", lambda: NOW)
    root = tmp_path / "1.root.json"
    root.write_bytes(owner.root)
    state, log = str(tmp_path / "st"), tmp_path / "findings.jsonl"
    assert cli.main(["init", "--state", state, "--root", str(root), "--robot", "r1"]) == 0
    path = str(bundle(owner.release(files)))
    args = ["verify", path, "--state", state, "--files", str(artifacts), "--findings", str(log)]
    assert cli.main([*args, "--accept"]) == 0
    assert "PASS rel-1" in capsys.readouterr().out and not log.exists()
    (artifacts / "config/robot.yaml").unlink()
    assert cli.main(args) == 1 and cli.main(args) == 1
    out = capsys.readouterr().out
    assert "FAIL rel-1" in out and "file-missing" in out
    assert [json.loads(line)["code"] for line in log.read_text().splitlines()] == ["file-missing"] * 2


def test_manifest_only_says_so(tmp_path, robot, owner, bundle, files, capsys, monkeypatch):
    from testkit import NOW
    monkeypatch.setattr(cli, "_now", lambda: NOW)
    assert cli.main(["verify", str(bundle(owner.release(files))), "--state", str(robot.path),
                     "--manifest-only"]) == 0
    assert "files and images were not checked" in capsys.readouterr().out


@pytest.mark.parametrize("volume,expected", [("vol", ContainerPath("app-1", "/opt/fleet-model")), (None, None)])
def test_bagel_active_model(tmp_path, volume, expected):
    path = tmp_path / "runtime.json"
    path.write_text(json.dumps({"active": {"container": "app-1", "volume": volume, "pair": {}}}))
    assert bagel.active_model(path) == expected


def test_bagel_without_active_application(tmp_path):
    path = tmp_path / "runtime.json"
    path.write_text(json.dumps({"binding": {}}))
    with pytest.raises(ValueError, match="no active application"):
        bagel.active_model(path)


def test_robot_package_has_no_signing_code():
    from pathlib import Path
    source = "".join(p.read_text() for p in Path(cli.__file__).parent.glob("*.py"))
    assert "Signer" not in source and ".sign(" not in source and "private" not in source.lower()
