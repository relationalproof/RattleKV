"""Compare four stages of an in-memory P16 MSET workload on one CPU."""
import argparse
import hashlib
import json
import os
from pathlib import Path
from statistics import median

from card_probe import measure
from map_probe import EVENTS

STAGES = ("parse", "lookup", "overwrite", "full")
SETUP = 64


def order(rounds):
    if rounds <= 0 or rounds % 4:
        raise ValueError("choose complete four-round rotations")
    for i in range(rounds):
        for j in range(len(STAGES)):
            stage = STAGES[(i + j) % len(STAGES)]
            for build in (("before", "after") if i % 2 == 0 else ("after", "before")):
                yield i + 1, stage, build


def report(data):
    hashes = data["sha256"]
    if set(hashes) != {"before", "after"} or hashes["before"] == hashes["after"]:
        raise ValueError("expected distinct before and after probes")
    count = data["iterations"]
    if data["setup"] != SETUP or count <= SETUP or count % SETUP:
        raise ValueError("invalid iteration count")
    rows = data["samples"]
    for expected, row in zip(order(data["rounds"]), rows, strict=True):
        if (row["round"], row["stage"], row["build"]) != expected:
            raise ValueError("unexpected measurement order")
        for field in ("instructions", "cycles"):
            if not row[field] > row["setup"][field] > 0:
                raise ValueError("invalid counter")
    for field in ("instructions", "cycles"):
        print(field, "per command, before, after, median paired change, wins")
        for stage in STAGES:
            groups = [[(r[field] - r["setup"][field]) / (count - SETUP)
                       for r in rows if r["stage"] == stage and r["build"] == name]
                      for name in ("before", "after")]
            ratios = [b / a for a, b in zip(*groups, strict=True)]
            print(stage, *(round(median(g), 1) for g in groups),
                  f"{median(ratios)-1:+.1%}", f"{sum(v < 1 for v in ratios)}/{len(ratios)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cpu", type=int)
    parser.add_argument("--rounds", type=int, default=8)
    parser.add_argument("--iterations", type=int, default=1048576)
    parser.add_argument("--builds", type=Path, nargs=2, metavar=("BEFORE", "AFTER"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not args.builds:
        report(json.loads(args.output.read_text()))
        return
    if args.cpu not in os.sched_getaffinity(0) or args.iterations <= SETUP or args.iterations % SETUP:
        parser.error("choose an available CPU and a multiple of 64 greater than 64")
    builds = dict(zip(("before", "after"), args.builds, strict=True))
    hashes = {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in builds.items()}
    if len(set(hashes.values())) != 2:
        parser.error("expected two distinct probes")
    samples = []
    for i, stage, build in order(args.rounds):
        def read(n):
            return measure(args.cpu, builds[build], STAGES.index(stage), n, EVENTS)

        samples.append(dict(round=i, stage=stage, build=build, setup=read(SETUP), **read(args.iterations)))
    data = dict(cpu=args.cpu, sha256=hashes, rounds=args.rounds, iterations=args.iterations,
                setup=SETUP, samples=samples)
    report(data)
    args.output.write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    main()
