#!/usr/bin/env bash
# Command Watch on a computer with systemd and no containers, itself in one container: machine.sh OUTPUT_DIR
# The approved program is a unit, nav.service. The real program is also started by hand, and the unit is restarted.
# One to two minutes. Needs Docker, and --privileged for systemd.
set -euo pipefail
out=$(mkdir -p "$1" && cd "$1" && pwd); rounds=${ROUNDS:-4}
cd "$(dirname "$0")"
docker build -q -t lox-demo-machine -f machine/Dockerfile .. >/dev/null
start() { # a machine of its own, so that the parts can run at once
  m=lox-machine-$1-$$; trap 'docker rm -f "$m" >/dev/null 2>&1' EXIT
  docker run -d --name "$m" --privileged --cgroupns private --tmpfs /run --tmpfs /tmp --network none -v "$PWD/..:/lox:ro" \
    -v "$PWD/../../../release_proof/robot/src:/release_proof:ro" lox-demo-machine >/dev/null
  # Without a network there is no multicast route.
  docker exec "$m" sh -c 'until systemctl is-active -q nav 2>/dev/null; do sleep 0.2; done; mkdir -p /data'
  inside ros-env python3 -m lox_command_watch learn --robot sim-robot-01 --topic /cmd_vel --motion-topic /odom --seconds 8 --out /data/proposed.yaml >/dev/null 2>&1
  inside sed 's/^approved_by: .*/approved_by: demo owner/' /data/proposed.yaml > "$out/$1.yaml"
  docker exec -i "$m" sh -c 'cat > /data/approved.yaml' < "$out/$1.yaml"
  inside systemd-run -q --unit=lox -p WorkingDirectory=/lox ros-env python3 -m lox_command_watch watch --policy /data/approved.yaml --dir /data
  sleep 6
}
inside() { docker exec "$m" "$@"; }
now() { python3 -c 'import time; print(time.time())'; }
collect() { sleep 7; inside cat /data/events.jsonl > "$out/$1.events.jsonl"; }
appeared() { printf '{"appeared": %s, "left": %s}\n' "$1" "$(now)"; }
login() { # the unit is stopped and the same program started as from a login shell, whose scope is called session-N
  start login
  for i in $(seq "$rounds"); do
    inside systemctl stop nav; from=$(now)
    inside systemd-run -q --scope --unit="session-$i" ros-env bash -c 'timeout 3 python3 demo/controller.py; true' >/dev/null 2>&1 || true
    appeared "$from"; inside systemctl start nav; sleep 7
  done > "$out/login.actions.jsonl"
  collect login
}
beside() { # the unit keeps running
  start beside
  for i in $(seq "$rounds"); do
    from=$(now)
    inside systemd-run -q --scope --unit="session-$i" ros-env bash -c 'timeout 3 python3 demo/controller.py; true' >/dev/null 2>&1 || true
    appeared "$from"; sleep 7
  done > "$out/beside.actions.jsonl"
  collect beside
}
units() { # clean and crash restarts by systemd
  start units
  for i in $(seq 20); do
    if [ $((i % 2)) = 0 ]; then inside systemctl restart nav; else inside systemctl kill --kill-whom=main -s KILL nav; fi
    sleep 2.5; printf '{"restart": %s}\n' "$i"
  done > "$out/units.actions.jsonl"
  sleep 33; collect units
}
pids=() code=0
for part in login beside units; do ("$part") & pids+=($!); done
for p in "${pids[@]}"; do wait "$p" || code=1; done
python3 takeover_report.py "$out"; exit $code
