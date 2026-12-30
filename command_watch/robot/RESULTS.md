# Measured results, 28 December 2026

ROS 2 Jazzy (`ros:jazzy-ros-core`, arm64, Fast DDS 2.14.8) in Docker on a laptop with 12 CPUs. Minimal simulated
robot, not Gazebo. The machine was heavily loaded by other work (load average about 48 before the final run), and
six simulated robots ran at once. Expect different numbers on a quiet robot network. Reproduce with
`demo/measure.sh OUTPUT_DIR`.

An attack is a new program, in another container, that publishes on `/cmd_vel` and drives the robot for one second.

```
host load before: 48.06
attacks: 60, reached the robot 60, caught 60 (0 without a name), extra findings 0
  missed (run, name, seconds alive): []
  detection after the publisher appeared: median 231 ms, min 22, max 662 (n=60)
  detection after its first command:      median 106 ms, min -2671, max 487 (n=60)
  motion result: {'already_moving': 3, 'followed': 57}
clean restarts: 20, false findings 0, health changes ['starting', 'watching']
crash restarts: 20, false findings 0, health changes ['starting', 'watching']
impostor beside the real node: [('duplicate_approved_name', '30.2 s')]
```

Negative values mean it was reported before it sent a command. `already_moving` (3 of 60): the robot was already
moving at the last look before the watcher discovered the rogue, so it does not claim that motion followed.
The impostor was tried once.

## Earlier runs, and what changed

| Run | Attacks missed | False findings | Change made afterwards |
|---|---|---|---|
| 1, default Fast DDS discovery | 2 of 25 | 0 of 40 restarts | Report publishers that leave before naming themselves |
| 2, default Fast DDS discovery | 6 of 60 | 1 of 40 restarts | That report caught nothing and caused the false finding: now a `note` |
| Two watchers, same 40 attacks | default 0, faster 0 | not measured | 90th percentile 1.00 s default, 0.40 s faster; worst 2.52 s and 0.59 s. Faster announcements adopted |
| 3, final (above) | 0 of 60 | 0 of 40 restarts | Afterwards only the wording of messages changed |

In runs 1 and 2 some controllers were stopped before they had started publishing, so not every restart counted
there was a full one. Run 3 waits for the publisher first.

The missed attacks were alive for 1.0 to 2.7 s and did reach the robot. 0 of 60 is not proof of 0: with that sample
the true miss rate for one-second attacks could still be about 5%.

## Other checks

- 85 unit tests (42 before `who` and alerts): `python3 -m pytest tests` in a ROS 2 shell.
- `ros2 node info /lox_command_watch` lists three publishers: `/lox/command_watch`, `/parameter_events`, `/rosout`.
  None is a command topic.
- With discovery accidentally broken by the container network, the real watcher reported `BLIND`.
- After `kill -9`, `check` exits 2.
- Bagel's configuration loader and live event trigger accept `bagel_startup.yaml` and fire each rule correctly on
  messages captured from the topic, with two rogues at once. The rosbridge connection itself was not run.
- One sample of the watcher's use: about 19% of one CPU and 39 MiB.

## `who` and alerts

Added after the runs above, which were not repeated. Same laptop, load average about 250. Alerts went only to a stand-in
server on the same machine. Reproduce with `demo/alerts.sh`.

- Address that never answers: findings were written locally 0.05 to 0.23 s after the rogue appeared (n=7), as with one
  that works. The watcher reported "alerts are failing: timed out" and `check` exited 1.
- The address appeared in no file but its own. A flood of 200 findings kept the queue at its limit and counted the rest.
- `who` from the documented command: 12 and 17 s in total with the robot present, of which 5 s was listening; 22 s to
  say it saw nothing. A robot started after `who` was found, because it kept listening.
