"""Measure four MSET stages after seeding and warming the store."""
import argparse
import hashlib
import json
import os
import select
import subprocess
from pathlib import Path
from statistics import median

from mset_probe import STAGES
from parse_instructions import counting

KEYS = (64, 1024, 16384, 262144)
L1 = "L1-dcache-load-misses"
L2 = "l2_cache_req_stat.dc_access_in_l2"
HITS = "l2_cache_req_stat.dc_hit_in_l2"
EVENTS = ("instructions", "cycles", L1, L2, HITS)


def order(rounds, paired=False):
    if rounds <= 0 or rounds % len(STAGES):
        raise ValueError("use complete four-round rotations")
    for i in range(rounds):
        for keys in KEYS if i % 2 == 0 else reversed(KEYS):
            if paired:
                for name in (("before", "after") if i % 2 == 0 else ("after", "before")):
                    yield i + 1, keys, "full", name
            else:
                for j in range(len(STAGES)):
                    yield i + 1, keys, STAGES[(i + j) % len(STAGES)], None


def barrier(proc):
    if not select.select([proc.stdout], [], [], 60)[0] or proc.stdout.readline() != b"ready\n":
        raise RuntimeError("MSET probe did not reach the measurement barrier")


def measure(binary, cpu, stage, keys, calls):
    cmd = ["taskset", "-c", str(cpu), binary, "probe", str(STAGES.index(stage)), str(calls), str(keys)]
    counts = {}
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        try:
            barrier(proc)
            with counting(proc.pid, counts, EVENTS):
                proc.stdin.write(b"+")
                proc.stdin.flush()
                barrier(proc)
            proc.stdin.write(b"+")
            proc.stdin.flush()
            if proc.wait(timeout=60):
                raise RuntimeError("MSET probe failed final value checks")
        finally:
            if proc.poll() is None:
                proc.kill()
    # Each probe must have one thread for the whole run.
    result = {}
    for field in EVENTS:
        result[field], = counts[field]
    return result


def report(data):
    calls = data["commands"]
    if calls <= 0 or calls % (max(KEYS) // 4):
        raise ValueError("use whole sweeps of all four working sets")
    rows = data["samples"]
    paired = isinstance(data["sha256"], dict)
    if paired and (set(data["sha256"]) != {"before", "after"}
                   or len(set(data["sha256"].values())) != 2):
        raise ValueError("expected distinct probes")
    for row, expected in zip(rows, order(data["rounds"], paired), strict=True):
        if (row["round"], row["keys"], row["stage"], row.get("build")) != expected:
            raise ValueError("unexpected measurement order")
        if (any(type(row.get(e)) is not int or row[e] < 0 for e in EVENTS)
                or row["instructions"] == 0 or row["cycles"] == 0 or row[HITS] > row[L2]):
            raise ValueError("invalid cache counters")
    if paired:
        print("keys metric before after paired change wins")
        for keys in KEYS:
            for field in ("instructions", "cycles", L1, "L2-misses"):
                def value(r):
                    return r[L2] - r[HITS] if field == "L2-misses" else r[field]

                a, b = [[value(s) / calls for s in rows if s["keys"] == keys and s["build"] == name]
                        for name in ("before", "after")]
                pairs = list(zip(a, b, strict=True))
                delta = f"{median(y / x for x, y in pairs) - 1:+.1%}" if all(a) else "n/a"
                print(keys, field, f"{median(a):.3f}", f"{median(b):.3f}", delta,
                      f"{sum(y < x for x, y in pairs)}/{len(a)}")
        return
    print("keys stage instructions cycles L1-misses L2-accesses L2-misses per command")
    for keys in KEYS:
        for stage in STAGES:
            group = [s for s in rows if s["keys"] == keys and s["stage"] == stage]
            fields = [median(s[e] / calls for s in group) for e in EVENTS[:-1]]
            fields.append(median((s[L2] - s[HITS]) / calls for s in group))
            print(keys, stage, *(f"{v:.3f}" for v in fields))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--binary", type=Path)
    mode.add_argument("--compare", nargs=2, type=Path, metavar=("BEFORE", "AFTER"))
    parser.add_argument("--cpu", type=int)
    parser.add_argument("--rounds", type=int, default=8)
    parser.add_argument("--commands", type=int, default=262144)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.binary is None and args.compare is None:
        report(json.loads(args.output.read_text()))
        return
    if args.cpu not in os.sched_getaffinity(0) or args.commands <= 0 or args.commands % (max(KEYS) // 4):
        parser.error("choose an available CPU and a positive multiple of 65536 commands")
    binaries = dict(zip(("before", "after"), args.compare, strict=True)) if args.compare else {None: args.binary}
    hashes = {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in binaries.items()}
    if len(set(hashes.values())) != len(binaries):
        parser.error("expected distinct probes")
    samples = []
    data = dict(commands=args.commands, rounds=args.rounds, cpu=args.cpu, samples=samples,
                sha256=hashes if args.compare else hashes[None])
    for i, keys, stage, name in order(args.rounds, bool(args.compare)):
        row = measure(binaries[name].resolve(), args.cpu, stage, keys, args.commands)
        if name:
            row["build"] = name
        samples.append(dict(round=i, keys=keys, stage=stage, **row))
        print(i, keys, stage, row["cycles"] / args.commands, flush=True)
    report(data)
    args.output.write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    main()
