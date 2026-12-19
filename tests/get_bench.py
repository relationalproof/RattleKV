"""Isolate GET hits and optionally count server instructions with Linux perf."""
import argparse
import hashlib
import json
import os
import platform
import statistics
import subprocess
import tempfile
from pathlib import Path

from bench import CASES, CLIENTS, KEYS, SIZE, cpu_seconds, host_ticks, preload, run_client
from support import REDIS, ROOT, running_server


def switches(pid):
    fields = dict(line.split(":", 1) for line in Path(f"/proc/{pid}/status").read_text().splitlines())
    return {k: int(fields[k]) for k in ("voluntary_ctxt_switches", "nonvoluntary_ctxt_switches")}


def measure(port, pid, depth, count, args):
    run_client(port, depth, count // 5, args.client_cpu, CLIENTS, ["GET"])
    with tempfile.TemporaryDirectory() as tmp:
        log = Path(tmp) / "stat"
        # Attach to the single server thread. The client only controls duration.
        prefix = (["perf", "stat", "--no-big-num", "-x,", "-o", log, "-e", "instructions:u",
                   "-p", str(pid), "--"] if args.perf else [])
        busy, total = host_ticks()
        before = switches(pid)
        start = cpu_seconds(pid)
        row = run_client(port, depth, count, args.client_cpu, CLIENTS, ["GET"], prefix=prefix)["GET"]
        elapsed = cpu_seconds(pid) - start
        changes = {k: n - before[k] for k, n in switches(pid).items()}
        end_busy, end_total = host_ticks()
        if args.perf:
            records = [line.split(",") for line in log.read_text().splitlines()]
            counter, = [r for r in records if len(r) >= 5 and r[2] == "instructions:u"]
            if not counter[0].isdigit() or float(counter[4]) < 99:
                raise RuntimeError(f"unavailable or multiplexed instruction counter: {counter}")
            changes["user_instructions"] = int(counter[0])
    preload(port, check_only=True)
    return dict(pipeline=depth, requests=count, GET=row, server_cpu_seconds=round(elapsed, 3),
                host_busy_fraction=round((end_busy - busy) / (end_total - total), 4), **changes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-cpu", type=int, required=True)
    parser.add_argument("--client-cpu", type=int, required=True)
    parser.add_argument("--baseline", type=Path, action="append", default=[],
                        help="additional RattleKV executable, labeled by filename")
    parser.add_argument("--poll-budgets", nargs="+", default=[],
                        help="also run the current binary with these budgets (0..65535, auto or credit)")
    parser.add_argument("--rounds", type=int, default=8)
    parser.add_argument("--pipelines", nargs="+", type=int, choices=[d for d, _ in CASES], default=[1])
    parser.add_argument("--perf", action="store_true", help="requires access to instructions:u")
    parser.add_argument("--output", type=Path, default=Path("build/get.json"))
    args = parser.parse_args()
    if args.server_cpu == args.client_cpu or args.rounds < 1:
        parser.error("choose distinct CPUs and at least one round")
    if len(set(args.pipelines)) != len(args.pipelines):
        parser.error("choose each depth once")
    servers = {"Redis": REDIS / "redis-server", "RattleKV": ROOT / "bazel-bin/rattlekv"}
    for path in args.baseline:
        if path.name in servers:
            parser.error("baseline filenames must be unique and distinct from Redis and RattleKV")
        servers[path.name] = path
    budgets = {}
    if args.poll_budgets and "RATTLEKV_POLL_BUDGET" in os.environ:
        parser.error("unset RATTLEKV_POLL_BUDGET for a polling comparison")
    for budget in args.poll_budgets:
        if budget not in ("auto", "credit"):
            if not budget.isascii() or not budget.isdecimal() or int(budget) > 65535:
                parser.error("budgets must be 0..65535, auto or credit")
            budget = str(int(budget))
        name = "poll-" + budget
        if name in servers or budget == "4":
            parser.error("duplicate candidate (the default budget is 4)")
        servers[name] = servers["RattleKV"]
        budgets[name] = budget
    samples = []
    info = Path("/proc/cpuinfo").read_text().splitlines()
    report = dict(cpu=next(line.split(":")[1].strip() for line in info if line.startswith("model name")),
                  kernel=platform.release(), server_cpu=args.server_cpu, client_cpu=args.client_cpu,
                  clients=CLIENTS, keys=KEYS, value_bytes=SIZE, verified_keys_after_each_case=KEYS,
                  redis=subprocess.check_output([servers["Redis"], "--version"], text=True).strip(),
                  sha256={name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in servers.items()},
                  poll_budget_override=os.environ.get("RATTLEKV_POLL_BUDGET"), samples=samples)
    if budgets:
        report["poll_budgets"] = budgets
    names = list(servers)
    for i in range(args.rounds):
        start = i % len(names)
        for name in names[start:] + names[:start]:
            kind = name if name in ("Redis", "RattleKV") else "Baseline"
            if name in budgets:
                kind = "RattleKV"
            with running_server(kind, args.server_cpu, servers[name], poll_budget=budgets.get(name)) as (port, pid):
                preload(port)
                for depth in args.pipelines:
                    item = measure(port, pid, depth, dict(CASES)[depth], args)
                    samples.append(dict(round=i + 1, server=name, **item))
                    print(i + 1, name, depth, round(item["GET"]["rps"]), flush=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    for depth in args.pipelines:
        for name in names:
            rows = [s for s in samples if s["server"] == name and s["pipeline"] == depth]
            rate = statistics.median(s["GET"]["rps"] for s in rows)
            cpu = statistics.median(s["server_cpu_seconds"] * 1e6 / s["requests"] for s in rows)
            print(f"Depth {depth} {name} median {rate:,.0f} GET/s, {cpu:.3f} CPU µs/GET", end="")
            if args.perf:
                ins = statistics.median(s["user_instructions"] / s["requests"] for s in rows)
                print(f", {ins:.1f} user instructions/GET", end="")
            print()


if __name__ == "__main__":
    main()
