"""Block new security advisories in the locked dependencies, and keep a report of the existing ones."""

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

PROJECTS = {"lox-security": ".", "lox-bagel": "bagel_addon/addon"}  # the folders with a uv.lock


def audit(project: Path, output: Path) -> set:
    """Return (package, advisory) for everything the lock file installs on this platform."""
    with tempfile.TemporaryDirectory() as work:
        requirements = Path(work) / "requirements.txt"
        export = ["uv", "export", "--quiet", "--frozen", "--all-groups", "--no-hashes"]
        export += ["--no-emit-workspace", "--no-emit-project", "--output-file", str(requirements)]
        subprocess.run(export, cwd=project, check=True, stdout=subprocess.DEVNULL)
        command = [sys.executable, "-m", "pip_audit", "--disable-pip", "--no-deps", "-r", str(requirements)]
        code = subprocess.run([*command, "--format", "json", "--output", str(output)]).returncode
    if code not in (0, 1):  # 1 means that it found advisories
        raise RuntimeError(f"pip-audit failed: {code}")
    dependencies = json.loads(output.read_text())["dependencies"]
    if not dependencies or any("skip_reason" in d for d in dependencies):
        raise RuntimeError("the audit is empty or incomplete")
    return {(d["name"].lower().replace("_", "-"), v["id"]) for d in dependencies for v in d["vulns"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True, help="a checkout of the commit to compare with")
    base = parser.parse_args().base
    introduced = False
    for name, folder in PROJECTS.items():
        before = audit(base / folder, Path(f"audit-base-{name}.json"))
        now = audit(Path(folder), Path(f"audit-current-{name}.json"))
        print(f"{name}: existing {sorted(now & before)}; resolved {sorted(before - now)}; new {sorted(now - before)}")
        introduced |= bool(now - before)
    sys.exit(introduced)


if __name__ == "__main__":
    main()
