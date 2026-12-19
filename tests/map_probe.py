"""Measure existing string reads, replacements and direct copies outside RESP."""
import argparse
import hashlib
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import tempfile

from rpop_probe import build
from support import ROOT

MODES = ("get", "put", "copy")
LOOKUP = ("key", "hash", "get")
DETAIL = ("pair", "equal", "hash", "contains", "get", "mutable")
CASES = [(4, width) for width in (8, 16, 64, 256)] + [(16, 16), (256, 16)]
EVENTS = ("instructions:u", "cycles:u")


def counters(text, events=EVENTS):
    counts = {}
    for line in text.splitlines():
        fields = line.split(",")
        if len(fields) < 5 or fields[2] not in events:
            continue
        if not fields[0].isdigit() or int(fields[0]) == 0 or float(fields[4]) < 99 or fields[2] in counts:
            raise ValueError(f"missing, multiplexed or duplicate count {line}")
        counts[fields[2]] = int(fields[0])
    if set(counts) != set(events):
        raise ValueError(f"incomplete perf output {text}")
    return {key.removesuffix(":u"): value for key, value in counts.items()}


def order(rounds, modes=MODES):
    for i in range(rounds):
        shift = i % len(modes)
        for keys, width in CASES if i % 2 == 0 else reversed(CASES):
            for mode in modes[shift:] + modes[:shift]:
                yield i + 1, keys, width, mode


def summarize(report):
    rows = report["samples"]
    modes = tuple(report.get("modes", MODES))
    if modes not in (MODES, LOOKUP, DETAIL) or report["rounds"] <= 0 or report["rounds"] % len(modes):
        raise ValueError("unexpected modes or incomplete rounds")
    expected = list(order(report["rounds"], modes))
    if expected != [(r["round"], r["keys"], r["width"], r["mode"]) for r in rows]:
        raise ValueError("unexpected workload or incomplete rounds")
    for keys, width in CASES:
        for mode in modes:
            group = [r for r in rows if (r["keys"], r["width"], r["mode"]) == (keys, width, mode)]
            print(keys, width, mode, *(round(median(r[field] for r in group) / report["iterations"], 1)
                                      for field in ("instructions", "cycles")))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    probes = parser.add_mutually_exclusive_group()
    probes.add_argument("--detail", action="store_true", help="compare slice equality, membership and value access")
    probes.add_argument("--lookup", action="store_true", help="isolate key access, hashing and lookup")
    parser.add_argument("--cpu", type=int, required=True)
    parser.add_argument("--rounds", type=int, default=6)
    parser.add_argument("--iterations", type=int, default=1048576)
    parser.add_argument("--output", type=Path, default=ROOT / "build/map-probe.json")
    args = parser.parse_args()
    if args.cpu not in os.sched_getaffinity(0):
        parser.error("choose an available CPU")
    modes = DETAIL if args.detail else LOOKUP if args.lookup else MODES
    if args.rounds < 1 or args.rounds % len(modes):
        parser.error(f"use a positive multiple of {len(modes)} rounds")
    if args.iterations < 256 or args.iterations % 256:
        parser.error("use a positive multiple of 256 operations")
    (ROOT / "build").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / "build", prefix="map_") as tmp:
        binary = build(Path(tmp), "map-probe.patch")
        measure(binary, args, modes)


def measure(binary, args, modes):
    rows = []
    report = dict(cpu=args.cpu, iterations=args.iterations, rounds=args.rounds,
                  sha256=hashlib.sha256(binary.read_bytes()).hexdigest(), value_bytes=64, samples=rows)
    report["modes"] = list(modes)
    for i, keys, width, mode in order(args.rounds, modes):
        cmd = ["taskset", "-c", str(args.cpu), "perf", "stat", "-x,", "--no-big-num",
               "-e", "{" + ",".join(EVENTS) + "}", "--", binary, "probe", mode,
               str(width), str(keys), str(args.iterations)]
        sample = subprocess.run(cmd, stderr=subprocess.PIPE, text=True, env=dict(os.environ, LC_ALL="C"))
        if sample.returncode:
            raise RuntimeError(f"{cmd} failed\n{sample.stderr}")
        rows.append(dict(round=i, keys=keys, width=width, mode=mode, **counters(sample.stderr)))
    summarize(report)
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
