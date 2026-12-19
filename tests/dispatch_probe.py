"""Time the two dispatch stages in a disposable build, outside throughput runs."""
import argparse
import hashlib
import json
import os
import tempfile
from pathlib import Path
from statistics import median

from owner_bench import DISPATCH_HOT_CASES, DOUBLE_PAIR
from rpop_probe import build
from shard_bench import pin_threads
from shard_writes import counter, measure
from support import ROOT, running_server


def summarize(data, double):
    samples = [tuple(map(int, line.split()[1:])) for line in data.splitlines()
               if line.startswith(b"turn ")][1:-1]
    if len(samples) < 30:
        raise ValueError("too few dispatch samples")
    splits = [row for row in samples if row[0] and row[1]]
    if not double and splits:
        raise ValueError("unexpected split in single-buffer control")
    waits = [wait for _, _, _, _, _, wait in samples]
    reads = sum(first + second for first, second, *_ in samples)
    overlap = [read + flush for _, _, read, flush, _, _ in splits]
    return dict(turns=len(samples), reads=reads, splits=len(splits),
                read_overlap=sum(row[2] > 0 for row in splits),
                flush_overlap=sum(row[3] > 0 for row in splits),
                late_start=sum(row[4] for row in splits),
                median_overlap_ns=median(overlap) if splits else None,
                median_wait_ns=median(waits), wait_ns_per_read=sum(waits) / reads)


def sample(binary, args, options, case, depth, count):
    with tempfile.TemporaryFile() as log, running_server(
            "Baseline", ",".join(map(str, args.server_cpus)), binary, stdout=log, **options) as (port, pid):
        pin_threads(pid, args.server_cpus, "Baseline")

        def load(n):
            if case == "INCR":
                counter(port, pid, args.client_cpus, depth, n)
            else:
                measure(port, pid, args.client_cpus, case, depth, n)

        load(count // 10)
        begin = log.tell()
        load(count)
        data = os.pread(log.fileno(), log.tell() - begin, begin)
    return summarize(data, options.get("buffers") == 2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-cpus", type=int, nargs=4, required=True)
    parser.add_argument("--client-cpus", type=int, nargs=4, required=True)
    parser.add_argument("--rounds", type=int, default=4)
    parser.add_argument("--output", type=Path, default=Path("build/dispatch-probe.json"))
    args = parser.parse_args()
    cpus = {*args.server_cpus, *args.client_cpus}
    if len(cpus) != 8 or not cpus <= os.sched_getaffinity(0) or args.rounds < 1:
        parser.error("choose eight distinct available CPUs and at least one round")
    (ROOT / "build").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / "build", prefix="probe_") as tmp:
        binary = build(Path(tmp), "dispatch-timers.patch")
        rows = []
        for i in range(args.rounds):
            for case, depth, count in DISPATCH_HOT_CASES:
                for name, _, _, options in (DOUBLE_PAIR if i % 2 == 0 else DOUBLE_PAIR[::-1]):
                    row = sample(binary, args, options, case, depth, count)
                    rows.append(dict(round=i + 1, server=name, layout=case, pipeline=depth, requests=count, **row))
                    print(i + 1, name, case, row, flush=True)
        report = dict(server_cpus=args.server_cpus, client_cpus=args.client_cpus, interval=17,
                      sha256=hashlib.sha256(binary.read_bytes()).hexdigest(), samples=rows)
        args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
