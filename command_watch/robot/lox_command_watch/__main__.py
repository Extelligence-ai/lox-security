import argparse
import os
import sys
import time

from .output import check
from .policy import PolicyError, load_policy


def _seconds(text):
    value = float(text)
    if not 0 < value <= 600:
        raise ValueError
    return value


def _ros_side():
    """node.py, the only part that needs ROS 2. Imported late, so that `check` and --help work without it."""
    try:
        from . import node
    except ImportError as exc:
        distro = os.environ.get("ROS_DISTRO") or "jazzy"
        raise PolicyError(
            f"cannot load ROS 2's Python packages ({exc}).\n"
            f"  In this shell, first run: source /opt/ros/{distro}/setup.bash   (with your ROS 2 release)\n"
            f"  If that does not help: sudo apt install ros-{distro}-rclpy ros-{distro}-nav-msgs ros-{distro}-std-msgs\n"
            "  In a virtual environment: make it with python3 -m venv --system-site-packages, using ROS 2's own Python."
        ) from exc
    return node


def main():
    parser = argparse.ArgumentParser(prog="lox_command_watch", description="Who is commanding this robot? Detect only.")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("watch", help="report publishers that are not on the approved list")
    p.add_argument("--policy", required=True)
    p.add_argument("--dir", required=True, help="where events.jsonl and status.json go")
    p = sub.add_parser("learn", help="propose an approved list for the owner to review")
    p.add_argument("--robot", required=True)
    p.add_argument("--topic", action="append", required=True, help="command topic; repeat for more")
    p.add_argument("--motion-topic", help="odometry topic, such as /odom")
    p.add_argument("--seconds", type=float, default=30.0)
    p.add_argument("--out", required=True, help="new file; an existing one is never overwritten")
    p = sub.add_parser("check", help="exit 0 only if a watcher is alive and can see the robot")
    p.add_argument("--dir", required=True)
    p.add_argument("--max-age", type=float, default=5.0)
    p = sub.add_parser("who", help="who can move this robot right now? Read-only, needs no approved list")
    p.add_argument("--json", action="store_true")
    p.add_argument("--seconds", type=_seconds, default=5.0, help="how long to listen; up to 3 times this if needed")
    args = parser.parse_args()

    if args.command == "check":
        code, words = check(args.dir, args.max_age, time.time())
        print(words)
        return code
    try:
        if args.command == "watch":
            policy = load_policy(args.policy)
            return _ros_side().watch(policy, args.dir)
        if args.command == "who":
            return _ros_side().who(args)
        return _ros_side().learn(args)
    except PolicyError as exc:
        print(f"NOT WATCHING: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
