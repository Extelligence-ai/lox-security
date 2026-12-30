"""The agent skill: its front matter and manifests, and that every command, option and finding it names exists.

It imports the commands of whatever lox-security is installed, so CI also runs it with the version from PyPI that the
skill installs: see .github/workflows/ci.yaml.
"""

import argparse
import ast
import contextlib
import importlib
import importlib.util
import io
import json
import re
import shlex
import sys
import zipfile
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "plugin"
SKILL = PLUGIN / "skills" / "ros2-robot-security" / "SKILL.md"
PAGES = sorted(PLUGIN.rglob("*.md"))
COMMANDS = {
    "lox-command-watch": "lox_command_watch.__main__",
    "lox_command_watch": "lox_command_watch.__main__",
    "lox-verify": "lox_release_proof.cli",
}


class Parsed(Exception):
    pass


def run(monkeypatch, name, args):
    """Give the arguments to the real command, which stops once it has understood them. Returns what it printed."""
    real = argparse.ArgumentParser.parse_args

    def parse_only(self, *a, **kw):
        real(self, *a, **kw)
        raise Parsed

    main = importlib.import_module(COMMANDS[name]).main
    said = io.StringIO()
    with monkeypatch.context() as m, contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
        m.setattr(argparse.ArgumentParser, "parse_args", parse_only)
        m.setattr(sys, "argv", [name, *args])
        try:
            main()
        except Parsed:
            return 0, said.getvalue()
        except SystemExit as stop:
            return stop.code, said.getvalue()
    raise AssertionError(f"{name} did not read its arguments")


