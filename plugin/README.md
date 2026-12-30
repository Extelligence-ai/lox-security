# Lox for coding agents

One skill, for Claude Code and OpenAI Codex, that lets you ask in plain words:

- "Who can move this robot right now?"
- "Set up Lox to watch who commands this robot."
- "Is this robot running only the software we approved?"

**Lox is in beta** and has so far only been run on simulated robots. It watches and reports; it never blocks, stops or commands a robot.
Read [LIMITS.md](https://github.com/Extelligence-ai/lox-security/blob/main/LIMITS.md) before relying on it.

## What it runs

The agent runs on the robot, or on a machine on its network with ROS 2. The skill tells it to ask you before it installs anything, and never
to approve a program or a release for you.

| What | Effect |
|---|---|
| `pip install` of `lox-security`, a fixed version from PyPI | Makes a Python environment in `~/lox` |
| `lox-command-watch` | Joins the ROS 2 network and reads it. `watch` writes its results to a folder you choose and to the ROS topic `/lox/command_watch` |
| `lox-verify` | Reads the approved files and asks Docker what is running. Keeps its own state in a folder you choose |

Lox sends nothing outside the robot's network unless you set an alert address. Your agent's provider sees what the commands print, such as
program and topic names. The skill contains no scripts, hooks or servers.

## Install

In Claude Code: `/plugin install lox-security --marketplace Extelligence-ai/lox-security`. For Codex, and for the command line, see the
[main README](https://github.com/Extelligence-ai/lox-security#use-it-from-claude-code-or-codex).

Licence: Apache-2.0. [Terms](https://github.com/Extelligence-ai/lox-security/blob/main/TERMS.md), [privacy](https://github.com/Extelligence-ai/lox-security/blob/main/PRIVACY.md).
