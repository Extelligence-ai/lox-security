#!/usr/bin/env bash
# The whole demo: a simulated robot, the watcher, and a rogue publisher in its own container.
set -euo pipefail
cd "$(dirname "$0")"
dc() { docker compose -p "lox-watch-demo-$$" --progress quiet "$@"; }
trap 'dc --profile "*" down -v -t 2 >/dev/null 2>&1' EXIT
tool() { dc exec -T tool /ros_entrypoint.sh "$@"; }
say() { printf '\n== %s\n' "$*"; }
healthy() { for _ in $(seq 40); do tool python3 -m lox_command_watch check --dir /data 2>/dev/null && return; sleep 0.5; done; dc logs watcher; exit 1; }

say "1. Start the simulated robot and its approved controller"
dc up -d robot controller tool
say "2. Learn who publishes /cmd_vel now, and propose a list"
tool python3 -m lox_command_watch learn --robot sim-robot-01 --topic /cmd_vel --motion-topic /odom --seconds 8 --out /data/proposed.yaml
tool cat /data/proposed.yaml
say "3. The watcher refuses a list nobody approved"
tool python3 -m lox_command_watch watch --policy /data/proposed.yaml --dir /data || echo "(exit $?)"
say "4. This script plays the owner and signs it, then the watcher starts"
tool sh -c 'sed "s/^approved_by: .*/approved_by: demo owner/" /data/proposed.yaml > /data/approved.yaml'
dc up -d watcher
healthy
say "5. A rogue publisher joins from another container and drives for 3 s"
dc run --rm -T rogue
sleep 7
say "6. What the watcher said"
dc logs --no-log-prefix watcher
say "   What the robot did (first move is the approved controller, second is the rogue)"
dc logs --no-log-prefix robot
say "   The findings as JSON lines"
dc exec -T watcher grep '"kind": "finding"' /data/events.jsonl
say "7. The approved controller is killed, and a program in another container takes its name"
dc kill controller >/dev/null
tool python3 demo/rogue.py collision_monitor 2 # a container that was there before; a new one could get the freed address
sleep 1
dc exec -T watcher grep '"rule": "replaced_publisher"' /data/events.jsonl
say "8. Kill the watcher: the outside check notices"
dc kill watcher >/dev/null
sleep 6
tool python3 -m lox_command_watch check --dir /data || echo "(exit $?)"
