#!/usr/bin/env bash
# Lox starts at boot, before the robot's software, with an approved list that the owner signed: boot.sh OUTPUT_DIR
# Each part is a whole computer with systemd in a container, restarted again and again. About two minutes.
# Needs Docker, and --privileged for systemd.
set -euo pipefail
out=$(mkdir -p "$1" && cd "$1" && pwd); rounds=${ROUNDS:-4}
cd "$(dirname "$0")/.."
docker build -q -t lox-demo-machine -f demo/machine/Dockerfile . >/dev/null
src=$(cd ../../release_proof && pwd)
inside() { docker exec "$m" "$@"; }
up() { docker exec "$m" sh -c 'until systemctl is-active -q nav 2>/dev/null; do sleep 0.2; done'; }
sign() { # the owner's computer: a container without a network, whose keys are gone when it stops
  docker run --rm --network none -e LOX_KEY_PASSPHRASE=demo -v "$src/robot/src:/release_proof:ro" -v "$src/owner/src:/owner:ro" \
    -v "$1:/w" -w /w --entrypoint sh lox-demo-machine -ec 'export PYTHONPATH=/owner:/release_proof PYTHONDONTWRITEBYTECODE=1
      s="/opt/lox/bin/python3 -m lox_release_signer.cli"; cd /tmp; $s keygen root; $s keygen release
      $s root --root-key root.pub.json --release-key release.pub.json --sign root.pem --out /w/bundle
      $s release --id nav-stack-7 --version 7.0 --sequence 7 --robot sim-robot-01 --files /w/files --sign release.pem --out /w/bundle; chmod -R a+rX /w' >/dev/null
}
machine() { # name, and "names" to leave out where programs run: a robot with Lox installed and a signed list
  m=lox-boot-$1-$$; trap 'docker rm -f "$m" >/dev/null 2>&1' EXIT
  docker run -d --name "$m" --privileged --cgroupns private --tmpfs /run --tmpfs /tmp --network none -v "$PWD:/lox:ro" \
    -v "$src/robot/src:/release_proof:ro" lox-demo-machine >/dev/null
  up; mkdir -p "$out/$1/files/command-watch"
  inside /opt/lox/bin/lox-command-watch learn --robot sim-robot-01 --topic /cmd_vel --motion-topic /odom --seconds 8 --out /tmp/l >/dev/null 2>&1
  inside sed 's/^approved_by: .*/approved_by: demo owner/' /tmp/l > "$out/$1/list"
  if [ "${2:-}" = names ]; then sed -i.bak '/origin:/,/command:/d' "$out/$1/list"; fi
  cp "$out/$1/list" "$out/$1/files/command-watch/approved.yaml"; sign "$out/$1"
  inside mkdir -p /opt/robot /etc/systemd/system/{nav,robot-base}.service.d
  docker cp -q "$out/$1/files" "$m:/opt/robot/release"; docker cp -q "$out/$1/bundle" "$m:/opt/robot/bundle"
  for unit in nav robot-base; do docker cp -q systemd/after-lox.conf "$m:/etc/systemd/system/$unit.service.d/"; done
  inside /opt/lox/bin/lox-verify init --state /var/lib/lox-release --root /opt/robot/bundle/1.root.json --robot sim-robot-01
  inside /opt/lox/bin/lox-verify verify /opt/robot/bundle --state /var/lib/lox-release --files /opt/robot/release --accept
  inside systemctl enable -q lox-command-watch
}
now() { python3 -c 'import time; print(time.time())'; }
round() { # reboot, or the command given, then wait and write when it was
  local from; from=$(now); "$@" >/dev/null; sleep "${pause:-20}"; printf '{"appeared": %s, "left": %s}\n' "$from" "$(now)"
}
reboot() { docker restart -t 5 "$m"; up; }
collect() { inside cat /var/log/lox/command-watch/events.jsonl > "$out/$1.events.jsonl"; }
boots() { machine boots >/dev/null; for _ in $(seq $((rounds * 2))); do pause=12 round reboot; done > "$out/boots.actions.jsonl"; collect boots; }
again() { # the watcher alone is restarted and killed while the robot runs
  machine again >/dev/null; reboot >/dev/null; sleep 10
  for i in $(seq $((rounds * 2))); do
    if [ $((i % 2)) = 0 ]; then pause=8 round inside systemctl restart lox-command-watch; else pause=8 round inside systemctl kill -s KILL --kill-whom=main lox-command-watch; fi
  done > "$out/again.actions.jsonl"; collect again
}
first() { # the impostor starts before Lox in each boot
  machine "$1" "${2:-}" >/dev/null; inside systemctl enable -q impostor; inside systemctl disable -q nav
  up() { sleep 1; }; for _ in $(seq "$rounds"); do round reboot; done > "$out/$1.actions.jsonl"; collect "$1"
}
away() { # the watcher is stopped, and meanwhile the impostor takes over
  machine away names >/dev/null; reboot >/dev/null; sleep 10
  swap() { inside systemctl stop lox-command-watch; inside systemctl stop nav; inside systemctl start impostor; sleep 1; inside systemctl start lox-command-watch; }
  for _ in $(seq "$rounds"); do pause=12 round swap; inside systemctl stop impostor; inside systemctl start nav; sleep 10; done > "$out/away.actions.jsonl"
  collect away
}
changed() { # somebody edits the list on the robot to let their own program in
  machine changed; reboot >/dev/null; sleep 8
  said() { inside /opt/lox/bin/lox-command-watch check --dir /var/log/lox/command-watch || echo "(exit $?)"; }
  said; echo "-- the list is edited on the robot, which is then restarted"
  inside sed -i 's/count: 1/count: 2/' /opt/robot/release/command-watch/approved.yaml; reboot >/dev/null; sleep 5; said
  echo "the robot's own software: $(inside systemctl is-active nav)"
}
pids=() code=0
for part in boots again "first impostor" "first impostor_names names" away; do ($part) & pids+=($!); done
(changed > "$out/changed.txt" 2>&1) & pids+=($!)
for p in "${pids[@]}"; do wait "$p" || code=1; done
cat "$out/changed.txt"; python3 demo/takeover_report.py "$out"; exit $code
