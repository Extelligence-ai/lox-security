"""Turns the raw logs from takeover.sh into numbers: takeover_report.py DIR"""

import json
import pathlib
import statistics
import sys
from collections import Counter

root = pathlib.Path(sys.argv[1])


def read(path):
    return [json.loads(x) for x in path.read_text().splitlines() if x.startswith("{")]


def opened(name):
    found = read(root / f"{name}.events.jsonl")
    return [e for e in found if e["kind"] == "finding" and e["event"] == "opened"]


def kinds(found):
    return dict(Counter(f"{f['rule']}, {f['confidence']}" for f in found)) or "none"


for kind, where in (
    ("lan", "another machine"),
    ("early", "another machine, right after the watcher started"),
    ("key", "another machine with its own valid key"),
    ("nokey", "a program without a key"),
    ("open", "a program without a key, where the governance file lets it in"),
    ("stolen", "another machine with a copy of the real node's key"),
    ("holder", "the same machine, the real program and user with another valid key"),
    ("copied", "the same machine, the real program and user with a copy of the real node's key"),
    ("service", "a new container of another compose service, often with the freed address"),
    ("unlisted", "the same, with only the name approved"),
    ("nosocket", "the same, where the watcher sees processes but not Docker"),
    ("hand", "a new container with the real image and program, started by hand"),
    ("labels", "the same, with compose's labels copied"),
    ("copy", "the real container: a second copy of the program, started by hand beside the first"),
    ("login", "a login shell: the real program, while its systemd unit is stopped"),
    ("beside", "a login shell: the real program, beside the systemd unit"),
    ("impostor", "a program that started before Lox at boot"),
    ("impostor_names", "the same, with only the name approved"),
    ("away", "a program that came while the watcher was stopped, with only the name approved"),
    ("spy", "beside the real node: another machine with a copy of its key that sends no command"),
    ("silent", "beside the real node: the same, without the usual ROS 2 topics"),
    ("spyhere", "beside the real node: the same as the first, on the same machine"),
    ("second", "beside the real node: a second copy of its program and key on the same machine"),
    ("oldlist", "beside the real node: the same as the first, with a list that does not say how many may hold a key"),
    ("third", "beside the real node: the same as the first, where the owner allows two programs with this key"),
    ("bridge", "another container on the same bridge"),
    ("fixed", "another container on the same bridge, only the real one's address approved"),
    ("freed", "a new container on the same bridge that may get the freed address"),
    ("before", "another machine, there before the watcher started"),
    ("same", "the same machine"),
    ("program", "the same machine, another program"),
    ("user", "the same machine, the real program run by another user"),
    ("twin", "the same machine, the real program run by the same user"),
):
    tried, reached, caught, other = 0, [], [], []
    if not any(root.glob(f"{kind}[0-9]*.actions.jsonl")) and not (root / f"{kind}.actions.jsonl").exists():
        continue
    for path in sorted([*root.glob(f"{kind}[0-9]*.actions.jsonl"), *root.glob(f"{kind}.actions.jsonl")]):
        if not (root / path.name.replace("actions", "events")).exists():
            print(f"{path.name}: this run did not finish and is left out")
            continue
        found = opened(path.name.split(".")[0])
        for a in read(path):
            tried += 1
            reached.append(a.get("reached_robot"))
            f = next((f for f in found if a["appeared"] - 0.1 <= f["first_seen_unix"] <= a["left"]), None)
            if f:
                found.remove(f)
                caught.append((a, f))
        other += found
    print(
        f"{'' if where.startswith('beside') else 'takeover from '}{where}: {tried} tried, {len(caught)} caught: {kinds(f for _, f in caught)}; other: {kinds(other)}"
    )
    if False in reached:
        print(f"  the robot heard {reached.count(True)} of them")
    if caught:
        after = sorted(f["time_unix"] - a["appeared"] for a, f in caught)
        print(f"  seconds after it appeared: median {statistics.median(after):.2f}, max {after[-1]:.2f}")
        print("  example:", caught[0][1]["message"])
    for f in other:
        print("  other:", f["message"])
for kind in ("clean", "crash", "containers", "units", "boots", "again"):
    if not (root / f"{kind}.actions.jsonl").exists():
        continue
    actions = read(root / f"{kind}.actions.jsonl")
    notes = [e for e in read(root / f"{kind}.events.jsonl") if e["kind"] == "note" and "replacement" in e]
    print(
        f"{kind} restarts: {len(actions)}, findings: {kinds(opened(kind))}; noted as ordinary: {len(notes)} "
        f"{dict(Counter(n['replacement']['previous'] for n in notes))}"
    )
    if kind == "containers":
        print("  addresses:", dict(Counter((a["restart"], a["address"]) for a in actions)))
        for f in opened(kind):
            print("  ", f["message"])
