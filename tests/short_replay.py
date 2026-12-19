"""Compare builds on identical 64-byte MSET pipelines without sockets."""
import argparse
import hashlib
from itertools import permutations
import json
import os
from pathlib import Path
from statistics import median

from mset_cache import measure
from mset_probe import STAGES
from parse_instructions import CACHE_EVENTS, HITS, L1, L2

BUILDS = ("retained", "packed", "direct")
TAG_BUILDS = ("retained", "byte", "word")
WRITE_BUILDS = ("retained", "first", "packed", "packed-first")
GROUPS = {"strings": BUILDS, "tags": TAG_BUILDS, "writes": WRITE_BUILDS}
KEYS = (64, 262144)
EVENTS = (*CACHE_EVENTS, "branch-misses")


def schedule(rounds, builds=BUILDS):
    if builds == WRITE_BUILDS:
        # A four-round Williams design balances positions and adjacent pairs.
        orders = [tuple(builds[(i + j) % 4] for j in (0, 1, 3, 2)) for i in range(4)]
        stages = ("full",)
    else:
        orders = tuple(permutations(builds))
        stages = STAGES
    if type(rounds) is not int or rounds <= 0 or rounds % len(orders):
        raise ValueError(f"use complete rotations of {len(orders)} rounds")
    for i in range(rounds):
        for keys in KEYS if i % 2 == 0 else reversed(KEYS):
            for j in range(len(stages)):
                stage = stages[(i + j) % len(stages)]
                for build in orders[i % len(orders)]:
                    yield i + 1, keys, stage, build


def validate(data):
    calls = data["commands"]
    if type(calls) is not int or calls <= 0 or calls % (max(KEYS) // 4):
        raise ValueError("use a positive multiple of 65536 commands")
    builds = GROUPS.get(data.get("comparison", "strings"))
    if builds is None:
        raise ValueError("unknown replay comparison")
    hashes = data["sha256"]
    if set(hashes) != set(builds) or len(set(hashes.values())) != len(builds):
        raise ValueError(f"expected {len(builds)} distinct probes")
    for sample, expected in zip(data["samples"], schedule(data["rounds"], builds), strict=True):
        if tuple(sample.get(k) for k in ("round", "keys", "stage", "build")) != expected:
            raise ValueError("missing or out-of-order sample")
        if (any(type(sample.get(e)) is not int or sample[e] < 0 for e in (*EVENTS, "cpu_ns", "wait_ns"))
                or not all(sample[e] for e in ("instructions", "cycles", "cpu_ns"))
                or sample[HITS] > sample[L2]):
            raise ValueError("invalid counters")
    return builds


def paired(rows, trial, base):
    # validate() checks that each build appears exactly once per round.
    def series(name):
        return (r for r in rows if r["build"] == name)

    pairs = list(zip(series(trial), series(base), strict=True))
    ratios = [x["cycles"] / y["cycles"] for x, y in pairs]
    return median(ratios) - 1, sum(x < 1 for x in ratios)


def report(data):
    builds = validate(data)
    calls = data["commands"]
    print("keys stage build instructions cycles branch-misses L1-misses L2-misses cpu-ns wait-ns "
          "paired-cycles-vs-retained wins")
    for keys in KEYS:
        for stage in (("full",) if builds == WRITE_BUILDS else STAGES):
            rows = [r for r in data["samples"] if r["keys"] == keys and r["stage"] == stage]
            for name in builds:
                group = [r for r in rows if r["build"] == name]
                values = [median(r[e] / calls for r in group)
                          for e in ("instructions", "cycles", "branch-misses", L1)]
                values.append(median((r[L2] - r[HITS]) / calls for r in group))
                values.extend(median(r[e] / calls for r in group) for e in ("cpu_ns", "wait_ns"))
                diff = "-"
                if name != "retained":
                    delta, wins = paired(rows, name, "retained")
                    diff = f"{delta:+.1%} {wins}/{len(group)}"
                print(keys, stage, name, *(f"{x:.3f}" for x in values), diff)
    if builds == WRITE_BUILDS:
        comparisons = [("first", "retained"), ("packed-first", "packed")]
    else:
        comparisons = [builds[1:]]
    for trial, base in comparisons:
        report_pair(data, trial, base)


def report_pair(data, trial, base):
    calls = data["commands"]
    label = f"{trial}-minus-{base}"
    print("keys full", label, "instructions branch-misses paired-cycles wins")
    for keys in KEYS:
        rows = [r for r in data["samples"] if r["keys"] == keys and r["stage"] == "full"]
        a, b = [[r for r in rows if r["build"] == name] for name in (trial, base)]
        changes = [median((x[e] - y[e]) / calls for x, y in zip(a, b, strict=True))
                   for e in ("instructions", "branch-misses")]
        delta, wins = paired(rows, trial, base)
        print(keys, "full", label, *(f"{x:+.4f}" for x in changes),
              f"{delta:+.1%}", f"{wins}/{len(a)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probes", type=Path, help="directory containing the named probes")
    parser.add_argument("--comparison", choices=GROUPS, help="strings uses retained, packed, direct (default). "
                        "tags uses retained, byte, word. writes compares both write paths "
                        "in the retained and packed layouts with full dispatch only")
    parser.add_argument("--cpu", type=int)
    parser.add_argument("--rounds", type=int)
    parser.add_argument("--commands", type=int, default=262144)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not args.probes:
        data = json.loads(args.output.read_text())
        if args.comparison and data.get("comparison", "strings") != args.comparison:
            parser.error("saved comparison does not match requested probes")
        report(data)
        return
    if args.cpu not in os.sched_getaffinity(0):
        parser.error("choose an available CPU")
    comparison = args.comparison or "strings"
    builds = GROUPS[comparison]
    paths = {name: (args.probes / name).resolve() for name in builds}
    hashes = {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in paths.items()}
    rounds = args.rounds if args.rounds is not None else (8 if builds == WRITE_BUILDS else 6)
    data = dict(comparison=comparison, commands=args.commands, rounds=rounds, cpu=args.cpu,
                sha256=hashes, samples=[])
    if args.commands <= 0 or args.commands % (max(KEYS) // 4) or len(set(hashes.values())) != len(paths):
        parser.error("use distinct probes and a positive multiple of 65536 commands")
    for i, keys, stage, name in schedule(rounds, builds):
        row = measure(paths[name], args.cpu, stage, keys, args.commands, events=EVENTS, scheduler=True)
        data["samples"].append(dict(round=i, keys=keys, stage=stage, build=name, **row))
        print(i, keys, stage, name, row["cycles"] / args.commands, flush=True)
    report(data)
    args.output.write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    main()