- `who` does not disturb the robot: it made 28 of 28 expected moves in runs with `who` and 26 of 28 without.
- Found on the way: in one Docker network the rogue's commands did not reach the robot. Fast DDS had given both
  containers the same machine ID and used shared memory they do not share. The demo now uses UDP only.
  `learn` in a `--network host` container lost node names for a similar reason; the README gives the setting.

## Fixes after the simulated TurtleBot3 test

Same laptop and minimal robot. 99 unit tests pass.

- **A publisher that leaves unnamed is now a finding when every approved one is present. This can false-alarm.** We
  killed the approved node, then ran 48 short copies of it (0 to 0.8 s, orderly exit), about half of them after each
  of two kills. The new code raised 9 false `unidentified_publisher` findings (8 in an earlier run of the same test);
  the old code wrote 7 notes and no finding. These findings are now marked `confidence: low` (see below). Only a crash followed by a copy that also dies almost at once does this.
- 20 clean and 20 crash restarts whose new copy stayed up at least 1.5 s: 0 false findings.
- From a container sharing the robot's network, `watch`, `learn` and `who` named the approved node with no setting. With
  `FASTDDS_BUILTIN_TRANSPORTS=DEFAULT` all three lost the name and `watch` lost odometry, so the override is obeyed.

## Low-confidence findings

One kill, then 23 short copies: 5 findings, all `confidence: low`, and the same 5 in `events.jsonl`, on the ROS topic and
at the stand-in alert address. No `high` finding. The rogue in `demo/run.sh` was `high`. The rules in
`bagel_startup.yaml` were then run in Bagel's own rule engine (fleet branch, 871a4e2d) on the messages of a second live run
with 7 low findings and one rogue: 7 `possible_unapproved_commander`, 1 `unapproved_commander`. With Bagel's cap of 6 a
minute one low event was held back; the cap is per rule, so low ones cannot use up the rogue's. The rosbridge connection
and the delivery to a fleet were not run.

## Taking the approved name (29 December 2026)

`demo/takeover.sh OUTPUT_DIR` with `ROUNDS=6`, run three times on the same laptop (load average 2 to 5), eleven simulated robots at once. A takeover
is: kill the approved node, then start a program with its name that drives the robot for 1.5 s. "Another machine"
is a container with an address of its own on a macvlan network, not a second computer. Output of the third run, shortened:

```
takeover from another machine: 24 tried, 24 caught: {'replaced_publisher, high': 24}; other: none
  seconds after it appeared: median 0.13, max 0.39
takeover from another container on the same bridge: 12 tried, 12 caught: {'replaced_publisher, low': 12}; other: none
  seconds after it appeared: median 0.15, max 0.22
takeover from a new container on the same bridge that may get the freed address: 6 tried, 0 caught: none; other: none
takeover from the same machine: 6 tried, 0 caught: none; other: none
clean restarts: 20, findings: none; noted as ordinary: 20 {'said_goodbye': 20}
crash restarts: 20, findings: none; noted as ordinary: 20 {'is_still_listed': 20}
containers restarts: 13, findings: none; noted as ordinary: 13 {'said_goodbye': 9, 'is_still_listed': 4}
```

| All three runs | Result |
|---|---|
| Takeover from another machine | 72 of 72 caught, high confidence |
| Takeover from a container that was already on the same bridge | 36 of 36 caught, low confidence |
| Takeover from a new container that got the freed address (third run only) | **0 of 6 caught** |
| Takeover on the same machine | **0 of 18 caught**, each written down as a `note` |
| Clean and crash restarts of the program | 0 findings in 120 |
| Restart, kill and start, and recreation of its container | 0 findings in 36: the address stayed the same |
| Robot and controller containers stopped, then started in another order | 2 low-confidence findings in 3: the containers had swapped addresses |

No restart gave a high-confidence finding. With 159 restarts and none, the true rate could still be about 2%.
A name that returns after more than a minute was tested only in the unit tests.

