"""Records a simulated robot while an unapproved program drives it, then asks Bagel's real server three questions.

    uv run python demo/demo.py

Uses Docker (one private network, no published ports) and a temporary folder. Removes only what it created.
Needs this repository's command_watch and release_proof.
"""

import asyncio
import base64
import json
import os
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from mcap.writer import Writer
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
WATCH_DEMO = REPO / "command_watch/robot/demo"
PROJECT = f"lox-bagel-demo-{os.getpid()}"
ENV = {
    **os.environ,
    "POLICY": "/lox/demo/policy.yaml",
    "SUBNET": os.environ.get("SUBNET", "10.213.8.0/28"),
    "WATCH_DEMO": str(WATCH_DEMO),
    "ADDON_DEMO": str(HERE),
}
COMPOSE = [
    "docker",
    "compose",
    "-p",
    PROJECT,
    "--progress",
    "quiet",
    "-f",
    str(WATCH_DEMO / "compose.yaml"),
    "-f",
    str(HERE / "recorder.yaml"),
]


def say(text):
    print(f"\n== {text}", flush=True)


def run(*args, ok=(0,), **more):
    done = subprocess.run([str(a) for a in args], capture_output=True, text=True, **more)
    if done.returncode not in ok:
        sys.exit(f"DEMO FAILED: {' '.join(map(str, args[:6]))}\n{done.stdout[-2000:]}{done.stderr[-2000:]}")
    return done.stdout


def wait_for(what, ready, seconds=40):
    end = time.monotonic() + seconds
    while not ready():
        if time.monotonic() > end:
            sys.exit(f"DEMO FAILED: {what} did not happen in {seconds} s\n" + run(*COMPOSE, "logs", "--tail", "20"))
        time.sleep(0.3)


def record_the_robot(lox, recordings):
    def file(name):
        done = subprocess.run(
            [*COMPOSE, "exec", "-T", "robot", "cat", f"/data/{name}"], env=ENV, capture_output=True, text=True
        )
        return done.stdout if done.returncode == 0 else ""

    try:
        run(*COMPOSE, "up", "-d", "robot", "controller", "watcher", "recorder", env=ENV)
        wait_for("Lox seeing the robot", lambda: '"state": "watching"' in file("status.json"))
        wait_for("the recording", lambda: file("recording.jsonl").count("/odom") > 20)
        print(run(*COMPOSE, "run", "--rm", "-T", "rogue", env=ENV).strip())
        wait_for("the finding closing", lambda: '"event": "closed"' in file("events.jsonl"))
        for name in ("events.jsonl", "status.json"):
            (lox / name).write_text(file(name))
        lines = [json.loads(line) for line in file("recording.jsonl").splitlines()]
    finally:
        subprocess.run([*COMPOSE, "--profile", "*", "down", "-v", "-t", "1"], env=ENV, capture_output=True)
    with open(recordings / "warehouse_run.mcap", "wb") as stream:
        writer, channels = Writer(stream), {}
        writer.start(profile="ros2")
        for line in lines:
            if "definition" in line:
                schema = writer.register_schema(line["type"], "ros2msg", line["definition"].encode())
                channels[line["topic"]] = writer.register_channel(line["topic"], "cdr", schema)
            else:
                writer.add_message(
                    channels[line["topic"]], line["time_ns"], base64.b64decode(line["cdr"]), line["time_ns"]
                )
        writer.finish()
    print(f"recording: {len(lines) - 2} messages")


