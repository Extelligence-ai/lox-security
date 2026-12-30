import json
import subprocess
import sys

from lox_command_watch.output import Output, check


def test_lines_and_status_and_gap(tmp_path):
    out = Output(tmp_path, publish=lambda s: None, now=lambda: 1000.0)
    assert out.previous is None
    out.emit({"kind": "finding", "message": "x\x1b[31m"})
    out.write_status({"kind": "status", "state": "watching"})
    line = (tmp_path / "events.jsonl").read_text()
    assert json.loads(line)["schema"] == "lox.command_watch.v1" and "\x1b" not in line
    again = Output(tmp_path, publish=lambda s: None, now=lambda: 1060.0)
    assert again.previous["state"] == "watching" and again.previous["time_unix"] == 1000.0


def test_unwritable_log_is_visible_and_still_published(tmp_path):
    sent = []
    out = Output(tmp_path / "d", publish=sent.append, now=lambda: 1.0)
    (tmp_path / "d" / "events.jsonl").mkdir()
    out.emit({"kind": "finding"})
    assert out.error and len(sent) == 1


def test_check(tmp_path):
    out = Output(tmp_path, publish=lambda s: None, now=lambda: 1000.0)
    assert check(tmp_path, 5, 1000.0)[0] == 2  # nothing written yet
    for state, code in [("watching", 0), ("degraded", 1), ("starting", 1), ("blind", 2), ("stopped", 2)]:
        out.write_status({"kind": "status", "state": state, "reasons": []})
        assert check(tmp_path, 5, 1001.0)[0] == code
    out.write_status({"kind": "status", "state": "watching", "reasons": []})
    assert check(tmp_path, 5, 1010.0)[0] == 2  # stale: stopped or hung
    assert check(tmp_path, 5, 900.0)[0] == 2  # from the future: clock moved, cannot tell
    (tmp_path / "status.json").write_text("{")
    assert check(tmp_path, 5, 1000.0)[0] == 2


def test_check_says_whether_names_are_proven(tmp_path):
    out = Output(tmp_path, publish=lambda s: None, now=lambda: 1000.0)
    out.write_status(
        {"kind": "status", "state": "watching", "reasons": [], "names_note": "node names are unauthenticated"}
    )
    assert check(tmp_path, 5, 1000.0) == (0, "WATCHING\nNote: node names are unauthenticated")


def test_check_and_bad_policy_need_no_ros(tmp_path):
    def run(*args):
        return subprocess.run([sys.executable, "-m", "lox_command_watch", *args], capture_output=True, text=True)

    assert run("check", "--dir", str(tmp_path)).returncode == 2
    r = run("watch", "--policy", str(tmp_path / "none.yaml"), "--dir", str(tmp_path))
    assert r.returncode == 2 and "none.yaml" in r.stderr


def test_command_lines_are_written_here_but_not_sent(tmp_path):
    sent = []
    Output(tmp_path, sent.append, lambda: 1.0).emit({"kind": "finding", "local": {"command": "x --token s3cret"}})
    assert "s3cret" in (tmp_path / "events.jsonl").read_text() and "s3cret" not in sent[0] and "local" not in sent[0]


def test_ready_needs_no_robot_but_a_live_watcher(tmp_path):
    out = Output(tmp_path, publish=lambda s: None, now=lambda: 1000.0)
    for state, ready, code in (("blind", True, 0), ("starting", False, 1)):
        out.write_status({"kind": "status", "state": state, "reasons": [], "ready": ready})
        assert check(tmp_path, 5, 1000.0, ready=True)[0] == code
    assert check(tmp_path, 5, 1010.0, ready=True)[0] == 2
    out.write_status({"kind": "status", "state": "failed", "reasons": ["the list is not signed"]})
    assert check(tmp_path, 5, 1000.0, ready=True)[0] == 1
    assert check(tmp_path, 5, 1000.0) == (2, "FAILED; the list is not signed")
