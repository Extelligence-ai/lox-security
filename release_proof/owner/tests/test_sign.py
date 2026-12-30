import json
import stat

import pytest
from lox_release_proof import cli as robot
from lox_release_signer import cli as owner

IMAGE = "registry.example/app@sha256:" + "a" * 64


@pytest.fixture
def work(tmp_path, monkeypatch):
    monkeypatch.setenv("LOX_KEY_PASSPHRASE", "test-only")
    monkeypatch.chdir(tmp_path)
    (tmp_path / "files").mkdir()
    (tmp_path / "files/model.bin").write_bytes(b"weights")
    for name in ("root1", "root2", "root3", "rel1", "rel2"):
        assert owner.main(["keygen", name]) == 0
    assert (
        owner.main(
            [
                "root",
                "--root-key",
                "root1.pub.json",
                "root2.pub.json",
                "root3.pub.json",
                "--root-threshold",
                "2",
                "--release-key",
                "rel1.pub.json",
                "--sign",
                "root1.pem",
                "root2.pem",
                "--out",
                "b",
            ]
        )
        == 0
    )
    assert robot.main(["init", "--state", "st", "--root", "b/1.root.json", "--robot", "r1"]) == 0
    return tmp_path


def release(sequence, key="rel1.pem", *extra):
    return owner.main(
        [
            "release",
            "--id",
            f"rel-{sequence}",
            "--version",
            "1.0",
            "--sequence",
            str(sequence),
            "--robot",
            "r1",
            "--files",
            "files",
            "--sign",
            key,
            "--out",
            "b",
            *extra,
        ]
    )


def verify(*extra):
    return robot.main(["verify", "b", "--state", "st", "--files", "files", *extra])


def test_private_key_is_encrypted_and_owner_only(work):
    pem = work / "rel1.pem"
    assert b"ENCRYPTED PRIVATE KEY" in pem.read_bytes()
    assert stat.S_IMODE(pem.stat().st_mode) == 0o600
    assert owner.main(["keygen", "rel1"]) == 2  # never overwrites a key


def test_wrong_passphrase(work, monkeypatch, capsys):
    monkeypatch.setenv("LOX_KEY_PASSPHRASE", "nope")
    assert release(1) == 2
    assert "passphrase" in capsys.readouterr().err


def test_sign_verify_rotate_revoke(work, capsys):
    assert release(1) == 0 and verify("--accept") == 0
    # Lost or stolen release key: replace it. One root key is not enough; two are.
    rotate = ["root", "--previous", "b/1.root.json", "--release-key", "rel2.pub.json", "--out", "b"]
    assert owner.main([*rotate, "--sign", "root1.pem"]) == 0
    assert verify() == 1 and "root-invalid" in capsys.readouterr().out
    assert owner.main(["sign", "b/2.root.json", "--key", "root3.pem"]) == 0
    assert verify() == 1 and "key-revoked" in capsys.readouterr().out
    assert release(2, "rel2.pem") == 0 and verify("--accept") == 0


def test_replace_a_lost_root_key(work):
    assert owner.main(["keygen", "root4"]) == 0
    assert (
        owner.main(
            [
                "root",
                "--previous",
                "b/1.root.json",
                "--root-key",
                "root1.pub.json",
                "root2.pub.json",
                "root4.pub.json",
                "--sign",
                "root1.pem",
                "root2.pem",
                "--out",
                "b",
            ]
        )
        == 0
    )
    root = json.loads((work / "b/2.root.json").read_text())["signed"]
    assert root["roles"]["root"]["threshold"] == 2 and len(root["roles"]["root"]["keyids"]) == 3
    assert release(1) == 0 and verify() == 0


def test_signer_refuses_a_release_robots_would_refuse(work, capsys):
    assert release(1, "rel1.pem", "--container", "app=app:latest") == 2
    assert "sha256" in capsys.readouterr().err
    (work / "files/link").symlink_to("model.bin")
    assert release(1) == 2


def test_container_listing(work):
    assert release(1, "rel1.pem", "--container", f"app={IMAGE}") == 0
    lox = json.loads((work / "b/release.json").read_text())["signed"]["x-lox"]
    assert lox["containers"] == [{"name": "app", "image": IMAGE}]


def test_container_start_command_is_signed(work, capsys):
    extra = ["--container", f"app={IMAGE}", "--container-command"]
    assert release(1, "rel1.pem", *extra, 'app=["/entry.sh", "--mode=watch"]') == 0
    signed = json.loads((work / "b/release.json").read_text())["signed"]
    assert signed["x-lox"]["containers"] == [{"name": "app", "image": IMAGE, "command": ["/entry.sh", "--mode=watch"]}]
    assert verify("--manifest-only") == 0  # the robot accepts what was signed
    for wrong in ('other=["x"]', "app", "app=not json", 'app="x"', "app=[]", "app=null", "app=[1]"):
        assert release(2, "rel1.pem", *extra, wrong) == 2, wrong
        assert "--container-command" in capsys.readouterr().err
    assert release(2, "rel1.pem", *extra, 'app=["a"]', "--container-command", 'app=["b"]') == 2
