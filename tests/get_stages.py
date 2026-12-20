"""Profile warmed GET replay and compare two encoders on identical requests."""
import argparse
import hashlib
import json
import os
from pathlib import Path
from statistics import median

from mset_cache import measure_command
from parse_instructions import CYCLE_EVENTS

STAGES = ("parse", "lookup", "reply", "full")
BUILDS = ("before", "after")
WIDTHS = (0, 9, 10, 16, 99, 100, 128, 129, 256)


def cases(i):
    stages = STAGES[i % len(STAGES):] + STAGES[:i % len(STAGES)]
    for depth in ((1, 16) if i % 2 == 0 else (16, 1)):
        for stage in stages:
            yield depth, 64, stage
    for size in WIDTHS if i % 2 == 0 else reversed(WIDTHS):
        yield 16, size, "full"


def order(rounds):
    if rounds <= 0 or rounds % len(STAGES):
        raise ValueError("use complete four-round rotations")
    for i in range(rounds):
        for depth, size, stage in cases(i):
            for name in BUILDS if i % 2 == 0 else reversed(BUILDS):
                yield i + 1, depth, size, stage, name


def report(data):
    count = data["commands"]
    hashes = data["sha256"]
    if count <= 0 or count % 10000 or set(hashes) != set(BUILDS) or len(set(hashes.values())) != 2:
        raise ValueError("expected complete sweeps and two distinct probes")
    groups = {case: {name: [] for name in BUILDS} for case in cases(0)}
    for expected, row in zip(order(data["rounds"]), data["samples"], strict=True):
        if tuple(row[k] for k in ("round", "depth", "bytes", "stage", "build")) != expected:
            raise ValueError("unexpected measurement order")
        if (any(type(row.get(k)) is not int or row[k] <= 0 for k in CYCLE_EVENTS[:-1])
                or type(row.get("branch-misses")) is not int
                or not 0 <= row["branch-misses"] <= row["branches"] <= row["instructions"]):
            raise ValueError("invalid perf counters")
        _, depth, size, stage, name = expected
        groups[depth, size, stage][name].append(row)
    for field in CYCLE_EVENTS:
        print(field, "per GET, depth bytes stage before after paired change wins")
        for case, group in groups.items():
            a, b = [[r[field] / count for r in group[name]] for name in BUILDS]
            pairs = list(zip(a, b, strict=True))
            delta = f"{median(y / x for x, y in pairs) - 1:+.1%}" if all(a) else "n/a"
            print(*case, f"{median(a):.3f}", f"{median(b):.3f}", delta,
                  f"{sum(y < x for x, y in pairs)}/{len(pairs)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--builds", type=Path, nargs=2, metavar=("BEFORE", "AFTER"))
    parser.add_argument("--cpu", type=int)
    parser.add_argument("--rounds", type=int, default=4)
    parser.add_argument("--commands", type=int, default=500000)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not args.builds:
        report(json.loads(args.output.read_text()))
        return
    if args.cpu not in os.sched_getaffinity(0) or args.commands <= 0 or args.commands % 10000:
        parser.error("choose an available CPU and a positive multiple of 10000 commands")
    binaries = dict(zip(BUILDS, args.builds, strict=True))
    hashes = {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in binaries.items()}
    if len(set(hashes.values())) != 2:
        parser.error("expected distinct probes")
    rows = []
    for i, depth, size, stage, name in order(args.rounds):
        cmd = ["taskset", "-c", str(args.cpu), binaries[name].resolve(), "probe",
               str(STAGES.index(stage)), str(args.commands), str(depth), str(size)]
        counts = measure_command(cmd, b"ready\n", CYCLE_EVENTS)
        rows.append(dict(round=i, depth=depth, bytes=size, stage=stage, build=name, **counts))
    data = dict(commands=args.commands, rounds=args.rounds, cpu=args.cpu, sha256=hashes, samples=rows)
    report(data)
    args.output.write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    main()
