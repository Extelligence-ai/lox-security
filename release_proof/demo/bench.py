"""Time `lox-verify verify` on one large model file. Usage: uv run python demo/bench.py [GiB]

"Uncached" is the first read after writing around the page cache; "cached" repeats it from memory.
CPU time is shown because wall time depends on what else the machine is doing.
"""

import fcntl
import os
import platform
import resource
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def main():
    gib = float(sys.argv[1]) if len(sys.argv) > 1 else 4
    bin_ = Path(sys.executable).parent
    env = {**os.environ, "LOX_KEY_PASSPHRASE": secrets.token_hex(16)}
    with tempfile.TemporaryDirectory(prefix="lox-bench-") as work:

        def run(tool, *args):
            subprocess.run([bin_ / tool, *args], cwd=work, env=env, check=True, stdout=subprocess.DEVNULL)

        model = Path(work, "files/model.bin")
        model.parent.mkdir()
        block = os.urandom(8 << 20)

        def write():
            with model.open("wb", buffering=0) as out:
                if sys.platform == "darwin":
                    fcntl.fcntl(out, fcntl.F_NOCACHE, 1)
                for _ in range(int(gib * 128)):
                    out.write(block)
                os.fsync(out.fileno())
                if hasattr(os, "posix_fadvise"):
                    os.posix_fadvise(out.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)

        write()
        for name in ("root", "release"):
            run("lox-sign", "keygen", name)
        run(
            "lox-sign",
            "root",
            "--root-key",
            "root.pub.json",
            "--release-key",
            "release.pub.json",
            "--sign",
            "root.pem",
            "--out",
            "b",
        )
        run(
            "lox-sign",
            "release",
            "--id",
            "bench",
            "--version",
            "1",
            "--sequence",
            "1",
            "--robot",
            "r",
            "--files",
            "files",
            "--sign",
            "release.pem",
            "--out",
            "b",
        )
        run("lox-verify", "init", "--state", "s", "--root", "b/1.root.json", "--robot", "r")
        write()  # Same bytes again, so signing has not left the file in the page cache.
        print(
            f"{platform.system()} {platform.machine()}, {gib:g} GiB file, load {os.getloadavg()[0]:.0f} "
            f"on {os.cpu_count()} CPUs"
        )
        for label, extra in (
            ("manifest only", ["--manifest-only"]),
            ("uncached", ["--files", "files"]),
            ("cached", ["--files", "files"]),
            ("cached", ["--files", "files"]),
        ):
            before, started = resource.getrusage(resource.RUSAGE_CHILDREN), time.monotonic()
            run("lox-verify", "verify", "b", "--state", "s", *extra)
            wall = time.monotonic() - started
            after = resource.getrusage(resource.RUSAGE_CHILDREN)
            cpu = after.ru_utime + after.ru_stime - before.ru_utime - before.ru_stime
            speed = "" if "only" in label else f", {gib / wall:.2f} GiB/s wall, {gib / cpu:.2f} GiB/s of CPU time"
            print(
                f"{label:14} {wall:6.2f} s wall, {cpu:6.2f} s CPU{speed}, "
                f"peak {after.ru_maxrss / (1 << 20 if sys.platform == 'darwin' else 1 << 10):.0f} MiB"
            )


if __name__ == "__main__":
    main()
