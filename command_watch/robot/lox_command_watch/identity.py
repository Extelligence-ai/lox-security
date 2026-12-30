"""Which key a DDS program proved it holds, when ROS 2 security (SROS 2) is on.

DDS Security 1.1, table 52 (`validate_local_identity`): the first bit of an authenticated program's ID is 1, and the
next 47 are the start of the SHA-256 hash of the subject name in its certificate. Each program checks that of the others
during the handshake. So the endpoint ID that ROS 2 already shows tells which certificate it belongs to. SROS 2 gives an
enclave a certificate whose subject is CN=<the enclave's path>.

Without security anybody can choose such an ID, so this means nothing then.
"""

from __future__ import annotations

import hashlib
import pathlib
import re

ENCLAVE = re.compile(r"/([A-Za-z_][A-Za-z0-9_]*(/[A-Za-z_][A-Za-z0-9_]*)*)?\Z")
KEY_ID = re.compile(r"key:[89a-f][0-9a-f]{11}\Z")

OFF, OPEN, PROVEN = "unauthenticated", "not proven", "authenticated"
WORDS = {
    OFF: "node names are unauthenticated: ROS 2 security is off, so any program can use any name",
    OPEN: "node names and keys are not proven: ROS 2 security is on, but not in a way that proves them",
    PROVEN: "ROS 2 security is on: programs proved which enclave's key they hold (a node name by itself is still only "
    "a claim)",
}


def key_id(gid):
    """The certificate part of an endpoint ID."""
    return f"key:{gid[:12]}"


def key_id_of(identity):
    """The same for an enclave's path, or for a value that is already one."""
    if identity.startswith("key:"):
        return identity
    name = identity.encode()
    text = b"\x06\x03\x55\x04\x03" + b"\x0c" + bytes([len(name)]) + name  # OID commonName, then a UTF8String
    pair = b"\x30" + bytes([len(text)]) + text
    subject = b"\x31" + bytes([len(pair)]) + pair
    digest = hashlib.sha256(b"\x30" + bytes([len(subject)]) + subject).digest()
    return f"key:{int.from_bytes(digest[:6], 'big') >> 1 | 1 << 47:012x}"


def valid(identity):
    return bool(KEY_ID.match(identity) or (ENCLAVE.match(identity) and len(identity) <= 64))  # 64: X.509's own limit


class Security:
    """What the watcher's own session proves about the others."""

    def __init__(self, environ):
        self.state, self.why, self.names = OFF, "", {}
        if environ.get("ROS_SECURITY_ENABLE") != "true":
            return
        folder = pathlib.Path(environ.get("ROS_SECURITY_KEYSTORE", ""), "enclaves")
        own = (environ.get("ROS_SECURITY_ENCLAVE_OVERRIDE") or "/").strip("/")
        if environ.get("ROS_SECURITY_STRATEGY") != "Enforce":
            self.why = "ROS_SECURITY_STRATEGY is not Enforce, so this program may have started without security"
        else:
            try:
                self.why = _weakness((folder / own / "governance.p7s").read_text("utf-8", "replace"))
            except OSError as exc:
                self.why = f"cannot read the governance file: {exc.strerror}"
        self.state = OPEN if self.why else PROVEN
        # Other enclaves, to give a key its name. A folder name that does not fit any key does no harm.
        for cert in sorted(folder.glob("**/cert.pem"))[:1000]:
            path = "/" + cert.parent.relative_to(folder).as_posix().strip(".")
            if valid(path):
                self.names[key_id_of(path)] = path

    def know(self, identities):
        self.names.update({key_id_of(i): i for i in identities if not i.startswith("key:")})
        return self

    def name(self, gid):
        """The enclave's path if we know it, else the key ID; None for a program that showed no key."""
        if self.state == OFF or int(gid[:2], 16) < 0x80:
            return None
        return self.names.get(key_id(gid), key_id(gid))

    def label(self, key):
        """The enclave's path for a key ID, if we know it."""
        return self.names.get(key, key)

    def record(self, gid):
        return {"enclave_or_key": self.name(gid), "proven": self.state == PROVEN and self.name(gid) is not None}

    def words(self):
        return WORDS[self.state] + (f" ({self.why})" if self.why else "")


def _weakness(governance):
    """Why these rules do not prove an identity, or nothing. DDS itself has checked the signature before we joined."""
    found = re.search(r"<dds\b.*?</dds>", re.sub(r"<!--.*?-->", "", governance, flags=re.S), re.S)
    rules = re.findall(r"<domain_rule>.*?</domain_rule>", found[0], re.S) if found else []
    if not rules:
        return "the governance file has no rules that Lox can read"

    def values(rule, tag):
        return [v.strip().lower() for v in re.findall(rf"<{tag}>(.*?)</{tag}>", rule, re.S)]

    for rule in rules:  # the strictest reading: every rule must be strong, whatever its domain
        if values(rule, "allow_unauthenticated_participants") not in (["false"], ["0"]):
            return "allow_unauthenticated_participants is not false"
        signed = values(rule, "rtps_protection_kind") not in ([], ["none"])
        topics = values(rule, "enable_discovery_protection")
        hidden = values(rule, "discovery_protection_kind") not in ([], ["none"])
        if not signed and not (hidden and topics and all(t in ("true", "1") for t in topics)):
            return "neither messages nor discovery data are protected"
    return ""
