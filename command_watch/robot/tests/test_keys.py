"""Private keys that others can read or copy."""

import json
import os
import sys

import pytest
from lox_command_watch.__main__ import main
from lox_command_watch.keys import scan
from lox_command_watch.output import check

SECRET = "the private key itself: never show this"


@pytest.fixture
def store(tmp_path, monkeypatch):
    """A keystore in a folder that everybody can enter; its files closed unless a test opens them."""
    for p in [tmp_path, *tmp_path.parents][:3]:
        if p.owner() != "root" or os.getuid() == 0:
            p.chmod(0o755)
    root = tmp_path / "keys"
    for name in ("nav", "arm/left"):
        (root / "enclaves" / name).mkdir(parents=True)
        write(root / "enclaves" / name / "key.pem", SECRET, 0o600)
    return root


def write(path, text, mode):
    path.write_text(text)
    path.chmod(mode)


def test_a_file_that_only_its_owner_can_read_can_still_be_copied(store):
    (only,) = scan(store)
    assert "/arm/left, /nav is an ordinary file" in only and SECRET not in only


def test_what_sros2_makes_by_default_is_open_to_all(store):
    (store / "enclaves/nav/key.pem").chmod(0o644)
    first = scan(store)[0]
    assert "private key of /nav can be read by every user" in first and "chmod 600" in first
    store.chmod(0o700)  # a closed folder above it is enough
    assert not any("can be read" in w for w in scan(store))


def test_a_group_can_read_it(store):
    key = store / "enclaves/nav/key.pem"
    key.chmod(0o640)
    try:
        os.chown(key, os.getuid(), os.getuid() + 12345)
    except PermissionError:
        pytest.skip("needs root to choose a group")
    assert "by a group of users" in scan(store)[0]
    os.chown(key, os.getuid(), os.getuid())  # Linux makes a group of one for each user
    assert not any("can be read" in w for w in scan(store))


def test_the_key_that_signs_all_others(store):
    (store / "private").mkdir()
    write(store / "private/ca.key.pem", SECRET, 0o644)
    (store / "private/identity_ca.key.pem").symlink_to("ca.key.pem")
    (found,) = (w for w in scan(store) if "signs all others" in w)
    assert found.count("ca.key.pem") == 1 and "readable by every user" in found and "Keep it off the robot" in found


def test_a_key_in_a_module(store):
    for name in ("nav", "arm/left"):
        (store / "enclaves" / name / "key.pem").unlink()
        write(store / "enclaves" / name / "key.p11", "pkcs11:token=robot;object=nav;type=private\n", 0o644)
    assert scan(store) == []
    write(store / "enclaves/nav/key.p11", "pkcs11:object=nav?pin-value=1234", 0o644)
    said = " ".join(scan(store))
    assert "PIN of /nav" in said and "can be read by every user" in said and "1234" not in said
    write(store / "enclaves/nav/key.p11", "pkcs11:object=nav", 0o600)
    write(store / "enclaves/nav/key.pem", SECRET, 0o600)
    (only,) = scan(store)
    assert "beside key.p11" in only
    (store / "enclaves/nav/key.pem").unlink()
    write(store / "enclaves/nav/key.p11", SECRET, 0o600)
    (only,) = scan(store)
    assert "no pkcs11: address" in only and SECRET not in only


def test_the_root_enclave_and_long_lists(store):
    write(store / "enclaves/key.pem", SECRET, 0o600)
    for i in range(9):
        (store / f"enclaves/n{i}").mkdir()
        write(store / f"enclaves/n{i}/key.pem", SECRET, 0o600)
    (only,) = scan(store)
    assert "of /, /arm/left," in only and "and 7 more" in only


def test_check_needs_no_watcher_for_a_keystore(store, monkeypatch, capsys, tmp_path):
    def run(*args):
        monkeypatch.setattr(sys, "argv", ["lox_command_watch", "check", *map(str, args)])
        return main(), capsys.readouterr().out

    code, words = run("--keystore", store)
    assert code == 1 and words.startswith("Warning: ")
    code, words = run("--keystore", tmp_path / "none")
    assert code == 2 and "KEYS NOT CHECKED" in words
    code, words = run("--keystore", store, "--dir", tmp_path)
    assert code == 2 and "NOT WATCHING" in words and "Warning: " in words
    for name in ("nav", "arm/left"):
        (store / "enclaves" / name / "key.pem").unlink()
    assert run("--keystore", store) == (0, "KEYS: nothing to warn about\n")
    with pytest.raises(SystemExit):
        run()


def test_the_watchers_own_warnings_do_not_change_the_exit_code(tmp_path):
    status = {"time_unix": 100, "state": "watching", "key_warnings": ["the private key of /lox is an ordinary file"]}
    (tmp_path / "status.json").write_text(json.dumps(status))
    assert check(tmp_path, 5, 101) == (0, "WATCHING\nWarning: the private key of /lox is an ordinary file")
