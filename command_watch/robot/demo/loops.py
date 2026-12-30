"""Repeats for the measurements: loops.py attacks N | clean N [SECONDS_BEFORE_THE_FIRST] | crash N [SECONDS]."""

import json
import pathlib
import random
import signal
import subprocess
import sys
import time

here = pathlib.Path(__file__).parent
kind, count = sys.argv[1], int(sys.argv[2])
rng = random.Random(1)
if kind == "attacks":
    for i in range(count):
        subprocess.run([sys.executable, here / "rogue.py", f"rogue_{i:02d}", "1"], check=True)
        time.sleep(0.8 + rng.random() * 0.3)  # let the robot stop; vary the phase against the poll
else:
    # The approved controller, restarted over and over; the last one is left running.
    for i in range(count + 1):
        p = subprocess.Popen([sys.executable, here / "controller.py"], stdout=subprocess.PIPE, text=True)
        assert p.stdout.readline() == "up\n"  # its publisher exists, so this is a real restart
        time.sleep(1.5 + rng.random() / 2 + (float(sys.argv[3]) if i == 0 and sys.argv[3:] else 0))
        if i < count:
            p.send_signal(signal.SIGTERM if kind == "clean" else signal.SIGKILL)
            p.wait()
            print(json.dumps({"restart": i, "kind": kind, "exit": p.returncode}), flush=True)
    time.sleep(36)  # longer than restart_grace_s, so a late false alarm would show
    p.kill()
