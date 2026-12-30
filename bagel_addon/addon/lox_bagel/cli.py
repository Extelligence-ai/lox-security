"""lox-bagel: Bagel's own MCP server with the read-only Lox tools added. This machine only."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

LOOPBACK = "127.0.0.1"


def _folder(text: str) -> Path:
    path = Path(text).expanduser()
    if not path.is_dir():
        raise argparse.ArgumentTypeError("is not a folder")
    return path.resolve()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="lox-bagel", description=__doc__)
    parser.add_argument("--lox-dir", required=True, type=_folder, help="folder Lox writes its findings to")
    parser.add_argument("--recordings", type=_folder, help="folder with .mcap recordings")
    parser.add_argument(
        "--transport",
        choices=["stdio", "both", "sse", "streamable-http"],
        default="stdio",
        help="default: stdio, for assistants that start the server themselves",
    )
    parser.add_argument("--port", type=int, default=8000, help=f"HTTP port on {LOOPBACK}, when not using stdio")
    parser.add_argument(
        "--check",
        action="store_true",
        help="load everything, say what is in the folders, and exit; makes the next start faster",
    )
    return parser


def main(argv=None) -> None:
    args = _parser().parse_args(argv)
    # Bagel's endpoint has no login. Set before Bagel is imported, because its server object is made on import, and
    # above any .env file Bagel reads. There is no option to listen anywhere else.
    os.environ["MCP_SERVER_HOST"] = LOOPBACK
    try:
        from bagel_mcp import server as bagel

        server, run = bagel.server, bagel.main
    except (ImportError, AttributeError) as error:
        sys.exit(f"lox-bagel: this version of Bagel is not supported ({type(error).__name__})")
    from .findings import FILES
    from .recording import MAX_FILES, Recordings
    from .tools import register

    register(server, args.lox_dir, args.recordings)
    if args.check:
        there = [name for name in FILES if (args.lox_dir / name).is_file()]
        found, cut = Recordings(args.recordings).files() if args.recordings else ([], False)
        count = f"more than {MAX_FILES}; only the first {MAX_FILES} are searched" if cut else len(found)
        print(f"Ready. Lox folder: {', '.join(there) or 'nothing from Lox yet'}. Recordings: {count}.")
        return
    run(["--transport", args.transport, "--host", LOOPBACK, "--port", str(args.port)])
