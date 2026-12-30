"""The Docker client against a stand-in engine on a real socket."""

import json
import pathlib
import socketserver
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler

import pytest
from lox_command_watch.containers import Docker

sys.path.append(str(pathlib.Path(__file__).parents[3] / "release_proof/robot/src"))
pytest.importorskip("lox_release_proof.content", reason="needs the release_proof folder beside this one")
A, B = "a" * 64, "b" * 64


def listed(container, address, mode="nav_default"):
    return {
        "Id": container,
        "HostConfig": {"NetworkMode": mode},
        "NetworkSettings": {"Networks": {"n": {"IPAddress": address}}},
    }


def record(labels):
    return {
        "Name": "/nav-ctl-1",
        "Image": "sha256:11",
        "Path": "/nav",
        "Args": ["-x"],
        "Config": {"Image": "nav:1", "Labels": labels},
    }


COMPOSE = {"com.docker.compose.project": "nav", "com.docker.compose.service": "ctl"}


@pytest.fixture
def engine():
    answers = {
        "/containers/json?limit=1": [],
        "/containers/json": [listed(A, "172.18.0.3"), listed(B, "172.18.0.4")],
        f"/containers/{A}/json": record(COMPOSE),
        f"/containers/{B}/json": record({}),
        "/images/sha256:11/json": {"RepoDigests": ["nav@sha256:22"]},
    }
    asked = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            answer = answers.get(self.path)
            self.send_response(200 if answer is not None else 404)
            self.end_headers()
            self.wfile.write(json.dumps(answer).encode())

        def log_message(self, *args):
            pass

        def address_string(self):
            return ""

    with tempfile.TemporaryDirectory() as folder:  # short: a socket's path has a limit
        path = f"{folder}/s"
        with socketserver.ThreadingUnixStreamServer(path, Handler) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            docker = Docker({"DOCKER_HOST": f"unix://{path}"})
            docker.answers, docker.asked = answers, asked
            yield docker
            server.shutdown()


def test_finds_a_container_by_address_and_describes_it(engine):
    assert engine.error is None and engine.at("172.18.0.3") == A and engine.at("172.18.0.9") is None
    assert engine.about(A) == {"name": "nav-ctl-1", "images": ("sha256:22", "sha256:11"), "compose": "nav/ctl"}
    assert engine.about(B)["compose"] is None
    assert engine.about("c" * 64) is None and engine.error is None  # gone, which is not a failure
    assert engine.asked.count("/images/sha256:11/json") == 1


def test_an_address_that_several_containers_share_names_none_of_them(engine):
    engine.answers["/containers/json"].append(listed(B, "", f"container:{A}"))
    assert engine.at("172.18.0.3") is None and engine.at("172.18.0.4") == B


def test_an_engine_that_cannot_be_asked_is_said_so_and_left_alone_for_a_while(engine):
    engine.answers["/containers/json"] = {"message": "odd"}
    assert engine.at("172.18.0.3") is None and "no answer from Docker" in engine.error
    asked = len(engine.asked)
    assert engine.about(A) is None and len(engine.asked) == asked
    for host in ("unix:///no/such", "ssh://x", "tcp://127.0.0.1:1"):
        assert "no answer from Docker at" in Docker({"DOCKER_HOST": host}).error
