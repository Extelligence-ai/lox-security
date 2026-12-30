# Lox

Security for robots that run ROS 2 and containers. Lox watches and reports; it never blocks, stops or commands a robot.

**Lox is in beta:** the version is 0.x, and the format of the findings and of the policy file may still change; see [LIMITS.md](https://github.com/Extelligence-ai/lox-security/blob/main/LIMITS.md).

| Part | What it does |
|---|---|
| [Command Watch](https://github.com/Extelligence-ai/lox-security/blob/main/command_watch/robot/README.md) | Tells you who can command the robot, and whether it moved after someone unexpected appeared |
| [Release Proof](https://github.com/Extelligence-ai/lox-security/blob/main/release_proof/README.md) | Checks that the robot runs only the software and models its owner signed |
| [Lox for Bagel](https://github.com/Extelligence-ai/lox-security/blob/main/bagel_addon/addon/README.md) | Lets an AI assistant answer questions from Lox findings and recordings |

The first two work on their own, on one robot, without any service or account. The add-on reads their output.
**Read [LIMITS.md](https://github.com/Extelligence-ai/lox-security/blob/main/LIMITS.md) before relying on any of this.** So far it has only been run on simulated robots.

## Quick start

Two packages on PyPI: `lox-security` is the robot side (Command Watch and Release Proof), and `lox-bagel` is the add-on.
Neither is in the ROS package index. Lox has nothing to do with the PyPI package called `lox`.

**Install the robot side** on a robot with ROS 2 already installed:

```bash
python3 -m venv --system-site-packages ~/lox               # the option lets it find ROS 2's own Python packages
~/lox/bin/pip install lox-security==0.1.0 -c https://raw.githubusercontent.com/Extelligence-ai/lox-security/main/constraints/lox-security-0.1.0.txt
~/lox/bin/lox-command-watch who                            # in a shell where ROS 2 is sourced
~/lox/bin/lox-verify --help
```

**Install the add-on** on the computer where your AI assistant runs, with [uv](https://docs.astral.sh/uv/). This prepares it and shows what
it found; [its README](https://github.com/Extelligence-ai/lox-security/blob/main/bagel_addon/addon/README.md) has the line that connects it to the assistant:

```bash
# The folder is a copy of the robot's Lox folder; it may still be empty.
uvx --constraints https://raw.githubusercontent.com/Extelligence-ai/lox-security/main/constraints/lox-bagel-0.1.0.txt lox-bagel@0.1.0 --lox-dir /var/log/lox --check
```

The two lists in [constraints](https://github.com/Extelligence-ai/lox-security/tree/main/constraints) hold the exact versions of the
other packages that this version was tested with, on Python 3.10, 3.11 and 3.12. Without them, pip and uv take the newest ones that
the package allows, which we may not have tested. To use the list in the assistant's line too, download it and give
`--constraints` its full path, so that the assistant can start without a network. ROS 2's own packages are not in the lists.

Everything below runs from a copy of this repository.

**Who can move this robot right now?** Reads only; installs nothing. On the robot, or a Linux machine on its network, with Docker:

```bash
cd command_watch/robot
docker run --rm --network host -e ROS_DOMAIN_ID -v "$PWD":/lox:ro -w /lox ros:jazzy-ros-core python3 -m lox_command_watch who
```

To keep watching, approve a list first: see [Command Watch](https://github.com/Extelligence-ai/lox-security/blob/main/command_watch/robot/README.md).

`lox-sign`, which signs releases, is kept out of the robot's package so that robots never hold signing code. Run it from this
folder, on the owner's computer: `uv run lox-sign --help`.

**No robot at hand?** These run a simulated one, on this machine only, and remove what they start:

```bash
command_watch/robot/demo/run.sh                                  # an unapproved program drives the robot, and is reported
(cd release_proof && uv run python demo/demo.py)                 # a model and a container are swapped, and both are caught
(cd bagel_addon/addon && uv run python demo/demo.py)             # an assistant's questions, answered through Bagel
```

They need Docker with Compose and uv. The Release Proof demo also needs `docker pull registry:2`.

## Tests

```bash
docker run --rm -v "$PWD/command_watch/robot":/lox:ro -w /lox -e PYTHONDONTWRITEBYTECODE=1 ros:jazzy-ros-core python3 -m pytest -p no:cacheprovider -q tests
uv run pytest -q                                  # Release Proof
(cd bagel_addon/addon && uv run pytest -q)
```

## Licence

Apache-2.0: [LICENSE](https://github.com/Extelligence-ai/lox-security/blob/main/LICENSE), [NOTICE](https://github.com/Extelligence-ai/lox-security/blob/main/NOTICE). Dependencies keep their own licences: [THIRD_PARTY_NOTICES.md](https://github.com/Extelligence-ai/lox-security/blob/main/THIRD_PARTY_NOTICES.md).
Report security problems as [SECURITY.md](https://github.com/Extelligence-ai/lox-security/blob/main/SECURITY.md) says. To help, see [CONTRIBUTING.md](https://github.com/Extelligence-ai/lox-security/blob/main/CONTRIBUTING.md).