**A mistake found under heavy load, and its fix.** In a later run at a load average above 200, 8 of 16 takeovers from another machine and
4 of 8 on the bridge were missed. The real node had been killed within seconds of the watcher's start, before its address was heard. The
watcher took the impostor's address as the usual one, and then reported the real node. Now such a replacement is itself
reported with low confidence, and an address learnt that way never leads to a high-confidence finding. A fourth run with the fix (load average 40 to 115)
added this case as "right after the watcher started":

```
takeover from another machine: 16 tried, 16 caught: {'replaced_publisher, high': 16}; other: none
takeover from another machine, right after the watcher started: 4 tried, 4 caught: {'replaced_publisher, high': 3, 'replaced_publisher, low': 1}; other: {'replaced_publisher, low': 1}
takeover from another container on the same bridge: 8 tried, 8 caught: {'replaced_publisher, low': 8}; other: none
clean restarts: 20, findings: none; noted as ordinary: 20 {'said_goodbye': 20}
crash restarts: 20, findings: none; noted as ordinary: 20 {'is_still_listed': 20}
containers restarts: 13, findings: {'replaced_publisher, low': 1}; noted as ordinary: 12 {'said_goodbye': 8, 'is_still_listed': 4}
```

The one "other" finding was about the killed node, which was still listed; that is fixed too, with a unit test. The one
container finding is again a swapped address after stopping and starting several.

`demo/measure.sh` was run again with this version: 60 of 60 attacks caught (median 155 ms), 0 false findings in 20 clean and
20 crash restarts. The impostor beside the real node is now reported by `replaced_publisher` after 0.1 s (low confidence,
same bridge), and by `duplicate_approved_name` after 30.1 s as before.

## Approving where a publisher runs (29 December 2026)

`demo/takeover.sh OUTPUT_DIR origins`: `learn` proposes the list while the real node runs, a script signs it, then the name is
taken as above. Three runs, 6, 4 and 4 takeovers for each row, up to thirteen simulated robots at once.

| Takeover of the approved name from | Caught | How |
|---|---|---|
| Another machine (own address on a macvlan network) | 28 of 28 | `unapproved_origin`, high; median 0.14 to 0.18 s |
| Another machine, seconds after the watcher started (third run only) | 4 of 4 | `unapproved_origin`, high |
| Another machine, there before the watcher started | 14 of 14 | `unapproved_origin`, high; 3.5 s after it appeared, and the watcher was started 2 s after it |
| Another container on the same bridge, `learn`'s proposal unchanged | 14 of 14 | `replaced_publisher`, **low** |
| The same, with only the real container's address approved | 14 of 14 | `unapproved_origin`, high |
| A new container that got the freed address | **0 of 14** | |
| The watcher's machine, another program | 14 of 14 | `unapproved_origin`, high |
| The watcher's machine, the real program file run by another user | 14 of 14 | `unapproved_origin`, high |
| The watcher's machine, the real program file and the same user | **0 of 14** | |

| Restarts of the real node, with the origin approved | Findings |
|---|---|
| 60 clean and 60 crash restarts of the program (address, program and user approved) | 0 |
| 36 container restarts, kills and recreations (network approved) | 0 |
| 3 times the whole robot stopped and started in another order | 0: the addresses stayed the same these times |

**A false finding seen:** in 2 of the 4 rounds "seconds after the watcher started", the killed real node was reported too, with low
confidence. It was still listed but silent, so its address could not be checked.

Without an `origin` in the list, another program on the watcher's machine is now caught as well when the watcher can see processes: 4 of
4 as `replaced_publisher`, high confidence. The other numbers of that mode did not change: 16 of 16 from another machine,
8 of 8 on the same bridge (low), 0 findings in 53 restarts.

An example, shortened: `a publisher named /collision_monitor, from this machine (program /usr/bin/python3.12 /lox/demo/rogue.py,
user 0), but program /usr/bin/python3.12 /lox/demo/controller.py was approved, can command /cmd_vel; motion followed`.

