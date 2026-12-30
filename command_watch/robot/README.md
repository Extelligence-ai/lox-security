# Lox Command Watch

Tells you who can command your ROS 2 robot, and whether it moved after someone unexpected appeared.
Detect only: it never sends a command and never blocks one. What it can and cannot catch is in
[DESIGN.md](DESIGN.md); read it before relying on this. In short: **node names can be forged**. An
intruder who takes an approved name is reported if it comes from another machine, or from another program where the watcher can see
processes, but not if it copies everything the watcher can check. Only ROS 2 security (SROS 2) prevents forged names.

Needs ROS 2 with Python (`rclpy`, `nav_msgs`, `std_msgs`) and PyYAML, all part of a ROS 2 install. Run and
tested on Jazzy with Fast DDS. Run these from this directory, in a sourced ROS 2 shell on the robot's network:

```bash
# 1. Propose a list from what is publishing now. It approves nothing.
python3 -m lox_command_watch learn --robot my-robot --topic /cmd_vel --motion-topic /odom --out approved.yaml
# 2. Review approved.yaml, delete what you do not recognise, put your name in approved_by.
# 3. Watch.
python3 -m lox_command_watch watch --policy approved.yaml --dir /var/log/lox
# 4. From cron, systemd or a container health check: exit 0 only if it is alive and sees the robot.
python3 -m lox_command_watch check --dir /var/log/lox
```

`watch`, `learn` and `who` use UDP only, so that they also work from a container that shares the robot's network.
To choose otherwise, set `FASTDDS_BUILTIN_TRANSPORTS` yourself, for example to `DEFAULT` for Fast DDS's own choice.
`check` only reads a file and does not use the network.

`check` exits 0 watching, 1 starting or degraded, 2 blind, stopped, hung or never started. A killed
watcher cannot report its own death, so run `check` from something else.

## Who can move this robot right now?

One command, no setup and no approved list. Run it on the robot, or on a Linux machine on its network, from this
directory. Use the image for the robot's ROS 2 release; the first run also downloads it.

```bash
docker run --rm --network host -e ROS_DOMAIN_ID -v "$PWD":/lox:ro -w /lox ros:jazzy-ros-core python3 -m lox_command_watch who
```

With ROS 2 already sourced, `python3 -m lox_command_watch who` is enough. Add `--json` for a program to read.
It listens for 5 s, and for up to 15 s while it has seen nothing or the picture is still changing; `--seconds`
changes the 5. It only reads: it joins as the node `lox_command_watch_who` and sends nothing to any other program's topic.

It shows who is connected **now**, not everyone who could connect, and **names can be forged**. It picks topics by
message type and usual name, and says "Guess" when only one of the two fits. Exit code: 0 found such topics, 1 saw
ROS nodes but none, 2 saw nothing, which usually means it cannot see the robot, not that the robot is safe.

## Alerts

Off until you give an address. `watch` then posts each finding to it, when it is `opened` and when `motion` follows.
Low-confidence findings are sent too; their message says so and why.

```bash
install -m 600 /dev/null /etc/lox-alert-url     # then put the address in it with an editor
LOX_ALERT_URL_FILE=/etc/lox-alert-url python3 -m lox_command_watch watch --policy approved.yaml --dir /var/log/lox
```

