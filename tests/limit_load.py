"""Hold work and connection count fixed while changing load-generator capacity."""
import argparse
import hashlib
import json
import os
import platform
import resource
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from bench import CLIENTS, cpu_seconds, host_ticks
from get_bench import switches
from intersection_bench import populate
from limit_bench import check, configure, run
from support import ROOT, running_server


def client_time():
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return usage.ru_utime + usage.ru_stime


def measure(port, pid, cpus, count):
    # Same total clients, requests and pipeline depth. Wall time includes
    # starting the generators and waiting for the slower one to exit.
    with ThreadPoolExecutor(max_workers=len(cpus)) as pool:
        def load(cpu):
            return run(port, cpu, 1, count // len(cpus), CLIENTS // len(cpus))

        busy, total = host_ticks()
        before = switches(pid)
        server = cpu_seconds(pid)
        clients = client_time()
        start = time.perf_counter()
        rows = list(pool.map(load, cpus))
        elapsed = time.perf_counter() - start
        clients = client_time() - clients
        server = cpu_seconds(pid) - server
        delta = {k: n - before[k] for k, n in switches(pid).items()}
        end_busy, end_total = host_ticks()
    return dict(generators=len(cpus), requests=count, elapsed=elapsed, rps=count / elapsed,
                client_cpu_seconds=clients, server_cpu_seconds=round(server, 3),
                host_busy_fraction=round((end_busy - busy) / (end_total - total), 4),
                workers=rows, **delta)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-cpu", type=int, required=True)
    parser.add_argument("--client-cpus", type=int, nargs=2, required=True)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--rounds", type=int, default=8)
    parser.add_argument("--output", type=Path, default=Path("build/limit-load.json"))
    args = parser.parse_args()
    if len({args.server_cpu, *args.client_cpus}) != 3 or args.rounds < 1:
        parser.error("choose three distinct CPUs and at least one round")
    if "RATTLEKV_POLL_BUDGET" in os.environ:
        parser.error("unset RATTLEKV_POLL_BUDGET before comparing modes")
    info = Path("/proc/cpuinfo").read_text().splitlines()
    samples = []
    report = dict(cpu=next(line.split(":")[1].strip() for line in info if line.startswith("model name")),
                  kernel=platform.release(), server_cpu=args.server_cpu, client_cpus=args.client_cpus,
                  clients=CLIENTS, pipeline=1, sizes=[10000, 1000], overlap=500, limit=10,
                  baseline_sha256=hashlib.sha256(args.baseline.read_bytes()).hexdigest(),
                  rattlekv_sha256=hashlib.sha256((ROOT / "bazel-bin/rattlekv").read_bytes()).hexdigest(),
                  samples=samples)
    names = ["Redis", "Baseline", "Baseline-auto", "RattleKV"]
    for i in range(args.rounds):
        offset = i % len(names)
        for name in names[offset:] + names[:offset]:
            kind, _, budget = name.partition("-")
            with running_server(kind, args.server_cpu, args.baseline, poll_budget=budget or None) as (port, pid):
                populate(port)
                items, hits, rank = configure(port, 2, stop_at_21=True)
                check(port, items, hits)
                for n in ((1, 2) if i % 2 == 0 else (2, 1)):
                    cpus = args.client_cpus[:n]
                    measure(port, pid, cpus, 60000)
                    sample = measure(port, pid, cpus, 300000)
                    check(port, items, hits)
                    samples.append(dict(round=i + 1, server=name, tenth_match=rank, **sample))
                    print(i + 1, name, n, round(sample["rps"]), flush=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    for name in names:
        for n in (1, 2):
            rates = [s["rps"] for s in samples if s["server"] == name and s["generators"] == n]
            print(name, n, round(statistics.median(rates)))


if __name__ == "__main__":
    main()
