"""Decides whether a release is genuine, current and meant for this robot.

All signature checks are python-tuf's. This module only orders them and explains failures.
"""

import hashlib
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tuf.api.exceptions import RepositoryError
from tuf.api.metadata import Metadata, Root, Targets

from . import release as contract

MAX_BYTES = 10 * 1024 * 1024
CLOCK_SKEW = timedelta(minutes=5)


class Problem(Exception):
    """One reason a release is not trusted."""

    def __init__(self, code, message, subject="release", expected=None, observed=None):
        super().__init__(message)
        self.code, self.message, self.subject = code, message, subject
        self.expected, self.observed = expected, observed


def _read(path: Path) -> bytes:
    with path.open("rb") as source:
        data = source.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError(f"{path.name} is too large")
    return data


def read_release(bundle: Path) -> Metadata:
    try:
        metadata = Metadata.from_bytes(_read(Path(bundle) / "release.json"))
        if not isinstance(metadata.signed, Targets):
            raise ValueError("release.json is not a release")
        return metadata
    except (OSError, ValueError, RepositoryError) as error:
        raise Problem("release-unreadable", f"Cannot read the release: {error}") from error


def roots(state: dict) -> list:
    """Load the trusted roots, rechecking every link in the stored chain."""
    try:
        chain = [from_state(raw) for raw in state["roots"]]
        for old, new in zip(chain[:1] + chain, chain, strict=False):
            _check_root(old, new)
        return chain
    except Exception as error:
        raise Problem("state-invalid", f"Stored root keys are damaged: {error}", "state") from error


def from_state(raw: dict) -> Metadata:
    return Metadata.from_dict(deepcopy(raw))  # python-tuf consumes the dictionary it parses.


def _check_root(old: Metadata, new: Metadata) -> None:
    if not isinstance(new.signed, Root):
        raise ValueError("not a root file")
    old.signed.verify_delegate("root", new.signed_bytes, new.signatures)
    new.signed.verify_delegate("root", new.signed_bytes, new.signatures)


def advance_roots(state: dict, bundle: Path) -> None:
    """Apply newer root files in order. Each must be signed by the root before it and by itself."""
    found = {}
    for path in Path(bundle).glob("*.root.json"):
        number = path.name.removesuffix(".root.json")
        if number.isdecimal():
            found[int(number)] = path
    current = roots(state)[-1]
    for number in sorted(found):
        if number <= current.signed.version:
            continue
        try:
            new = Metadata.from_bytes(_read(found[number]))
            _check_root(current, new)
            if new.signed.version != current.signed.version + 1 or new.signed.version != number:
                raise ValueError(f"expected root version {current.signed.version + 1}")
        except (OSError, ValueError, RepositoryError) as error:
            raise Problem("root-invalid", f"Refused new root keys: {error}", found[number].name) from error
        old_keys = set(current.signed.roles["targets"].keyids)
        if old_keys.isdisjoint(new.signed.roles["targets"].keyids):
            # Every earlier release is now unsigned, so none can be replayed. Clearing the
            # floor lets the owner recover from a stolen key that signed a huge sequence.
            state["sequence"], state["signed_sha256"] = 0, None
        state["roots"].append(new.to_dict())
        current = new


def check_signature(chain: list, metadata: Metadata) -> None:
    root = chain[-1].signed
    result = root.get_verification_result("targets", metadata.signed_bytes, metadata.signatures)
    if result:
        return
    claimed = set(metadata.signatures)
    allowed = set(root.roles["targets"].keyids)
    earlier = {key for old in chain[:-1] for key in old.signed.roles["targets"].keyids} - allowed
    if (claimed & allowed) - set(result.signed):
        raise Problem("release-altered", "The signature does not match: the release was changed after signing.")
    if result.signed:
        raise Problem(
            "signatures-missing",
            "The release needs more signatures.",
            expected=result.threshold,
            observed=len(result.signed),
        )
    if claimed & earlier:
        raise Problem(
            "key-revoked", "The release is signed by a key the owner has revoked.", observed=sorted(claimed & earlier)
        )
    raise Problem(
        "key-unknown",
        "The release is not signed by a key this robot trusts.",
        expected=sorted(allowed),
        observed=sorted(claimed),
    )


def _time(value):
    return datetime.strptime(value, contract.TIME).replace(tzinfo=timezone.utc) if value else None


def see_clock(state: dict, now: datetime) -> None:
    latest = max(filter(None, [now, _time(state["last_seen"])]))
    state["last_seen"] = latest.strftime(contract.TIME)


def signed_digest(metadata: Metadata) -> str:
    return hashlib.sha256(metadata.signed_bytes).hexdigest()


def check_floor(state: dict, metadata: Metadata) -> None:
    sequence = metadata.signed.version
    if sequence < state["sequence"]:
        raise Problem(
            "release-rollback",
            "This release is older than one this robot already accepted.",
            expected=f">= {state['sequence']}",
            observed=sequence,
        )
    if sequence == state["sequence"] and state["signed_sha256"] not in (None, signed_digest(metadata)):
        raise Problem(
            "release-conflict", "A different release with this sequence was already accepted.", observed=sequence
        )


def judge(state: dict, config: dict, metadata: Metadata, now: datetime):
    """Return (release, problems). Raises Problem when the content cannot be trusted at all."""
    chain = roots(state)
    check_signature(chain, metadata)
    try:
        release = contract.parse(metadata)
    except (ValueError, TypeError) as error:
        raise Problem("release-invalid", f"Signed, but not a valid release: {error}") from error
    problems = []

    def add(*args, **kw):
        problems.append(Problem(*args, **kw))

    floor = max(filter(None, [release.created, _time(state["signed_time"]), _time(state["last_seen"])]))
    if now < floor - CLOCK_SKEW:
        add(
            "clock-untrusted",
            "The robot clock is behind a time already proven to have passed, so expiry was judged from that time.",
            "clock",
            f">= {floor.strftime(contract.TIME)}",
            now.strftime(contract.TIME),
        )
    moment = max(now, floor)
    root = chain[-1].signed
    if moment >= root.expires:
        add(
            "root-expired",
            "The trusted root keys have expired; deliver a newer root file.",
            "root",
            f"before {root.expires.strftime(contract.TIME)}",
            moment.strftime(contract.TIME),
        )
    if config["robot_id"] not in release.robots and not set(config["fleets"]) & set(release.fleets):
        add(
            "wrong-target",
            "This release is not for this robot.",
            expected={"robots": release.robots, "fleets": release.fleets},
            observed={"robot_id": config["robot_id"], "fleets": config["fleets"]},
        )
    try:
        check_floor(state, metadata)
    except Problem as problem:
        problems.append(problem)
    if moment >= release.expires:
        add(
            "release-expired",
            "The release has expired.",
            expected=f"before {release.expires.strftime(contract.TIME)}",
            observed=moment.strftime(contract.TIME),
        )
    return release, problems
