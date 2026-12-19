"""Compare SINTERCARD handlers or string pipelines on one CPU without sockets."""
import argparse
import hashlib
import json
import os
import subprocess
from pathlib import Path
from statistics import median

from bench import OPTION_COMMANDS
from map_probe import EVENTS, counters

# Optional AMD counters. Require one group throughout each process.
FRONTEND = EVENTS + ("branch-misses:u", "de_no_dispatch_per_slot.no_ops_from_frontend:u",
                     "op_cache_hit_miss.op_cache_miss:u", "L1-dcache-load-misses:u")

# Tenth hit, operations per process. Amortize startup and set construction
# over roughly the same number of member visits in each case.
CASES = [(10, 524288), (21, 262144), (100, 65536)]
GET_CASES = [(1, 1000000), (16, 1000000)]
OPTION_CASES = [(name, 500000) for name in ("GET", *OPTION_COMMANDS)]
WORKLOADS = {"SINTERCARD": (CASES, "rank"), "GET": (GET_CASES, "pipeline"),
             "options": (OPTION_CASES, "command")}


def order(names, rounds, cases=CASES):
    if len(names) < 2 or len(set(names)) != len(names) or rounds < 1 or rounds % len(names):
        raise ValueError("use full rotations of distinct builds")
    for i in range(rounds):
        shift = i % len(names)
        for case, count in cases if i % 2 == 0 else reversed(cases):
            for name in names[shift:] + names[:shift]:
                yield i + 1, case, count, name


def summarize(report):
    names = list(report["sha256"])
    rows = report["samples"]
    if len(set(report["sha256"].values())) != len(names):
        raise ValueError("expected distinct binaries")
    workload = report.get("workload", "SINTERCARD")
    if workload not in WORKLOADS:
        raise ValueError("unexpected workload")
    cases, key = WORKLOADS[workload]
    expected = list(order(names, report["rounds"], cases))
    if expected != [(r["round"], r[key], r["iterations"], r["build"]) for r in rows]:
        raise ValueError("unexpected workload or incomplete rotation")
    events = FRONTEND if report.get("frontend") else EVENTS
    for event in events:
        field = event.removesuffix(":u")
        print(field, "per call", *names)
        for case, count in cases:
            values = [[(r[field] - r["setup"][field]) / count for r in rows
                       if r[key] == case and r["build"] == name] for name in names]
            if any(n <= 0 for group in values for n in group):
                raise ValueError("invalid counter")
            precision = 3 if field == "branch-misses" else 1
            print(case, *(round(median(v), precision) for v in values))
            for name, previous in zip(names[:-1], values[:-1], strict=True):
                ratios = [x / y for x, y in zip(values[-1], previous, strict=True)]
                wins = sum(r < 1 for r in ratios)
                print(f"  vs {name} {median(values[-1]) / median(previous) - 1:+.1%} "
                      f"({wins}/{len(previous)}), paired {median(ratios) - 1:+.1%}")


def measure(cpu, path, case, iterations, events):
    cmd = ["taskset", "-c", str(cpu), "perf", "stat", "-x,", "--no-big-num",
           "-e", "{" + ",".join(events) + "}", "--", path, "probe", str(case), str(iterations)]
    result = subprocess.run(cmd, stderr=subprocess.PIPE, text=True, env=dict(os.environ, LC_ALL="C"))
    if result.returncode:
        raise RuntimeError(f"{cmd} failed\n{result.stderr}")
    return counters(result.stderr, events)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cpu", type=int)
    workloads = parser.add_mutually_exclusive_group()
    workloads.add_argument("--get", dest="workload", action="store_const", const="GET",
                           help="use get-probe.patch at depths 1 and 16")
    workloads.add_argument("--options", dest="workload", action="store_const", const="options",
                           help="use options-probe.patch at depth 16")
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
    cases, key = WORKLOADS[args.workload or "SINTERCARD"]
    if args.workload:
        report["workload"] = args.workload
    for i, case, count, name in order(list(builds), args.rounds, cases):
        # Zero calls still construct, verify and drop the workload.
        setup = measure(args.cpu, builds[name], case, 0, events)
        total = measure(args.cpu, builds[name], case, count, events)
        rows.append(dict(round=i, iterations=count, build=name, setup=setup, **{key: case}, **total))
    summarize(report)
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
