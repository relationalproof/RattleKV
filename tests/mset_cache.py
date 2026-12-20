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
from shard_bench import thread_ns
from parse_instructions import CACHE_EVENTS, HITS, L1, L2, counting

KEYS = (64, 1024, 16384, 262144)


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


def barrier(proc, marker):
    if not select.select([proc.stdout], [], [], 60)[0] or proc.stdout.readline() != marker:
        raise RuntimeError("probe did not reach the measurement barrier")


def measure(binary, cpu, stage, keys, calls, *, ordered=False, events=CACHE_EVENTS, scheduler=False):
    cmd = ["taskset", "-c", str(cpu), binary, "probe", str(STAGES.index(stage)), str(calls), str(keys)]
    marker = b"ready\n"
    if ordered:
        cmd.append("ordered")
        marker = b"ordered\n"
    return measure_command(cmd, marker, events, scheduler)


def measure_command(cmd, marker, events, scheduler=False):
    counts = {}
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        try:
            barrier(proc, marker)
            with counting(proc.pid, counts, events):
                if scheduler:
                    start = thread_ns(proc.pid)[str(proc.pid)]
                proc.stdin.write(b"+")
                proc.stdin.flush()
                barrier(proc, marker)
                if scheduler:
                    end = thread_ns(proc.pid)[str(proc.pid)]
            proc.stdin.write(b"+")
            proc.stdin.flush()
            if proc.wait(timeout=60):
                raise RuntimeError("probe failed final checks")
        finally:
            if proc.poll() is None:
                proc.kill()
    # Each probe must have one thread for the whole run.
    result = {}
    for field in events:
        result[field], = counts[field]
    if scheduler:
        result.update(cpu_ns=end[0] - start[0], wait_ns=end[1] - start[1])
    return result


def report(data):
    calls = data["commands"]
    if calls <= 0 or calls % (max(KEYS) // 4):
        raise ValueError("use whole sweeps of all four working sets")
    rows = data["samples"]
    locality = "strides" in data
    if locality and (data["strides"] != {"before": 7919, "after": 1} or not isinstance(data["sha256"], str)):
        raise ValueError("expected one probe and both strides")
    paired = locality or isinstance(data["sha256"], dict)
    if paired and not locality and (set(data["sha256"]) != {"before", "after"}
                   or len(set(data["sha256"].values())) != 2):
        raise ValueError("expected distinct probes")
    for row, expected in zip(rows, order(data["rounds"], paired), strict=True):
        if (row["round"], row["keys"], row["stage"], row.get("build")) != expected:
            raise ValueError("unexpected measurement order")
        if (any(type(row.get(e)) is not int or row[e] < 0 for e in CACHE_EVENTS)
                or row["instructions"] == 0 or row["cycles"] == 0 or row[HITS] > row[L2]):
            raise ValueError("invalid cache counters")
    if paired:
        if locality:
            print("Same binary, stride 7919 before and insertion order after")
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
            fields = [median(s[e] / calls for s in group) for e in CACHE_EVENTS[:-1]]
            fields.append(median((s[L2] - s[HITS]) / calls for s in group))
            print(keys, stage, *(f"{v:.3f}" for v in fields))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--binary", type=Path)
    mode.add_argument("--locality", type=Path, help="compare a stride of 7919 with insertion order on one probe")
    mode.add_argument("--compare", nargs=2, type=Path, metavar=("BEFORE", "AFTER"))
    parser.add_argument("--cpu", type=int)
    parser.add_argument("--rounds", type=int, default=8)
    parser.add_argument("--commands", type=int, default=262144)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not (args.binary or args.compare or args.locality):
        report(json.loads(args.output.read_text()))
        return
    if args.cpu not in os.sched_getaffinity(0) or args.commands <= 0 or args.commands % (max(KEYS) // 4):
        parser.error("choose an available CPU and a positive multiple of 65536 commands")
    binaries = dict(zip(("before", "after"), args.compare, strict=True)) if args.compare else {None: args.binary or args.locality}
    hashes = {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in binaries.items()}
    if len(set(hashes.values())) != len(binaries):
        parser.error("expected distinct probes")
    samples = []
    data = dict(commands=args.commands, rounds=args.rounds, cpu=args.cpu, samples=samples,
                sha256=hashes if args.compare else hashes[None])
    if args.locality:
        data["strides"] = {"before": 7919, "after": 1}
    for i, keys, stage, name in order(args.rounds, bool(args.compare or args.locality)):
        binary = args.locality or binaries[name]
        row = measure(binary.resolve(), args.cpu, stage, keys, args.commands,
                      ordered=bool(args.locality and name == "after"))
        if name:
            row["build"] = name
        samples.append(dict(round=i, keys=keys, stage=stage, **row))
        print(i, keys, stage, row["cycles"] / args.commands, flush=True)
    report(data)
    args.output.write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    main()
