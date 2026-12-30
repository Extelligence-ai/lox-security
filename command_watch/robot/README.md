# Lox Command Watch

Tells you who can command your ROS 2 robot, and whether it moved after someone unexpected appeared.
Detect only: it never sends a command and never blocks one. What it can and cannot catch is in
[DESIGN.md](DESIGN.md); read it before relying on this. In short: **node names can be forged**. An
intruder who takes an approved name is reported if it comes from another machine, or from another program where the watcher can see
processes, but not if it copies everything the watcher can check. Only ROS 2 security (SROS 2) proves who a program is;
when it is on, the watcher [checks the key](#with-ros-2-security-sros-2) behind each name.

Needs ROS 2 with Python (`rclpy`, `nav_msgs`, `std_msgs`) and PyYAML, all part of a ROS 2 install. Run and
tested on Jazzy with Fast DDS, and in small tests with Cyclone DDS. Run these from this directory, in a sourced ROS 2 shell on the robot's network:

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

`check --keystore DIR` looks at who can read your private keys; see [Keeping keys safe](#keeping-keys-safe).
`check` and `who` also say whether node names are unauthenticated (ROS 2 security off) or keys are proven.
`check --ready` is for start order only: 0 as soon as the robot's software may start.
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
container. `demo/measure.sh OUTPUT_DIR` repeats attacks and restarts, and `demo/takeover.sh OUTPUT_DIR` repeats takeovers of the approved name (add `origins` to approve what `learn` proposes, `keys` for ROS 2 security, `started` for containers and how a program was started, or `shared` for copied keys); results are in [RESULTS.md](RESULTS.md).
`demo/machine.sh OUTPUT_DIR` does the same with programs started by systemd.
`demo/boot.sh OUTPUT_DIR` boots a robot computer with Lox and a signed list again and again.
`demo/secure.sh` shows a robot with ROS 2 security and a real keystore, about a minute.
`demo/hardware.sh` tries keys in a PKCS#11 module and in a simulated TPM; it downloads packages.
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
        uid: 1000            # from here on: only for programs on the watcher's own machine
        compose: nav/monitor # compose project/service; or `container:` with a name you gave it
        image: sha256:...    # the image's digest
        unit: nav.service    # systemd unit
        parent: "/usr/bin/python3.12 /opt/ros/jazzy/bin/ros2 launch nav2_bringup *"  # what started it; * is any text
        command: "/opt/ros/jazzy/lib/nav2_collision_monitor/collision_monitor --ros-args *"
      identity: /nav         # optional, only with ROS 2 security: the enclave whose key it must hold
holders:                     # optional, only with ROS 2 security: programs that may hold each key at once
  /nav: 1
motion:                      # optional; without it motion is "unknown"
  topic: /odom               # nav_msgs/Odometry
settings:                    # optional; defaults are in lox_command_watch/policy.py
  restart_grace_s: 30        # keep above your DDS lease
  restart_window_s: 60       # an approved name that was away for longer is reported when it returns
```

Run `learn` and `watch` in the same place and with the same rights, because `local`, `program` and `uid` are as seen from
there. To see programs from a container, start it with `--network host --pid host`, and as root with `--cap-add SYS_PTRACE` if
the robot runs as other users. For a container on a bridge network, `learn` proposes the whole network, because addresses
there can change; a fixed address is stricter. If the watcher can see containers, it also proposes the compose service and image, which no
other container has by accident. What stays the same over restarts: [DESIGN.md](DESIGN.md#where-a-publisher-runs).
Lists without `origin` or `identity` work as before.

List each topic in the chain (for example `/cmd_vel_nav`, `/cmd_vel_smoothed`, `/cmd_vel`). A command sent
into an earlier one comes out of the approved node and looks legitimate.

## What the watcher may see

Each line lets it check more. It says in `status.json`, under `sight`, what it can see, and `learn` says what it left out.

| Run it | What it can check |
|---|---|
| On the robot's network only | names, addresses |
| Also with `--network host` (or natively) | user of a program on the same machine |
| Also with `--pid host --cap-add SYS_PTRACE`, as root (or natively as root) | program, command line, parent process, systemd unit, container ID |
| Also with Docker's socket, `-v /var/run/docker.sock:/var/run/docker.sock` | compose service, container name, image. Alone, without the line above, only for containers with an address of their own |

**The Docker socket gives control of the whole machine** to whoever has it, also when mounted read-only. Lox only asks questions. To make Docker
enforce that, put a filtering proxy in between and set `DOCKER_HOST=tcp://PROXY:PORT` for the watcher; it needs only `GET` for `/containers` and `/images`
(tried with `tecnativa/docker-socket-proxy`, `CONTAINERS=1 IMAGES=1`). Even then it can read the containers' environment variables, which may hold secrets.

Looking up containers uses a part of Release Proof. `pip install lox-security` has both; from a copy of this repository set
`PYTHONPATH=.:../../release_proof/robot/src`. Podman and Kubernetes have not been tried.

**Start robot programs from systemd or compose,** not by hand: then a copy that somebody starts by hand looks different.

## Signed list

The list can be part of a release that the owner signs with `lox-sign` ([Release Proof](../../release_proof/README.md)). On the owner's computer, with
the approved list at `FILES/command-watch/approved.yaml` beside the release's other files:

```bash
uv run lox-sign release --id nav-stack-7 --version 7.0 --sequence 7 --robot my-robot --files FILES --sign release.pem --out BUNDLE
```

On the robot, after copying both and `lox-verify init` ([first install](../../release_proof/robot/README.md)):

```bash
lox-verify verify BUNDLE --state /var/lib/lox-release --files /opt/robot/release --accept
lox-command-watch watch --policy /opt/robot/release/command-watch/approved.yaml --signed-state /var/lib/lox-release --dir /var/log/lox/command-watch
```

`watch` then refuses any list but the signed one. To change it, sign and accept a new release, then restart the watcher.

## Start at boot

Start Lox before the robot's software and add `--starts-first`. Then a publisher that was there before Lox is reported.

**systemd.** [lox-command-watch.service](systemd/lox-command-watch.service) expects `lox-security` in the environment `/opt/lox` and a signed list; edit it if yours are elsewhere,
and drop `--signed-state` for an unsigned one.

```bash
sudo python3 -m venv --system-site-packages /opt/lox && sudo /opt/lox/bin/pip install ../..   # this repository; 0.1.0 on PyPI is too old for this
sudo cp systemd/lox-command-watch.service /etc/systemd/system/
sudo install -D systemd/after-lox.conf /etc/systemd/system/NAME.service.d/after-lox.conf    # for each unit of the robot that can send commands
sudo systemctl daemon-reload && sudo systemctl enable lox-command-watch
```

`ROS_DOMAIN_ID` and other settings go in `/etc/lox/command-watch.env`. The unit runs as root with few of root's rights, and systemd restarts it if it hangs.

**Containers.** [demo/first.yaml](demo/first.yaml): the watcher's health check is `check --ready`, and the robot's services have `depends_on` it with
`condition: service_healthy`. With `restart: always`, Docker ignores that order when the computer boots; start compose from a systemd unit instead.

If Lox cannot start, for example because the list is not the signed one, the robot's systemd units start anyway. With compose they do not.

## With ROS 2 security (SROS 2)

When the robot runs with [ROS 2 security](https://docs.ros.org/en/jazzy/Concepts/Intermediate/About-Security.html), the watcher needs an
enclave of its own. Where you keep the keystore, with `ROS_DOMAIN_ID` set as on the robot because permissions are per domain:

```bash
ros2 security create_enclave KEYSTORE /lox
ros2 security create_permission KEYSTORE /lox demo/secure/lox_enclave.xml   # first change /odom in it to your topic
```

Copy only `KEYSTORE/enclaves/lox` to the watcher (`cp -rL`, some of its files are links), into the same `enclaves/lox` folder of a keystore folder
there. Then run `learn`, `watch` and `who` as above with:

```bash
export ROS_SECURITY_ENABLE=true ROS_SECURITY_STRATEGY=Enforce ROS_SECURITY_KEYSTORE=/etc/lox/keys ROS_SECURITY_ENCLAVE_OVERRIDE=/lox
```

- `learn` proposes `identity`, the enclave whose key each publisher proved it holds. If the watcher cannot tell which enclave a key belongs
  to, it proposes the key's ID, such as `key:ae597208aab1`; you can replace it with the enclave's path.
- `watch` reports an approved node name with any other key as `unapproved_identity`. It does not start if the list has
  identities and security is off.
- `watch` reports a key that more running programs hold than `holders` allows as `shared_identity`. `learn` proposes the numbers it saw.
- Give each program that commands the robot its own enclave: programs that share one cannot be told apart by key.
- The permissions let the watcher publish only its own topics. It needs none for command topics.
- A program without a valid key is kept out by DDS itself, so the watcher does not see it and reports nothing.

With security off nothing changes, and `check`, `who`, `learn` and `status.json` say that names are unauthenticated. Details and
what remains uncaught: [DESIGN.md](DESIGN.md#proven-identity-ros-2-security).

### Keeping keys safe

Whoever can read a private key can be that program. `ros2 security` makes them readable by every user of the computer, so:

```bash
umask 077                                   # before `ros2 security create_keystore`; for an existing one: chmod -R go-rwx KEYSTORE
python3 -m lox_command_watch check --keystore /etc/robot/keys   # as root, on the robot; needs no watcher and no ROS 2
```

It exits 0 if there is nothing to warn about, 1 with warnings, 2 if it cannot look. The watcher also looks at its own keystore, and `check --dir` prints
those warnings without changing its exit code.

- Copy only `enclaves/NAME` to a robot, never `private/`: its key can make a valid key for any program.
- To take away the copy itself, keep the key in a TPM or another PKCS#11 module. **This works with Fast DDS. With Cyclone DDS under ROS 2 Jazzy it does not:** protect the
  file, and run each program as its own user.

With Fast DDS, a file `key.p11` in the enclave's folder holds the key's address instead of the key. For a TPM, on the robot, as the user that runs the node:

```bash
sudo apt install libengine-pkcs11-openssl libtpm2-pkcs11-1 libtpm2-pkcs11-tools
export TPM2_PKCS11_STORE=/var/lib/robot/tpm                      # a folder only for this user
tpm2_ptool init --path $TPM2_PKCS11_STORE
tpm2_ptool addtoken --pid=1 --label=robot --userpin=PIN --sopin=OTHER_PIN --path $TPM2_PKCS11_STORE
tpm2_ptool import --label=robot --key-label=nav --userpin=PIN --privkey=KEYS/enclaves/nav/key.pem --algorithm=ecc --path $TPM2_PKCS11_STORE
echo 'pkcs11:token=robot;object=nav;type=private' > KEYS/enclaves/nav/key.p11
rm KEYS/enclaves/nav/key.pem                                     # and every other copy; a deleted file can sometimes be recovered
# for the node:
export PKCS11_PROVIDER=/usr/lib/$(uname -m)-linux-gnu/libtpm2_pkcs11.so.1 FASTDDS_PKCS11_PIN=PIN
```

`demo/hardware.sh` runs these steps with a **simulated** TPM, and with SoftHSM; no real TPM has been tried. For another module, use its own tool to import the key and
name its library in `PKCS11_PROVIDER`. Do not write the PIN into `key.p11`. What was tried and what was only read: [DESIGN.md](DESIGN.md#copied-keys).

## Output

`events.jsonl` in `--dir` holds findings and health changes. `status.json` is rewritten every second with the
current state and who is publishing on each topic. The same JSON goes to the ROS topic
`/lox/command_watch` as `std_msgs/msg/String`.

A finding has `robot`, `topic`, `publisher` (node, namespace, endpoint IDs), `time_unix`, `rule`, `confidence`, `motion`
and a one-sentence `message`. `event` is `opened`, then `motion` if motion follows later, then `closed`;
all three share a `finding_id`. "Motion followed" is about timing. It does not show who caused it.

`confidence` is `high` or `low`. When it is `low`, the message starts with `LOW CONFIDENCE` and
`low_confidence_reason` says why. There are five cases:

- `unidentified_publisher`: a publisher left before saying which node it is, while every approved one was present. It could
  be a stranger that left within about a second, or an approved node's replacement that died right after a crash. It gets
  no `motion` event because it has already left. If an approved publisher was away, it is only a `note`.
- `replaced_publisher`: an approved name came back in an unusual way that a restart can also cause: with another address on
  the same container bridge, from another image, unit or parent process, with other arguments, more than `restart_window_s` after it was last seen, or without showing its address. From another machine or compose service, or as another program or user, it is `high`.
- `present_at_start`: with `--starts-first`, a publisher with an approved name that was already there when the watcher started. Always `low`,
  because the robot's own software may have started too early.
- `shared_identity`: more running programs hold an approved key than expected, but the list has no `holders` for it, or keys are not proven. Otherwise `high`.
- `unapproved_origin`: the list says where the node may run, but the watcher could not see it. When it saw a wrong value, it
  is `high`.

`unapproved_identity` is always `high`. With ROS 2 security on, `publisher.identity` has `enclave_or_key` (`null` if it showed none) and
`proven`. `status.json` has `names` (`unauthenticated`, `not proven` or `authenticated`) and `names_note`, which says why.

`publisher.origin` has the `addresses`, `program`, `uid`, `container` (`id`, `name`, `compose`, `images`), `unit` and `started_by` that were seen (`null`
if not seen). `local` has the full command lines. It is only in `events.jsonl`, because command lines can hold passwords.

A `shared_identity` finding has a `shared_key` part: `enclave_or_key`, `allowed` and the `programs`, oldest first. Its `topic` is `null` for a key that no
command topic is approved for. `status.json` has all `shared_keys`, and `key_warnings`.

A `replaced_publisher` finding has a `replacement` part with the evidence: `addresses`, `usual_addresses` (`local` is
this machine), `previous_endpoint`, `seconds_away`, and in `previous` how the earlier one left: `said_goodbye`, `went_silent`,
`is_still_listed` or `left_unobserved`. A restart that looks ordinary is a `note` with the same part. After you move a node to another machine
on purpose, restart the watcher.

Findings from older versions have no `confidence`; read them as `high`. `check` and `who` do not show findings.

`events.jsonl` is not rotated; use logrotate.

`status.json` also has `list` (`approved_by`, `signed`, and the release it is from), `ready`, and `alerts`: `off`, `ready` (none sent yet), `working` or `failing`, with counts.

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
