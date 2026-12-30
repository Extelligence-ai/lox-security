"""Turns the raw logs from measure.sh into numbers: report.py DIR"""

import json
import pathlib
import statistics
import sys

root = pathlib.Path(sys.argv[1])


def read(name):
    return [json.loads(x) for x in (root / name).read_text().splitlines() if x.startswith("{")]


def findings(run, event="opened"):
    return [e for e in read(f"{run}.events.jsonl") if e["kind"] == "finding" and e["event"] == event]


def low(found):
    return sum(f.get("confidence") == "low" for f in found)


def ms(values):
    v = sorted(values)
    return f"median {statistics.median(v) * 1000:.0f} ms, min {v[0] * 1000:.0f}, max {v[-1] * 1000:.0f} (n={len(v)})"


print("host load before:", (root / "loadavg.txt").read_text().split()[0])
attacks, caught, missed, late, motion = [], [], [], 0, []
for run in sorted(p.name.split(".")[0] for p in root.glob("attacks*.actions.jsonl")):
    actions, opened, closed = (
        read(f"{run}.actions.jsonl"),
        findings(run),
        {f["finding_id"]: f for f in findings(run, "closed")},
    )
    attacks += actions
    for a in actions:
        # By name, or unnamed and first seen while this rogue was there.
        f = next(
            (
                f
                for f in opened
                if f["publisher"]["node"] == a["name"]
                or (
                    f["rule"] == "unidentified_publisher"
                    and a["appeared"] - 0.1 <= f["first_seen_unix"] <= a["left"] + 0.5
                )
            ),
            None,
        )
        if f is None:
            missed.append((run, a["name"], round(a["left"] - a["appeared"], 2)))
            continue
        opened.remove(f)
        caught.append((a, f))
        motion.append(closed.get(f["finding_id"], f)["motion"]["result"])
    late += len(opened)
print(
    f"attacks: {len(attacks)}, reached the robot {sum(a['reached_robot'] for a in attacks)}, caught {len(caught)} "
    f"({sum(f['rule'] == 'unidentified_publisher' for _, f in caught)} without a name, {low(f for _, f in caught)} low confidence), extra findings {late}"
)
print("  missed (run, name, seconds alive):", missed)
print("  detection after the publisher appeared:", ms([f["time_unix"] - a["appeared"] for a, f in caught]))
print("  detection after its first command:     ", ms([f["time_unix"] - a["first_command"] for a, f in caught]))
print("  motion result:", {r: motion.count(r) for r in sorted(set(motion))})
for run in ("clean", "crash"):
    n = len(read(f"{run}.actions.jsonl"))
    health = [e["state"] for e in read(f"{run}.events.jsonl") if e["kind"] == "health"]
    print(
        f"{run} restarts: {n}, false findings {len(findings(run))} ({low(findings(run))} low confidence), health changes {health}"
    )
a, f = read("impostor.actions.jsonl")[0], findings("impostor")
print("impostor beside the real node:", [(x["rule"], f"{x['time_unix'] - a['appeared']:.1f} s") for x in f])