Tried by hand with `who`: from a container with `--network host`, only the user was seen; with `--pid host` also the program. Fast DDS and
Cyclone DDS gave the same. The robot ran as root there, like the container; other users would need `CAP_SYS_PTRACE`.

## ROS 2 security (29 December 2026)

`demo/takeover.sh OUTPUT_DIR keys`: the same takeovers with a keystore made by `ros2 security`, `Enforce`, Fast DDS, and the list that `learn`
proposed. Put together from three runs, shortened:

```
takeover from another machine with its own valid key: 12 tried, 12 caught: {'unapproved_identity, high': 12}
  seconds after it appeared: median 0.27, max 0.30
takeover from the same machine, the real program and user with another valid key: 6 tried, 6 caught: {'unapproved_identity, high': 6}
  seconds after it appeared: median 0.70, max 0.99
takeover from the same machine, the real program and user with a copy of the real node's key: 6 tried, 0 caught
a program without a key: 8 tried, 0 caught; the robot heard 0 of them
a program without a key, where the governance file lets it in: 4 tried, 4 caught: {'unapproved_identity, high': 4}
another machine with a copy of the real node's key: 4 tried, 4 caught: {'unapproved_origin, high': 4}
clean restarts: 20, findings: none; noted as ordinary: 21
crash restarts: 20, findings: none; noted as ordinary: 21
```

The same program, user and machine with another key is the case that nothing else catches: 0 of 14 without security (above), 6 of 6 here.
**A copied key there is not caught, 0 of 6.** With 40 restarts and no finding, the true rate could still be about 7%.

`demo/secure.sh` was run with Fast DDS and with Cyclone DDS (`RMW_IMPLEMENTATION=rmw_cyclonedds_cpp` and an image that has it): the same results. `/nav` was
`key:ae597208aab1` on both, as calculated from the specification. The watcher saw the publishers of `/cmd_vel` with no permission on that topic, and
DDS refused its key when it tried to publish there. 162 unit tests pass.

## Which container, and who started it (29 December 2026)

`demo/takeover.sh OUTPUT_DIR started` (robot parts are compose services; the watcher has `--pid host`, `SYS_PTRACE` and the Docker socket) and
`demo/machine.sh OUTPUT_DIR` (robot parts are systemd units, no containers), twice each at a load average of 35 to 200. The list is `learn`'s proposal.
Shortened output of the second run of each:

```
takeover from a new container of another compose service, often with the freed address: 8 tried, 8 caught: {'unapproved_origin, high': 8}
takeover from the same, with only the name approved: 4 tried, 4 caught: {'replaced_publisher, high': 4}
takeover from the same, where the watcher sees processes but not Docker: 4 tried, 4 caught: {'unapproved_origin, high': 4}
takeover from a new container with the real image and program, started by hand: 4 tried, 4 caught: {'unapproved_origin, high': 4}
takeover from the same, with compose's labels copied: 4 tried, 0 caught: none
takeover from the real container: a second copy of the program, started by hand beside the first: 4 tried, 4 caught: {'unapproved_origin, high': 3, 'unidentified_publisher, low': 1}
takeover from a login shell: the real program, while its systemd unit is stopped: 4 tried, 4 caught: {'unapproved_origin, high': 4}
takeover from a login shell: the real program, beside the systemd unit: 4 tried, 4 caught: {'unapproved_origin, high': 4}
```

| Both runs | Result |
|---|---|
| New container of another service, often with the freed address (0 of 14 and 0 of 6 before) | 16 of 16 high; median 0.16 s, slowest 0.33 s |
| The same with only the name approved, and without Docker's socket | 8 of 8 and 8 of 8, high |
| Real image and program in a container started by hand | 4 of 4 high in the second run. In the first the script killed each one, so its finding was still open when the next came, and all four were in one |
| The same with compose's labels copied | **0 of 8**. Somebody who can start containers can do this |
| Second copy of the program in the real container | 8 of 8: 7 high, 1 low because it had left before it was named |
| Real program from a login shell, unit stopped or running (0 of 14 before) | 16 of 16 high |

