# What Lox cannot do

**All parts**

- **It detects; it does not prevent.** Nothing is blocked, stopped or slowed down.
- **Simulator only.** Everything we say about how well it works comes from simulated robots and development machines. It
  has never run on a real robot, so its speed and accuracy on yours are unknown.
- **One robot at a time.** There is no view across several robots.
- **Someone with full control of the robot can fake everything Lox says.** Its logs are not signed.

**Command Watch** (details: [DESIGN.md](command_watch/robot/DESIGN.md), measurements: [RESULTS.md](command_watch/robot/RESULTS.md))

- **A forged name is not caught while the real program is away.** ROS 2 programs name themselves. Only ROS 2 security
  (SROS 2) proves who they are. An impostor beside the real program is reported after about 30 s.
- **It says who can command the robot, not who sent a command.** "Motion followed" is about time, not cause.
- **Run only on ROS 2 Jazzy with Fast DDS.** Other DDS vendors and releases have not been tried.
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
