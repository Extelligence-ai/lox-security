#!/usr/bin/env bash
# Six separate simulated robots at once, two to five minutes depending on load: measure.sh OUTPUT_DIR
set -euo pipefail
out=$(mkdir -p "$1" && cd "$1" && pwd)
cd "$(dirname "$0")"
export POLICY=/lox/demo/policy.yaml
one() { # name, subnet, extra service, then the command to run in the rogue's container
  local name=$1 with=$3; export SUBNET=$2; shift 3
  local dc=(docker compose -p "lox-watch-$name-$$" --progress quiet)
  "${dc[@]}" up -d robot watcher $with
  sleep 6
  "${dc[@]}" run --rm -T rogue "$@" > "$out/$name.actions.jsonl"
  sleep 7
  "${dc[@]}" exec -T watcher cat /data/events.jsonl > "$out/$name.events.jsonl"
  "${dc[@]}" --profile '*' down -v -t 2 >/dev/null 2>&1
}
docker run --rm ros:jazzy-ros-core cat /proc/loadavg > "$out/loadavg.txt"
pids=()
for i in 1 2 3; do
  one "attacks$i" "10.213.9.$((i * 16))/28" controller python3 demo/loops.py attacks 20 & pids+=($!)
done
one clean 10.213.8.16/28 "" python3 demo/loops.py clean 20 & pids+=($!)
one crash 10.213.8.32/28 "" python3 demo/loops.py crash 20 & pids+=($!)
one impostor 10.213.8.48/28 controller python3 demo/rogue.py collision_monitor 45 & pids+=($!)
for p in "${pids[@]}"; do wait "$p"; done
python3 report.py "$out"
