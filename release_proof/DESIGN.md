# Release Proof: design

**Question it answers:** is this robot running exactly the software and models its owner approved?

**User:** an engineer shipping containers and model files to a robot fleet.

## Shape

| Part | Runs where | Holds private keys |
|---|---|---|
| `owner/` (`lox-sign`) | Owner's signing machine | Yes, encrypted at rest |
| `robot/` (`lox-verify`) | Robot | Never; contains no signing code |

The owner signs a release listing image digests and file hashes. The robot verifies it offline before use,
records it as the approved release, and later compares what is running with it. The running check only
reports. It never stops software.

## Signing choice: TUF metadata

| Option | Offline | Expiry, rollback, key rotation | Verdict |
|---|---|---|---|
| Sigstore / cosign | Possible with bundles or a fixed key, but keyless trust roots need refreshing | Not covered for a release on a robot; we would design them | Strong for public build provenance, wrong centre of gravity here |
| Ed25519 in a DSSE envelope | Yes | Not covered; we would design them | Smallest, but home-made rotation and revocation is where such designs fail |
| **TUF metadata (`python-tuf`)** | Yes, metadata is plain signed files | Specified: versions, expiry, thresholds, cross-signed root rotation | **Chosen** |

Signatures are Ed25519 through `securesystemslib` and `cryptography`. We use two TUF roles: `root` (which
keys count) and `targets` (the release). Containers, target robots and release ID go in one extra signed
field, `x-lox`, which TUF permits. We leave out `timestamp` and `snapshot`: they prove freshness against a
live repository, which an offline robot cannot reach. So this is a TUF profile, not a full TUF client.

## Threat model

Attacker may: change files on the robot or in transit, alter or replay release files, hold a revoked key,
deliver a release meant for another robot, or change the clock. Attacker does not hold a currently trusted
key, and does not control the robot's root account.

| Caught | How |
|---|---|
| Altered, missing or extra model/config file | Length, SHA-256, and a full listing of the artifact directory |
| Altered release | Signature over the whole release |
| Wrong or revoked key | Current root lists the only accepted keys |
| Wrong robot | Robot ID or fleet must be listed |
| Rollback | Highest accepted sequence is stored; lower is refused, as is a different release with the same number |
| Expired release | Signed expiry against the clock rules below |
| Swapped, extra, missing container, or a changed start command | Running check against approved digests |

**Not caught:**

- **Someone with full control of the robot can fake the running check** (replace the checker, its state, or
  the container engine's answers). Only hardware-backed proof (measured boot plus TPM attestation to another
  machine) addresses that, and this version has none.
- Changes made inside a running container's writable layer or memory, or through its environment, mounts or
  privileges. Run containers read-only.
- A file changed between the check and its use. Mount models read-only.
- Software outside containers, and containers outside the configured scope (the check reports how many it skipped).
- A robot that has not yet received a revocation. It keeps trusting the old key until the new root arrives.
- Whether an approved release is good or safe.

## Decisions

- **Release number:** `sequence` is an integer that must rise. `version` is only a label. To go back on
  purpose, sign the old contents again with a higher sequence.
- **Verify and accept are separate.** Accepting moves the rollback floor, so a release that fails its health
  check can be abandoned without locking out the previous one.
- **Offline expiry:** an expired release is refused before use. If the accepted release expires while in use,
  the running check reports it and nothing is stopped. Choose an expiry longer than the longest time offline.
- **Untrusted clock:** time used is the latest of the system clock, the last time this robot saw, and the
  signed creation time of the release. Turning the clock back therefore cannot revive a release that this robot
  already saw expire. If the clock is behind that point we warn, because expiry cannot be fully judged; set
  `require_trusted_clock` to refuse instead. A clock that jumps forward fails closed; `lox-verify reset-clock`
  recovers once it is fixed. On a robot whose clock never advances, expiry is not enforceable; the rollback
  check still is.
- **The signing machine's clock must be right.** Robots treat a signed creation time as proven, so accepting a
  release dated far in the future makes later ones look expired until the robot is provisioned again.
- **Everything is strict:** unlisted files and symlinks under the artifact directory are failures.
- **If the check cannot look** (container engine down, unreadable file), that is a finding, never a pass.
