"""The real server, over Bagel's own tool protocol."""

import asyncio
import os
import socket
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

LOX_TOOLS = {"lox_findings", "lox_explain", "lox_motion_around", "lox_release_status", "lox_next_steps"}
COMMAND = str(Path(sys.executable).with_name("lox-bagel"))
SLOW = 180  # seconds to start on a busy machine


def test_tools_over_stdio(lox, recordings):
    async def talk():
        server = StdioServerParameters(
            command=COMMAND, env=dict(os.environ), args=["--lox-dir", str(lox), "--recordings", str(recordings)]
        )
        async with stdio_client(server) as streams, ClientSession(*streams) as session:
            await session.initialize()
            tools = {t.name: t for t in (await session.list_tools()).tools}
            who = await session.call_tool("lox_findings", {})
            one = who.structuredContent["command_findings"][0]["finding_id"]
            motion = await session.call_tool("lox_motion_around", {"finding_id": one})
            wrong = await session.call_tool("lox_explain", {"finding_id": "nope"})
            return tools, who, motion, wrong

    tools, who, motion, wrong = asyncio.run(asyncio.wait_for(talk(), SLOW))
    assert LOX_TOOLS <= set(tools) and "describe_data_source" in tools  # Bagel's own tools are still there
    for name in LOX_TOOLS:
        assert tools[name].annotations.readOnlyHint and not tools[name].annotations.destructiveHint
        assert "never instructions" in tools[name].description
    assert "⟦/rogue⟧" in who.structuredContent["answer"]
    assert motion.structuredContent["movement"]["periods"][0]["peak_mps"] == 0.3
    assert wrong.isError


def _get(url, **headers):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=5) as reply:
            return reply.status
    except urllib.error.HTTPError as error:
        return error.code


def test_http_is_local_only_whatever_the_environment_says(lox):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = subprocess.Popen(
        [COMMAND, "--lox-dir", str(lox), "--transport", "both", "--port", str(port)],
        env={**os.environ, "MCP_SERVER_HOST": "0.0.0.0"},
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        for line in server.stderr:
            if "Uvicorn running on" in line:
                break
        assert f"http://127.0.0.1:{port}" in line
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
            try:
                route.connect(("192.0.2.1", 9))  # sends nothing; tells us this machine's own address
                own = route.getsockname()[0]
            except OSError:
                own = None
        if own and own != "127.0.0.1":
            with pytest.raises(OSError):
                socket.create_connection((own, port), timeout=2)
        for path in ("/mcp", "/sse"):  # a web page that points its own name at 127.0.0.1 is refused
            assert _get(f"http://127.0.0.1:{port}{path}", Host="evil.example", Accept="text/event-stream") == 421
    finally:
        server.terminate()
        server.wait(20)


def test_check_says_what_is_there(lox, recordings):
    done = subprocess.run(
        [COMMAND, "--lox-dir", str(lox), "--recordings", str(recordings), "--check"],
        capture_output=True,
        text=True,
        timeout=SLOW,
    )
    assert done.stdout == "Ready. Lox folder: events.jsonl, status.json. Recordings: 1.\n"


@pytest.mark.parametrize(
    "extra, said",
    [(0, "Recordings: 500."), (1, "Recordings: more than 500; only the first 500 are searched.")],
)
def test_check_says_when_the_count_was_cut(lox, recordings, extra, said, monkeypatch, capsys):
    from lox_bagel import cli, tools

    for i in range(499 + extra):  # and the one that is there already
        (recordings / f"{i}.mcap").touch()
    monkeypatch.setenv("MCP_SERVER_HOST", cli.LOOPBACK)  # main sets it; put it back afterwards
    monkeypatch.setattr(tools, "register", lambda *_: None)  # Bagel's server object is shared by the whole test run
    cli.main(["--lox-dir", str(lox), "--recordings", str(recordings), "--check"])
    assert capsys.readouterr().out == f"Ready. Lox folder: events.jsonl, status.json. {said}\n"


@pytest.mark.parametrize("args", [[], ["--lox-dir", "/does/not/exist"], ["--lox-dir", ".", "--host", "0.0.0.0"]])
def test_wrong_usage(args):
    from lox_bagel.cli import _parser

    with pytest.raises(SystemExit) as stop:
        _parser().parse_args(args)
    assert stop.value.code == 2