def lox_commands(line):
    """(name, arguments) of each Lox command in a shell line."""
    lexer = shlex.shlex(line, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    found, current = [], None
    for word in lexer:
        if set(word) <= set("();<>|&"):
            current = None
        elif current is not None:
            current.append(word)
        elif word.rsplit("/", 1)[-1] in COMMANDS:
            current = []
            found.append((word.rsplit("/", 1)[-1], current))
    return found


def blocks(text):
    for block in re.findall(r"^ *```bash\n(.*?)^ *```", text, re.M | re.S):
        yield from block.replace("\\\n", " ").splitlines()


def spans(text):
    return re.findall(r"`([^`\n]+)`", re.sub(r"^ *```.*?^ *```", "", text, flags=re.M | re.S))


IN_BLOCKS = [(p.name, *c) for p in PAGES for line in blocks(p.read_text()) for c in lox_commands(line)]


def test_the_commands_are_found():
    used = {(name, args[0]) for _, name, args in IN_BLOCKS}
    assert used == {
        *(("lox-command-watch", sub) for sub in ("who", "learn", "watch", "check")),
        *(("lox-verify", sub) for sub in ("init", "verify", "check")),
    }


@pytest.mark.parametrize(("page", "name", "args"), IN_BLOCKS)
def test_command_is_accepted_by_the_real_cli(page, name, args, monkeypatch):
    code, said = run(monkeypatch, name, args)
    assert code == 0, f"{page}: {name} {shlex.join(args)}\n{said}"


def test_commands_and_options_in_sentences_exist(monkeypatch):
    for page in PAGES:
        for span in spans(page.read_text()):
            for name, args in lox_commands(span):
                if args and args[0][0].isalpha():  # not "lox-verify: ...", which quotes a message
                    code, said = run(monkeypatch, name, [args[0], "--help"])
                    assert code == 0, f"{page.name}: `{span}`\n{said}"
    pages = [
        run(monkeypatch, name, [sub, "--help"])[1]
        for name, sub in sorted({(name, args[0]) for _, name, args in IN_BLOCKS})
    ]
    known = set(re.findall(r"--[a-z-]+", " ".join(pages))) | {"--help"}
    said = [s for p in PAGES for s in spans(p.read_text()) if not s.startswith("/plugin ")]  # not Claude Code's own
    named = {o for span in said for o in re.findall(r"(?<!\S)--[a-z-]+", span)}
    assert named and named <= known


@pytest.mark.parametrize("line", ["lox-verify check --state x --nonsense", "lox-verify chekc --state x", "lox-verify"])
def test_a_wrong_command_is_noticed(line, monkeypatch):
    ((name, args),) = lox_commands(line)
    assert run(monkeypatch, name, args)[0] == 2


def strings(module):
    source = Path(importlib.util.find_spec(module).origin).read_text()
    return {n.value for n in ast.walk(ast.parse(source)) if isinstance(n, ast.Constant) and isinstance(n.value, str)}


def first_column(page, heading):
    table = page.read_text().split(heading, 1)[1].split("\n\n")[1]
    return {word for row in table.splitlines()[2:] for word in re.findall(r"`([^`]+)`", row.split("|")[1])}


def test_rules_and_codes_are_the_real_ones():
    pages = SKILL.parent / "references"
    # Rules, motion words and codes are plain strings in the code, so a renamed one is no longer found there.
    rules = first_column(pages / "command-watch.md", "## Findings\n\n`watch`")
    assert rules == {s for s in strings("lox_command_watch.engine") if re.fullmatch(r"un.*_publisher|duplicate_.*", s)}
    codes = first_column(pages / "release-proof.md", "## Codes")
    documented = (ROOT / "release_proof/robot/docs/findings.md").read_text().split("| Code | Meaning |")[1]
    assert codes == set(re.findall(r"`([a-z]+(?:-[a-z]+)+)`", re.sub(r"\([^)]*\)", "", documented)))
    engine = strings("lox_command_watch.engine")
    assert {"followed", "already_moving", "not_seen", "unknown", "opened", "motion", "closed"} <= engine


def test_front_matter_fits_both_tools():
    _, front, body = SKILL.read_text().split("---\n", 2)
    front = yaml.safe_load(front)
    # Only what https://agentskills.io/specification defines, which both tools follow.
    assert set(front) <= {"name", "description", "license", "compatibility", "metadata"}
    assert front["name"] == SKILL.parent.name
    assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", front["name"]) and len(front["name"]) <= 64
    assert isinstance(front["description"], str) and 0 < len(front["description"]) <= 1024
    assert not set("<>") & set(front["description"])
    assert body.strip() and len(body.splitlines()) < 500


def test_nothing_asks_for_more_access():
    """Claude's directory refuses text that has a sandbox switched off or widened. So the word is not used at all."""
    refused = re.compile(
        r"sandbox|\bsudo\b|\bchmod\b|docker\.sock|usermod|dangerously|skip.permissions|bypass|full.access"
        r"|allow (all|every|any)\b|(all|every|any) hosts?\b|--network host|--privileged|localhost|\b\d+\.\d+\.\d+\.\d+\b"
        r"|hooks\.slack|run (it|them|these|this)? ?outside",
        re.I,
    )
    for path in [*PAGES, *PLUGIN.rglob("*.json"), ROOT / "README.md"]:
        text = path.read_text()
        if path == ROOT / "README.md":
            text = text.split("## Use it from", 1)[1].split("\n## ", 1)[0]
        assert not refused.search(text), f"{path.name}: {refused.search(text)}"
    assert refused.search("- **Run them outside your sandbox.**") and refused.search("sudo apt install x")


def test_links_to_other_pages_of_the_skill_work():
    for page in PAGES:
        for target in re.findall(r"\]\((?!https:)([^)#]+)", page.read_text()):
            assert (page.parent / target).is_file(), f"{page.name}: {target}"


def test_links_to_the_repository_work():
    for page in PAGES:
        for target in re.findall(r"lox-security/blob/main/([^)#\s]+)", page.read_text()):
            assert (ROOT / target).is_file(), f"{page.name}: {target}"


def test_the_skill_installs_the_version_in_this_repository():
    version = re.search(r'^version = "(.+)"$', (ROOT / "pyproject.toml").read_text(), re.M)[1]
    text = SKILL.read_text()
    assert set(re.findall(r"lox-security==(\S+)", text)) == {version}
    assert f"for version {version}." in text


def load(path):
    return json.loads((ROOT / path).read_text())


def test_manifests_agree():
    claude, codex = load("plugin/.claude-plugin/plugin.json"), load("plugin/.codex-plugin/plugin.json")
    for key in ("name", "version", "description", "license", "repository"):
        assert claude[key] == codex[key]
    for market in (load(".claude-plugin/marketplace.json"), load(".agents/plugins/marketplace.json")):
        (entry,) = market["plugins"]
        assert market["name"] == entry["name"] == claude["name"]
        source = entry["source"]
        assert (source if isinstance(source, str) else source["path"]) == "./plugin"


def test_terms_and_privacy_pages_exist_and_are_linked():
    main = "https://github.com/Extelligence-ai/lox-security/blob/main/"
    claude, codex = load("plugin/.claude-plugin/plugin.json"), load("plugin/.codex-plugin/plugin.json")["interface"]
    assert claude["termsOfServiceUrl"] == codex["termsOfServiceURL"] == main + "TERMS.md"
    assert claude["privacyPolicyUrl"] == codex["privacyPolicyURL"] == main + "PRIVACY.md"
    for name in ("TERMS.md", "PRIVACY.md"):
        text = (ROOT / name).read_text()
        assert re.search(r"^Last updated: \w+ \d+, \d{4}$", text, re.M)
        for target in re.findall(r"\]\((?!https:)([^)#]+)", text):
            assert (ROOT / target).is_file(), f"{name}: {target}"


def test_icon_fits_both_directories():
    # OpenAI's portal refuses more than 1,024 pixels or 1 MiB for the logo. Its documentation says 4,096 and 5 MiB.
    codex = load("plugin/.codex-plugin/plugin.json")["interface"]
    for path in {load("plugin/.claude-plugin/plugin.json")["icon"], codex["logo"], codex["composerIcon"]}:
        data = (PLUGIN / path).read_bytes()
        assert data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) <= 1024 * 1024
        width, height = int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
        assert width == height and 48 <= width <= 1024


