import json
from datetime import timedelta

import pytest
from testkit import IMAGE_A, NOW, FakeEngine
from securesystemslib.signer import CryptoSigner
from tuf.api.metadata import Metadata

from lox_release_proof import store
from lox_release_proof.verify import verify


def codes(result):
    return [f["code"] for f in result.findings]


def run(robot, path, artifacts=None, now=NOW, **kw):
    kw.setdefault("manifest_only", artifacts is None)
    return verify(robot, path, artifacts, now=now, **kw)


def test_good_release_passes(robot, owner, bundle, files, artifacts):
    result = run(robot, bundle(owner.release(files)), artifacts)
    assert result.ok and result.findings == []
    assert result.release.release_id == "rel-1"


def test_good_release_by_fleet(robot, owner, bundle, files):
    assert run(robot, bundle(owner.release(files, robots=(), fleets=["warehouse"]))).ok


def test_altered_file(robot, owner, bundle, files, artifacts):
    data = bytearray(files["models/policy.bin"])
    data[5] ^= 1  # same length, one bit
    (artifacts / "models/policy.bin").write_bytes(data)
    result = run(robot, bundle(owner.release(files)), artifacts)
    assert not result.ok and codes(result) == ["file-altered"]
    assert result.findings[0]["subject"] == "models/policy.bin"


def test_truncated_and_missing_files_are_all_reported(robot, owner, bundle, files, artifacts):
    (artifacts / "models/policy.bin").write_bytes(b"short")
    (artifacts / "config/robot.yaml").unlink()
    result = run(robot, bundle(owner.release(files)), artifacts)
    assert sorted(codes(result)) == ["file-altered", "file-missing"]


def test_extra_file_and_symlink(robot, owner, bundle, files, artifacts):
    (artifacts / "models/extra.py").write_text("x")
    target = artifacts / "config/robot.yaml"
    target.rename(artifacts.parent / "elsewhere.yaml")
    target.symlink_to(artifacts.parent / "elsewhere.yaml")
    result = run(robot, bundle(owner.release(files)), artifacts)
    assert sorted(codes(result)) == ["file-not-regular", "file-unexpected"]


def test_symlinked_directory_is_not_skipped(robot, owner, bundle, files, artifacts):
    (artifacts / "more").symlink_to(artifacts.parent)
    assert codes(run(robot, bundle(owner.release(files)), artifacts)) == ["file-not-regular"]


def test_missing_artifact_directory(robot, owner, bundle, files, tmp_path):
    result = run(robot, bundle(owner.release(files)), tmp_path / "nope")
    assert codes(result) == ["files-unreadable"]


@pytest.mark.parametrize(
    "change",
    [
        lambda s: s["x-lox"].update(robots=["r1", "r2"]),
        lambda s: s.update(version=99),
        lambda s: s.update(expires="2099-01-01T00:00:00Z"),
        lambda s: s["targets"]["models/policy.bin"].update(length=1),
    ],
)
def test_altered_manifest(robot, owner, bundle, files, change):
    doc = json.loads(owner.release(files))
    change(doc["signed"])
    assert codes(run(robot, bundle(json.dumps(doc).encode()))) == ["release-altered"]


@pytest.mark.parametrize("raw", [b"", b"{}", b"not json", b"[]", b'{"signed":{"_type":"targets"},"signatures":[]}'])
def test_garbage_manifest(robot, bundle, raw):
    assert codes(run(robot, bundle(raw))) == ["release-unreadable"]


def test_missing_manifest(robot, bundle):
    path = bundle(b"")
    (path / "release.json").unlink()
    assert codes(run(robot, path)) == ["release-unreadable"]


def test_root_file_offered_as_release(robot, owner, bundle):
    assert codes(run(robot, bundle(owner.root))) == ["release-unreadable"]


def test_wrong_key(robot, owner, bundle, files):
    stranger = CryptoSigner.generate_ed25519()
    assert codes(run(robot, bundle(owner.release(files, keys=[stranger])))) == ["key-unknown"]


def test_threshold_needs_two_signatures(tmp_path, owner, bundle, files):
    second = CryptoSigner.generate_ed25519()
    root = owner.make_root([owner.key, second], threshold=2)
    robot = store.init(tmp_path / "s2", root, "r1", [])
    assert codes(run(robot, bundle(owner.release(files)))) == ["signatures-missing"]
    assert run(robot, bundle(owner.release(files, keys=[owner.key, second]))).ok


def test_revoked_key(robot, owner, bundle, files):
    new = CryptoSigner.generate_ed25519()
    root2 = owner.make_root([new], version=2)
    assert codes(run(robot, bundle(owner.release(files), root2))) == ["key-revoked"]
    # The revocation sticks even though that release failed and root 2 is no longer supplied.
    assert codes(run(robot, bundle(owner.release(files)))) == ["key-revoked"]
    assert run(robot, bundle(owner.release(files, keys=[new]))).ok


def test_root_not_signed_by_current_root_is_refused(robot, owner, bundle, files):
    forged = owner.make_root([owner.key], version=2, signers=[CryptoSigner.generate_ed25519()])
    assert codes(run(robot, bundle(owner.release(files), forged))) == ["root-invalid"]


def test_root_versions_cannot_be_skipped(robot, owner, bundle, files):
    assert codes(run(robot, bundle(owner.release(files), owner.make_root([owner.key], version=3)))) == ["root-invalid"]


def test_old_roots_in_bundle_are_ignored(robot, owner, bundle, files):
    root2 = owner.make_root([owner.key], version=2)
    assert run(robot, bundle(owner.release(files), owner.root, root2)).ok
    assert run(robot, bundle(owner.release(files), owner.root)).ok


