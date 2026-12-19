"""Compare three builds on identical 64-byte MSET pipelines without sockets."""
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
ORDERS = tuple(permutations(BUILDS))
KEYS = (64, 262144)
EVENTS = (*CACHE_EVENTS, "branch-misses")


def schedule(rounds):
    if type(rounds) is not int or rounds <= 0 or rounds % len(ORDERS):
        raise ValueError("use complete six-round rotations")
    for i in range(rounds):
        for keys in KEYS if i % 2 == 0 else reversed(KEYS):
            for j in range(len(STAGES)):
                stage = STAGES[(i + j) % len(STAGES)]
                for build in ORDERS[i % len(ORDERS)]:
                    yield i + 1, keys, stage, build


def validate(data):
    calls = data["commands"]
    if type(calls) is not int or calls <= 0 or calls % (max(KEYS) // 4):
        raise ValueError("use a positive multiple of 65536 commands")
    hashes = data["sha256"]
    if set(hashes) != set(BUILDS) or len(set(hashes.values())) != len(BUILDS):
        raise ValueError("expected three distinct probes")
    for sample, expected in zip(data["samples"], schedule(data["rounds"]), strict=True):
        if tuple(sample.get(k) for k in ("round", "keys", "stage", "build")) != expected:
            raise ValueError("missing or out-of-order sample")
        if (any(type(sample.get(e)) is not int or sample[e] < 0 for e in (*EVENTS, "cpu_ns", "wait_ns"))
                or not all(sample[e] for e in ("instructions", "cycles", "cpu_ns"))
                or sample[HITS] > sample[L2]):
            raise ValueError("invalid counters")


def paired(rows, trial, base):
    # validate() checks that each build appears exactly once per round.
    def series(name):
        return (r for r in rows if r["build"] == name)

    pairs = list(zip(series(trial), series(base), strict=True))
    ratios = [x["cycles"] / y["cycles"] for x, y in pairs]
    return median(ratios) - 1, sum(x < 1 for x in ratios)


def report(data):
    validate(data)
    calls = data["commands"]
    print("keys stage build instructions cycles branch-misses L1-misses L2-misses cpu-ns wait-ns "
          "paired-cycles-vs-retained wins")
    for keys in KEYS:
        for stage in STAGES:
            rows = [r for r in data["samples"] if r["keys"] == keys and r["stage"] == stage]
            for name in BUILDS:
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
    print("keys full packed-minus-direct instructions branch-misses paired-cycles wins")
    for keys in KEYS:
        rows = [r for r in data["samples"] if r["keys"] == keys and r["stage"] == "full"]
        packed, direct = [[r for r in rows if r["build"] == name] for name in ("packed", "direct")]
        changes = [median((x[e] - y[e]) / calls for x, y in zip(packed, direct, strict=True))
                   for e in ("instructions", "branch-misses")]
        delta, wins = paired(rows, "packed", "direct")
        print(keys, "full packed-minus-direct", *(f"{x:+.4f}" for x in changes),
              f"{delta:+.1%}", f"{wins}/{len(packed)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probes", type=Path, help="directory containing retained, packed and direct")
    parser.add_argument("--cpu", type=int)
    parser.add_argument("--rounds", type=int, default=6)
    parser.add_argument("--commands", type=int, default=262144)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not args.probes:
        report(json.loads(args.output.read_text()))
        return
    if args.cpu not in os.sched_getaffinity(0):
        parser.error("choose an available CPU")
    paths = {name: (args.probes / name).resolve() for name in BUILDS}
    hashes = {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in paths.items()}
    data = dict(commands=args.commands, rounds=args.rounds, cpu=args.cpu, sha256=hashes, samples=[])
    if args.commands <= 0 or args.commands % (max(KEYS) // 4) or len(set(hashes.values())) != len(paths):
        parser.error("use distinct probes and a positive multiple of 65536 commands")
    for i, keys, stage, name in schedule(args.rounds):
        row = measure(paths[name], args.cpu, stage, keys, args.commands, events=EVENTS, scheduler=True)
        data["samples"].append(dict(round=i, keys=keys, stage=stage, build=name, **row))
        print(i, keys, stage, name, row["cycles"] / args.commands, flush=True)
    report(data)
    args.output.write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    main()
