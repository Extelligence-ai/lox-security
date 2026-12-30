# Command Watch: findings, health and next steps

## Findings

`watch` adds one JSON object per line to `events.jsonl`. Lines of kind `finding` have a one-sentence `message`; start from that.
`event` is `opened`, then `motion` if motion follows later, then `closed`. The lines of one finding share a `finding_id`: count them as one.

| `rule` | Meaning |
|---|---|
| `unapproved_publisher` | A program that is not on the approved list can command this topic |
| `duplicate_approved_name` | More programs use an approved name than the list allows. One may be an impostor, or it may be a restart |
| `unidentified_publisher` | A program that does not say which node it is |

| Field | How to read it |
|---|---|
| `confidence` | `low`: it left before it said which node it is. It could be a stranger that left within about a second, or an approved program's replacement that died right after a crash. Give both explanations. No `confidence` means `high` |
| `motion` | `followed`: the robot started to move after the program appeared. `already_moving`, `not_seen`, or `unknown` without fresh odometry. This is about time; it does **not** show who caused it |
| `publisher` | The name it gave itself, and its endpoint IDs. A name proves nothing |
| `approved_present` | The approved programs that were there at the time |

`closed` means that the program is gone, not that it was harmless.

## Next steps for a finding

1. If anyone could be in danger, stop the robot with its own emergency stop.
2. Ask the people who work on this robot whether they started a program at that time. A laptop with a teleoperation tool is a common reason.
3. Run `who` to see whether it is still there.
4. Compare network addresses and login records with the time of the finding.
5. Keep `events.jsonl` and any recording from that time.
6. If the program belongs there, the **owner** adds it to `approved.yaml`, and the watcher is restarted. Do not add it to silence a finding.
7. To stop unknown programs from commanding the robot at all, the robot needs ROS 2 security (SROS 2). Lox cannot do that.

## Health

`status.json` holds the current state and who is publishing, rewritten every second. `check` turns it into an exit code.

| It says | Usual reason |
|---|---|
| `NOT WATCHING: no readable status` | It never started, or the folder is wrong |
| `NOT WATCHING: last sign of life ... s ago` | It was killed or hangs |
| `BLIND; no node is listening on ...` | Wrong topic, `ROS_DOMAIN_ID` or network, a session that cannot reach that network, or the robot is off |
| `DEGRADED; no fresh odometry on ...` | Publishers are still watched, but `motion` is unknown |
| `NOT WATCHING: approved.yaml: approved_by is empty` (from `watch`) | The owner has not approved the list yet |

`learn` writes nothing and says `no node is listening on ...` when it cannot see the robot. The reasons are the same as for blind.

## Approved list

```yaml
robot: my-robot
approved_by: ""              # the owner's name; empty means not approved
topics:
  /cmd_vel:
    - node: /collision_monitor
      count: 1               # publishers allowed at once under this name
motion:                      # optional; without it motion is "unknown"
  topic: /odom               # nav_msgs/Odometry
```

## Alerts

Off until the user sets an address, for example of a Slack webhook. That address works like a password, so this step is the user's: they put it in a
file that only they can read, and start the watcher themselves, in their own terminal, with the name of that file. Do not ask for the address or open the file.

```bash
source /opt/ros/jazzy/setup.bash && LOX_ALERT_URL_FILE=ALERT_URL_FILE ~/lox/bin/lox-command-watch watch --policy approved.yaml --dir lox-log
```

Only findings are sent. A blind or dead watcher sends nothing, so `check` must still be run from something else.

## What it does not see

- An intruder that uses an approved name while the real program is away. Beside the real program it is reported after about 30 s.
- Topics that are not listed, actions, services, parameters, serial and CAN. Commands through an approved program, such as a bridge, look approved.
- A program that comes and goes within about a second can be missed.
- It has run only on ROS 2 Jazzy with Fast DDS.
