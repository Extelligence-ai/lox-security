# Release Proof

Checks that a robot runs exactly the software and models its owner approved. The owner signs a release; the
robot verifies it offline before use, then compares what is running with it and reports any difference.

- [DESIGN.md](DESIGN.md): threat model, what is and is not caught, main choices
- [KEYS.md](KEYS.md): key setup, rotation, and what to do when a key is lost
- [robot/](robot/README.md): `lox-verify`, the robot-side package, usable on its own; [findings format](robot/docs/findings.md)
- `owner/`: `lox-sign`, the signing command, a package of its own so that robots never get signing code

**Limit:** someone with full control of the robot can fake the running check. Stopping that needs
hardware-backed proof, which this version does not have.

## Try it

Needs `uv` and Docker with the `registry:2` image. Everything stays on this machine and is removed afterwards.

    cd release_proof
    uv run python demo/demo.py      # sign, verify, swap a model and a container, show both caught
    uv run pytest                   # Docker tests skip themselves if Docker is unavailable
    uv run python demo/bench.py 4   # time a 4 GiB model file

## Command Watch's approved list

Put the list into the release's files as `command-watch/approved.yaml`, and Command Watch can be told to accept only that one:
[how](../command_watch/robot/README.md#signed-list).

## Containers started with their own command

If a container is started with a command that is not the image's own (such as `command:` in a compose file), sign that
too, as entrypoint and arguments together. Otherwise the running check reports `container-command-changed`. To see it:
`docker inspect -f '{{json .Path}} {{json .Args}}' CONTAINER`.

    lox-sign release ... --container app=IMAGE@sha256:... --container-command 'app=["/entry.sh","watch"]'

On Intel Macs the lock file keeps `cryptography` at version 48, the last with a ready-made build for them.

## Verification time

One 4 GiB file, Apple silicon Mac (12 CPUs), SHA-256 on one core. The machine was very busy (load average 135),
so the wall times are pessimistic; the CPU times are the better guide. Not measured on robot hardware.

| | Wall | CPU | Peak memory |
|---|---|---|---|
| Release only, no files | 0.08 s | 0.07 s | 32 MiB |
| 4 GiB, first read from disk | 9.8 s | 2.5 s | 33 MiB |
| 4 GiB, already in memory (two runs) | 11.4 s, 11.2 s | 2.3 s, 2.3 s | 33 MiB |

The running check hashes the files again each time, so choose its interval, and a low process priority, with
model size in mind.
