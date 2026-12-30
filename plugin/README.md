# Lox for coding agents

One skill, for Claude Code and OpenAI Codex, that lets you ask in plain words:

- "Who can move this robot right now?"
- "Set up Lox to watch who commands this robot."
- "Is this robot running only the software we approved?"

**Lox is in beta.** It watches and reports; it never blocks, stops or commands a robot.
Read [LIMITS.md](https://github.com/Extelligence-ai/lox-security/blob/main/LIMITS.md) before relying on it.

## What it runs

The agent runs on the robot, or on a machine on its network with ROS 2. The skill tells it to ask you before it installs anything, never
to approve a program or a release for you, and to stay within the access you gave it: when a step needs more, it stops and gives you the command to run.

| What | Effect |
|---|---|
| `pip install` of `lox-security`, a fixed version from PyPI | Downloads from `pypi.org` and `files.pythonhosted.org`, and makes a Python environment in `~/lox` |
| `lox-command-watch` | Joins the ROS 2 network and reads it. `watch` writes its results to a folder you choose and to the ROS topic `/lox/command_watch` |
| `lox-verify` | Reads the approved files and asks Docker what is running. Keeps its own state in a folder you choose |

Lox sends nothing outside the robot's network unless you set an alert address. Your agent's provider sees what the commands print, such as
program and topic names. The skill contains no scripts, hooks or servers.

## If something does not work

- **It sees nothing.** The agent's session may not reach the robot's network. Run the command it shows in your own terminal and give it the output.
- **Anything else:** open an [issue](https://github.com/Extelligence-ai/lox-security/issues), or for a security problem follow
  [SECURITY.md](https://github.com/Extelligence-ai/lox-security/blob/main/SECURITY.md).

## Install

In Claude Code: `/plugin install lox-security --marketplace Extelligence-ai/lox-security`. For Codex, and for the command line, see the
[main README](https://github.com/Extelligence-ai/lox-security#use-it-from-claude-code-or-codex).

Licence: Apache-2.0. [Terms](https://github.com/Extelligence-ai/lox-security/blob/main/TERMS.md), [privacy](https://github.com/Extelligence-ai/lox-security/blob/main/PRIVACY.md).
