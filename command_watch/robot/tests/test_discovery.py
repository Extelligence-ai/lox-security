"""Announcements as two DDS vendors really sent them (shortened), and packets that nobody should send."""

import struct

import pytest
from lox_command_watch import discovery
from lox_command_watch.discovery import MAX_PROGRAMS, Discovery, parse

FAST, CYCLONE = "010f32a71c00b05700000000", "0110a651ec60468d491e49d0"
WRITER = "00000000" + "000100c2"  # reader, writer


def packet(program, flags, body):
    data = bytes.fromhex(body)
    return b"RTPS\x02\x03\x01\x0f" + bytes.fromhex(program) + struct.pack("<BBH", 0x15, flags, len(data)) + data


def hello(program):
    return packet(program, 5, "00001000" + WRITER + "0000000001000000" + "00030000" + "01000000")


# Fast DDS sends its ID and the status as inline parameters; Cyclone sends the status inline and its ID as the payload.
FAST_BYE = packet(
    FAST,
    3,
    "00001000" + WRITER + "0000000002000000" + "70001000" + FAST + "000001c1" + "7100040000000003" + "01000000",
)
CYCLONE_BYE = packet(
    CYCLONE,
    11,
    "00001000" + WRITER + "0000000002000000" + "7100040000000003" + "01000000"
    "00030000" + "50001000" + CYCLONE + "000001c1" + "01000000",
)


@pytest.fixture
def heard(monkeypatch):
    monkeypatch.setattr(discovery, "is_local", lambda a: a == "10.0.0.1", 5000)
    monkeypatch.setattr(discovery, "container_network", lambda a: None)
    monkeypatch.setattr(discovery, "owner", lambda address, port: (1000, "/opt/nav") if port == 5000 else None)
    d = Discovery("not a number")  # so that it opens nothing
    assert d.error
    return d


def test_both_vendors_hello_and_goodbye():
    assert parse(hello(FAST)) == (FAST, False)
    assert parse(FAST_BYE) == (FAST, True)
    assert parse(CYCLONE_BYE) == (CYCLONE, True)


def test_broken_packets_are_ignored():
    for whole in (hello(FAST), FAST_BYE, CYCLONE_BYE):
        for cut in range(len(whole)):
            parse(whole[:cut])
        for at in range(20, len(whole)):
            for value in (0, 1, 255):
                parse(whole[:at] + bytes([value]) + whole[at + 1 :])
    assert parse(b"") is None and parse(b"HTTP" + bytes(60)) is None


def test_origin_is_found_by_endpoint_id(heard):
    heard.heard(hello(FAST), "10.0.0.7", 5000)
    heard.heard(hello(FAST), "10.0.0.1", 5000)
    origin = heard.origin(FAST + "00001303")
    assert origin.where == {"10.0.0.7", "local"} and not origin.goodbye
    assert origin.record() == {"addresses": ["10.0.0.7", "local"], "program": "/opt/nav", "uid": 1000}
    heard.heard(FAST_BYE, "10.0.0.7", 5000)
    assert heard.origin(FAST + "00001303").goodbye
    assert heard.origin(CYCLONE + "00001303") is None


def test_a_flood_of_programs_is_bounded_and_keeps_those_still_announcing(heard):
    heard.heard(hello(FAST), "10.0.0.7", 5000)
    for i in range(MAX_PROGRAMS + 50):
        heard.heard(hello(f"{i:024x}"), "10.0.0.9", 5000)
        if i % 500 == 0:
            heard.heard(hello(FAST), "10.0.0.7", 5000)
    assert len(heard.programs) == MAX_PROGRAMS and heard.origin(FAST) is not None
