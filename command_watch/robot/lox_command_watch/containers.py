"""Asks the local Docker engine which container has an address, and what it is. Only reads.

The engine's socket gives full control of the machine to whoever can use it. Lox sends GET requests only, but the engine
cannot limit it to that; a proxy in between can (see README.md).
"""

from __future__ import annotations

import http.client
import json
import os
import socket
import time

TIMEOUT_S = 2.0
PAUSE_S = 10.0  # after a failure, so that a stuck engine does not hold up the other look-ups


class _Unix(http.client.HTTPConnection):
    def __init__(self, path):
        super().__init__("localhost", timeout=TIMEOUT_S)
        self.path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(TIMEOUT_S)
        self.sock.connect(self.path)


class Docker:
    def __init__(self, environ=os.environ):
        self.host = environ.get("DOCKER_HOST") or "unix:///var/run/docker.sock"
        self.error, self.retry_at, self.images = None, 0.0, {}
        try:
            from lox_release_proof.content import describe

            self.describe = describe
            self._get("/containers/json?limit=1")
        except ImportError:
            self.error, self.retry_at = "Lox's Release Proof is not installed beside it", float("inf")
        except (OSError, ValueError, http.client.HTTPException) as exc:
            self._failed(exc)

    def _failed(self, exc):
        self.error = (
            f"no answer from Docker at {self.host}: {getattr(exc, 'strerror', None) or exc or type(exc).__name__}"
        )
        self.retry_at = time.monotonic() + PAUSE_S

    def _get(self, path):
        kind, _, where = self.host.partition("://")
        if kind == "unix":
            link = _Unix(where)
        elif kind == "tcp":
            link = http.client.HTTPConnection(where, timeout=TIMEOUT_S)
        else:
            raise ValueError("DOCKER_HOST must be unix:// or tcp://")
        try:
            link.request("GET", path)
            answer = link.getresponse()
            body = answer.read()
            if answer.status == 404:
                return None  # it has just been removed
            if answer.status != 200:
                raise ValueError(f"it said {answer.status}")
            return json.loads(body)
        finally:
            link.close()

    def _ask(self, question):
        if time.monotonic() < self.retry_at:
            return None
        try:
            found = question()
            self.error = None
            return found
        except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException) as exc:
            self._failed(exc)
            return None

    def at(self, address):
        """The ID of the running container with this address, or None if there is none or more than one can use it."""

        def question():
            running = self._get("/containers/json") or []
            own = [
                c["Id"]
                for c in running
                if any(n.get("IPAddress") == address for n in (c["NetworkSettings"].get("Networks") or {}).values())
            ]
            sharing = [c for c in running if c["HostConfig"]["NetworkMode"] in {f"container:{i}" for i in own}]
            return own[0] if len(own) == 1 and not sharing else None

        return self._ask(question)

    def about(self, container):
        """{"name", "images", "compose"} for a container ID, or None."""

        def question():
            info = self._get(f"/containers/{container}/json")
            if info is None:
                return None
            image = info["Image"]
            if image not in self.images:
                self.images = {**dict(list(self.images.items())[-99:]), image: self._get(f"/images/{image}/json") or {}}
            found = self.describe(info, self.images[image])
            project, service = (found["labels"].get(f"com.docker.compose.{x}") for x in ("project", "service"))
            if found["labels"].get("com.docker.compose.oneoff") == "True":  # `docker compose run`
                service = f"{service} (one-off)"
            return {
                "name": found["name"],
                # The registry's digests, which are also in a signed release, then the engine's own ID for local images.
                "images": tuple(dict.fromkeys([*found["digests"], image])),
                "compose": f"{project}/{service}" if project and service else None,
            }

        return self._ask(question)