| Variable | Meaning |
|---|---|
| `LOX_ALERT_URL_FILE` | File holding the address. Preferred: a Slack webhook address works like a password |
| `LOX_ALERT_URL` | The address itself, instead of a file. Anyone who can inspect the process or container can read it |
| `LOX_ALERT_EVENTS` | Default `opened,motion`. Add `closed` if wanted |
| `LOX_ALERT_FORMAT` | `slack` (the finding's sentence and time) or `json` (the finding as in `events.jsonl`). Default: `slack` for Slack's own addresses, otherwise `json` |

The address must be https, except to localhost. Redirects are not followed and proxy settings are not used. The
address is read once, at start. Each finding is tried three times, 5 s each, and at most 100 wait; the rest are dropped
from alerts, never from `events.jsonl`. A receiver may get one twice: use `finding_id` with `event` to spot it.

When alerts fail, the watcher says so, adds a line of kind `alerts` to `events.jsonl`, and is `degraded`, so `check`
exits 1 until one gets through. Detection carries on, so do not restart it for that. Only findings are sent: a
blind or dead watcher sends **no** alert, so keep running `check`.

## Demo and measurements

Needs Docker with Compose. `demo/run.sh` starts a simulated robot, the watcher and a rogue publisher in its own
container. `demo/measure.sh OUTPUT_DIR` repeats attacks and restarts, and `demo/takeover.sh OUTPUT_DIR` repeats takeovers of the approved name (add `origins` to approve what `learn` proposes); results are in [RESULTS.md](RESULTS.md).
`demo/alerts.sh` shows `who`, and alerts to a local stand-in address that works and one that never answers.
The robot is a minimal simulated base, not Gazebo.

## Approved list

```yaml
robot: my-robot
approved_by: Your Name       # empty means not approved: the watcher will not start
topics:
  /cmd_vel:
    - node: /collision_monitor
      count: 1               # publishers allowed at once under this name
      origin:                # optional: where it may come from; `learn` proposes it
        address: [local]     # local (the watcher's own machine), IPv4 addresses or networks such as 172.18.0.0/16
        program: /opt/ros/jazzy/lib/nav2_collision_monitor/collision_monitor
        uid: 1000            # program and uid can only be checked on the watcher's own machine
motion:                      # optional; without it motion is "unknown"
  topic: /odom               # nav_msgs/Odometry
settings:                    # optional; defaults are in lox_command_watch/policy.py
  restart_grace_s: 30        # keep above your DDS lease
  restart_window_s: 60       # an approved name that was away for longer is reported when it returns
```

Run `learn` and `watch` in the same place and with the same rights, because `local`, `program` and `uid` are as seen from
there. To see programs from a container, start it with `--network host --pid host`, and as root with `--cap-add SYS_PTRACE` if
the robot runs as other users. For a container on a bridge network, `learn` proposes the whole network, because addresses
there can change; a fixed address is stricter. What stays the same over restarts: [DESIGN.md](DESIGN.md#where-a-publisher-runs).
Lists without `origin` work as before.

List each topic in the chain (for example `/cmd_vel_nav`, `/cmd_vel_smoothed`, `/cmd_vel`). A command sent
into an earlier one comes out of the approved node and looks legitimate.

## Output

`events.jsonl` in `--dir` holds findings and health changes. `status.json` is rewritten every second with the
current state and who is publishing on each topic. The same JSON goes to the ROS topic
`/lox/command_watch` as `std_msgs/msg/String`.

A finding has `robot`, `topic`, `publisher` (node, namespace, endpoint IDs), `time_unix`, `rule`, `confidence`, `motion`
and a one-sentence `message`. `event` is `opened`, then `motion` if motion follows later, then `closed`;
all three share a `finding_id`. "Motion followed" is about timing. It does not show who caused it.

`confidence` is `high` or `low`. When it is `low`, the message starts with `LOW CONFIDENCE` and
`low_confidence_reason` says why. There are three cases:

- `unidentified_publisher`: a publisher left before saying which node it is, while every approved one was present. It could
  be a stranger that left within about a second, or an approved node's replacement that died right after a crash. It gets
  no `motion` event because it has already left. If an approved publisher was away, it is only a `note`.
- `replaced_publisher`: an approved name came back in an unusual way that a restart can also cause: with another address on
  the same container bridge, more than `restart_window_s` after it was last seen, or without showing its address. From another machine, or as another program or user, it is `high`.
- `unapproved_origin`: the list says where the node may run, but the watcher could not see it. When it saw a wrong value, it
  is `high`.

`publisher.origin` has the `addresses`, `program` and `uid` that were seen (`null` if not seen).

A `replaced_publisher` finding has a `replacement` part with the evidence: `addresses`, `usual_addresses` (`local` is
this machine), `previous_endpoint`, `seconds_away`, and in `previous` how the earlier one left: `said_goodbye`, `went_silent`,
`is_still_listed` or `left_unobserved`. A restart that looks ordinary is a `note` with the same part. After you move a node to another machine
on purpose, restart the watcher.

Findings from older versions have no `confidence`; read them as `high`. `check` and `who` do not show findings.

`events.jsonl` is not rotated; use logrotate.

`status.json` also has `alerts`: `off`, `ready` (none sent yet), `working` or `failing`, with counts.

## Forwarding with Bagel

Bagel can subscribe to the topic through rosbridge. Add [bagel_startup.yaml](bagel_startup.yaml) to its
startup manifest. The file uses Bagel's event rules (`streams:`), which are not in a Bagel release yet: they are in
[pull request 326](https://github.com/Extelligence-ai/bagel/pull/326). Bagel 2.5.21 ignores that section.

## Dependencies

| Package | Licence | Used by |
|---|---|---|
| rclpy, nav_msgs, std_msgs | Apache-2.0 | watcher |
| PyYAML | MIT | watcher |
| geometry_msgs | Apache-2.0 | demo only |
| pytest | MIT | tests only |
| `ros:jazzy-ros-core` image (Ubuntu, ROS 2, Fast DDS and others) | various; not redistributed here | demo and tests only |

Nothing is copied into this package. The names above are what it imports directly.
