"""What a signed release contains.

A release is a TUF "targets" metadata file. Files use the normal TUF target entries.
Everything TUF has no field for lives in one extra signed field, "x-lox".
"""

import re
from dataclasses import dataclass
from datetime import datetime, timezone

from tuf.api.metadata import Metadata, Targets

FIELD = "x-lox"
SCHEMA = "lox.release.v1"
TIME = "%Y-%m-%dT%H:%M:%SZ"
IMAGE = re.compile(r"[a-z0-9][a-zA-Z0-9._:/-]*@sha256:[a-f0-9]{64}")
REQUIRED = {"schema", "release_id", "version", "created", "robots", "fleets", "containers"}
OPTIONAL = {"source_digest"}


@dataclass(frozen=True)
class Release:
    release_id: str
    version: str
    sequence: int
    created: datetime
    expires: datetime
    robots: list
    fleets: list
    containers: list
    files: dict  # path -> (length, sha256)


def _text(value) -> bool:
    return isinstance(value, str) and 0 < len(value) <= 200 and value.isprintable()


def _texts(value) -> bool:
    return isinstance(value, list) and all(_text(item) for item in value)


def safe_path(path: str) -> bool:
    """Only plain relative paths, so a release cannot point outside the artifact directory."""
    return path.isprintable() and "\\" not in path and all(part not in ("", ".", "..") for part in path.split("/"))


def parse(metadata: Metadata) -> Release:
    """Validate release content strictly. Raises ValueError with the reason."""
    signed = metadata.signed
    if not isinstance(signed, Targets):
        raise ValueError("not a release")
    lox = signed.unrecognized_fields.get(FIELD)
    if (
        not isinstance(lox, dict)
        or REQUIRED - set(lox)
        or set(lox) - REQUIRED - OPTIONAL
        or set(signed.unrecognized_fields) != {FIELD}
        or signed.delegations
    ):
        raise ValueError("unexpected or missing release fields")
    if lox["schema"] != SCHEMA:
        raise ValueError(f"unsupported schema {lox['schema']!r}")
    if not _text(lox["release_id"]) or not _text(lox["version"]):
        raise ValueError("release_id and version must be short printable text")
    if not _texts(lox["robots"]) or not _texts(lox["fleets"]) or not lox["robots"] + lox["fleets"]:
        raise ValueError("list at least one target robot or fleet")
    if not isinstance(lox["created"], str):
        raise ValueError("created must be a UTC time")
    created = datetime.strptime(lox["created"], TIME).replace(tzinfo=timezone.utc)
    if created >= signed.expires:
        raise ValueError("release expires before it was created")
    if not isinstance(lox["containers"], list):
        raise ValueError("containers must be a list")
    for item in lox["containers"]:
        if (
            not isinstance(item, dict)
            or set(item) - {"name", "image", "command"}
            or not _text(item.get("name"))
            or not isinstance(item.get("image"), str)
            or not IMAGE.fullmatch(item["image"])
            or (
                "command" in item
                and not (
                    isinstance(item["command"], list)
                    and item["command"]
                    and all(isinstance(arg, str) for arg in item["command"])
                )
            )
        ):
            raise ValueError("each container needs a name and an image pinned with @sha256")
    names = [item["name"] for item in lox["containers"]]
    if len(names) != len(set(names)):
        raise ValueError("container names must be distinct")
    files = {}
    for path, target in signed.targets.items():
        if not safe_path(path) or "sha256" not in target.hashes:
            raise ValueError(f"unsafe path or missing sha256 for {path!r}")
        files[path] = (target.length, target.hashes["sha256"])
    if not files and not lox["containers"]:
        raise ValueError("release lists no containers and no files")
    return Release(
        lox["release_id"],
        lox["version"],
        signed.version,
        created,
        signed.expires,
        lox["robots"],
        lox["fleets"],
        lox["containers"],
        files,
    )
