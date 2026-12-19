"""Attribute reply-channel wait in a disposable dispatch build."""
import argparse
import hashlib
import json
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path
from statistics import median

from owner_bench import HANDOFF_CASES, run, schedule
from rpop_probe import build
from shard_bench import pin_threads
from support import ROOT, running_server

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
    modes = [2, "rolling"] if args.rolling else [1, 2]
    for i in range(args.rounds):
        for buffers, ((case, depth, count),) in schedule(modes, i, True, HANDOFF_CASES):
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


def validate(data):
    rows = data["samples"]
    modes = [2, "rolling"] if any(r["buffers"] == "rolling" for r in rows) else [1, 2]
    rounds, partial = divmod(len(rows), len(HANDOFF_CASES) * len(modes))
    if not rounds or partial or rounds % 2 or data["interval"] != 31:
        raise ValueError("incomplete probe rotation or incorrect sampling interval")
    ordered = iter(rows)
    for i in range(rounds):
        for buffers, (case,) in schedule(modes, i, True, HANDOFF_CASES):
            row = next(ordered)
            if (row["round"], row["buffers"], row["layout"], row["pipeline"], row["requests"]) != (
                    i + 1, buffers, *case):
                raise ValueError("unexpected probe order")
            if (row["batches"] < 30 or row["entries"] < row["batches"] or min(row[f] for f in FIELDS) < 0
                    or row["queue_wait"] > row["queued"] or row["execution_wait"] > row["execution"]
                    or sum(row[f] for f in FIELDS[3:6]) != row["wait"]):
                raise ValueError("inconsistent probe totals")
    return modes


def before_receive(row):
    total = row["queued"] + row["execution"]
    # Wall time from submission through execution that elapsed before
    # recv. The I/O loop can be working on other clients or descheduled.
    return 1 - (row["queue_wait"] + row["execution_wait"]) / total if total else 0


def report(data):
    modes = validate(data)
    print("depth case buffers entries/batch queue_ns run_ns reply_ns wait_ns (per entry) before_recv")
    for case, depth, _ in HANDOFF_CASES:
        for buffers in modes:
            group = [r for r in data["samples"] if (r["layout"], r["pipeline"], r["buffers"]) ==
                     (case, depth, buffers)]
            print(depth, case, buffers, round(median(r["entries"] / r["batches"] for r in group), 2),
                  *(round(median(r[f] / r["entries"] for r in group)) for f in FIELDS[3:]),
                  f"{median(before_receive(r) for r in group):.1%}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-cpus", type=int, nargs=4)
    parser.add_argument("--client-cpus", type=int, nargs=4)
    parser.add_argument("--rolling", action="store_true", help="compare Double with rolling buffers")
    parser.add_argument("--rounds", type=int, default=4)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--output", type=Path)
    action.add_argument("--report", type=Path, help="check a saved run and print the timing table")
    args = parser.parse_args()
    if args.report:
        report(json.loads(args.report.read_text()))
        return
    if not args.server_cpus or not args.client_cpus:
        parser.error("choose server and client CPUs")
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
