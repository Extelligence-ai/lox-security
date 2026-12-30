#!/usr/bin/env bash
# `who`, then alerts to a stand-in address that works and to one that never answers. About a minute; two robots at once.
set -euo pipefail
cd "$(dirname "$0")"
out=$(mktemp -d)
one() { # mode, subnet
  local mode=$1; export SUBNET=$2
  dc=(docker compose -p "lox-watch-alerts-$mode-$$" --progress quiet)
  local tool=("${dc[@]}" exec -T tool /ros_entrypoint.sh)
  trap '"${dc[@]}" --profile "*" down -v -t 2 >/dev/null 2>&1' EXIT
  "${dc[@]}" up -d robot controller tool
  if [ "$mode" = ok ]; then echo "== who"; "${tool[@]}" python3 -m lox_command_watch who; fi
  "${tool[@]}" sh -c "echo http://localhost:8099/hook/T0SECRET > /data/address
    python3 demo/alert_receiver.py $mode /data/received >/dev/null 2>&1 &
    export LOX_ALERT_FORMAT=slack LOX_ALERT_URL_FILE=/data/address
    exec python3 -m lox_command_watch watch --policy demo/policy.yaml --dir /data 2>/data/log" &
  local watcher=$!
  for _ in $(seq 40); do "${tool[@]}" python3 -m lox_command_watch check --dir /data >/dev/null 2>&1 && break; sleep 0.5; done
  for i in 1 2; do "${dc[@]}" run --rm -T rogue python3 demo/rogue.py "rogue_$i" 1; done > "$out/$mode"
  sleep 7
  echo "== $mode: check says"; "${tool[@]}" python3 -m lox_command_watch check --dir /data || echo "(exit $?)"
  "${tool[@]}" pkill -TERM -f 'lox_command_watch watch'; wait $watcher || true
  echo "== $mode: what the watcher said"; "${tool[@]}" cat /data/log
  echo "== $mode: what the address received"; "${tool[@]}" sh -c 'cat /data/received 2>/dev/null || echo nothing'
  echo "== $mode: rogues, then when each finding was written locally"; cat "$out/$mode"
  "${tool[@]}" python3 -c 'import json
for x in map(json.loads, open("/data/events.jsonl")):
    if x["kind"] == "finding": print(x["event"], x["publisher"]["node"], x["time_unix"])'
  echo "== $mode: files that contain the address (expect only /data/address)"; "${tool[@]}" grep -rl T0SECRET /data
}
(one ok 10.213.6.0/28 > "$out/ok.txt" 2>&1) & a=$!
(one hang 10.213.6.16/28 > "$out/hang.txt" 2>&1) & b=$!
code=0; wait $a || code=1; wait $b || code=1
cat "$out/ok.txt" "$out/hang.txt"
rm -r "$out"
exit $code