| Ordinary restarts | Findings |
|---|---|
| 100 clean and crash restarts of the program inside its container (20 more came before the watcher was up and are not counted) | 2 low, see below |
| 10 restarts and 10 kills of a systemd unit (second run; the first could not be read) | 0 |
| 26 container restarts, kills and recreations | 0 |

**One false finding of low confidence in each of the first two runs**: the first copy was killed within two seconds of the watcher's start, before its
address was heard, as described above. The script now waits longer. At the high load the slowest detections took 5 to 14 s, because the program itself
took that long to start: times are counted from the command that starts it.

Tried by hand: a node under `ros2 launch` was killed and respawned three times without a finding, and `learn` proposed the launch command as `parent`. A filtering proxy in front of the Docker socket gave the same answers and refused to create a container. 185 unit tests pass.

## Signed list and start at boot (29 December 2026)

`demo/boot.sh OUTPUT_DIR`: computers with systemd (each one a container) with the shipped unit, `--starts-first`, a list from `learn`, and a release signed with fresh keys.
Six at once, load average about 240. "Appeared" is the moment of the reboot command, so the seconds include the boot. Shortened output:

```
FAILED; /opt/robot/release/command-watch/approved.yaml is not the list that was signed in release nav-stack-7
(exit 2)
the robot's own software: active
takeover from a program that started before Lox at boot: 4 tried, 4 caught: {'unapproved_origin, high': 4}; other: {'present_at_start, low': 4}
  seconds after it appeared: median 16.85, max 17.31
takeover from the same, with only the name approved: 4 tried, 4 caught: {'present_at_start, low': 4}; other: none
takeover from a program that came while the watcher was stopped, with only the name approved: 4 tried, 4 caught: {'present_at_start, low': 4}; other: {'replaced_publisher, low': 4}
boots restarts: 8, findings: none
again restarts: 8, findings: none
```

- "boots" are ordinary reboots; "again" are restarts and kills of the watcher alone, with the robot running.
- The four other low findings are about the real node, when it came back after the impostor. Before a fix made here the first of them had high confidence.
- The first line: the list was edited on the robot, so the watcher did not start, and the robot's software did.
- With compose ([demo/first.yaml](demo/first.yaml)): 5 ordinary starts of the whole robot, 0 findings.
- With only 21 ordinary starts and no finding, the true rate could still be about 13%.

191 unit tests pass, and 9 for the signed list among those of Release Proof.

## Copied keys (30 December 2026)

`demo/takeover.sh OUTPUT_DIR shared`: ROS 2 security on, a list from `learn`, load average about 300. The real node keeps running, and a second program with its key joins for 12 s.
Fast DDS, two runs; output of the second, shortened:

```
beside the real node: another machine with a copy of its key that sends no command: 4 tried, 4 caught: {'shared_identity, high': 4}; other: none
  seconds after it appeared: median 7.41, max 8.71
  example: sim-robot-01: 2 running programs hold the key of /nav, and 1 may: /collision_monitor from 10.213.12.18 and /camera_viewer from 10.213.12.17; the key may have been copied, and can command /cmd_vel; no motion yet
beside the real node: the same, without the usual ROS 2 topics: 4 tried, 4 caught: {'shared_identity, high': 4}; other: none
beside the real node: the same as the first, on the same machine: 4 tried, 4 caught: {'shared_identity, high': 4}; other: none
beside the real node: a second copy of its program and key on the same machine: 4 tried, 4 caught: {'unapproved_origin, high': 4}; other: {'shared_identity, high': 4}
beside the real node: the same as the first, with a list that does not say how many may hold a key: 4 tried, 4 caught: {'shared_identity, low': 4}; other: none
beside the real node: the same as the first, where the owner allows two programs with this key: 4 tried, 4 caught: {'shared_identity, high': 4}; other: none
clean restarts: 20, findings: none; noted as ordinary: 20 {'said_goodbye': 20}
crash restarts: 20, findings: none; noted as ordinary: 20 {'is_still_listed': 20}
containers restarts: 13, findings: none; noted as ordinary: 13 {'said_goodbye': 9, 'is_still_listed': 4}
```

