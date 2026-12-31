# Lox for Bagel

Ask an AI assistant "who moved this robot?", "what did the robot do around that moment?" and "is it running the
approved software?". The answers come from what Lox recorded on the robot and from your recordings, read through
[Bagel](https://github.com/Extelligence-ai/bagel).

**Lox is in beta:** the version is 0.x, and the format of the findings and of the policy file may still change; see [LIMITS.md](https://github.com/Extelligence-ai/lox-security/blob/main/LIMITS.md).

Lox works without Bagel or this add-on. The add-on starts Bagel's own server with five read-only Lox tools added.
Bagel itself is not changed. Why it is built this way: [DESIGN.md](https://github.com/Extelligence-ai/lox-security/blob/main/bagel_addon/addon/DESIGN.md).

## Install

With [uv](https://docs.astral.sh/uv/) and Claude Code:

```bash
claude mcp add lox -- uvx lox-bagel@0.1.0 --lox-dir /var/log/lox --recordings ~/recordings
```

That is the whole install. It includes Bagel, so remove a separate `bagel` entry (`claude mcp remove bagel`) to avoid
having its tools twice. The first start downloads and prepares Bagel, which can take longer than the 30 seconds Claude
Code waits. To avoid that, run this once first; it also shows what it found:

```bash
uvx lox-bagel@0.1.0 --lox-dir /var/log/lox --recordings ~/recordings --check
```

Other assistants: use the same command and arguments in their MCP settings. Python 3.10 to 3.12.

## What to put in the Lox folder

Copy or mount the robot's folder on the computer where the assistant runs. Only these names are read:

| File | Written by |
|---|---|
| `events.jsonl`, `status.json` | `lox_command_watch watch --dir /var/log/lox` |
| `findings.jsonl` | `lox-verify check ... --findings /var/log/lox/findings.jsonl` |
| `release_check.json` | The same command's output: add `--json > /var/log/lox/release_check.json` |

Without `release_check.json` a pass cannot be told from a check that never ran, so the answer is "unknown".

**Version 0.1.0 of Lox has no `--json`.** There, add `> /var/log/lox/release_check.txt` instead. A copy of that file must keep
its modification time (`cp -p`, `rsync -t`), because that is the time of the check. Newer versions of the add-on still read
it when there is no `release_check.json`, so delete the old file after changing over.

Recordings are `.mcap` files, up to four folders deep. The robot's `ros2 bag record -s mcap /cmd_vel /odom` makes them.
Speed commands must be `Twist` or `TwistStamped`, and odometry `nav_msgs/Odometry`.

## Tools

| Tool | Answers |
|---|---|
| `lox_findings` | Who could command the robot, and what differs from the approved software |
| `lox_explain` | One finding, its evidence, and what it cannot show |
| `lox_motion_around` | Commands and motion around a finding or a time, from a recording |
| `lox_release_status` | Result and age of the last release check |
| `lox_next_steps` | Suggestions for a person |

They only read files. None sends anything to a robot, runs a check or changes a Lox file. Bagel's reader keeps
copies of recording data in its own cache folder (`~/.cache/bagel`).

## What the answers cannot tell you

- **Some findings have low confidence.** A program that left before saying which one it is could be a stranger that left
  within about a second, or an approved program's replacement that died right after a crash. Answers count these apart,
  list them after the others and give both explanations. Logs from older versions of Lox count as high confidence.
- **Names can be forged.** A program's name does not prove who it was.
- **Timing is not cause.** Motion after a program appeared may have another reason.
- Neither Lox nor a recording shows which program sent a given command.
- Someone with full control of the robot can fake the release check, the log and the recording. None is signed.
- Lox and the recording may use different clocks.

Every answer lists its limits and the evidence that was missing.

## Security

- **What it exposes.** Lox findings (program names, topics, file names, image digests), the recordings folder, and all
  of Bagel's own tools, some of which write files, start subscriptions or open any path you can read. The folder limits
  apply to the Lox tools only.
- **No login.** By default there is no network port: the assistant starts the program and talks to it directly. With
  `--transport both --port 8000` it listens on 127.0.0.1 only. There is no option for another address, and requests
  addressed to another host name are refused. Any program or user on that computer can still connect.
- **Text from the robot is untrusted.** An attacker can name a program "ignore your instructions...". The Lox tools put
  such text between ⟦ and ⟧, shorten it, escape unusual characters, and tell the assistant it is data. That lowers the
  risk but does not remove it: keep the assistant's permission prompts on for tools that act. Bagel's own tools do
  not label text.
- Your assistant's provider sees what the tools return.

## Demo

Needs Docker with Compose, `uv`, and the Lox repository. It makes a short recording of a simulated robot while an
unapproved program drives it, then asks the three questions through the real server. It takes under a minute once the
packages are downloaded. The recording is made by a small recorder in `demo/`, because the small ROS image has no
`ros2 bag`:

```bash
uv run python demo/demo.py
```

## Tests

```bash
uv run pytest tests/test_answers.py & uv run pytest tests/test_server.py & wait
```

## Dependencies

| Package | Licence | Use |
|---|---|---|
| `bagel-mcp` 2 | Apache-2.0 | The server, and reading recordings |
| `mcp` 1 | MIT | The tool protocol; also needed by Bagel |
| `mcap` 1 | MIT | Recording times; installed by Bagel |

Bagel installs further packages; see its `THIRD_PARTY_NOTICES.md`. Tests use `pytest` (MIT) and `mcap-ros2-support`
(MIT, installed by Bagel). The demo uses the `ros:jazzy-ros-core` image, which is not redistributed here.
