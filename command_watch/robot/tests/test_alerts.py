"""Alerts against a stand-in server on this machine only. Nothing here posts to a real address."""

import http.server
import json
import shutil
import socket
import ssl
import subprocess
import threading
import time

import pytest

from lox_command_watch.alerts import Alerts, from_env

from test_engine import warm

SECRET = "T0SECRET"
FINDING = {
    "kind": "finding",
    "event": "opened",
    "finding_id": "f1",
    "robot": "r1",
    "time_unix": 1000.0,
    "message": "r1: unapproved publisher /<!channel>&x can command /cmd_vel; no motion yet",
}


class Server:
    """Answers with each code in turn, repeating the last. A function as code handles the socket itself."""

    def __init__(self, *codes, context=None, headers=()):
        self.got = got = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                got.append((self.path, dict(self.headers), json.loads(body)))
                code = codes[min(len(got), len(codes)) - 1]
                if callable(code):
                    return code(self)
                self.send_response(code)
                for k, v in headers:
                    self.send_header(k, v)
                self.end_headers()

            def log_message(self, *_):
                pass

        self.http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.http.daemon_threads = True
        self.http.handle_error = lambda *_: None
        if context:
            self.http.socket = context.wrap_socket(self.http.socket, server_side=True)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.url = f"http{'s' if context else ''}://localhost:{self.http.server_port}/hook/{SECRET}"


def until(condition, seconds=15):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.01)


def make(url, **kw):
    return Alerts(url, **{"timeout": 1.0, "waits": (0.01, 0.01), **kw})


def test_off_until_configured():
    for env in ({}, {"LOX_ALERT_URL": " "}, {"LOX_ALERT_EVENTS": "nonsense"}):
        a = from_env(env)
        a.offer(FINDING)
        assert a.problem() is None and a.status() == {"state": "off"}


def test_sends_only_opened_and_motion_findings_exactly():
    s = Server(200)
    a = make(s.url)
    for event in (
        FINDING,
        {**FINDING, "event": "motion"},
        {**FINDING, "event": "closed"},
        {"kind": "health", "state": "blind"},
        {"kind": "note"},
    ):
        a.offer(event)
    assert a.close(10) == 0
    assert [body.pop("schema") for _, _, body in s.got] == ["lox.command_watch.v1"] * 2
    assert [body for _, _, body in s.got] == [FINDING, {**FINDING, "event": "motion"}]
    assert {k.lower() for k in s.got[0][1]} == {
        "host",
        "accept-encoding",
        "content-type",
        "content-length",
        "user-agent",
        "connection",
    }
    assert a.status() == {"state": "working", "delivered": 2, "undelivered": 0, "waiting": 0}


@pytest.mark.parametrize("style", ["slack", "json"])
def test_low_confidence_findings_are_sent_and_say_so(style):
    """From the engine to the address, so the marking cannot get lost on the way."""
    s = warm()
    s.pubs["fast"] = None
    s.run(0.5)
    del s.pubs["fast"]
    finding = s.findings(1)[0]
    server = Server(200)
    a = from_env({"LOX_ALERT_URL": server.url, "LOX_ALERT_FORMAT": style})
    a.offer(finding)
    assert a.close(10) == 0
    body = server.got[0][2]
    if style == "json":
        assert body["confidence"] == "low"
    text = body["text" if style == "slack" else "message"]
    assert text.startswith("r1: LOW CONFIDENCE: ") and "it could be a stranger" in text


def test_slack_text_cannot_be_used_to_page_a_channel():
    s = Server(200)
    a = from_env({"LOX_ALERT_URL": s.url, "LOX_ALERT_FORMAT": "slack", "LOX_ALERT_EVENTS": "opened"})
    a.offer({**FINDING, "event": "motion"})
    a.offer(FINDING)
    a.close(10)
    assert [b for _, _, b in s.got] == [
        {
            "mrkdwn": False,
            "text": "r1: unapproved publisher /&lt;!channel&gt;&amp;x can "
            "command /cmd_vel; no motion yet (1970-01-01 00:16:40 UTC)",
        }
    ]


def test_slack_address_is_recognised():
    assert from_env({"LOX_ALERT_URL": "https://hooks.slack.com/services/x"}).style == "slack"
    assert from_env({"LOX_ALERT_URL": "https://example.com/x"}).style == "json"


def test_retries_then_recovers():
    s = Server(500, 429, 200)
    a = make(s.url)
    a.offer(FINDING)
    assert a.close(10) == 0
    assert len(s.got) == 3 and a.problem() is None and a.status()["delivered"] == 1


@pytest.mark.parametrize("code, tries", [(503, 3), (404, 1)])
def test_retries_are_limited_and_failure_is_visible_until_one_gets_through(code, tries):
    s = Server(*[code] * tries, 200)
    a = make(s.url)
    a.offer(FINDING)
    a.close(10)
    assert len(s.got) == tries
    assert a.problem() == f"alerts are failing: the address answered HTTP {code}; 1 not delivered"
    a.offer(FINDING)
    a.close(10)
    assert a.problem() is None and a.status()["undelivered"] == 1


