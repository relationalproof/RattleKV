"""Attribute reply-channel wait in a disposable dispatch build."""
import argparse
import hashlib
import json
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path
from statistics import median

from owner_bench import run, schedule
from rpop_probe import build
from shard_bench import pin_threads
from support import ROOT, running_server

CASES = [(case, depth, 640000 if depth == 16 else 96000)
         for depth in (1, 16) for case in ("GET", "split", "SINTERCARD")]
FIELDS = ("entries", "queued", "execution", "queue_wait", "execution_wait", "reply_wait", "wait")


def summarize(data):
    records = [list(map(int, line.split()[1:])) for line in data.splitlines()
               if line.startswith(b"handoff ")][1:-1]
    if len(records) < 30:
        raise ValueError("too few sampled batches")
    for entries, queued, execution, queue, run_ns, reply, wait in records:
        if (entries <= 0 or min(queue, run_ns, reply) < 0 or queue > queued or run_ns > execution
                or queue + run_ns + reply != wait):
            raise ValueError("inconsistent timing intervals")
    totals = dict(zip(FIELDS, map(sum, zip(*records, strict=True)), strict=True))
    return dict(batches=len(records), **totals)


@contextmanager
def measure(log, row):
    begin = log.tell()
    yield
    row.update(summarize(os.pread(log.fileno(), log.tell() - begin, begin)))


def sample(binary, args):
    rows = []
    for i in range(args.rounds):
        for buffers, ((case, depth, count),) in schedule([1, 2], i, True, CASES):
            row = dict(round=i + 1, buffers=buffers, layout=case, pipeline=depth, requests=count)
            with tempfile.TemporaryFile() as log, running_server(
                    "Baseline", ",".join(map(str, args.server_cpus)), binary, stdout=log,
                    dispatch=4, buffers=buffers) as (port, pid):
                pin_threads(pid, args.server_cpus, "Baseline")
                timing = run(port, pid, args.client_cpus, case, depth, count, measurement=measure(log, row))
                row["host_busy_fraction"] = timing["host_busy_fraction"]
            rows.append(row)
    return dict(server_cpus=args.server_cpus, client_cpus=args.client_cpus, interval=31,
                sha256=hashlib.sha256(binary.read_bytes()).hexdigest(), samples=rows)


def report(data):
    print("depth case buffers entries/batch queue_ns run_ns reply_ns wait_ns (per entry)")
    for case, depth, _ in CASES:
        for buffers in (1, 2):
            group = [r for r in data["samples"] if (r["layout"], r["pipeline"], r["buffers"]) ==
                     (case, depth, buffers)]
            print(depth, case, buffers, round(median(r["entries"] / r["batches"] for r in group), 2),
                  *(round(median(r[f] / r["entries"] for r in group)) for f in FIELDS[3:]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-cpus", type=int, nargs=4, required=True)
    parser.add_argument("--client-cpus", type=int, nargs=4, required=True)
    parser.add_argument("--rounds", type=int, default=4)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    cpus = {*args.server_cpus, *args.client_cpus}
    if len(cpus) != 8 or not cpus <= os.sched_getaffinity(0) or args.rounds < 2 or args.rounds % 2:
        parser.error("choose eight distinct CPUs and a positive even number of rounds")
    (ROOT / "build").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / "build", prefix="handoff_") as tmp:
        data = sample(build(Path(tmp), "handoff-timers.patch"), args)
    report(data)
    args.output.write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    main()
