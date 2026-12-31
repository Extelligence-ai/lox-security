# lox-verify: the robot side of Release Proof

Part of the `lox-security` package. Checks, on the robot and without a network, that it runs only the software and models its owner approved.
It holds public keys only and contains no signing code.

    lox-verify init   --state /var/lib/lox --root 1.root.json --robot robot-1 --fleet warehouse
    lox-verify verify BUNDLE --state /var/lib/lox --files /opt/models --accept
    lox-verify check  --state /var/lib/lox --files /opt/models --findings /var/log/lox/findings.jsonl

`verify` answers "may this release be used?" and `check` answers "is it what is running now?". Exit code 0 is
pass, 1 is fail or findings, 2 is wrong usage. `check` only reports; run it from a timer.
Add `--json` when a program reads the result.

- **Bundle:** a directory with `release.json` and any newer `N.root.json`.
- **First install:** `init` trusts the root file it is given, so deliver that one over a trusted path.
- **Files:** `--files DIR`, or `--files-in CONTAINER:/path` to read them as the container sees them. The
  directory must hold exactly the approved files.
- **Before starting a container:** create it, then run `verify --candidate NAME` to check its image, command
  and mounted files, then start it.
- **Bagel:** `check --bagel-state RUNTIME.JSON` finds the active container's mounted model. It reads a file written by
  Bagel's application worker, which is not in a Bagel release yet
  ([pull request 326](https://github.com/Extelligence-ai/bagel/pull/326)).
- **Settings** in `robot.json`, edited only by the operator: `container_label` limits the container check to
  containers carrying that label (the others are counted, not checked); `require_trusted_clock` turns a clock
  warning into a failure.

**Limit:** someone with full control of the robot can fake the running check. Preventing that needs
hardware-backed proof, which this version does not have. The check needs access to the container engine, which
on most systems is as powerful as root, so run it as its own service.

The findings and the JSON result are described in [docs/findings.md](docs/findings.md).

## Dependencies

| Package | Licence | Use |
|---|---|---|
| `tuf` 7 | Apache-2.0 OR MIT | Release and root metadata, signature thresholds |
| `securesystemslib` 1 | MIT | Signature verification |
| `cryptography` 51 (48 on Intel Macs) | Apache-2.0 OR BSD-3-Clause | Ed25519; bundles OpenSSL (Apache-2.0) |
| `cffi` 2, `pycparser` 3 | MIT-0; BSD-3-Clause | Needed by `cryptography` |
| `typing-extensions` 4 | PSF-2.0 | Needed by `cryptography` on Python 3.10 only |
| `urllib3` 2 | MIT | Needed by `tuf`; not used here |

The Docker command-line tool is called when containers are checked. Tests use `pytest` (MIT).
