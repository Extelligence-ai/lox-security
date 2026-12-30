#!/usr/bin/env bash
# ROS 2 security on, with a real keystore: a program that takes the approved name is caught by its key. About a minute.
set -euo pipefail
cd "$(dirname "$0")"
export POLICY=/data/approved.yaml
dc() { docker compose -p "lox-watch-secure-$$" -f compose.yaml -f secure/compose.yaml --progress quiet "$@"; }
trap 'dc --profile "*" down -v -t 2 >/dev/null 2>&1' EXIT
lox() { dc run --rm -T watcher python3 -m lox_command_watch "$@" 2>&1 | grep -v 'Found security directory'; }
say() { printf '\n== %s\n' "$*"; }

say "1. Make a keystore: enclaves /base (robot), /nav (approved controller), /other (another program), /lox (the watcher)"
dc run --rm -T tool demo/secure/keystore.sh /data/keys | tail -1
dc up -d robot controller; sleep 3
say "2. Who can move this robot? The key is shown beside the name"
lox who | sed -n '/^\/cmd_vel/,/^$/p; /^Keep/,/^- /p'
say "3. Learn: the proposal has the enclave whose key the controller proved it holds"
lox learn --robot sim-robot-01 --topic /cmd_vel --motion-topic /odom --seconds 8 --out /data/proposed.yaml
dc run --rm -T watcher sh -c 'sed "s/^approved_by: .*/approved_by: demo owner/" /data/proposed.yaml > /data/approved.yaml; sed -n "/^topics/,\$p" /data/approved.yaml'
dc up -d watcher; sleep 6
say "4. The controller is killed; a program WITHOUT a key takes its name. DDS keeps it out: the robot does not hear it"
dc kill controller >/dev/null
dc run --rm -T -e ROS_SECURITY_ENABLE=false rogue python3 demo/rogue.py collision_monitor 2 | tee /dev/stderr | grep '"reached_robot": false' >/dev/null
say "5. Another program on the robot, with its OWN valid key, takes the name. The robot obeys it, and the key gives it away"
dc run --rm -T rogue python3 demo/rogue.py collision_monitor 2 2>/dev/null | tee /dev/stderr | grep '"reached_robot": true' >/dev/null
sleep 1
dc exec -T watcher grep -m1 '"rule": "unapproved_identity"' /data/events.jsonl
say "6. The real controller comes back: quiet"
dc up -d controller; sleep 12
dc exec -T watcher python3 -m lox_command_watch check --dir /data
dc logs --no-log-prefix watcher | grep sim-robot-01
[ "$(dc exec -T watcher grep -c '"event": "opened"' /data/events.jsonl)" = 1 ]
say "7. DDS stops the watcher's own key from sending a command"
! said=$(dc run --rm -T -e ROS_SECURITY_ENCLAVE_OVERRIDE=/lox rogue python3 demo/rogue.py lox_command_watch 1 2>&1)
tail -1 <<< "$said"
