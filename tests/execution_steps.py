"""Count owner and I/O instructions across successive command-path builds."""
import argparse
import hashlib
import json
import os
from pathlib import Path
from statistics import median

from owner_bench import DISPATCH_HOT_CASES, schedule
from parse_instructions import sample
from shard_bench import pin_threads
from support import running_server

STAGES = ("Before", "Encode", "Dispatch", "Lookup", "Digits")


CONTROLS = [(case, 16, 1280000) for case in ("GET", "SET", "split", "SINTERCARD")]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-cpus", type=int, nargs=4, required=True)
    parser.add_argument("--client-cpus", type=int, nargs=4, required=True)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--builds", type=Path, nargs=len(STAGES), metavar=STAGES)
    source.add_argument("--controls", type=Path, nargs=2, metavar=("BEFORE", "AFTER"),
                        help="check GET, SET, split MSET and SINTERCARD LIMIT 10")
    parser.add_argument("--rounds", type=int, default=len(STAGES))
    parser.add_argument("--output", type=Path, default=Path("build/execution-steps.json"))
    args = parser.parse_args()
    cpus = {*args.server_cpus, *args.client_cpus}
    if len(cpus) != 8 or not cpus <= os.sched_getaffinity(0) or args.rounds < 1:
        parser.error("choose eight distinct available CPUs and at least one round")
    stages = ("Before", "After") if args.controls else STAGES
    workloads = CONTROLS if args.controls else DISPATCH_HOT_CASES
    modes = list(zip(stages, args.controls or args.builds, strict=True))
    hashes = {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in modes}
    if len(set(hashes.values())) != len(modes):
        parser.error("expected distinct binaries for each step")
    rows = []
    for i in range(args.rounds):
        for (name, path), cases in schedule(modes, i, True, workloads):
            with running_server("Baseline", ",".join(map(str, args.server_cpus)), path,
                                dispatch=4, buffers=2) as (port, pid):
                pin_threads(pid, args.server_cpus, "Baseline")
                row = sample(port, pid, args.client_cpus, *cases[0])
                rows.append(dict(round=i + 1, server=name, **row))
                print(i + 1, name, row["layout"], row["instructions"], flush=True)
    report = dict(server_cpus=args.server_cpus, client_cpus=args.client_cpus,
                  sha256=hashes, samples=rows)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    for case, _, count in workloads:
        for name in stages:
            values = [s["instructions"] for s in rows if s["server"] == name and s["layout"] == case]
            print(case, name, "owner", round(median(x[0] for x in values) / count, 1),
                  "total", round(median(sum(x) for x in values) / count, 1))


if __name__ == "__main__":
    main()
