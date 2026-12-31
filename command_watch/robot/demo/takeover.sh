#!/usr/bin/env bash
# Take the approved name after killing the real node, and restart the real node in every ordinary way:
# takeover.sh OUTPUT_DIR. About two minutes; twelve separate simulated robots at once.
set -euo pipefail
out=$(mkdir -p "$1" && cd "$1" && pwd)
cd "$(dirname "$0")"
export POLICY=${POLICY:-/lox/demo/policy.yaml}
rounds=${ROUNDS:-4}
one() { # name, subnet, compose files, function
  local name=$1 files=$3; export SUBNET=$2
  dc=(docker compose -p "lox-take-$name-$$" $files --progress quiet)
  # Twice: a macvlan network can still be busy the first time.
  trap 'for _ in 1 2; do "${dc[@]}" --profile "*" down -v -t 2 >/dev/null 2>&1; done' EXIT
  "$4" > "$out/$name.actions.jsonl"
  sleep 7
  "${dc[@]}" exec -T watcher cat /data/events.jsonl > "$out/$name.events.jsonl"
  "${dc[@]}" logs --no-log-prefix watcher > "$out/$name.log" 2>&1
}
takeover() { # the container the impostor runs in
  "${dc[@]}" --profile tool --profile rogue run -d --name "$name-$$-rogue" rogue sleep infinity >/dev/null
  "${dc[@]}" up -d robot watcher tool
  local in=(docker exec "$name-$$-rogue" /ros_entrypoint.sh) real=("${dc[@]}" exec -T tool /ros_entrypoint.sh)
  [ "$1" = other ] || in=("${real[@]}")
  sleep 4
  for _ in $(seq "$rounds"); do
    "${real[@]}" python3 demo/controller.py >/dev/null 2>&1 & sleep 4
    "${real[@]}" pkill -KILL -f demo/controller.py; wait $! || true
    "${in[@]}" python3 demo/rogue.py collision_monitor 1.5
    sleep 6 # longer than clear_after_s, so that the next one is a finding of its own
  done
  docker rm -f "$name-$$-rogue" >/dev/null
}
other() { takeover other; }
same() { takeover same; }
early() { # the real node is killed as soon as the watcher lists it, which can be before its address was announced
  "${dc[@]}" --profile tool --profile rogue run -d --name "$name-$$-rogue" rogue sleep infinity >/dev/null
  "${dc[@]}" up -d robot tool watcher; sleep 3
  local real=("${dc[@]}" exec -T tool /ros_entrypoint.sh)
  for _ in $(seq "$rounds"); do
    "${dc[@]}" stop -t 3 watcher
    "${real[@]}" python3 demo/controller.py >/dev/null 2>&1 & sleep 3
    "${dc[@]}" start watcher
    "${real[@]}" timeout 20 sh -c 'until grep "\"state\": \"watching\"" /data/status.json | grep -q /collision_monitor; do sleep 0.05; done'
    "${real[@]}" pkill -KILL -f demo/controller.py
    docker exec "$name-$$-rogue" /ros_entrypoint.sh python3 demo/rogue.py collision_monitor 1.5
    sleep 6
  done
  docker rm -f "$name-$$-rogue" >/dev/null
}
freed() { # the impostor is a new container, which Docker can give the address of the one just killed
  "${dc[@]}" up -d robot watcher controller; sleep 5
  for _ in $(seq "$rounds"); do
    "${dc[@]}" kill controller
    "${dc[@]}" run --rm -T rogue python3 demo/rogue.py collision_monitor 1.5
    "${dc[@]}" up -d controller; sleep 6
  done
}
restarts() { "${dc[@]}" up -d robot watcher; sleep 5; "${dc[@]}" run --rm -T rogue python3 demo/loops.py "$kind" 20; }
containers() { # every way a container comes back, with its address after each
  "${dc[@]}" up -d robot watcher controller; sleep 5
  step() {
    printf '{"restart": "%s", "address": "%s"}\n' "$1" "$("${dc[@]}" exec -T controller hostname -i)"; sleep 3
  }
  for _ in 1 2 3 4; do
    "${dc[@]}" restart -t 1 controller; step restart
    "${dc[@]}" kill controller; "${dc[@]}" up -d controller; step "kill, start"
    "${dc[@]}" up -d --force-recreate -t 1 controller; step recreate
  done
  "${dc[@]}" stop -t 1 robot controller; "${dc[@]}" start robot; "${dc[@]}" start controller; step "whole robot, other order"
}
lan="-f compose.yaml -f lan.yaml" bridge="-f compose.yaml" pids=()
run() { (one "$@") & pids+=($!); }
for i in 1 2 3 4; do run "lan$i" "10.213.12.$((i * 16))/28" "$lan" other; done
for i in 1 2; do run "bridge$i" "10.213.11.$((i * 16))/28" "$bridge" other; done
run same 10.213.11.48/28 "$lan" same
for kind in clean crash; do run "$kind" "10.213.11.$([ $kind = clean ] && echo 64 || echo 80)/28" "$lan" restarts; done
run early 10.213.11.128/28 "$lan" early
run freed 10.213.11.112/28 "$bridge" freed
run containers 10.213.11.96/28 "$bridge" containers
code=0; for p in "${pids[@]}"; do wait "$p" || code=1; done
python3 takeover_report.py "$out"
exit $code
