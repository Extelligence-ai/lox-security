# Lox Command Watch: design

Answers two questions for an engineer running ROS 2 mobile robots without ROS 2 security: who is
commanding this robot, and did it move after they appeared? Detect only: it creates no publisher on a
command topic, calls no service and blocks nothing.

## Threat model

Anyone who can reach the robot's DDS network can publish on `/cmd_vel`. We assume a stray or hostile
program joins the ROS graph from another process, container or machine. We assume the watcher's own host,
its approved list and its log file are not controlled by the attacker.

| Caught | How |
|---|---|
| A publisher whose node name is not approved for that topic | `unapproved_publisher` |
| A publisher that never says which node it belongs to (for example plain DDS) | `unidentified_publisher`, after `name_grace_s` |
| A publisher that leaves before its node name arrives, while every approved publisher is present | `unidentified_publisher` with **low confidence**, when it leaves |
| A second live publisher using an approved name | `duplicate_approved_name`, after `restart_grace_s` |
| The watcher seeing no robot, losing odometry, stopping or dying | health events, status file, `check` |

| Not caught | Why |
|---|---|
| **A forged name while the real node is absent** | Names are self-declared. The approved list is a check for the unexpected, not authentication. Only ROS 2 security (SROS 2) proves identity |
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
- **Identity is the node name; the endpoint ID is evidence.** Endpoint IDs change at every restart, so
  they are recorded but never approved.
- **Restarts.** After a crash DDS keeps the old endpoint until its lease ends (20 s by default in Fast
  DDS), so old and new overlap. Two endpoints count as a duplicate only when *both* have been present for
  longer than `restart_grace_s` (30 s). The price: an impostor beside the real node is reported after
  30 s, not at once.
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
  until a person fills it in. It is a speed bump against accidents, not a signature.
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
