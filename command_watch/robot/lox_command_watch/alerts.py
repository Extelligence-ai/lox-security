"""Sends findings to one web address the owner chose. Off until configured.

The watcher only ever puts a finding in a bounded queue; a thread does the sending. The address is a secret (a Slack
webhook address is a password), so no text made here contains it, any part of it, or an exception's own words.
"""

from __future__ import annotations

import http.client
import ipaddress
import json
import queue
import re
import socket
import ssl
import threading
import time
from urllib.parse import urlsplit

from .output import SCHEMA

EVENTS = ("opened", "motion", "closed")
_SLACK = ("hooks.slack.com", "hooks.slack-gov.com")


class _Setup(ValueError):
    pass


def from_env(env):
    """A bad setting makes alerts fail visibly. It does not stop the watcher."""
    try:
        address = _address(env)
        if address is None:
            return Alerts(None)
        events = [e.strip() for e in (env.get("LOX_ALERT_EVENTS") or "opened,motion").split(",")]
        if not set(events) <= set(EVENTS):
            raise _Setup(f"LOX_ALERT_EVENTS may contain only {', '.join(EVENTS)}")
        style = env.get("LOX_ALERT_FORMAT") or None
        if style not in (None, "slack", "json"):
            raise _Setup("LOX_ALERT_FORMAT must be slack or json")
        return Alerts(address, style, events)
    except _Setup as exc:
        return Alerts(None, broken=f"alerts are set up wrong and none will be sent: {exc}")


def _address(env):
    direct, path = ((env.get(k) or "").strip() for k in ("LOX_ALERT_URL", "LOX_ALERT_URL_FILE"))
    if direct and path:
        raise _Setup("set LOX_ALERT_URL or LOX_ALERT_URL_FILE, not both")
    if path:
        try:
            with open(path, encoding="utf-8") as f:
                direct = f.read(8192).strip()
        except (OSError, ValueError):  # the path is not repeated: it may be the address, put there by mistake
            raise _Setup("cannot read the file named by LOX_ALERT_URL_FILE") from None
        if not direct:
            raise _Setup("the file named by LOX_ALERT_URL_FILE is empty")
    return direct or None


def _parse(address):
    try:
        url = urlsplit(address)
        url.port  # noqa: B018 -- raises if it is not a number
        ok = re.fullmatch(r"[!-~]+", address) and url.scheme in ("http", "https") and url.hostname
    except ValueError:
        ok = False
    if not ok:
        raise _Setup("the alert address is not a valid https address")
    if "@" in url.netloc:
        raise _Setup("the alert address must not contain a user name or password")
    if url.scheme == "http" and not _this_machine(url.hostname):
        raise _Setup("the alert address must start with https (http is allowed only for localhost)")
    return url