| | Fast DDS | Cyclone DDS |
|---|---|---|
| Second holder of the key, one allowed (two allowed: a third) | 40 of 40, high confidence | **14 of 16**, high |
| The same with a list that has no `holders` | 8 of 8, low | not run |
| Seconds until reported | median about 7, max 9 | median about 9, max 12.5 |
| Findings in restarts | 0 in 106 | 0 in 40 |

- Cyclone announces a program about every 8 s, so the two that were missed left before the proof was complete. One that stays is reported.
- The first run gave one false `unapproved_origin` of high confidence in each group of 20 restarts, because the script had approved a node started in one way and then
  started it in another. The script now approves the way it is started; the watcher was right.
- A mistake found with Cyclone, and fixed: `learn` could write that 0 programs may hold a key, and `watch` refused that list. Two runs without a watcher because of it are left out.
- With 146 restarts and no finding, the true rate could still be about 2%.

`demo/hardware.sh`: keys in a PKCS#11 module in software and in a **simulated** TPM. Shortened output:

```
== What sros2 makes by default
Warning: the private key of /base, /nav can be read by every user of this computer, who can then pass for that program: chmod 600 the file, or 700 the keystore's folder
Warning: the key that signs all others is here (/keys/private/ca.key.pem, readable by every user of this computer): with it anybody can make a key for any program. Keep it off the robot
Warning: the private key of /base, /nav is an ordinary file, not in a TPM or other PKCS#11 module, so it can be copied
== With the key of /nav in the module (softhsm)
KEYS: nothing to warn about
Fast DDS, key in the module, PIN from FASTDDS_PKCS11_PIN: joined, and the robot heard it
Fast DDS, wrong PIN: did not join: The private key was not found
Fast DDS, with a useless key.pem beside key.p11: joined, and the robot heard it
Cyclone DDS, key in the module: did not join: could not find all security files
Cyclone DDS, with key.pem beside key.p11: joined, and the robot heard it
== With the key of /nav in the module (tpm)
KEYS: nothing to warn about
Fast DDS, key in the module, PIN from FASTDDS_PKCS11_PIN: joined, and the robot heard it
Fast DDS, wrong PIN: did not join: The private key was not found
```

**The earlier measurements again with this version:** `names`, `keys` and `started` modes with four rounds, and `demo/measure.sh`. Same results: 60 of 60 attacks caught (median 190 ms); other machine 12 of 12 high; other key 12 of 12 high, no key where it is let in 4 of 4 high;
a stolen key from another machine 4 of 4 and, now that `learn` also proposes the parent process, by hand on the same machine 4 of 4 high. Still 0 of 4 on the same machine and 0 of 4 with the freed address when only names are approved.
0 high-confidence findings in 173 restarts, 1 low (containers that swapped addresses).

213 unit tests pass.

## Not run

A real TPM or hardware module; a key made inside one; how much slower programs join with one; copied keys on a robot with Nav2, where one process holds many nodes.


Podman, Kubernetes; Docker on a robot computer instead of Docker Desktop; a real computer's boot, where the
network can come up late; a release signed by several people.

An attack on the DDS vendors' own check of keys; a robot whose many nodes all share one enclave; security with Nav2.

A real Slack address or any other real web address; `who` on a real robot or with other ROS 2 releases.


Gazebo, Nav2 or the TurtleBot3 simulation; real robots; other DDS vendors, except the few Cyclone DDS checks above; other ROS 2 releases; a publisher that is
not a ROS node; more than one command topic at once; long runs.
