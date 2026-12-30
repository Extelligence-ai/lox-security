"""Who can read the private keys in a ROS 2 keystore, and whether they can be copied at all.

Looks at names, permissions and the address in `key.p11`. Never opens a private key.
"""

from __future__ import annotations

import os
import pathlib
import stat

ALL, GROUP = "every user of this computer", "a group of users"


def scan(keystore):
    """What is wrong, as sentences; empty if nothing. Raises OSError if there is no keystore to look at."""
    root = pathlib.Path(keystore)
    enclaves, closed = root / "enclaves", []
    os.scandir(enclaves).close()
    open_to, plain, both, pins, odd = {ALL: [], GROUP: []}, [], [], [], []
    for folder, _, files in os.walk(enclaves, onerror=closed.append):
        folder = pathlib.Path(folder)
        name = "/" + folder.relative_to(enclaves).as_posix().strip(".")
        address = _address(folder / "key.p11", closed) if "key.p11" in files else None
        if address is not None:
            if not address.startswith("pkcs11:"):
                odd.append(name)
            if "pin-value=" in address:
                pins.append(name)
                _add(open_to, folder / "key.p11", name, closed)
        if "key.pem" in files:
            (both if address is not None else plain).append(name)
            _add(open_to, folder / "key.pem", name, closed)
    found = [
        f"the private key of {_list(names)} can be read by {who}, who can then pass for that program: "
        "chmod 600 the file, or 700 the keystore's folder"
        for who, names in open_to.items()
        if names
    ]
    authority = sorted({p.resolve() for p in root.glob("private/*.key.pem") if p.exists()})
    if authority:
        who = [w for w in (_readers(p, closed) for p in authority) if w]
        found.append(
            f"the key that signs all others is here ({', '.join(map(str, authority))}"
            f"{', readable by ' + who[0] if who else ''}): with it anybody can make a key for any program. "
            "Keep it off the robot"
        )
    if both:
        found.append(f"{_list(both)} has key.pem beside key.p11, so the key can still be copied: delete key.pem")
    if pins:
        found.append(
            f"the PIN of {_list(pins)} is written in key.p11: whoever reads it can use the key on this computer"
        )
    if odd:
        found.append(f"key.p11 of {_list(odd)} has no pkcs11: address")
    if plain:
        found.append(
            f"the private key of {_list(plain)} is an ordinary file, not in a TPM or other PKCS#11 module, so it can be copied"
        )
    if closed:
        found.append(f"{len(closed)} file(s) or folder(s) could not be looked at; run this as root")
    return found


def _add(open_to, path, name, closed):
    who = _readers(path, closed)
    if who and name not in open_to[who]:
        open_to[who].append(name)


def _readers(path, closed):
    """Who else than the owner can read this file, by the permissions of the file and of the folders above it."""
    try:
        path = path.resolve()
        file, above = path.stat(), [p.stat() for p in path.parents]
    except OSError as exc:
        closed.append(exc)
        return None
    if file.st_mode & stat.S_IROTH and all(p.st_mode & stat.S_IXOTH for p in above):
        return ALL
    own = file.st_gid in (0, file.st_uid)  # root's group, or the group that Linux makes for one user
    through = all(p.st_mode & (stat.S_IXGRP if p.st_gid == file.st_gid else stat.S_IXOTH) for p in above)
    return GROUP if file.st_mode & stat.S_IRGRP and through and not own else None


def _address(path, closed):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read(4096).strip()
    except OSError as exc:
        closed.append(exc)
        return "pkcs11:"


def _list(names):
    names = sorted(names)
    return ", ".join(names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else "")