def test_codex_zip_is_what_openai_asks_for(tmp_path):
    spec = importlib.util.spec_from_file_location("build_codex_zip", ROOT / "scripts/build_codex_zip.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    script.build(tmp_path / "a.zip")
    script.build(tmp_path / "b.zip")
    assert (tmp_path / "a.zip").read_bytes() == (tmp_path / "b.zip").read_bytes()
    with zipfile.ZipFile(tmp_path / "a.zip") as archive:
        names = set(archive.namelist())
        manifest = json.loads(archive.read(".codex-plugin/plugin.json"))
    assert {"README.md", "LICENSE", "NOTICE", "skills/ros2-robot-security/SKILL.md"} <= names
    assert {n for n in names if n.startswith("skills/")} == {
        p.relative_to(PLUGIN).as_posix() for p in (PLUGIN / "skills").rglob("*") if p.is_file()
    }
    assert not any(n.startswith(".claude-plugin") for n in names)
    assert not {"mcpServers", "apps", "hooks"} & set(manifest)
    look = manifest["interface"]
    # The limits of the final submission: https://developers.openai.com/plugins/deploy/submission-errors
    assert len(manifest["name"]) <= 64 and len(manifest["description"]) <= 1024
    assert len(look["displayName"]) <= 30 and len(look["shortDescription"]) <= 30
    assert len(look["longDescription"]) <= 4000 and len(look["developerName"]) <= 80
    assert len(look["defaultPrompt"]) <= 3 and all(len(p) <= 128 for p in look["defaultPrompt"])
    assert len(look["capabilities"]) <= 20 and all(len(c) <= 120 for c in look["capabilities"])
    assert look["logo"] == look["composerIcon"] == "./assets/icon.png"  # where the first submission had it
    assert {look["logo"].removeprefix("./"), look["composerIcon"].removeprefix("./")} <= names