def test_redirects_are_not_followed():
    other = Server(200)
    a = make(Server(307, headers=[("Location", other.url)]).url)
    a.offer(FINDING)
    a.close(10)
    assert other.got == [] and "redirect" in a.problem() and SECRET not in a.problem()


def _drip(handler):
    try:
        handler.wfile.write(b"HTTP/1.1 200 OK\r\nX: ")
        while True:
            handler.wfile.write(b"a")
            handler.wfile.flush()
            time.sleep(0.05)
    except OSError:
        pass


@pytest.mark.parametrize("behaviour", [lambda h: time.sleep(20), _drip])
def test_slow_address_never_blocks_the_caller_and_the_queue_is_bounded(behaviour):
    s = Server(behaviour)
    a = make(s.url, timeout=0.5, waits=(), size=5)
    worst = 0.0
    for _ in range(200):
        began = time.thread_time()  # our own cost: the machine may be busy
        a.offer(FINDING)
        worst = max(worst, time.thread_time() - began)
    assert worst < 0.05
    assert a.status()["waiting"] <= 6 and a.status()["undelivered"] >= 194
    until(lambda: a.status()["undelivered"] >= 196)
    assert "timed out" in a.problem()
    began = time.monotonic()
    assert make(s.url, timeout=5).close(0.1) == 0  # nothing waiting
    a.close(0.1)
    assert time.monotonic() - began < 3


def test_a_lookup_that_hangs_is_visible(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: time.sleep(20))
    a = make("https://alerts.invalid/x", timeout=0.1)
    a.offer(FINDING)
    until(lambda: a.problem())
    assert "no answer" in a.problem()


@pytest.mark.parametrize(
    "url",
    [
        f"http://example.com/{SECRET}",
        f"http://localhost.example.com/{SECRET}",
        f"ftp://localhost/{SECRET}",
        f"https:///{SECRET}",
        f"https://u:{SECRET}@localhost/",
        f"https://localhost:{SECRET}/",
        f"https://[{SECRET}/",
        f"https://localhost/a b{SECRET}",
        f"https://localhost/{SECRET}\nX: y",
        SECRET,
    ],
)
def test_bad_addresses_are_refused_visibly_without_repeating_them(url):
    a = from_env({"LOX_ALERT_URL": url})
    a.offer(FINDING)
    assert SECRET not in a.problem() and a.status()["state"] == "failing"
    assert SECRET not in repr(vars(a))


def test_address_file(tmp_path):
    s = Server(200)
    f = tmp_path / "url"
    f.write_text(s.url + "\n")
    a = from_env({"LOX_ALERT_URL_FILE": str(f)})
    a.offer(FINDING)
    a.close(10)
    assert s.got[0][0] == f"/hook/{SECRET}"
    f.write_text("")
    for env in (
        {"LOX_ALERT_URL_FILE": str(f)},
        {"LOX_ALERT_URL_FILE": s.url},  # an address put there by mistake
        {"LOX_ALERT_URL_FILE": str(f), "LOX_ALERT_URL": s.url},
        {"LOX_ALERT_URL": s.url, "LOX_ALERT_EVENTS": "opend"},
        {"LOX_ALERT_URL": s.url, "LOX_ALERT_FORMAT": "x"},
    ):
        a = from_env(env)
        assert "set up wrong" in a.problem() and SECRET not in a.problem()


def test_errors_never_contain_the_address(capfd):
    with socket.socket() as unused:
        unused.bind(("127.0.0.1", 0))
        port = unused.getsockname()[1]
    for url in (f"http://localhost:{port}/{SECRET}", f"https://{SECRET}.invalid/{SECRET}"):
        a = make(url, waits=())
        a.offer(FINDING)
        a.close(10)
        assert "alerts are failing" in a.problem()
        assert SECRET.lower() not in (a.problem() + str(a.status()) + repr(a)).lower()
    out = capfd.readouterr()
    assert out.out + out.err == ""


@pytest.mark.skipif(not shutil.which("openssl"), reason="needs openssl to make a certificate")
def test_https_certificate_is_checked(tmp_path, monkeypatch):
    cert, key = tmp_path / "c.pem", tmp_path / "k.pem"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "2",
            "-subj",
            "/CN=localhost",
            "-addext",
            "subjectAltName=DNS:localhost",
            "-keyout",
            key,
            "-out",
            cert,
        ],
        check=True,
        capture_output=True,
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    s = Server(200, context=context)
    a = make(s.url, waits=(), timeout=5)
    a.offer(FINDING)
    a.close(10)
    assert s.got == [] and "certificate is not trusted" in a.problem()
    if "LibreSSL" in ssl.OPENSSL_VERSION:
        pytest.skip("refusal checked; the Python that ships with macOS does not accept this test certificate")
    monkeypatch.setenv("SSL_CERT_FILE", str(cert))
    a = make(s.url, waits=(), timeout=5)
    a.offer(FINDING)
    a.close(10)
    assert (len(s.got), a.problem()) == (1, None)