def _this_machine(host):
    try:
        return host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class Alerts:
    def __init__(
        self, address, style=None, events=("opened", "motion"), broken=None, timeout=5.0, waits=(1.0, 5.0), size=100
    ):
        """``waits`` are the pauses before each retry, so its length is the number of retries."""
        self.events, self.timeout, self.waits, self.broken = events, timeout, waits, broken
        self.lock, self.queue = threading.Lock(), queue.Queue(size)
        self.delivered = self.undelivered = self.pending = 0
        self.failure = self.began = None
        self.on = address is not None
        if not self.on:
            return
        self._url = _parse(address)
        self.style = style or ("slack" if self._url.hostname in _SLACK else "json")
        self._tls = ssl.create_default_context() if self._url.scheme == "https" else None
        threading.Thread(target=self._run, daemon=True, name="alerts").start()

    def offer(self, event):
        """Queue a finding if it is one we send. Returns at once, whatever the network is doing."""
        if not self.on or event.get("kind") != "finding" or event["event"] not in self.events:
            return
        body = json.dumps(_slack(event) if self.style == "slack" else {"schema": SCHEMA, **event}).encode()
        with self.lock:
            try:
                self.queue.put_nowait(body)
                self.pending += 1
            except queue.Full:
                self.undelivered += 1
                self.failure = self.failure or "too many are waiting"

    def problem(self):
        """What is wrong with alerts, in words, or None."""
        with self.lock:
            words = self.failure
            if words is None and self.began is not None and time.monotonic() - self.began > self.timeout + 1:
                words = "no answer yet"  # stuck somewhere no timeout reaches, such as a name lookup
            if words is None:
                return self.broken
            return f"alerts are failing: {words}" + (f"; {self.undelivered} not delivered" if self.undelivered else "")

    def status(self):
        if not self.on and not self.broken:
            return {"state": "off"}
        state = "failing" if self.problem() else "working" if self.delivered else "ready"  # ready: none sent yet
        with self.lock:
            return {
                "state": state,
                "delivered": self.delivered,
                "undelivered": self.undelivered,
                "waiting": self.pending,
            }

    def close(self, seconds):
        """Give waiting alerts a last chance. Returns how many are still waiting."""
        end = time.monotonic() + seconds
        while self.pending and time.monotonic() < end:
            time.sleep(0.02)
        return self.pending

    def _run(self):
        while True:
            body = self.queue.get()
            for wait in (*self.waits, None):
                with self.lock:
                    self.began = time.monotonic()
                failure, retry, asked = self._post(body)
                last = failure is None or wait is None or not retry
                with self.lock:
                    self.began, self.failure = None, failure
                    if last:
                        self.pending -= 1
                        self.delivered += failure is None
                        self.undelivered += failure is not None
                if last:
                    break
                time.sleep(max(wait, asked))

    def _post(self, body):
        """One attempt: (what went wrong or None, whether to retry, seconds the server asked us to wait)."""
        url, cut, connection = self._url, threading.Event(), None

        def give_up():  # the socket timeout restarts with every byte; this one does not
            cut.set()
            try:
                socket.socket.shutdown(connection.sock, socket.SHUT_RDWR)
            except (OSError, AttributeError, TypeError):
                pass

        timer = threading.Timer(self.timeout, give_up)
        timer.daemon = True
        try:
            if self._tls:
                connection = http.client.HTTPSConnection(
                    url.hostname, url.port, timeout=self.timeout, context=self._tls
                )
            else:
                connection = http.client.HTTPConnection(url.hostname, url.port, timeout=self.timeout)
            timer.start()
            connection.request(
                "POST",
                (url.path or "/") + (f"?{url.query}" if url.query else ""),
                body,
                {"Content-Type": "application/json", "User-Agent": "lox-command-watch", "Connection": "close"},
            )
            answer = connection.getresponse()  # http.client never follows redirects
            code, asked = answer.status, answer.getheader("Retry-After") or ""
            if cut.is_set():
                return "timed out", True, 0
        except Exception as exc:
            return "timed out" if cut.is_set() else _why(exc), True, 0
        finally:
            timer.cancel()
            if connection:
                connection.close()
        if 200 <= code < 300:
            return None, False, 0
        if 300 <= code < 400:
            return f"the address answered with a redirect (HTTP {code}), which is not followed", False, 0
        asked = min(int(asked), 30) if re.fullmatch(r"[0-9]{1,9}", asked) else 0
        return f"the address answered HTTP {code}", code == 429 or code >= 500, asked


def _why(exc):
    for kind, words in (
        (socket.timeout, "timed out"),
        (ssl.SSLCertVerificationError, "the certificate is not trusted"),
        (ssl.SSLError, "no secure connection"),
        (socket.gaierror, "the address cannot be looked up"),
        (ConnectionRefusedError, "connection refused"),
    ):
        if isinstance(exc, kind):
            return words
    return f"connection failed ({type(exc).__name__})"


def _slack(finding):
    """The finding's sentence and time. Escaped, because node names come from the network: <!channel> pages people."""
    text = "".join(c if c.isprintable() else "?" for c in finding["message"])[:2000]
    for raw, safe in (("&", "&amp;"), ("<", "&lt;"), (">", "&gt;")):
        text = text.replace(raw, safe)
    at = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(finding["time_unix"]))
    return {"text": f"{text} ({at})", "mrkdwn": False}
