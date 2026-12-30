"""Looks at the files and containers that are actually on the robot. Never changes them."""

import hashlib
import json
import os
import stat
import subprocess
import tarfile
from dataclasses import dataclass
from pathlib import Path

CHUNK = 4 * 1024 * 1024


@dataclass(frozen=True)
class ContainerPath:
    """A directory as seen inside a container, such as a mounted model volume."""

    container: str
    path: str


def _sha256(source) -> str:
    sha, buffer = hashlib.sha256(), memoryview(bytearray(CHUNK))
    while count := source.readinto(buffer):
        sha.update(buffer[:count])
    return sha.hexdigest()


def list_directory(root: Path, wanted: dict | None = None):
    """Yield (path, size, sha256). size None means not a regular file.

    With wanted, only files of the expected size are hashed; the rest get sha256 None.
    """

    def fail(error):
        raise error

    root = Path(root)
    for folder, folders, names in os.walk(root, onerror=fail):
        links = [name for name in folders if os.path.islink(os.path.join(folder, name))]
        for name in names + links:
            full = os.path.join(folder, name)
            path = os.path.relpath(full, root).replace(os.sep, "/")
            if not stat.S_ISREG(os.lstat(full).st_mode):
                yield path, None, None
                continue
            with os.fdopen(os.open(full, os.O_RDONLY | os.O_NOFOLLOW), "rb", buffering=0) as source:
                size = os.fstat(source.fileno()).st_size
                match = wanted is None or (path in wanted and size == wanted[path][0])
                yield path, size, _sha256(source) if match else None


def _container(source: ContainerPath, wanted: dict):
    process = subprocess.Popen(
        ["docker", "cp", f"{source.container}:{source.path}/.", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
    )
    try:
        with tarfile.open(fileobj=process.stdout, mode="r|", bufsize=CHUNK) as archive:
            for member in archive:
                path = member.name.removeprefix("./").strip("/")
                if member.isdir():
                    continue
                if not member.isfile():
                    yield path, None, None
                    continue
                match = path in wanted and member.size == wanted[path][0]
                yield path, member.size, _sha256(archive.extractfile(member)) if match else None
        if process.wait(timeout=30):
            raise OSError("docker cp failed")
    except tarfile.TarError as error:
        raise OSError(f"cannot read {source.path} in container {source.container}") from error
    finally:
        process.kill()
        process.stdout.close()
        process.wait()


def compare_files(source, wanted: dict):
    """Yield (code, path, expected, observed, message) for every difference."""
    seen = set()
    listing = _container if isinstance(source, ContainerPath) else list_directory
    for path, size, sha in listing(source, wanted):
        seen.add(path)
        if size is None:
            yield (
                "file-not-regular",
                path,
                "regular file",
                "link or special file",
                "Links and special files are not allowed among approved files.",
            )
        elif path not in wanted:
            yield "file-unexpected", path, None, f"{size} bytes", "This file is not in the release."
        elif size != wanted[path][0]:
            yield (
                "file-altered",
                path,
                f"{wanted[path][0]} bytes",
                f"{size} bytes",
                "The file is not the approved size.",
            )
        elif sha != wanted[path][1]:
            yield (
                "file-altered",
                path,
                "sha256:" + wanted[path][1],
                "sha256:" + sha,
                "The file content is not what was approved.",
            )
    for path in sorted(set(wanted) - seen):
        yield "file-missing", path, "sha256:" + wanted[path][1], None, "An approved file is missing."


class Docker:
    """Read-only questions to the local Docker engine."""

    def _run(self, *args) -> str:
        try:
            result = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise RuntimeError(f"docker {args[0]} did not run") from error
        if result.returncode:
            raise RuntimeError(f"docker {' '.join(args[:2])} failed")
        return result.stdout

    def has_image(self, image: str) -> bool:
        self._run("version", "--format", "{{.Server.Version}}")  # Tell "absent" from "engine down".
        try:
            self._run("image", "inspect", image)
            return True
        except RuntimeError:
            return False

    def containers(self, label: str | None = None) -> tuple:
        """Return (running containers with this label, how many others are running)."""
        for attempt in range(3):
            everything = self._run("ps", "--no-trunc", "--quiet").split()
            names = everything
            if label:
                scoped = self._run("ps", "--no-trunc", "--quiet", "--filter", "label=" + label).split()
                names = [name for name in everything if name in scoped]
            try:
                return (self._describe(names) if names else []), len(everything) - len(names)
            except RuntimeError:  # One may have exited between the two calls; list again.
                if attempt == 2:
                    raise

    def container(self, name: str) -> dict:
        return self._describe([name])[0]

    def _images(self, ids: list) -> dict:
        try:
            return dict(zip(ids, json.loads(self._run("image", "inspect", *ids)), strict=False))
        except RuntimeError:
            if len(ids) == 1:
                return {}  # Image record deleted: nothing proves what this is, so it cannot match.
            return {key: value for one in ids for key, value in self._images([one]).items()}

    def _describe(self, names: list) -> list:
        """Two engine calls, however many containers there are."""
        found = json.loads(self._run("container", "inspect", *names))
        images = self._images(sorted({info["Image"] for info in found}))
        described = []
        for info in found:
            image = images.get(info["Image"], {})
            config = image.get("Config") or {}
            described.append(
                {
                    "name": info["Name"].lstrip("/"),
                    "image": info["Config"]["Image"],
                    "digests": [ref.split("@")[1] for ref in image.get("RepoDigests") or []],
                    "command": [info["Path"], *info["Args"]],
                    "image_command": [*(config.get("Entrypoint") or []), *(config.get("Cmd") or [])],
                    "labels": info["Config"].get("Labels") or {},
                }
            )
        return described


def _wanted_command(entry: dict, container: dict) -> list:
    return entry.get("command", container["image_command"])


def compare_containers(running: list, approved: list, *, require_all: bool = True):
    """Match running containers one-to-one with approved entries; yield every difference."""
    waiting, unmatched = list(approved), []
    for container in running:
        entry = next(
            (
                e
                for e in waiting
                if e["image"].split("@")[1] in container["digests"]
                and _wanted_command(e, container) == container["command"]
            ),
            None,
        )
        if entry:
            waiting.remove(entry)
        else:
            unmatched.append(container)
    for container in unmatched:
        same = [e for e in approved if e["image"].split("@")[1] in container["digests"]]
        entry = next((e for e in same if e in waiting), None)
        observed = container["digests"] or container["image"]
        if not same:
            yield (
                "container-not-approved",
                container["name"],
                None,
                observed,
                "This container's image is not in the approved release.",
            )
        elif entry:
            waiting.remove(entry)
            yield (
                "container-command-changed",
                container["name"],
                _wanted_command(entry, container),
                container["command"],
                "Approved image, but started with a different command.",
            )
        else:
            yield (
                "container-duplicate",
                container["name"],
                None,
                observed,
                "More copies of this approved image are running than the release lists.",
            )
    if require_all:
        for entry in waiting:
            yield (
                "container-not-running",
                entry["name"],
                entry["image"],
                None,
                "An approved container is not running.",
            )
