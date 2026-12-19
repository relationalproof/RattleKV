"""Rotate collection writes across two release builds and Redis."""
import argparse
import hashlib
import json
import os
import platform
import subprocess
from contextlib import nullcontext
from pathlib import Path
from statistics import median

import list_bench
from bench import CLIENTS, KEYS, SIZE, hash_values, run_client, set_values
from owner_bench import schedule
from parse_instructions import counting
from shard_bench import measure_load, pin_threads
from support import REDIS, ROOT, running_server

COMMANDS = ("HSET", "SADD", "LPUSH")
DEPTH = 16
REQUESTS = 1280000


def sample(port, pid, cpus, command, counters, *, measurement=None):
    def run(requests):
        def load(cpu):
            n = requests // len(cpus)
            if command == "LPUSH":
                return list_bench.run(port, cpu, DEPTH, n, command)
            return run_client(port, DEPTH, n, cpu, CLIENTS, [command])[command]

        return measure_load(pid, cpus, command, DEPTH, requests, load)

    if command == "HSET":
        hash_values(port, reset=True)
    run(REQUESTS // 10)
    # Discard warmup changes before starting the counters or timer.
    if command == "LPUSH":
        list_bench.run(port, cpus[0], DEPTH, REQUESTS // 10, "RPOP")
        list_bench.verify(port, 0)
    elif command == "HSET":
        hash_values(port, reset=True)
    else:
        set_values(port, reset=True)
    counts = {}
    if counters:
        if measurement is not None:
            raise ValueError("choose one measurement context")
        measurement = counting(pid, counts, ("instructions", "cycles"))
    with measurement if measurement is not None else nullcontext():
        row = run(REQUESTS)
    if command == "LPUSH":
        list_bench.verify(port, REQUESTS)
    elif command == "HSET":
        hash_values(port, reset=False)
    else:
        set_values(port, reset=False)
    return dict(**row, **counts)


def modes(counters, cores=4):
    return ["Baseline", "RattleKV"] + ([] if counters else ["RedisIO4" if cores == 4 else "Redis"])


def validate(rows, cores=4):
    if cores not in (1, 4):
        raise ValueError("expected one or four server cores")
    if not rows:
        raise ValueError("no measurements")
    counters = "instructions" in rows[0]
    names = modes(counters, cores)
    rounds, extra = divmod(len(rows), len(COMMANDS) * len(names))
    if extra:
        raise ValueError("partial round")
    samples = iter(rows)
    for i in range(rounds):
        for name, (cmd,) in schedule(names, i, True, COMMANDS):
            r = next(samples)
            if (r["round"], r["server"], r["command"], r["pipeline"], r["requests"]) != (
                    i + 1, name, cmd, DEPTH, REQUESTS):
                raise ValueError("unexpected workload or rotation")
            if not r["seconds"] > 0 or not 0 <= r["host_busy_fraction"] <= 1:
                raise ValueError("invalid timing")
            for event in ("instructions", "cycles"):
                if (event in r) != counters or (counters and (len(r[event]) != cores or min(r[event]) <= 0)):
                    raise ValueError("invalid counter sample")
    return counters


def aggregate(rows):
    return sum(r["requests"] for r in rows) / sum(r["seconds"] for r in rows)


def summarize(report):
    rows = report["samples"]
    cores = len(report["server_cpus"])
    counters = validate(rows, cores)
    print(f"Median host busy {median(r['host_busy_fraction'] for r in rows):.1%}")
    for command in COMMANDS:
        groups = {name: [r for r in rows if r["command"] == command and r["server"] == name]
                  for name in modes(counters, cores)}
        new = groups["RattleKV"]
        for name, data in groups.items():
            if counters:
                for event in ("instructions", "cycles"):
                    work = median(r[event][0] / r["requests"] for r in data)
                    print(command, name, "owner", event, round(work, 1))
            else:
                print(command, name, "aggregate/s", round(aggregate(data)),
                      "median/s", round(median(r["requests"] / r["seconds"] for r in data)),
                      "median worst generator p99 ms",
                      round(median(max(g["p99_latency_ms"] for g in r["generators"]) for r in data), 3))
                if name != "RattleKV":
                    ratios = [r["seconds"] / n["seconds"] for r, n in zip(data, new, strict=True)]
                    print("  RattleKV vs", name, f"{aggregate(new) / aggregate(data):.3f}x aggregate",
                          f"{median(ratios):.3f}x paired median", sum(x > 1 for x in ratios), "wins")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-cpus", type=int, nargs="+", required=True)
    parser.add_argument("--client-cpus", type=int, nargs=4, required=True)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--rounds", type=int, default=6)
    parser.add_argument("--counters", action="store_true", help="profile the two builds without Redis")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    cpus = {*args.server_cpus, *args.client_cpus}
    cores = len(args.server_cpus)
    if (cores not in (1, 4) or len(cpus) != cores + 4
            or not cpus <= os.sched_getaffinity(0) or args.rounds < 1):
        parser.error("choose one or four server CPUs, four disjoint client CPUs and at least one round")
    if "RATTLEKV_POLL_BUDGET" in os.environ:
        parser.error("unset RATTLEKV_POLL_BUDGET")
    names = modes(args.counters, cores)
    rows = []
    report = dict(kernel=platform.release(), server_cpus=args.server_cpus, client_cpus=args.client_cpus,
                  clients_per_generator=CLIENTS, hash_fields=KEYS, set_members=KEYS, value_bytes=SIZE,
                  redis=subprocess.check_output([REDIS / "redis-server", "--version"], text=True).strip(),
                  baseline_sha256=hashlib.sha256(args.baseline.read_bytes()).hexdigest(),
                  rattlekv_sha256=hashlib.sha256((ROOT / "bazel-bin/rattlekv").read_bytes()).hexdigest(),
                  samples=rows)
    for i in range(args.rounds):
        for name, (cmd,) in schedule(names, i, True, COMMANDS):
            options = {} if cores == 1 or name == "RedisIO4" else dict(dispatch=4, buffers=2)
            affinity = ",".join(map(str, args.server_cpus))
            with running_server(name, affinity, args.baseline, **options) as (port, pid):
                pin_threads(pid, args.server_cpus, name)
                row = sample(port, pid, args.client_cpus, cmd, args.counters)
                rows.append(dict(round=i + 1, server=name, **row))
                print(i + 1, name, cmd, round(row["rps"]), row["host_busy_fraction"], flush=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n")
    summarize(report)


if __name__ == "__main__":
    main()
