"""Compare SINTERCARD builds on one CPU without sockets, RESP parsing or dispatch."""
import argparse
import hashlib
import json
import os
import subprocess
from pathlib import Path
from statistics import median

from map_probe import EVENTS, counters

# Optional AMD counters. Require one group throughout each process.
FRONTEND = EVENTS + ("branch-misses:u", "de_no_dispatch_per_slot.no_ops_from_frontend:u",
                     "op_cache_hit_miss.op_cache_miss:u", "L1-dcache-load-misses:u")

# Tenth hit, operations per process. Amortize startup and set construction
# over roughly the same number of member visits in each case.
CASES = [(10, 524288), (21, 262144), (100, 65536)]


def order(names, rounds):
    if len(names) < 2 or len(set(names)) != len(names) or rounds < 1 or rounds % len(names):
        raise ValueError("use full rotations of distinct builds")
    for i in range(rounds):
        shift = i % len(names)
        for rank, count in CASES if i % 2 == 0 else reversed(CASES):
            for name in names[shift:] + names[:shift]:
                yield i + 1, rank, count, name


def summarize(report):
    names = list(report["sha256"])
    rows = report["samples"]
    if len(set(report["sha256"].values())) != len(names):
        raise ValueError("expected distinct binaries")
    expected = list(order(names, report["rounds"]))
    if expected != [(r["round"], r["rank"], r["iterations"], r["build"]) for r in rows]:
        raise ValueError("unexpected workload or incomplete rotation")
    events = FRONTEND if report.get("frontend") else EVENTS
    for event in events:
        field = event.removesuffix(":u")
        print(field, "per call", *names)
        for rank, count in CASES:
            values = [[(r[field] - r["setup"][field]) / count for r in rows
                       if r["rank"] == rank and r["build"] == name] for name in names]
            if any(n <= 0 for group in values for n in group):
                raise ValueError("invalid counter")
            print(rank, *(round(median(v), 1) for v in values))
            for name, previous in zip(names[:-1], values[:-1], strict=True):
                wins = sum(x < y for x, y in zip(values[-1], previous, strict=True))
                print(f"  vs {name} {median(values[-1]) / median(previous) - 1:+.1%} ({wins}/{len(previous)})")


def measure(cpu, path, rank, iterations, events):
    cmd = ["taskset", "-c", str(cpu), "perf", "stat", "-x,", "--no-big-num",
           "-e", "{" + ",".join(events) + "}", "--", path, "probe", str(rank), str(iterations)]
    result = subprocess.run(cmd, stderr=subprocess.PIPE, text=True, env=dict(os.environ, LC_ALL="C"))
    if result.returncode:
        raise RuntimeError(f"{cmd} failed\n{result.stderr}")
    return counters(result.stderr, events)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cpu", type=int)
    parser.add_argument("--frontend", action="store_true", help="also measure AMD dispatch slots and cache misses")
    parser.add_argument("--rounds", type=int, default=9)
    parser.add_argument("--builds", type=Path, nargs="+")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not args.builds:
        summarize(json.loads(args.output.read_text()))
        return
    if args.cpu not in os.sched_getaffinity(0):
        parser.error("choose an available CPU")
    builds = {p.name: p.resolve() for p in args.builds}
    hashes = {n: hashlib.sha256(p.read_bytes()).hexdigest() for n, p in builds.items()}
    if len(set(hashes.values())) != len(args.builds):
        parser.error("use distinct binary names and contents")
    rows = []
    report = dict(cpu=args.cpu, rounds=args.rounds, sha256=hashes, samples=rows)
    events = FRONTEND if args.frontend else EVENTS
    if args.frontend:
        report["frontend"] = True
    for i, rank, count, name in order(list(builds), args.rounds):
        # A run with zero calls still builds, verifies and drops both sets.
        setup = measure(args.cpu, builds[name], rank, 0, events)
        total = measure(args.cpu, builds[name], rank, count, events)
        rows.append(dict(round=i, rank=rank, iterations=count, build=name, setup=setup, **total))
    summarize(report)
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
