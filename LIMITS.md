# What Lox cannot do

**All parts**

- **It detects; it does not prevent.** Nothing is blocked, stopped or slowed down.
- **Simulator only.** Everything we say about how well it works comes from simulated robots and development machines. It
  has never run on a real robot, so its speed and accuracy on yours are unknown.
- **One robot at a time.** There is no view across several robots.
- **Someone with full control of the robot can fake everything Lox says.** Its logs are not signed.

**Command Watch** (details: [DESIGN.md](command_watch/robot/DESIGN.md), measurements: [RESULTS.md](command_watch/robot/RESULTS.md))

- **A forged name is not caught on the same machine soon after the real program stopped**, unless the watcher can see
  processes and containers and something about it differs: program, user, container, or what started it. It looks like a restart. ROS 2
  programs name themselves; only ROS 2 security (SROS 2) proves who they are, and then Lox checks the key. From another machine it is reported at once,
  and from another container on the same bridge with low confidence, unless Docker gave that one the address of the
  container that stopped: then it is caught only if the watcher can see processes or containers. Beside the real program, on the same machine, it takes about 30 s.
- An impostor that was there before the watcher saw the real program is caught with high confidence only if the approved list says where the program runs
  (`origin`). If Lox is set up to start first (`--starts-first`), it is otherwise reported with low confidence. One that also forges its network address is not caught.
- **With ROS 2 security on**, a forged name with another key is reported at once if the list has an `identity`. Two running programs with
  one key are reported too, unless the list allows them. Not caught: a stolen copy of the approved key used on the same machine while the real program is stopped, another node that shares the approved enclave, and a certificate made by someone who has the
  keystore's CA key. It cannot tell which of two holders is the thief, and one that stays for less than about 5 s is missed. A program without a key is kept out by DDS, so Lox does not report the attempt.
- **Keys in hardware** work with Fast DDS, tried with a module in software and a simulated TPM, not with a real one. With Cyclone DDS on Jazzy they do not. Hardware stops copying a
  key, not using it on that computer. `check --keystore` sees file permissions, not access control lists.
- A signed approved list stops somebody who can write files. Somebody who is root can change how Lox is started or which keys it trusts.
- **To see processes and containers the watcher needs much access**: root on the robot's processes, and the Docker socket, which gives control of the
  machine. Someone who controls Docker or is root can copy everything it compares. A program or library changed inside the approved
  container is not seen.
- With an `origin` in the list, a real program that dies seconds after the watcher started can cause a false finding of low
  confidence. The list must be changed when you move or rename the program's file, update its image, start it in another way, or its machine gets another address.
- An approved program that comes back after more than a minute, or containers that swap addresses, cause a false finding
  of low confidence. One that you move to another machine causes a false finding of high confidence.
- **It says who can command the robot, not who sent a command.** "Motion followed" is about time, not cause.
- It learns addresses only from multicast announcements. With a discovery server or localhost-only discovery it cannot.
- **Run only on ROS 2 Jazzy, almost only with Fast DDS.** Cyclone DDS had a few checks; other vendors and releases have not been tried.
- **Only listed topics are watched.** Actions, services, parameters, serial and CAN are not. Commands sent through an
  approved program, such as a bridge, look approved.
- A program that comes and goes within about a second can be missed.
- An approved program that crashes, and whose replacement dies at once, causes a false finding of low confidence.
- A watcher that is dead or cannot see the robot sends no alert. Run its `check` command from something else.

**Release Proof** (details: [DESIGN.md](release_proof/DESIGN.md))

- Proof against someone who controls the robot needs hardware support (measured boot and a TPM). There is none here.
- It does not see changes inside a running container's memory or writable layer, software outside containers, or a file
  changed between the check and its use.
- A robot that is offline keeps trusting a revoked key until it receives the new root file.

**Lox for Bagel** (details: [README](bagel_addon/addon/README.md))

- **The first start can take longer than the 30 s that Claude Code waits**, because it downloads and prepares Bagel.
  Run it once with `--check` first.
- Text from the robot can carry instructions meant for the assistant. Lox labels it, which lowers the risk but does not
  remove it. Keep permission prompts on.
- It depends on parts of Bagel that are not a promised interface, so a Bagel release can break it.
- Bagel in Docker is not supported.

**With Bagel on the robot.** Two optional connections need a Bagel version that is not released yet
([pull request 326](https://github.com/Extelligence-ai/bagel/pull/326)): forwarding findings with `bagel_startup.yaml`, and
`lox-verify check --bagel-state`. Everything else works without it.