def release_proof(work):
    """Sign a release holding one model file, and return a function that runs the robot's check."""
    env = {**os.environ, "LOX_KEY_PASSPHRASE": secrets.token_hex(16)}
    env.pop("VIRTUAL_ENV", None)
    (work / "models").mkdir()
    (work / "models/policy.bin").write_bytes(b"approved model")

    def tool(name, *args, ok=(0,)):
        return run("uv", "run", "-q", "--project", REPO, name, *args, cwd=work, env=env, ok=ok)

    tool("lox-sign", "keygen", "root")
    tool("lox-sign", "keygen", "release")
    tool(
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
        "lox-sign",
        "release",
        "--id",
        "pick-7",
        "--version",
        "1.4.0",
        "--sequence",
        "7",
        "--robot",
        "sim-robot-01",
        "--files",
        "models",
        "--sign",
        "release.pem",
        "--out",
        "bundle",
    )
    tool("lox-verify", "init", "--state", "state", "--root", "bundle/1.root.json", "--robot", "sim-robot-01")
    config = work / "state/robot.json"  # other containers on this computer are not the robot's: do not check them
    config.write_text(json.dumps({**json.loads(config.read_text()), "container_label": PROJECT}))
    tool("lox-verify", "verify", "bundle", "--state", "state", "--files", "models", "--accept")
    return lambda: (work / "lox/release_check.json").write_text(
        tool(
            "lox-verify",
            "check",
            "--state",
            "state",
            "--files",
            "models",
            "--findings",
            "lox/findings.jsonl",
            "--json",
            ok=(0, 1),
        )
    )


async def ask(work, check):
    server = StdioServerParameters(
        command=str(Path(sys.executable).with_name("lox-bagel")),
        cwd=work,
        env={**os.environ, "CACHE_DIRECTORY": str(work / "cache")},
        args=["--lox-dir", str(work / "lox"), "--recordings", str(work / "recordings")],
    )
    with open(work / "server.log", "w") as log:
        async with stdio_client(server, errlog=log) as streams, ClientSession(*streams) as session:
            hello = await session.initialize()
            names = [t.name for t in (await session.list_tools()).tools]
            print(
                f"connected to {hello.serverInfo.name!r}: {len(names)} tools, of which "
                f"{', '.join(n for n in names if n.startswith('lox_'))}"
            )

            async def call(tool, **args):
                print(f"\n$ {tool}({json.dumps(args)[1:-1]})")
                result = await session.call_tool(tool, args)
                if result.isError:
                    sys.exit(f"DEMO FAILED: {result.content[0].text}")
                answer = result.structuredContent
                print(answer["answer"])
                for title, key in (("missing", "missing_evidence"), ("limit", "limits")):
                    for line in answer[key]:
                        print(f"  {title}: {line}")
                return answer

            say("Who moved this robot?")
            who = await call("lox_findings")
            one = who["command_findings"][0]["finding_id"]
            say("What did the robot do around that moment?")
            motion = await call("lox_motion_around", finding_id=one)
            say("Is it running the approved software?")
            first = await call("lox_release_status")
            say("Someone changes the model file, and the robot's next check runs. Asked again:")
            (work / "models/policy.bin").write_bytes(b"swapped  model")
            check()
            second = await call("lox_release_status")
            say("What should I do about the first one?")
            for step in (await call("lox_next_steps", finding_id=one))["steps"]:
                print(f"  - {step}")
            wrong = [
                name
                for name, good in {
                    "the unapproved program was named": "/rogue" in who["answer"],
                    "it is a confirmed finding": who["command_findings"][0]["confidence"] == "high",
                    "it moved the robot": any(
                        p["from_s"] < 3 and p["distance_m"] > 0.3 for p in motion["movement"]["periods"]
                    ),
                    "software approved, then not": [first["status"], second["status"]]
                    == ["approved_at_last_check", "not_approved"],
                }.items()
                if not good
            ]
            if wrong:
                sys.exit(f"DEMO FAILED: not true: {wrong}")


def main():
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="lox-bagel-demo-") as work:
        work = Path(work).resolve()
        for name in ("lox", "recordings"):
            (work / name).mkdir()
        say("Recording a simulated robot; an unapproved program joins from another container and drives for 3 s")
        record_the_robot(work / "lox", work / "recordings")
        say("Lox Release Proof: the owner signs a release, the robot accepts it and checks itself")
        check = release_proof(work)
        check()
        print((work / "lox/release_check.json").read_text().strip())
        say("Starting Bagel's server with the Lox tools, and asking over its tool protocol")
        asyncio.run(ask(work, check))
    print(f"\nDEMO OK in {time.monotonic() - started:.0f} s")


if __name__ == "__main__":
    main()
