"""lox-verify: the robot-side command. Exit 0 pass, 1 fail or findings, 2 wrong usage."""

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from tuf.api.exceptions import RepositoryError

from . import bagel, store
from .content import ContainerPath
from .release import TIME
from .verify import check, verify


def _now():
    return datetime.now(timezone.utc)


def _container_path(value: str) -> ContainerPath:
    name, separator, path = value.partition(":")
    if not separator or not name or name.startswith("-") or not path.startswith("/"):
        raise argparse.ArgumentTypeError("use CONTAINER:/absolute/path")
    return ContainerPath(name, path.rstrip("/"))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="lox-verify", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name, text):
        sub = commands.add_parser(name, help=text, description=text)
        sub.add_argument("--state", required=True, type=Path, help="trust state directory")
        return sub

    setup = command("init", "Provision this robot with the owner's root keys.")
    setup.add_argument("--root", required=True, type=Path)
    setup.add_argument("--robot", required=True)
    setup.add_argument("--fleet", action="append", default=[])
    command("reset-clock", "Forget the last clock reading after fixing a wrong forward jump.")
    before = command("verify", "Decide whether a delivered release may be used.")
    before.add_argument("bundle", type=Path, help="directory with release.json and any N.root.json")
    before.add_argument("--manifest-only", action="store_true", help="skip files and images")
    before.add_argument("--accept", action="store_true", help="on PASS, record as the approved release")
    before.add_argument("--candidate", metavar="CONTAINER", help="also check this created container")
    running = command("check", "Compare what is running with the accepted release. Report only.")
    for sub in (before, running):
        where = sub.add_mutually_exclusive_group()
        where.add_argument("--files", type=Path, help="artifact directory")
        where.add_argument("--files-in", type=_container_path, metavar="CONTAINER:/PATH")
        where.add_argument("--bagel-state", type=Path, metavar="RUNTIME.JSON")
        sub.add_argument("--findings", type=Path, help="append findings here as JSON lines")
        sub.add_argument("--json", action="store_true", help="print the result as one line of JSON, for programs")
    return parser


def _print_json(result, seconds: float, manifest_only: bool) -> None:
    """The contract with programs, described in docs/findings.md. Only add fields; anything else needs a new schema."""
    release = result.release
    errors = sum(finding["severity"] == "error" for finding in result.findings)
    value = {
        "schema": "lox.check_result.v1",
        "time": result.now.strftime(TIME),
        "check": result.check,
        "result": "pass" if result.ok else "fail",
        "errors": errors,
        "warnings": len(result.findings) - errors,
        "robot_id": result.robot_id,
        "release_id": release and release.release_id,
        "release_version": release and release.version,
        "sequence": release and release.sequence,
        "files": release and len(release.files),
        "containers": release and len(release.containers),
        "skipped_containers": result.skipped_containers,
        "manifest_only": manifest_only,
        "seconds": round(seconds, 2),
    }
    print(json.dumps(value))


def _print_text(result, seconds: float, manifest_only: bool) -> None:
    release = result.release
    name = f"{release.release_id} (version {release.version}, sequence {release.sequence})" if release else "release"
    if manifest_only and result.ok:
        scope = "manifest only: files and images were not checked"
    elif release:
        scope = f"{len(release.files)} files, {len(release.containers)} containers"
    else:
        scope = "content not checked"
    if result.skipped_containers:
        scope += f", {result.skipped_containers} running containers out of scope"
    print(f"{'PASS' if result.ok else 'FAIL'} {name}: {scope}, {seconds:.2f} s")
    for finding in result.findings:
        print(f"  {finding['severity']} {finding['code']} [{finding['subject']}] {finding['message']}")
        for key in ("expected", "observed"):
            if finding[key] is not None:
                print(f"      {key}: {finding[key]}")


def _report(result, seconds: float, manifest_only: bool, as_json: bool, log: Path | None) -> int:
    (_print_json if as_json else _print_text)(result, seconds, manifest_only)
    if log and result.findings:
        lines = "".join(json.dumps(finding, sort_keys=True) + "\n" for finding in result.findings)
        with os.fdopen(os.open(log, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "w") as out:
            out.write(lines)
    return 0 if result.ok else 1


def main(argv=None) -> int:
    args = _parser().parse_args(argv)
    robot = store.Store(args.state)
    try:
        if args.command == "init":
            store.init(args.state, args.root.read_bytes(), args.robot, args.fleet)
            print(f"Robot {args.robot} now trusts the owner's root keys.")
            return 0
        if args.command == "reset-clock":
            robot.reset_clock()
            print("Clock record cleared.")
            return 0
        files = args.files or args.files_in
        if args.bagel_state:
            files = bagel.active_model(args.bagel_state)
        started = time.monotonic()
        if args.command == "verify":
            result = verify(
                robot,
                args.bundle,
                files,
                manifest_only=args.manifest_only,
                accept=args.accept,
                candidate=args.candidate,
                now=_now(),
            )
        else:
            result = check(robot, files, now=_now())
        manifest_only = args.command == "verify" and args.manifest_only
        return _report(result, time.monotonic() - started, manifest_only, args.json, args.findings)
    except (OSError, ValueError, KeyError, RepositoryError, store.StateError) as error:
        print(f"lox-verify: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
