"""Test owner: keys are generated in memory for each test and never written down."""

import hashlib
import json
from datetime import datetime, timedelta, timezone

import pytest
from securesystemslib.signer import CryptoSigner
from tuf.api.metadata import Metadata, Root, TargetFile, Targets

from lox_release_proof import store

NOW = datetime(2030, 6, 1, 12, tzinfo=timezone.utc)
IMAGE_A = "registry.example/robot/app@sha256:" + "a" * 64
IMAGE_B = "registry.example/robot/app@sha256:" + "b" * 64


class Owner:
    def __init__(self):
        self.root_key = CryptoSigner.generate_ed25519()
        self.key = CryptoSigner.generate_ed25519()
        self.root = self.make_root([self.key])

    def make_root(self, keys, version=1, signers=None, days=365, threshold=1):
        root = Root(version=version, expires=NOW + timedelta(days=days))
        root.add_key(self.root_key.public_key, "root")
        for key in keys:
            root.add_key(key.public_key, "targets")
        root.roles["targets"].threshold = threshold
        md = Metadata(root)
        for signer in signers or [self.root_key]:
            md.sign(signer, append=True)
        return md.to_bytes()

    def release(
        self,
        files,
        sequence=1,
        robots=("r1",),
        fleets=(),
        containers=(),
        keys=None,
        created=NOW - timedelta(days=1),
        expires=NOW + timedelta(days=30),
        **extra,
    ):
        targets = {
            path: TargetFile(len(data), {"sha256": hashlib.sha256(data).hexdigest()}, path)
            for path, data in files.items()
        }
        lox = {
            "schema": "lox.release.v1",
            "release_id": f"rel-{sequence}",
            "version": f"1.{sequence}",
            "created": created.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "robots": list(robots),
            "fleets": list(fleets),
            "containers": list(containers),
            **extra,
        }
        md = Metadata(Targets(version=sequence, expires=expires, targets=targets, unrecognized_fields={"x-lox": lox}))
        for key in keys or [self.key]:
            md.sign(key, append=True)
        return md.to_bytes()


class FakeEngine:
    """Stands in for Docker. Real Docker is covered by test_docker.py."""

    def __init__(self, running=(), images=()):
        self.running, self.images = list(running), set(images)

    def containers(self, label=None):
        scoped = [c for c in self.running if not label or label in c["labels"]]
        return scoped, len(self.running) - len(scoped)

    def container(self, name):
        return next(c for c in self.running if c["name"] == name)

    def has_image(self, image):
        return image in self.images


def container(name="app", image=IMAGE_A, command=("/app",), image_command=("/app",), labels=None):
    return {
        "name": name,
        "digests": [image.split("@")[1]],
        "image": image,
        "command": list(command),
        "image_command": list(image_command),
        "labels": labels or {},
    }


@pytest.fixture
def owner():
    return Owner()


@pytest.fixture
def files():
    return {"models/policy.bin": b"weights" * 1000, "config/robot.yaml": b"speed: 1\n"}


@pytest.fixture
def artifacts(tmp_path, files):
    root = tmp_path / "artifacts"
    for path, data in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_bytes(data)
    return root


@pytest.fixture
def robot(tmp_path, owner):
    return store.init(tmp_path / "state", owner.root, "r1", ["warehouse"])


@pytest.fixture
def bundle(tmp_path):
    def write(release, *roots):
        path = tmp_path / "bundle"
        path.mkdir(exist_ok=True)
        for old in path.iterdir():
            old.unlink()
        (path / "release.json").write_bytes(release)
        for raw in roots:
            (path / f"{json.loads(raw)['signed']['version']}.root.json").write_bytes(raw)
        return path

    return write
