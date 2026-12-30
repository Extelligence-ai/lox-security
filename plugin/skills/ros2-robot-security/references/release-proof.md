# Release Proof: set up, read and act

The owner signs a release on their own computer: files, such as models, and container images. The robot holds public keys only, checks the
release without a network, and later compares what is running with it.

## Not set up yet

1. **On the owner's computer:** make keys and sign a release with `lox-sign`. It is not in the robot's package, so that robots never
   hold signing code. Send the user to [Release Proof](https://github.com/Extelligence-ai/lox-security/blob/main/release_proof/README.md)
   and [KEYS.md](https://github.com/Extelligence-ai/lox-security/blob/main/release_proof/KEYS.md). Do not make keys on the robot.
2. **On the robot, once:** trust the owner's root file. Whoever controls that file controls what the robot accepts, so ask how it was
   delivered. The user runs this one:

   ```bash
   ~/lox/bin/lox-verify init --state /var/lib/lox --root 1.root.json --robot robot-1 --fleet warehouse
   ```

3. **For each release:** check the delivered folder, which holds `release.json` and any newer `N.root.json`. This one only decides:

   ```bash
   ~/lox/bin/lox-verify verify BUNDLE --state /var/lib/lox --files /opt/models
   ```

   After a `PASS`, show the release name and sequence. If the user approves it, they record it as the approved release themselves:

   ```bash
   ~/lox/bin/lox-verify verify BUNDLE --state /var/lib/lox --files /opt/models --accept
   ```

`--files` must point to a folder with exactly the approved files. To read them as a container sees them, use `--files-in CONTAINER:/path`
instead. `--candidate CONTAINER` also checks a container that was created but not started. `--manifest-only` skips files and images: its pass
says nothing about what is on the robot.

## Codes

| Code | Meaning | Next step |
|---|---|---|
| `file-altered`, `file-missing`, `file-unexpected`, `file-not-regular` | Files differ from the approved ones | Find out who changed them and when. Restore them from the signed release |
| `files-unreadable`, `files-not-checked` | Files could not be read, or no location was given | Tell the user which path it was. They correct it or run the check themselves. This is not a pass |
| `image-missing` | The approved image is not on the robot | Load it, then verify again |
| `container-not-approved`, `container-not-running` | Another image is running, or the approved one is not | Ask who started or stopped it. Compare `expected` with `observed` |
| `container-command-changed`, `container-duplicate` | Approved image with another start command, or too many copies | Often a start command in a compose file that was not signed; the owner signs it too |
| `engine-unavailable` | Docker did not answer | Ask the user whether Docker runs, and to run the check themselves if you have no access to it |
| `release-altered`, `release-unreadable`, `release-invalid` | The release was changed after signing, or is broken | Do not use it. Get it again from the owner |
| `key-unknown`, `key-revoked`, `signatures-missing` | Not signed by enough keys that are trusted now | Ask the owner. Do not work around it |
| `root-invalid`, `root-expired` | New root keys were refused, or the trusted ones have expired | The owner issues a new root file: see KEYS.md |
| `wrong-target` | The release is for other robots | Deliver the right one |
| `release-expired`, `release-rollback`, `release-conflict` | Too old, older than the accepted one, or the same sequence with other content | The owner signs a new release with a higher sequence |
| `clock-untrusted` | The robot's clock is behind a time that has already passed | Set the clock |
| `state-invalid`, `no-approved-release` | The trust state is missing or damaged, or nothing was accepted yet | Check `--state`; otherwise set it up as above |

An `error` means that the check failed; a `warning` does not. Do not delete the state folder or accept another release to make a finding go away.

## Regular checks

The user sets up a timer that runs `check`. It reads every file each time, so choose the interval with the size of the models in mind. Every run reports again
what is still wrong.

To let an assistant read the results through [Lox for Bagel](https://github.com/Extelligence-ai/lox-security/blob/main/bagel_addon/addon/README.md),
keep the printed result too. In 0.1.0 it is the only record of a pass:

```bash
~/lox/bin/lox-verify check --state /var/lib/lox --files /opt/models --findings lox-log/findings.jsonl > lox-log/release_check.txt
```

## What it does not see

- Changes in a running container's memory or writable layer, software outside containers, and a file changed between the check and its use.
- Someone with full control of the robot can fake the check. Stopping that needs hardware support, which Lox does not have.
- A robot that is offline keeps trusting a revoked key until it receives the new root file.
