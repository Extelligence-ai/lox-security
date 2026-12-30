"""Sign a release, verify it, then swap a model file and a container and show both caught.

    uv run python demo/demo.py

Uses only this machine's Docker engine: a throwaway registry on the engine's loopback, two tiny images
built from registry:2, and temporary keys. Everything it creates is removed at the end.
"""

import json
import os
import random
import secrets
import shlex
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

TAG = "lox-demo-" + uuid.uuid4().hex[:8]
BASE = "registry:2"


def docker(*args, check=True, **kw):
    done = subprocess.run(["docker", *args], capture_output=True, text=True, **kw)
    if check and done.returncode:
        sys.exit(f"docker {args[0]} failed: {done.stderr.strip()}")
    return done.stdout.strip()


def step(text):
    print(f"\n== {text}", flush=True)


def tool(expected, *args):
    print("$ " + shlex.join(args), flush=True)
    code = subprocess.run([str(Path(sys.executable).with_name(args[0])), *args[1:]]).returncode
    if code != expected:
        sys.exit(f"DEMO FAILED: exit {code}, expected {expected}")


def image(port, name):
    ref = f"127.0.0.1:{port}/{TAG}:{name}"
    docker(
        "build",
        "-q",
        "-t",
        ref,
        "-",
        input=f'FROM {BASE}\nLABEL variant={name}-{TAG}\nENTRYPOINT ["/bin/sleep"]\nCMD ["600"]\n',
    )
    docker("push", "-q", ref)
    refs = docker("image", "inspect", "-f", '{{join .RepoDigests "\\n"}}', ref).split()
    return ref, next(item for item in refs if TAG in item)


def start(ref, model):
    docker(
        "run",
        "-d",
        "--name",
        TAG + "-app",
        "--label",
        "lox.demo=" + TAG,
        "--read-only",
        "--mount",
        f"type=bind,src={model},dst=/opt/model,readonly",
        ref,
    )


def main():
    os.environ["LOX_KEY_PASSPHRASE"] = secrets.token_hex(16)
    port, tags = random.randint(20000, 60000), []
    with tempfile.TemporaryDirectory(prefix="lox-demo-") as work:
        os.chdir(work)
        work = Path(work).resolve()
        try:
            step("Setup: local registry, an approved image and a different one")
            docker(
                "run",
                "-d",
                "--name",
                TAG + "-registry",
                "--network",
                "host",
                "-e",
                f"REGISTRY_HTTP_ADDR=127.0.0.1:{port}",
                BASE,
            )
            (tag, good), (other_tag, bad) = image(port, "good"), image(port, "other")
            tags = [tag, other_tag]
            model = work / "artifacts/policy.bin"
            model.parent.mkdir()
            approved = os.urandom(1 << 20)
            model.write_bytes(approved)

            step("Owner: create keys and sign the release")
            tool(0, "lox-sign", "keygen", "root")
            tool(0, "lox-sign", "keygen", "release")
            tool(
                0,
                "lox-sign",
                "root",
                "--root-key",
                "root.pub.json",
                "--release-key",
                "release.pub.json",
                "--sign",
                "root.pem",
                "--out",
                "bundle",
            )
            tool(
                0,
                "lox-sign",
                "release",
                "--id",
                "pick-7",
                "--version",
                "1.4.0",
                "--sequence",
                "7",
                "--robot",
                "robot-1",
                "--container",
                "app=" + good,
                "--files",
                "artifacts",
                "--sign",
                "release.pem",
                "--out",
                "bundle",
            )

            step("Robot: trust the owner's root, verify, accept, start, check")
            tool(0, "lox-verify", "init", "--state", "state", "--root", "bundle/1.root.json", "--robot", "robot-1")
            config = json.loads(Path("state/robot.json").read_text())
            Path("state/robot.json").write_text(json.dumps({**config, "container_label": "lox.demo"}))
            tool(0, "lox-verify", "verify", "bundle", "--state", "state", "--files", "artifacts", "--accept")
            start(good, model.parent)
            check = ["lox-verify", "check", "--state", "state", "--files", "artifacts", "--findings", "findings.jsonl"]
            tool(0, *check)

            step("Swap the model file (same size, one byte changed)")
            model.write_bytes(bytes([approved[0] ^ 1]) + approved[1:])
            tool(1, "lox-verify", "verify", "bundle", "--state", "state", "--files", "artifacts")
            tool(1, *check)

            step("Put the model back, swap the container")
            model.write_bytes(approved)
            docker("rm", "-f", "-v", TAG + "-app")
            start(bad, model.parent)
            tool(1, *check)

            step("Findings written on the robot")
            lines = Path("findings.jsonl").read_text()
            print(lines, end="")
            codes = [json.loads(line)["code"] for line in lines.splitlines()]
            if codes != ["file-altered", "container-not-approved", "container-not-running"]:
                sys.exit(f"DEMO FAILED: unexpected findings {codes}")
            print("\nDEMO OK: both swaps were caught.")
        finally:
            os.chdir("/")
            docker("rm", "-f", "-v", TAG + "-app", TAG + "-registry", check=False)
            if tags:
                docker("rmi", *tags, check=False)


if __name__ == "__main__":
    main()
