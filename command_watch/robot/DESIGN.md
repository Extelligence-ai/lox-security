# Lox Command Watch: design

Answers two questions for an engineer running ROS 2 mobile robots, with or without ROS 2 security: who is
commanding this robot, and did it move after they appeared? Detect only: it creates no publisher on a
command topic, calls no service and blocks nothing.

## Threat model

Anyone who can reach the robot's DDS network can publish on `/cmd_vel`. We assume a stray or hostile
program joins the ROS graph from another process, container or machine. We assume the watcher's own host
and its log file are not controlled by the attacker. The approved list can be [signed](#signed-list-and-start-at-boot).

| Caught | How |
|---|---|
| A publisher whose node name is not approved for that topic | `unapproved_publisher` |
| A publisher that never says which node it belongs to (for example plain DDS) | `unidentified_publisher`, after `name_grace_s` |
| A publisher that leaves before its node name arrives, while every approved publisher is present | `unidentified_publisher` with **low confidence**, when it leaves |
| A second live publisher using an approved name | `duplicate_approved_name`, after `restart_grace_s` |
| An approved name that is taken over from another machine, whether the real node is away or not | `replaced_publisher`, at once |
| An approved name from a machine, program or user that the owner did not approve, also if it was there first | `unapproved_origin`, if the list has an `origin` |
| Another program or user taking an approved name on the watcher's own machine | `replaced_publisher` or `unapproved_origin`, if the watcher can see processes |
| With ROS 2 security on: an approved name used with another key, or with none where the rules let that in | `unapproved_identity`, at once, if the list has an `identity` |
| With ROS 2 security on: two running programs with the same key, also if one of them sends nothing | `shared_identity`, within about 5 to 13 s |
| An approved name taken from another container on the same bridge, or after the name was away for more than a minute | `replaced_publisher` with **low confidence** |
| The watcher seeing no robot, losing odometry, stopping or dying | health events, status file, `check` |

| Not caught | Why |
|---|---|
| **A forged name on the same machine, soon after the real node stopped, started in the same way as the real one, or where the watcher cannot see processes and containers** | It looks like an ordinary restart. It is written down as a `note`, not a finding. Only ROS 2 security (SROS 2) proves identity; see [Proven identity](#proven-identity-ros-2-security) |
| **A forged name from a new container that got the stopped one's address, where the watcher cannot see containers or processes** | Docker hands out a freed address again at once. The address is the same, so it looks like an ordinary restart. [Seeing containers](#which-container-and-who-started-it) or a fixed address prevents it |
| The same from somebody who can use Docker or is root, and copies the image, command and compose labels | These are what the watcher compares, and whoever controls Docker can write them |
| A forged name that was there before the watcher started, if the list has no `origin` for it and Lox does not [start first](#signed-list-and-start-at-boot) | The watcher takes the first address it sees for an approved name as the usual one, and forgets it when it stops. It only writes a `note` that the publisher was already there |
| A taker that also forges its network address | Announcements are not signed. It needs raw network access on the same network |
| With ROS 2 security on: a program with a copy of the approved node's own key, on the same machine, **while the real node is not running** | The key is the identity, and only one program holds it at that moment. From another machine `origin` or `replaced_publisher` still reports it |
| Commands injected through an approved program | A web client of rosbridge, a bridge, or a topic upstream of the approved node looks like the approved node. Watch each topic in the chain |
| A publisher that comes and goes before DDS discovery tells us, or between two polls (0.1 s) | Each program discovers the others separately, so a robot can obey a publisher we have not seen yet. See RESULTS.md |
| A publisher that leaves before its node name arrives, while an approved publisher is away | Logged as a `note`, not a finding: an approved node shutting down looks the same, and alarming on it gave a false alarm in measurements |
| Movement by other routes: actions, services, parameters, serial or CAN | Only the listed topics are watched |
| Forged odometry, or forged messages on our own ROS topic | No ROS security. The local JSON lines file is the record to trust |

## Main choices

- **Read the graph, not the messages.** `get_publishers_info_by_topic` gives node name, namespace and
  endpoint ID. ROS 2's Python client does not say which publisher sent a given message, so we report who
  *can* command, not who sent message N.
- **"Motion followed", never "caused".** `followed`: motion began after the last look at which the
  publisher was absent. `already_moving`: the robot was moving before, so nothing can be concluded.
  `not_seen`: it stayed still. `unknown`: no fresh odometry. Approved publishers present at the time are
  listed, because they may be the reason it moved.
- **Without ROS 2 security, identity is the node name; the endpoint ID is evidence.** Endpoint IDs change at every restart, so
  they are recorded but never approved. With security on, the part of the ID that stands for the key can be approved.
- **Replacement or restart?** See the section below.
- **Restarts.** After a crash DDS keeps the old endpoint until its lease ends (20 s by default in Fast
  DDS), so old and new overlap. Two endpoints count as a duplicate only when *both* have been present for
  longer than `restart_grace_s` (30 s). The price: an impostor beside the real node on the same machine is reported
  after 30 s, not at once.
- **Known false alarm.** An approved node crashes, and its new copy also dies before its name arrives (usually
  within a second). The crashed node still looks present until its lease ends, so the new copy is reported as
  `unidentified_publisher`. We keep this, to catch strangers that stay for about a second, and to mark
  it `confidence: low`; every other finding is `high`. It is still sent at once everywhere, and the message gives both
  explanations. The two kinds are tracked apart, so a low one never hides a high one from the same publisher.
- **One finding, at most three lines:** `opened`, `motion` (once, if motion follows later), `closed` (gone
  for `clear_after_s`). A publisher that flaps faster than that stays one finding. At most 100 are open at
  once; the excess is counted and reported.
- **Blind is a state, not silence.** If no node listens on a command topic, we cannot be seeing the robot
  (wrong domain, network, topic name), so health becomes `blind` and open findings are held, not closed.
  A killed process cannot speak, so `check` reads the status file's age for use by a supervisor, and the
  next start reports the gap.
- **Announce often.** Fast DDS announces a program every 3 s by default, so one lost packet hid short-lived
  publishers. The watcher ships a Fast DDS profile that announces it every 0.2 s, unless the owner has set a
  profile. Other DDS vendors ignore it.
- **The owner approves.** `learn` writes a proposal with `approved_by` empty; `watch` refuses to start
  until a person fills it in. It is a speed bump against accidents, not a signature; the list can be signed too, see below.
- **Output.** JSON lines on disk, and the same JSON in `std_msgs/String` on `/lox/command_watch`. A status
  message follows every finding, because Bagel's event rules fire on a false-to-true change and would
  otherwise merge two findings in a row.
- **Alerts cannot hurt detection.** The watcher writes the finding to disk, then puts it in a bounded queue; one thread
  sends. A bad alert setting is shown as a failure and does not stop the watcher. Error text is made only from our own
  words, because library errors can contain the address. In Slack text, `<`, `>` and `&` are escaped so that a node name
  cannot page a channel.
- **`who` never says "safe".** It looks for movement types and usual names, calls single matches guesses, listens longer
  while the picture changes, and treats seeing nothing as probably not seeing the robot.
- **UDP by default** for `watch`, `learn` and `who`. In a container on the robot's network Fast DDS would otherwise try
  shared memory it does not have, and lose node names and odometry. `FASTDDS_BUILTIN_TRANSPORTS` overrides it.
- **Demo robot.** Gazebo with Nav2 is too heavy for the development machine, so the demo uses a minimal
  simulated base on `/cmd_vel` and `/odom`, with a stand-in for the Nav2 collision monitor that, like the
  real one, is normally the only publisher of `/cmd_vel`.

## Replacement or restart?

When a new publisher appears under an approved name, one question decides: could the owner's own restart have done this?
This is what there is to go on, checked on Jazzy with Fast DDS 2.14.8 and Cyclone DDS 0.10.5:

| Evidence | Where from | What it is worth |
|---|---|---|
| Endpoint ID. Its first 12 bytes are the program's ID | ROS graph | New at every start, so a change means nothing. Fast DDS puts 2 bytes made from the machine's addresses and the process number in it, Cyclone random bytes. The program chooses it |
| Sender address of the program's announcement | Network | The best evidence: an ordinary restart keeps it, and the sender must forge packets to change it. ROS 2 does not show it, so the watcher listens for the announcements itself |
| Goodbye | Announcement with "disposed" or "unregistered" set | Sent on SIGINT and SIGTERM, not after a kill. **Not a sign of attack**: crashes are ordinary, and an attacker can also stop the node politely. Reported as evidence only |
| Old endpoint still listed | ROS graph | After a kill it stays until its lease ends (Fast DDS 20 s, Cyclone 10 s). An impostor beside the real node looks the same at first |
| How long the name was away | ROS graph | A supervisor restarts in seconds. Minutes are unusual, but a person may have done it |

So the decision, made once for each new publisher with an approved name:

| What was seen | Result |
|---|---|
| Same address, back within `restart_window_s` (60 s) | `note`: ordinary restart |
| Another address | `replaced_publisher`, high confidence |
| Another address, both on one container bridge | Low: containers can swap addresses when several start again |
| Same address, but away for longer than that | Low. Not raised if the whole robot was out of sight in between |
| The earlier one was gone before its address was heard, seconds after the watcher started | Low, and later differences too, because nobody knows which of the two was the usual one. Quiet if Fast DDS's own machine number is the same in both IDs |
| No announcement within `origin_grace_s` (10 s), though the earlier one had one | Low |

- **The usual address** is the first one seen for that name since the watcher started, or the first `count` ones. The taker's
  address is never added, so the real node is not reported when it returns.
- **Container bridge or real network?** From the kernel: an interface with the driver `veth`, or a bridge that has only
  those on it. The watcher can tell for networks it is attached to itself.
- **The program and user**, when they can be seen (next section), must also be the usual ones. If not: high confidence.
- **The listener** is a normal multicast receiver on 239.255.0.1, port 7400 + 250 x domain. It sends nothing. It reads three things: the program's ID, the
  sender's address and port, and the goodbye flag. Broken packets are dropped, and at most 1,000 programs are remembered. It hears nothing if
  the robot uses a discovery server, `ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST`, shared memory only or IPv6 only; then
  only the time away is checked, and `status.json` says `origins: no DDS announcement heard`.

## Where a publisher runs

The approved list can say for each node where it may come from. `learn` proposes it, the owner approves it, and `watch`
reports an approved name from anywhere else as `unapproved_origin`. What DDS and ROS 2 show, and who says so:

| Value | Fast DDS 2.14.8 | Cyclone DDS 0.10.5 | Who says so | Used |
|---|---|---|---|---|
| Sender address of the announcement | yes | yes | The network | `address` |
| User of the sending socket | on the watcher's machine | same | The kernel, `/proc/net/udp` | `uid` |
| Program file of the sending socket | on the watcher's machine, with rights | same | The kernel, `/proc/PID/exe`. For Python and other interpreters also the script, which is only an argument and can be forged | `program` |
| Host name, process number | in the announcement, with the user name | in the announcement, with the process name | The program itself: free text | no |
| The same with DDS security on | not sent | process details not sent, host name still sent | | no |
| Machine number inside the endpoint ID | 2 bytes made from its addresses | none, random | The program itself | no |
| Node name, enclave name | yes | yes | The program itself | node name only |

ROS 2's own tools show none of the first three. What stays the same, as measured or as the system defines it:

| Value | Program restarts | Container restarts or is recreated | Several containers restart | Machine restarts |
|---|---|---|---|---|
| Endpoint ID, process number | changes | changes | changes | changes |
| `local` (the watcher's own machine, also containers with `--network host`) | same | same | same | same |
| Address of a container on a bridge | same | same in 108 of 108 | **can be swapped** (3 of 9 times when the robot's containers were stopped and started) | can change |
| Address of another machine | same | | | can change with DHCP; give it a fixed one |
| Program file, user | same | same | same | same; the file can move with an update |
| Container host name | same | **changes when recreated** | same | same |

- **Bridge networks:** `learn` proposes the whole container network instead of one address, so that restarts are quiet. Then
  another container on that network passes this check, and only the low-confidence `replaced_publisher` is left. To close
  that, give the container a fixed address and approve only that. Even then, a new container could be given the address
  while the real one is down, unless the container network keeps it reserved.
- **Seeing processes** needs the same process and network namespace as the publisher, and the same user or
  `CAP_SYS_PTRACE`. Run natively as root, or in Docker with `--network host --pid host`. Without that, only `uid` is seen, and
  `learn` leaves `program` out. Paths are as the program sees them, so a container can bring its own file under the same path.
- **Not visible is not the same as wrong.** If an approved value cannot be seen for `origin_grace_s`, the finding has low
  confidence. If no announcement at all is heard, the watcher is `degraded` instead of reporting every publisher.
- **What still passes** if only these values are approved: the same program file run by the same user (also with a library loaded into it), a
  container with the freed address, and anyone who can send packets with a forged sender address on the robot's network.

## Which container, and who started it

An address and a program file can be reused. So the watcher also looks up which container a publisher runs in and what started it. The packet's
sender address and port lead to the socket, the socket to the process, and the process to the rest:

| Value | From | What the watcher needs | When it changes | Key in the list |
|---|---|---|---|---|
| Container ID | Control groups in `/proc/PID/cgroup`, or Docker by address | the host's processes, or the Docker socket | at each recreation, so it is recorded and never approved | |
| Container name, compose project and service | Docker | the socket | same over restart and recreation; a name that Docker made up is new each time | `container`, `compose` |
| Image digest | Docker | the socket | at an update | `image` |
| systemd unit | Control groups | the host's processes | same; a login session has a new number, and is shown as such | `unit` |
| What started it, with its arguments | `/proc/PID/status`, then the parent's `exe` and `cmdline` | the host's processes, and root with `CAP_SYS_PTRACE` for other users' | same for a unit, `ros2 launch` or a container's own init | `parent` |
| Its own command line | `/proc/PID/cmdline` | same | same, except the parameter files that `ros2 launch` makes up, which are replaced by `*` | `command` |

- **Two words for a parent that is outside the container:** `container start` is the container's first program, `container runtime` anything entered
  from outside, such as `docker exec`. In a container that shares the host's process numbers both are `container runtime`.
- **Who started it** is as far as the system tells: the parent process and the unit. Docker does not record who asked for a container.
- **With no approved `origin`** the watcher compares with what it saw first. Another compose service, program or user is `replaced_publisher` with
  high confidence. Another image, unit, parent or command line is low, because an update or an owner who starts the node by hand looks the
  same. The same compose service with another address is a restart, so swapped addresses no longer cause a false finding.
- **Command lines can hold passwords.** They are written to `events.jsonl` (`local`) and to `learn`'s proposal, never to the ROS topic, alerts or messages.
- **The look-up runs beside the main loop**, so that a slow Docker cannot delay other findings. A finding that needs it waits for it, at most `origin_grace_s`.
- **No access.** `status.json` says under `sight` what can be seen. A value that is in the list and cannot be seen gives a finding of
  low confidence, and without Docker the watcher is `degraded` if the list has `compose`, `container` or `image`.
- **Reuse.** What identifies a container is read by the same code as in Release Proof (`lox_release_proof.content.describe`), so an `image` here is the
  digest that a signed release has.
- **What still passes:** somebody who controls Docker and copies everything; something changed *inside* the approved container, such as a file it
  loads or a library put into its environment; and forged packets, as above.

## Signed list and start at boot

**Signed list.** `approved_by` is a speed bump, not a signature. With `--signed-state` the watcher accepts the list only as a file of the release that this robot
accepted with `lox-verify verify --accept` ([Release Proof](../../release_proof/README.md)). The owner puts it into the release's files as
`command-watch/approved.yaml`; the format of releases does not change.

- The watcher checks the owner's signature, that the release is meant for this robot, was not replaced by an older one, and that the list is that
  file, byte for byte. It parses the bytes it checked. Otherwise it does not start, exits with 2, and `check` says why.
- **An expired release or a wrong clock only degrades it.** The list is still the owner's, and refusing it would leave nobody watching.
- Every 30 s it checks again. A list that no longer fits, or a newly accepted one, makes it `degraded`; the list in use stays until a restart.
- The image digests in `origin` can be the ones in the same release's containers. Nothing compares the two yet.
- It protects against somebody who can write the list. Somebody who is root can also change the watcher's command line, or the trusted keys.

**Start first.** With systemd (`Type=notify`) or compose (`check --ready`) the robot's software waits until the watcher is ready: it listens, and `settle_s` (3 s) have passed, in
which programs that were already there answer. If Lox cannot start, the robot starts anyway.

| A publisher with an approved name that | Without `--starts-first` | With it |
|---|---|---|
| was there before the watcher | `note`, naming it | `present_at_start`, **low confidence** |
| was already seen by the last run (same endpoint ID in `status.json`) | in the note | nothing: the watcher was restarted, not the robot |
| came while the watcher was stopped | in the note | `present_at_start`, low |
| proved the approved key | in the note | nothing |

- "Was there before" means found within `settle_s`, or, where the watcher can see processes, started before the watcher.
- It is low because a robot whose units are not ordered looks the same. A wrong `origin` or key is a finding of its own, with high confidence.
- What was usual for a name is doubtful if its first program was already there, so later differences have low confidence too.
- **What still passes:** an impostor that starts between the watcher and the real node looks like the real one if only its name is approved; and one
  that is there first and copies an earlier endpoint ID, which a program can choose.

## Proven identity (ROS 2 security)

With ROS 2 security (SROS 2) on, every program has a private key and a certificate for its *enclave*, and DDS checks them
before it lets the program in. The approved list can then name the enclave (`identity`), and `watch` reports an approved
node name that comes with another key as `unapproved_identity`, high confidence, at once. A restart keeps the key.

**What is compared.** ROS 2 has no call that says which certificate a publisher used. Its endpoint ID does: by the DDS
Security specification (1.1, table 52) the ID of an authenticated program starts with a 1 bit and the first 47 bits of the SHA-256 hash of
the certificate's subject, and the others check that in the handshake. SROS 2 makes the subject from the enclave's path, so
the watcher can work out the ID part for `/nav`. We compared it with live programs on Fast DDS 2.14.8 and Cyclone DDS
0.10.5: the same value on both, as calculated. For certificates with another subject the list takes the ID itself, `key:` and 12 digits.

| Value | Who says so | Used |
|---|---|---|
| First 48 bits of the endpoint ID, security enforced | The handshake: the program holds a key certified for that subject | `identity` |
| The same bits, security off | The program chooses them | no; shown as unauthenticated |
| Enclave name in the announcement | The program itself, even with security on. In our test it was `/` for a program that held another enclave's key | no |
| Node name | The program itself, even with security on: any key holder can use any node name | only together with the key |

**When a key counts as proven.** The watcher's own session has to enforce it. It checks `ROS_SECURITY_ENABLE=true`,
`ROS_SECURITY_STRATEGY=Enforce`, and in its enclave's governance file that programs without a key are refused and that messages or
discovery data are protected, which is what `ros2 security create_keystore` writes. If not, it says that keys are not
proven, and is `degraded` when the list has identities; it still compares and reports. If security is off and the list has
identities, `watch` refuses to start.

**What the watcher may do.** [demo/secure/lox_enclave.xml](demo/secure/lox_enclave.xml) is all it needs: publish its own three topics, read
odometry, and the parameter services every node has. It needs no permission on a command topic, because it reads discovery and not
commands; DDS then refuses if its key is used to send one.

| Takeover of the approved name, security on | Result |
|---|---|
| Without a key | DDS keeps it out: the robot does not hear it, and neither does the watcher, so **there is no finding** |
| Without a key, where the governance file lets such programs in | `unapproved_identity` |
| With another enclave's valid key | `unapproved_identity`, on the same machine too |
| With a copy of the approved key, from another machine | `unapproved_origin` or `replaced_publisher` |
| With a copy of the approved key, while the real node runs | `shared_identity`, wherever it runs |
| With a copy of the approved key, on the same machine, while the real node is stopped | **Not caught**, unless it is another program or user, or was started in another way, and the watcher can see processes |
| By another node in the same enclave | **Not caught** by the key: give each program that commands the robot its own enclave |
| By someone with the keystore's CA key | **Not caught** by the key: they can make a certificate for any enclave. Keep that key off the robot |

We rely on the DDS vendors to check the ID against the certificate; we did not attack that check. 47 bits are enough against
chance; making another certificate with the same bits also needs the CA to sign it.

## Copied keys

A copy of a key is as good as the key. Two things help: noticing that two programs use it, and making it hard to copy.

**Two holders at once.** The endpoint ID shows which key a program holds, and every program has an ID of its own. So the watcher counts the programs on the graph for each
key, whatever they do: nearly all are found through the internal topic `ros_discovery_info`, which every ROS 2 program publishes. If one announces itself with a key and is
not there, all topics are read. An announcement alone never counts, because it can be made up without a key.

| Question | Answer |
|---|---|
| Restart or two at once? | After a crash the old program stays listed until its lease ends (20 s), but it no longer announces itself. Two programs count only if each still announced itself `shared_key_s` (5 s) after the other had appeared. So a restart, a crash loop, or a new program that starts before the old one ends is quiet |
| No announcements heard? | Both listed for `restart_grace_s` (30 s) counts instead |
| One process that joins twice? | One holder, if the watcher can see processes. Else `learn` counts two, as `watch` will |
| How many may hold a key? | `holders` in the list. More is `shared_identity`, high confidence. `learn` proposes the number it saw |
| The list has no `holders` for an approved key, as in older lists? | The number of approved publishers with that key. More is low confidence, because owners do share enclaves |
| A key that is not in the list at all? | A `note`, and `shared_keys` in `status.json` |
| Keys not proven, because the governance file is weak? | Low confidence |

- The finding cannot say which of them is the thief. It lists each with its node name, address and program, the newest last. `topic` is the command
  topic for which the key is approved, or `null`.
- The number in `holders` is a limit, so a thief is hidden while one of several allowed programs is down.
- **What still passes:** using the key while the real program is not running, and for less than about 5 s at a time. The other checks on names, addresses and
  programs still apply. The watcher counts itself, so a second program with its key is in the note above.

**Who can read the key files.** `check --keystore DIR` looks at names and permissions, and never opens a private key. It warns about keys that other users can read (the
permissions of the folders above count), the key that signs all others lying on the robot, a PIN written into `key.p11`, and keys in ordinary files. The
watcher does the same for its own keystore. It does not know access control lists, and in a container it sees only the folders inside.

`ros2 security create_keystore` and `create_enclave` leave **every private key readable by all users** of the computer (Jazzy, usual umask 022), including the one that signs all others.

**Keys that cannot be copied.** With PKCS#11 the key stays in a TPM or another module, and DDS asks the module to sign. How to set it up is in the
[README](README.md#keeping-keys-safe). What is known, and how:

| | Fast DDS 2.14.8 | Cyclone DDS 0.10.5 |
|---|---|---|
| Key in SoftHSM, a module in software | **Tried:** works | **Tried:** ROS 2 does not start the node ("could not find all security files") |
| Key in a TPM | **Tried with a simulated TPM only:** works | not possible, same reason |
| `key.p11` and `key.pem` both there | **Tried:** uses `key.p11` | **Tried:** uses `key.pem` |
| What the documentation says | [PKCS#11 addresses](https://fast-dds.docs.eprosima.com/en/latest/fastdds/security/pkcs11_support/pkcs11_support.html) for the private key, through OpenSSL's libp11 engine | [`file:` and `data:`](https://github.com/eclipse-cyclonedds/cyclonedds/blob/0.10.5/docs/manual/security.rst) only; hardware is not mentioned |

Not tried: a real TPM or a hardware module, a key made inside the TPM instead of imported, and how much slower joining gets.

A module stops copying, not use: somebody with the PIN and access to the module on that computer can still sign with it, as a second holder. SoftHSM keeps its keys in files, so it is only good for trying this out.
