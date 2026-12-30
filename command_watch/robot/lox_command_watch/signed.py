"""The approved list as a file of the release that the robot accepted with `lox-verify verify --accept`."""

from __future__ import annotations

import hashlib
import pathlib

import yaml

from .policy import PolicyError, parse_policy

PATH = "command-watch/approved.yaml"  # its name among the release's files
# The list is still what the owner signed. Refusing it would leave nobody watching, so this only degrades.
_STALE = ("release-expired", "root-expired", "clock-untrusted")


def load_signed(path, state, now=None):
    """(policy, {"release_id", "sequence", "sha256"}, warnings). Raises PolicyError unless the owner signed this file."""
    try:
        from lox_release_proof.store import Store
        from lox_release_proof.verify import accepted
    except ImportError as exc:
        raise PolicyError(f"a signed list needs the whole lox-security package: {exc}") from exc
    try:
        data = pathlib.Path(path).read_bytes()
    except OSError as exc:
        raise PolicyError(f"cannot read {path}: {exc.strerror}") from exc
    result = accepted(Store(state), now)
    release, stale = result.release, [f for f in result.findings if f["code"] in _STALE]
    for f in result.findings:
        if f not in stale:
            raise PolicyError(f"the release this robot accepted cannot be trusted ({f['code']}): {f['message']}")
    if PATH not in release.files:
        raise PolicyError(f"release {release.release_id} has no file {PATH}, so there is no signed list")
    digest = hashlib.sha256(data).hexdigest()
    if (len(data), digest) != tuple(release.files[PATH]):
        raise PolicyError(f"{path} is not the list that was signed in release {release.release_id}")
    try:  # the bytes that were checked, not the file again
        policy = parse_policy(yaml.safe_load(data.decode()))
    except (UnicodeDecodeError, yaml.YAMLError) as exc:
        raise PolicyError(f"cannot read {path}: {exc}") from exc
    signed = {"release_id": release.release_id, "sequence": release.sequence, "sha256": digest}
    return policy, signed, [f"{f['code']}: {f['message']}" for f in stale]
