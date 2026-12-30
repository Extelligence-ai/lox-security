"""Real Docker engine and a throwaway registry on this machine only.

Set LOX_TEST_IMAGE to a small local image with /bin/sh. Skipped when Docker is unavailable.
"""

import json
import os
import random
import shutil
import subprocess
import uuid

import pytest
from testkit import NOW

from lox_release_proof.content import ContainerPath, Docker
from lox_release_proof.verify import check, verify

BASE = os.environ.get("LOX_TEST_IMAGE", "registry:2")
TAG = "lox-test-" + uuid.uuid4().hex[:8]
LABEL = "lox.test." + TAG  # Unique, so parallel runs do not see each other


def docker(*args, check=True, **kw):
    return subprocess.run(
        ["docker", *args], check=check, capture_output=True, text=True, timeout=60, **kw
    ).stdout.strip()


available = (
    shutil.which("docker") and subprocess.run(["docker", "image", "inspect", BASE], capture_output=True).returncode == 0
)
pytestmark = pytest.mark.skipif(not available, reason=f"needs Docker with {BASE} present")


@pytest.fixture(scope="module")
def images():
    # On the engine's own loopback, which is inside the VM on Docker Desktop. Exposed nowhere else.
    port = random.randint(20000, 60000)
    docker(
        "run",
        "-d",
        "--name",
        TAG + "-registry",
        "--network",
        "host",
        "-e",
        f"REGISTRY_HTTP_ADDR=127.0.0.1:{port}",
        "registry:2",
    )
    made = []
    try:
        for name in ("good", "bad"):
            ref = f"127.0.0.1:{port}/{TAG}:{name}"
            docker(
                "build",
                "-q",
                "-t",
                ref,
                "-",
                input=(f'FROM {BASE}\nLABEL variant={name}-{TAG}\nENTRYPOINT ["/bin/sh","-c"]\nCMD ["sleep 600"]\n'),
            )
            made.append(ref)
            docker("push", "-q", ref)
        yield [
            next(d for d in docker("image", "inspect", "-f", '{{join .RepoDigests "\\n"}}', ref).split() if TAG in d)
            for ref in made
        ]
    finally:
        names = docker("ps", "-aq", "--filter", f"name={TAG}", check=False).split()
        docker("rm", "-f", "-v", *names, check=False)
        docker("rmi", *made, check=False)
        docker("volume", "rm", TAG + "-model", check=False)


@pytest.fixture
def start(images):
    names = []

    def go(image, *args, command=(), verb=("run", "-d")):
        name = f"{TAG}-{len(names)}"
        names.append(name)
        docker(*verb, "--name", name, "--label", f"{LABEL}={TAG}", *args, image, *command)
        return name

    yield go
    if names:
        docker("rm", "-f", "-v", *names, check=False)


@pytest.fixture
def accepted(robot, owner, bundle, images):
    config = json.loads(robot.config_path.read_text())
    robot.config_path.write_text(json.dumps({**config, "container_label": LABEL}))
    path = bundle(owner.release({"model.bin": b"weights"}, containers=[{"name": "app", "image": images[0]}]))
    return path


def codes(result):
    return sorted(f["code"] for f in result.findings)


def test_real_containers_and_volume(robot, accepted, images, start):
    volume = f"type=volume,src={TAG}-model,dst=/opt/fleet-model"
    seed = start(images[0], "--mount", volume, command=["printf weights > /opt/fleet-model/model.bin"])
    docker("wait", seed)
    docker("rm", "-v", seed)

    # Before start: a created container's image, command and mounted model are all checked.
    name = start(images[0], "--mount", volume + ",readonly", verb=("create",))
    model = ContainerPath(name, "/opt/fleet-model")
    result = verify(robot, accepted, model, candidate=name, accept=True, now=NOW)
    assert result.ok, result.findings
    docker("start", name)
    assert check(robot, model, now=NOW).findings == []

    # The model behind the running container is replaced.
    writer = start(images[0], "--mount", volume, command=["printf WEIGHTS > /opt/fleet-model/model.bin"])
    docker("wait", writer)
    assert codes(check(robot, model, now=NOW)) == ["file-altered"]


def test_real_swapped_image_and_command(robot, accepted, images, start, tmp_path):
    (tmp_path / "m").mkdir()
    (tmp_path / "m/model.bin").write_bytes(b"weights")
    assert verify(robot, accepted, tmp_path / "m", accept=True, now=NOW).ok
    name = start(images[1])
    assert codes(check(robot, tmp_path / "m", now=NOW)) == ["container-not-approved", "container-not-running"]
    assert codes(verify(robot, accepted, tmp_path / "m", candidate=name, now=NOW)) == ["container-not-approved"]
    docker("rm", "-f", "-v", name)
    start(images[0], command=["sleep 601"])
    assert codes(check(robot, tmp_path / "m", now=NOW)) == ["container-command-changed"]


def test_real_missing_image_and_container():
    engine = Docker()
    assert not engine.has_image("localhost:1/none@sha256:" + "0" * 64)
    with pytest.raises(RuntimeError):
        engine.container("lox-no-such-container")
