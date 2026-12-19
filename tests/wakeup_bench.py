"""Interleave short requests across polling modes and Redis on the same CPUs."""
import argparse
import hashlib
import json
import os
import platform
import resource
import statistics
import subprocess
from contextlib import ExitStack
from pathlib import Path

import limit_bench
import list_bench
from bench import CLIENTS, KEYS, SIZE, host_ticks, preload, run_client
from get_bench import switches
from intersection_bench import populate
from support import REDIS, ROOT, running_server

CASES = {1: 100000, 16: 320000}
COMMANDS = ("LIMIT", "GET", "LPUSH", "RPOP")


def counters(pid):
    runtime, waiting, _ = map(int, Path(f"/proc/{pid}/schedstat").read_text().split())
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return dict(server_cpu_ns=runtime, run_queue_ns=waiting,
                client_cpu_us=round(1e6 * (usage.ru_utime + usage.ru_stime)), **switches(pid))


def run(command, port, cpu, depth, n):
    if command == "LIMIT":
        return limit_bench.run(port, cpu, depth, n)
    if command == "GET":
        return run_client(port, depth, n, cpu, CLIENTS, ["GET"])["GET"]
    return list_bench.run(port, cpu, depth, n, command)


def measure(command, port, pid, cpu, depth, intersection):
    n = CASES[depth]
    # Both list passes need exactly n stored values between them.
    if command == "LPUSH":
        run("LPUSH", port, cpu, depth, n // 5)
        run("RPOP", port, cpu, depth, n // 5)
        list_bench.verify(port, 0)
    elif command != "RPOP":
        run(command, port, cpu, depth, n // 5)
    busy, total = host_ticks()
    before = counters(pid)
    row = run(command, port, cpu, depth, n)
    delta = {k: v - before[k] for k, v in counters(pid).items()}
    end_busy, end_total = host_ticks()
    if command == "LIMIT":
        limit_bench.check(port, *intersection)
    elif command == "GET":
        preload(port, check_only=True)
    else:
        list_bench.verify(port, n if command == "LPUSH" else 0)
    return dict(command=command, pipeline=depth, requests=n, **row, **delta,
                host_busy_fraction=round((end_busy - busy) / (end_total - total), 4))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-cpu", type=int, required=True)
    parser.add_argument("--client-cpu", type=int, required=True)
    parser.add_argument("--rounds", type=int, default=8)
    parser.add_argument("--pipelines", type=int, nargs="+", choices=CASES, default=[1, 16])
    parser.add_argument("--output", type=Path, default=Path("build/wakeup.json"))
    args = parser.parse_args()
    if args.server_cpu == args.client_cpu or args.rounds < 1:
        parser.error("choose distinct CPUs and at least one round")
    if len(set(args.pipelines)) != len(args.pipelines):
        parser.error("choose each depth once")
    if "RATTLEKV_POLL_BUDGET" in os.environ:
        parser.error("unset RATTLEKV_POLL_BUDGET before comparing modes")
    budgets = {"Redis": None, "Fixed": "4", "Credit": "credit", "Auto": "auto"}
    names = list(budgets)
    samples = []
    info = Path("/proc/cpuinfo").read_text().splitlines()
    report = dict(cpu=next(line.split(":")[1].strip() for line in info if line.startswith("model name")),
                  kernel=platform.release(), server_cpu=args.server_cpu, client_cpu=args.client_cpu,
                  clients=CLIENTS, keys=KEYS, value_bytes=SIZE, sizes=[10000, 1000], overlap=500,
                  tenth_match=21, limit=10, budgets=budgets,
                  redis=subprocess.check_output([REDIS / "redis-server", "--version"], text=True).strip(),
                  rattlekv_sha256=hashlib.sha256((ROOT / "bazel-bin/rattlekv").read_bytes()).hexdigest(),
                  samples=samples)
    for i in range(args.rounds):
        with ExitStack() as stack:
            servers = {}
            for name, budget in budgets.items():
                kind = "Redis" if name == "Redis" else "RattleKV"
                port, pid = stack.enter_context(running_server(kind, args.server_cpu, poll_budget=budget))
                preload(port)
                populate(port)
                items, hits, _ = limit_bench.configure(port, 2, stop_at_21=True)
                limit_bench.check(port, items, hits)
                servers[name] = port, pid, (items, hits)
            # Rotate the first server, reverse direction every four rounds.
            # Only one load generator runs at once, with peers idle.
            order = names[i % len(names):] + names[:i % len(names)]
            if i // len(names) % 2:
                order.reverse()
            for depth in args.pipelines:
                for command in COMMANDS:
                    for name in order:
                        port, pid, intersection = servers[name]
                        row = measure(command, port, pid, args.client_cpu, depth, intersection)
                        samples.append(dict(round=i + 1, server=name, **row))
                        print(i + 1, depth, command, name, round(row["rps"]), flush=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    summarize(report)


def summarize(report):
    samples = report["samples"]
    print("Depth Command Mode RPS vs_Redis Wins p99_us CPU_us/op Queue_us/op Switches/1k")
    for depth in sorted({s["pipeline"] for s in samples}):
        for command in COMMANDS:
            group = [s for s in samples if s["pipeline"] == depth and s["command"] == command]
            redis = {s["round"]: s["rps"] for s in group if s["server"] == "Redis"}
            for name in report["budgets"]:
                rows = [s for s in group if s["server"] == name]
                if sorted(s["round"] for s in rows) != sorted(redis):
                    raise ValueError(f"unpaired samples for {name}, {command}, depth {depth}")
                rate = statistics.median(s["rps"] for s in rows)
                diff = rate / statistics.median(redis.values()) - 1
                wins = sum(s["rps"] > redis[s["round"]] for s in rows)
                p99 = statistics.median(s["p99_latency_ms"] * 1000 for s in rows)
                cpu = statistics.median(s["server_cpu_ns"] / s["requests"] / 1000 for s in rows)
                queue = statistics.median(s["run_queue_ns"] / s["requests"] / 1000 for s in rows)
                voluntary = statistics.median(s["voluntary_ctxt_switches"] * 1000 / s["requests"] for s in rows)
                print(depth, command, name, round(rate), f"{diff:+.1%}" if name != "Redis" else "-",
                      f"{wins}/{len(rows)}" if name != "Redis" else "-", round(p99),
                      f"{cpu:.3f}", f"{queue:.3f}", f"{voluntary:.1f}")


if __name__ == "__main__":
    main()
