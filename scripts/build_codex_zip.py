"""Build the ZIP of the agent plugin that is uploaded to OpenAI's plugin directory. Uploads nothing.

    python3 scripts/build_codex_zip.py NEW_FILE.zip

The ZIP is the plugin/ folder without the Claude folder, with the licence files added and the icon, which Claude's directory
wants in that folder, at assets/icon.png. The same files always give the
same ZIP. What OpenAI asks for: https://developers.openai.com/plugins/deploy/submission
"""

import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ICON = (".claude-plugin/icon.png", "assets/icon.png")  # in plugin/, in the ZIP
LEFT_OUT = {".claude-plugin", ".DS_Store", "__pycache__"}


def contents() -> dict[str, bytes]:
    plugin = ROOT / "plugin"
    files = {p.relative_to(plugin): p for p in plugin.rglob("*") if p.is_file()}
    named = {name.as_posix(): p for name, p in files.items() if not LEFT_OUT & set(name.parts)}
    named |= {"LICENSE": ROOT / "LICENSE", "NOTICE": ROOT / "NOTICE", ICON[1]: plugin / ICON[0]}
    data = {name: p.read_bytes() for name, p in sorted(named.items())}
    manifest = ".codex-plugin/plugin.json"
    data[manifest] = data[manifest].replace(ICON[0].encode(), ICON[1].encode())
    return data


def build(out: Path) -> None:
    with zipfile.ZipFile(out, "x", zipfile.ZIP_DEFLATED) as archive:
        for name, data in contents().items():
            entry = zipfile.ZipInfo(name)  # its fixed date keeps the ZIP the same from one build to the next
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    build(Path(sys.argv[1]))
    print(sys.argv[1])