def test_expired_root(robot, owner, bundle, files):
    late = NOW + timedelta(days=366)
    path = bundle(owner.release(files, expires=NOW + timedelta(days=900)))
    assert codes(run(robot, path, now=late)) == ["root-expired"]


def test_wrong_target(robot, owner, bundle, files):
    path = bundle(owner.release(files, robots=["r2"], fleets=["hospital"]))
    assert codes(run(robot, path)) == ["wrong-target"]


def test_expired_release(robot, owner, bundle, files):
    assert codes(run(robot, bundle(owner.release(files)), now=NOW + timedelta(days=31))) == ["release-expired"]


def test_rollback(robot, owner, bundle, files):
    assert run(robot, bundle(owner.release(files, sequence=5)), accept=True).ok
    assert codes(run(robot, bundle(owner.release(files, sequence=4)))) == ["release-rollback"]
    assert run(robot, bundle(owner.release(files, sequence=5))).ok
    other = owner.release({"config/robot.yaml": b"x"}, sequence=5)
    assert codes(run(robot, bundle(other))) == ["release-conflict"]


def test_verify_without_accept_does_not_move_the_floor(robot, owner, bundle, files):
    assert run(robot, bundle(owner.release(files, sequence=5))).ok
    assert run(robot, bundle(owner.release(files, sequence=4))).ok


def test_failed_release_is_never_accepted(robot, owner, bundle, files, artifacts):
    (artifacts / "config/robot.yaml").unlink()
    assert not run(robot, bundle(owner.release(files)), artifacts, accept=True).ok
    assert robot.load()["accepted"] is None


def test_replacing_every_release_key_resets_the_floor(robot, owner, bundle, files):
    """Recovers from a stolen key that signed a release with a huge number."""
    assert run(robot, bundle(owner.release(files, sequence=10**9)), accept=True).ok
    new = CryptoSigner.generate_ed25519()
    path = bundle(owner.release(files, sequence=2, keys=[new]), owner.make_root([new], version=2))
    assert run(robot, path, accept=True).ok
    assert codes(run(robot, bundle(owner.release(files, sequence=3)))) == ["key-revoked"]


def test_keeping_a_release_key_keeps_the_floor(robot, owner, bundle, files):
    assert run(robot, bundle(owner.release(files, sequence=9)), accept=True).ok
    new = CryptoSigner.generate_ed25519()
    path = bundle(owner.release(files, sequence=2, keys=[new]), owner.make_root([owner.key, new], version=2))
    assert codes(run(robot, path)) == ["release-rollback"]


def test_clock_turned_back_does_not_revive_expired_release(robot, owner, bundle, files):
    path = bundle(owner.release(files))
    assert codes(run(robot, path, now=NOW + timedelta(days=31))) == ["release-expired"]
    result = run(robot, path, now=NOW)
    assert not result.ok and codes(result) == ["clock-untrusted", "release-expired"]


def test_clock_behind_signed_time_warns_or_fails_by_policy(robot, owner, bundle, files):
    path = bundle(owner.release(files))
    past = NOW - timedelta(days=9999)
    result = run(robot, path, now=past)
    assert result.ok and codes(result) == ["clock-untrusted"]
    config = json.loads(robot.config_path.read_text())
    robot.config_path.write_text(json.dumps({**config, "require_trusted_clock": True}))
    assert not run(robot, path, now=past).ok


def test_small_clock_skew_is_ignored(robot, owner, bundle, files):
    assert run(robot, bundle(owner.release(files, created=NOW + timedelta(minutes=2)))).findings == []


def test_forward_clock_jump_can_be_reset(robot, owner, bundle, files):
    path = bundle(owner.release(files))
    assert not run(robot, path, now=NOW + timedelta(days=9999)).ok
    assert not run(robot, path).ok
    robot.reset_clock()
    assert run(robot, path).ok


def test_missing_image(robot, owner, bundle, files, artifacts):
    path = bundle(owner.release(files, containers=[{"name": "app", "image": IMAGE_A}]))
    assert codes(run(robot, path, artifacts, engine=FakeEngine())) == ["image-missing"]
    assert run(robot, path, artifacts, engine=FakeEngine(images=[IMAGE_A])).ok


@pytest.mark.parametrize(
    "bad",
    [
        {"containers": [{"name": "app", "image": "app:latest"}]},
        {"containers": [{"name": "app", "image": IMAGE_A, "privileged": True}]},
        {"robots": [], "fleets": []},
        {"robots": "r1"},
        {"release_id": ""},
        {"schema": "lox.release.v2"},
        {"created": "2099-01-01T00:00:00Z"},
        {"surprise": 1},
    ],
)
def test_signed_but_invalid_release(robot, owner, bundle, files, bad):
    raw = json.loads(owner.release(files))
    raw["signed"]["x-lox"].update(bad)
    # Sign the invalid content properly, so only the content check can refuse it.
    md = Metadata.from_dict(raw)
    md.sign(owner.key)
    assert codes(run(robot, bundle(md.to_bytes()))) == ["release-invalid"]


@pytest.mark.parametrize("path", ["../x", "/etc/x", "a//b", "a/./b", "a\\b", "a\nb"])
def test_unsafe_paths_are_invalid(robot, owner, bundle, path):
    assert codes(run(robot, bundle(owner.release({path: b"x"})))) == ["release-invalid"]


def test_uninitialised_or_corrupt_state_fails(robot, owner, bundle, files, tmp_path):
    path = bundle(owner.release(files))
    assert codes(run(store.Store(tmp_path / "none"), path)) == ["state-invalid"]
    robot.state_path.write_text("{")
    assert codes(run(robot, path)) == ["state-invalid"]


def test_init_refuses_to_replace_existing_state(robot, owner):
    with pytest.raises(FileExistsError):
        store.init(robot.path, owner.root, "r1", [])
