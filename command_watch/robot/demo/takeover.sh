#!/usr/bin/env bash
# Take the approved name after killing the real node, and restart the real node in every ordinary way. One to two minutes.
#   takeover.sh OUTPUT_DIR            only names are approved; thirteen simulated robots at once
#   takeover.sh OUTPUT_DIR origins    the origin that `learn` proposes is approved too; thirteen robots
#   takeover.sh OUTPUT_DIR keys       ROS 2 security is on, and the key that `learn` proposes is approved too; eleven robots
#   takeover.sh OUTPUT_DIR started    how it was started is approved: the watcher may use /proc and the Docker socket; ten robots
#   takeover.sh OUTPUT_DIR shared     a second program holds the real node's key while the real node runs; nine robots, two minutes
set -euo pipefail
out=$(mkdir -p "$1" && cd "$1" && pwd) mode=${2:-names}
cd "$(dirname "$0")"
rounds=${ROUNDS:-4}
one() { # name, subnet, compose files, function and its arguments
  local name=$1 files=$3; export SUBNET=$2
  dc=(docker compose -p "lox-take-$name-$$" $files --progress quiet)
  # Twice: a macvlan network can still be busy the first time.
  trap 'for _ in 1 2; do "${dc[@]}" --profile "*" down -v -t 2 >/dev/null 2>&1; done' EXIT
  shift 3; "$@" > "$out/$name.actions.jsonl"
  sleep 7
  "${dc[@]}" exec -T watcher cat /data/events.jsonl > "$out/$name.events.jsonl"
}
tool() { "${dc[@]}" exec -T tool /ros_entrypoint.sh "$@"; }
rogue() { docker exec ${as:+-u "$as"} "$name-$$-rogue" /ros_entrypoint.sh "$@"; }
watch() { # start the watcher; in "origins" mode, learn first, from the same place, while the real node runs
  export POLICY=/lox/demo/policy.yaml
  if [ "$mode" != names ] && [ -z "${learnt:-}" ]; then
    export POLICY=/data/approved.yaml
    "${dc[@]}" run --rm -T watcher python3 -m lox_command_watch learn --robot sim-robot-01 --topic /cmd_vel \
      --motion-topic /odom --seconds 8 --out /data/proposed.yaml >/dev/null 2>&1
    "${dc[@]}" run --rm -T watcher sed -e 's/^approved_by: .*/approved_by: demo owner/' \
      ${fixed:+-e "s|address: .*|address: $(tool hostname -i)|"} ${old_list:+-e "/^holders:/,/^motion:/{/^motion:/!d;}"} /data/proposed.yaml > "$out/$name.yaml"
    "${dc[@]}" run --rm -T watcher sh -c 'cat > /data/approved.yaml' < "$out/$name.yaml"
  fi
  "${dc[@]}" up -d watcher; sleep 6 # long enough to hear the real node, which announces itself every 3 s
}
real() { tool python3 demo/controller.py >/dev/null 2>&1 & sleep "$1"; }
kill_real() { tool pkill -KILL -f demo/controller.py; }
make_keys() { # before the robot, which needs one; so in a container that does not share the robot's network
  [ "$mode" = keys ] || [ "$mode" = shared ] || return 0
  docker compose -p "lox-take-$name-$$" ${files/-f onehost.yaml/} --progress quiet run --rm -T tool \
    demo/secure/keystore.sh /data/keys ${open:+open} >/dev/null 2>&1
}
begin() {
  make_keys
  "${dc[@]}" --profile tool --profile rogue run -d --name "$name-$$-rogue" rogue sleep infinity >/dev/null
  "${dc[@]}" up -d robot tool; real 3; [ -z "${two:-}" ] || real 3; watch
}
takeover() { # the container the impostor runs in, then its program
  local where=$1; shift
  begin
  for _ in $(seq "$rounds"); do
    kill_real; "$where" "$@"; sleep 6 # longer than clear_after_s, so that the next one is a finding of its own
    real 4
  done
  docker rm -f "$name-$$-rogue" >/dev/null
}
impostor=(python3 demo/rogue.py collision_monitor 1.5)
now() { python3 -c 'import time; print(time.time())'; }
twin() { # the same program file as the real node, run by the attacker for about 2 s; it says nothing, so we do
  local from; from=$(now)
  rogue env HOME=/tmp ROS_LOG_DIR=/tmp/twin ${enclave:+ROS_SECURITY_ENCLAVE_OVERRIDE=$enclave} timeout 3 python3 demo/controller.py >/dev/null 2>&1 || true
  printf '{"appeared": %s, "left": %s}\n' "$from" "$(now)"
}
other_user() { as=1000 twin; }
freed() { # the impostor is a new container, which Docker can give the address of the one just killed
  "${dc[@]}" up -d robot controller; watch
  for _ in $(seq "$rounds"); do
    "${dc[@]}" kill controller
    "${dc[@]}" run --rm -T rogue "${impostor[@]}"
    "${dc[@]}" up -d controller; sleep 6
  done
}
early() { # the real node is killed as soon as the watcher lists it, which can be before its address was announced
  begin; kill_real
  for _ in $(seq "$rounds"); do
    "${dc[@]}" stop -t 3 watcher; real 3; "${dc[@]}" start watcher
    tool timeout 20 sh -c 'until grep "\"state\": \"watching\"" /data/status.json | grep -q /collision_monitor; do sleep 0.05; done'
    kill_real; rogue "${impostor[@]}"; sleep 6
  done
  docker rm -f "$name-$$-rogue" >/dev/null
}
before() { # the impostor is there before the watcher starts
  begin; kill_real
  for _ in $(seq "$rounds"); do
    "${dc[@]}" stop -t 3 watcher; rogue python3 demo/rogue.py collision_monitor 9 & sleep 2
    "${dc[@]}" start watcher; wait $!; sleep 6
  done
  docker rm -f "$name-$$-rogue" >/dev/null
}
without_key() { rogue env ROS_SECURITY_ENABLE=false "${impostor[@]}"; }
stolen_key() { rogue env ROS_SECURITY_ENCLAVE_OVERRIDE=/nav "${impostor[@]}" 2>/dev/null; }
other_key() { rogue "${impostor[@]}" 2>/dev/null; }
restarts() {
  make_keys
  "${dc[@]}" up -d robot
  loops() { "${dc[@]}" run --rm -T -e ROS_SECURITY_ENCLAVE_OVERRIDE=/nav rogue python3 demo/loops.py "$@" 2> >(grep -v 'security directory' >&2); }
  if [ "$mode" = names ]; then watch; loops "$1" 20
  else loops "$1" 20 45 & sleep 5; watch; wait $!; fi # learn the first one: the others are started in the same way
}
# "started" mode: the real node is the service `controller`, as on a robot whose parts are containers.
again() { "${dc[@]}" up -d controller; sleep 6; }
swap() { # the controller's container is stopped, then the command given here takes the name and often its address
  "${dc[@]}" up -d robot controller; watch
  for _ in $(seq "$rounds"); do "${dc[@]}" kill controller; "$@"; again; done
}
service() { "${dc[@]}" run --rm -T rogue "${impostor[@]}"; }
by_hand() { # the real program in a container of the same image, on the same network, but not started by compose
  local from id; from=$(now)
  id=$(docker run -d --init --network "lox-take-$name-$$_robot" --env-file "$out/$name.env" -v "$PWD/..:/lox:ro" -w /lox \
    ${labels:+--label com.docker.compose.project=lox-take-$name-$$ --label com.docker.compose.service=controller} \
    "$(docker inspect -f '{{.Config.Image}}' "$("${dc[@]}" ps -aq controller)")" python3 demo/controller.py)
  sleep 3; docker stop -t 3 "$id" >/dev/null; docker rm "$id" >/dev/null # politely, so that its finding closes
  printf '{"appeared": %s, "left": %s}\n' "$from" "$(now)"
}
env_file() { "${dc[@]}" exec -T controller env | grep -E '^(FASTDDS|PYTHON|RMW|ROS_LOG)' > "$out/$name.env"; }
hand_swap() { "${dc[@]}" up -d robot controller; env_file; swap by_hand; }
copy() { # beside the real node, in its own container, with its own program and arguments
  "${dc[@]}" up -d robot controller; watch
  for _ in $(seq "$rounds"); do
    local from; from=$(now)
    "${dc[@]}" exec -d controller /ros_entrypoint.sh python3 demo/controller.py; sleep 3
    "${dc[@]}" exec -T controller pkill -n -f demo/controller.py
    printf '{"appeared": %s, "left": %s}\n' "$from" "$(now)"; sleep 6
  done
}
supervised() { # the program is restarted inside its container by the same parent each time
  export CONTROLLER="python3 demo/loops.py $1 20 45"
  "${dc[@]}" up -d robot controller; sleep 3; watch
  until [ "$("${dc[@]}" logs --no-log-prefix controller | grep -c '"restart"')" = 20 ]; do sleep 2; done
  sleep 33; "${dc[@]}" logs --no-log-prefix controller | grep '"restart"'
}
containers() { # every way a container comes back, with its address after each
  make_keys
  "${dc[@]}" up -d robot controller; watch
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
# "shared" mode: the real node keeps running; the other program stays for 12 s, because two that overlap briefly are no finding.
beside() { # what the other program is
  begin
  for _ in $(seq "$rounds"); do rogue env ROS_SECURITY_ENCLAVE_OVERRIDE=/nav "$@" 2>/dev/null; sleep 7; done
  docker rm -f "$name-$$-rogue" >/dev/null
}
copied_program() {
  begin
  for _ in $(seq "$rounds"); do
    local from; from=$(now)
    rogue env HOME=/tmp ROS_LOG_DIR=/tmp/twin ROS_SECURITY_ENCLAVE_OVERRIDE=/nav timeout 13 python3 demo/controller.py >/dev/null 2>&1 || true
    printf '{"appeared": %s, "left": %s}\n' "$from" "$(now)"; sleep 7
  done
  docker rm -f "$name-$$-rogue" >/dev/null
}
lan="-f compose.yaml -f lan.yaml" bridge="-f compose.yaml" onehost="-f compose.yaml -f onehost.yaml" pids=() n=0
net=${NET:-10.213.12} # the first three numbers of the addresses to use
run() { # all of them, or those named in ONLY
  n=$((n + 1)); [[ " ${ONLY:-$1} " == *" $1 "* ]] || return 0
  (one "$1" "$net.$((n * 16))/28" "${@:2}") & pids+=($!)
}
finish() { # wait for all, then count
  local code=0 p; for p in "${pids[@]}"; do wait "$p" || code=1; done
  python3 takeover_report.py "$out"; exit $code
}
if [ "$mode" = keys ]; then
  keys="-f secure/compose.yaml"
  for i in 1 2 3; do run "key$i" "$lan $keys" takeover other_key; done
  run nokey1 "$lan $keys" takeover without_key
  run nokey2 "$lan $keys" takeover without_key
  open=1 run open "$lan $keys" takeover without_key
  run stolen "$lan $keys" takeover stolen_key
  run holder "$onehost $keys" takeover twin
  enclave=/nav run copied "$onehost $keys" takeover twin
  run clean "$onehost $keys" restarts clean
  run crash "$onehost $keys" restarts crash
  finish
fi
if [ "$mode" = shared ]; then
  keys="-f secure/compose.yaml"
  run spy "$lan $keys" beside python3 demo/spy.py 12
  run silent "$lan $keys" beside python3 demo/spy.py 12 silent
  run spyhere "$onehost $keys" beside python3 demo/spy.py 12
  run second "$onehost $keys" copied_program
  old_list=1 run oldlist "$lan $keys" beside python3 demo/spy.py 12
  two=1 run third "$lan $keys" beside python3 demo/spy.py 12
  run clean "$onehost $keys" restarts clean
  run crash "$onehost $keys" restarts crash
  run containers "$bridge $keys" containers
  finish
fi
if [ "$mode" = started ]; then
  sight="$bridge -f sight.yaml"
  run service1 "$sight" swap service
  run service2 "$sight" swap service
  learnt=no run unlisted "$sight" swap service
  run hand "$sight" hand_swap
  labels=1 run labels "$sight" hand_swap
  run copy "$sight" copy
  DOCKER_HOST_SEEN=unix:///none run nosocket "$sight" swap service
  run containers "$sight" containers
  run clean "$sight" supervised clean
  run crash "$sight" supervised crash
  finish
fi
run lan1 "$lan" takeover rogue "${impostor[@]}"
run lan2 "$lan" takeover rogue "${impostor[@]}"
run early "$lan" early
run bridge1 "$bridge" takeover rogue "${impostor[@]}"
run freed "$bridge" freed
run containers "$bridge" containers
if [ "$mode" = names ]; then
  run lan3 "$lan" takeover rogue "${impostor[@]}"
  run lan4 "$lan" takeover rogue "${impostor[@]}"
  run bridge2 "$bridge" takeover rogue "${impostor[@]}"
  run program "$onehost" takeover rogue "${impostor[@]}"
  run same "$lan" takeover tool "${impostor[@]}"
  run clean "$lan" restarts clean
  run crash "$lan" restarts crash
else
  fixed=1 run fixed "$bridge" takeover rogue "${impostor[@]}"
  run before "$lan" before
  run program "$onehost" takeover rogue "${impostor[@]}"
  run user "$onehost" takeover other_user
  run twin "$onehost" takeover twin
  run clean "$onehost" restarts clean
  run crash "$onehost" restarts crash
fi
finish
