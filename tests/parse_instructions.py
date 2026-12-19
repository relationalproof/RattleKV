"""Count user instructions by thread during the shared-key parser comparison."""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from statistics import median

from bench import SIZE
from owner_bench import DISPATCH_HOT_CASES, PARSE_PAIR, run, schedule
from rpop_probe import build
from shard_bench import pin_threads, thread_ns
from support import ROOT, running_server


L1 = "L1-dcache-load-misses"
L2 = "l2_cache_req_stat.dc_access_in_l2"
HITS = "l2_cache_req_stat.dc_hit_in_l2"
CACHE_EVENTS = ("instructions", "cycles", L1, L2, HITS)
CYCLE_EVENTS = ("instructions", "cycles", "branches", "branch-misses")


def counters(text, tids, event="instructions"):
    counts = {}
    for line in text.splitlines():
        fields = line.split(",")
        if len(fields) < 6 or fields[3] != event + ":u":
            continue
        tid = fields[0].rsplit("-", 1)[-1]
        if not fields[1].isdigit() or float(fields[5]) < 99 or tid in counts:
            raise ValueError(f"unavailable, multiplexed or duplicate counter {line}")
        counts[tid] = int(fields[1])
    if counts.keys() != set(tids):
        raise ValueError(f"expected instructions for {tids}, got {text}")
    return [counts[tid] for tid in tids]


@contextmanager
def counting(pid, counts, events):
    tids = list(thread_ns(pid))
    # perf starts its child once the counters are attached. Keep the child
    # alive across all four generators, counting only the server threads.
    with tempfile.TemporaryDirectory() as tmp:
        log = Path(tmp) / "stat.csv"
        spec = ",".join(event + ":u" for event in events)
        if len(events) > 1:
            spec = "{" + spec + "}"
        cmd = ["perf", "stat", "-x,", "--no-big-num", "--per-thread", "-o", log,
               "-e", spec, "-t", ",".join(tids), "--", sys.executable,
               "-c", "import sys; print('ready', flush=True); sys.stdin.read()"]
        with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as perf:
            try:
                if perf.stdout.readline() != b"ready\n":
                    raise RuntimeError("perf failed to attach")
                yield
            finally:
                perf.stdin.close()
            if perf.wait(timeout=10):
                raise RuntimeError("perf stat failed")
        text = log.read_text()
        for event in events:
            counts[event] = counters(text, tids, event)


def sample(port, pid, cpus, case, depth, count, *, events=("instructions",), spread_bytes=SIZE):
    counts = {}
    row = run(port, pid, cpus, case, depth, count, measurement=counting(pid, counts, events),
              spread_bytes=spread_bytes)
    return dict(layout=case, pipeline=depth, requests=count, **counts,
                seconds=row["seconds"], runnable_wait_ms=row["runnable_wait_ms"],
                thread_ms=row["thread_ms"], host_busy_fraction=row["host_busy_fraction"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-cpus", type=int, nargs=4, required=True)
    parser.add_argument("--client-cpus", type=int, nargs=4, required=True)
    parser.add_argument("--rounds", type=int, default=6)
    parser.add_argument("--compact", action="store_true", help="also build a disposable 16-bit index variant")
    parser.add_argument("--output", type=Path, default=Path("build/parse-instructions.json"))
    args = parser.parse_args()
    cpus = {*args.server_cpus, *args.client_cpus}
    if len(cpus) != 8 or not cpus <= os.sched_getaffinity(0) or args.rounds < 1:
        parser.error("choose eight distinct available CPUs and at least one round")
    if args.compact:
        with tempfile.TemporaryDirectory(dir=ROOT / "build", prefix="probe_") as tmp:
            compare(args, build(Path(tmp), "parse-compact.patch"))
    else:
        compare(args, None)


def compare(args, trial):
    modes = PARSE_PAIR.copy()
    if trial is not None:
        modes.append(("Compact", "Baseline", 4, PARSE_PAIR[-1][-1]))
    rows = []
    for i in range(args.rounds):
        for (name, kind, _, options), cases in schedule(modes, i, True, DISPATCH_HOT_CASES):
            with running_server(kind, ",".join(map(str, args.server_cpus)), trial, **options) as (port, pid):
                pin_threads(pid, args.server_cpus, kind)
                row = sample(port, pid, args.client_cpus, *cases[0])
                rows.append(dict(round=i + 1, server=name, **row))
                print(i + 1, name, row["layout"], row["instructions"], flush=True)
    report = dict(server_cpus=args.server_cpus, client_cpus=args.client_cpus,
                  rattlekv_sha256=hashlib.sha256((ROOT / "bazel-bin/rattlekv").read_bytes()).hexdigest(),
                  samples=rows)
    if trial is not None:
        report["compact_sha256"] = hashlib.sha256(trial.read_bytes()).hexdigest()
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    for case, _, count in DISPATCH_HOT_CASES:
        for name, *_ in modes:
            values = [s["instructions"] for s in rows if s["server"] == name and s["layout"] == case]
            print(case, name, "owner", round(median(x[0] for x in values) / count, 1),
                  "total", round(median(sum(x) for x in values) / count, 1))


if __name__ == "__main__":
    main()
