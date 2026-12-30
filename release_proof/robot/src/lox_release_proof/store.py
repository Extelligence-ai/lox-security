"""The robot's local trust state: trusted roots, accepted release, rollback floor, clock floor.

robot.json is written once and edited only by the operator. state.json is replaced
atomically as a whole, so a power cut leaves either the old or the new state.
"""

import fcntl
import json
import os
from contextlib import contextmanager
from pathlib import Path

from tuf.api.metadata import Metadata, Root

SCHEMA = "lox.state.v1"


class StateError(Exception):
    """Local trust state is missing or damaged. Always treated as a failure."""


def _write(path: Path, value: dict) -> None:
    temporary = path.with_suffix(".tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as out:
        json.dump(value, out)
        out.flush()
        os.fsync(out.fileno())
    os.replace(temporary, path)
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.state_path = self.path / "state.json"
        self.config_path = self.path / "robot.json"

    def load(self) -> dict:
        try:
            state = json.loads(self.state_path.read_text())
            if state["schema"] != SCHEMA or not state["roots"] or type(state["sequence"]) is not int:
                raise ValueError("unexpected content")
            state["accepted"], state["signed_sha256"], state["last_seen"], state["signed_time"]
            return state
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise StateError(f"cannot read {self.state_path}: {error}") from error

    def config(self) -> dict:
        try:
            config = json.loads(self.config_path.read_text())
            if not isinstance(config["robot_id"], str) or not isinstance(config["fleets"], list):
                raise ValueError("robot_id and fleets are required")
            unknown = set(config) - {"robot_id", "fleets", "container_label", "require_trusted_clock"}
            if unknown:  # A mistyped setting must not silently weaken a check.
                raise ValueError(f"unknown settings {sorted(unknown)}")
            return config
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise StateError(f"cannot read {self.config_path}: {error}") from error

    @contextmanager
    def transaction(self):
        """Load, let the caller change, then save. One process at a time."""
        try:
            lock = open(self.path / "lock", "w")  # noqa: SIM115
        except OSError as error:
            raise StateError(f"cannot lock {self.path}: {error}") from error
        with lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            state = self.load()
            before = json.dumps(state)
            yield state
            if json.dumps(state) != before:
                _write(self.state_path, state)

    def reset_clock(self) -> None:
        """Forget the last clock reading, after a wrong forward jump has been fixed."""
        with self.transaction() as state:
            state["last_seen"] = None


def init(path, root: bytes, robot_id: str, fleets: list) -> Store:
    """Provision a robot. The root file must arrive over a trusted path (first install)."""
    store = Store(path)
    metadata = Metadata.from_bytes(root)
    if not isinstance(metadata.signed, Root):
        raise ValueError("not a root file")
    metadata.signed.verify_delegate("root", metadata.signed_bytes, metadata.signatures)
    store.path.mkdir(parents=True, exist_ok=True, mode=0o700)
    if store.state_path.exists() or store.config_path.exists():
        raise FileExistsError(f"{path} is already initialised")
    _write(store.config_path, {"robot_id": robot_id, "fleets": list(fleets)})
    _write(
        store.state_path,
        {
            "schema": SCHEMA,
            "roots": [metadata.to_dict()],
            "accepted": None,
            "sequence": 0,
            "signed_sha256": None,
            "signed_time": None,
            "last_seen": None,
        },
    )
    return store
