import argparse
import contextlib
import sys
import time

from .keys import scan
from .output import Output, check
from .policy import PolicyError, load_policy


def _seconds(text):
    value = float(text)
    if not 0 < value <= 600:
        raise ValueError
    return value


def _watch(args):
    signed = None
    try:
        if args.signed_state:
            from .signed import load_signed

            def reload():
                return load_signed(args.policy, args.signed_state)

            policy, *signed = reload()
            signed.append(reload)
        else:
            policy = load_policy(args.policy)
        from .node import watch

        return watch(policy, args.dir, signed, args.starts_first)
    except PolicyError as exc:
        with contextlib.suppress(OSError):  # so that `check` can say why nobody is watching
            out = Output(args.dir, lambda text: None, time.time)
            before = (out.previous or {}).get("commanders", {})
            out.write_status({"kind": "status", "state": "failed", "reasons": [str(exc)], "commanders": before})
        raise


def _check(args):
    code = 0
    if args.dir:
        code, words = check(args.dir, args.max_age, time.time(), args.ready)
        print(words)
    if args.keystore:
        try:
            warnings = scan(args.keystore)
        except OSError as exc:
            print(f"KEYS NOT CHECKED: cannot look at {args.keystore}: {exc.strerror}")
            return 2
        print("\n".join(f"Warning: {w}" for w in warnings) or "KEYS: nothing to warn about")
        code = max(code, 1 if warnings else 0)
    return code


def main():
    parser = argparse.ArgumentParser(prog="lox_command_watch", description="Who is commanding this robot? Detect only.")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("watch", help="report publishers that are not on the approved list")
    p.add_argument("--policy", required=True)
    p.add_argument("--dir", required=True, help="where events.jsonl and status.json go")
    p.add_argument(
        "--signed-state",
        metavar="STATE",
        help="accept the list only if it is in the release that this robot accepted; STATE is lox-verify's directory",
    )
    p.add_argument(
        "--starts-first",
        action="store_true",
        help="the robot's software is started after this watcher: report publishers that were there before it",
    )
    p = sub.add_parser("learn", help="propose an approved list for the owner to review")
    p.add_argument("--robot", required=True)
    p.add_argument("--topic", action="append", required=True, help="command topic; repeat for more")
    p.add_argument("--motion-topic", help="odometry topic, such as /odom")
    p.add_argument("--seconds", type=float, default=30.0)
    p.add_argument("--out", required=True, help="new file; an existing one is never overwritten")
    p = sub.add_parser("check", help="exit 0 only if a watcher is alive and can see the robot")
    p.add_argument("--dir")
    p.add_argument(
        "--keystore",
        metavar="DIR",
        help="also look at who can read the private keys in this ROS 2 keystore; alone, it needs no watcher. Exit 1 if "
        "there is a warning",
    )
    p.add_argument("--max-age", type=float, default=5.0)
    p.add_argument("--ready", action="store_true", help="exit 0 once the robot's software may start; for start order")
    p = sub.add_parser("who", help="who can move this robot right now? Read-only, needs no approved list")
    p.add_argument("--json", action="store_true")
    p.add_argument("--seconds", type=_seconds, default=5.0, help="how long to listen; up to 3 times this if needed")
    args = parser.parse_args()

    if args.command == "check":
        if not (args.dir or args.keystore):
            parser.error("check needs --dir, --keystore or both")
        return _check(args)
    try:
        if args.command == "watch":
            return _watch(args)
        if args.command == "who":
            from .node import who

            return who(args)
        from .node import learn

        return learn(args)
    except PolicyError as exc:
        print(f"NOT WATCHING: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
