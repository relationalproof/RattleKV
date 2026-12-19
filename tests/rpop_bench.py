"""Measure RPOP instructions and CPU costs with no timers in the server."""
import argparse
import hashlib
import json
import os
import platform
import statistics
import subprocess
import tempfile
from contextlib import ExitStack
from pathlib import Path

from bench import CLIENTS, SIZE, host_ticks
from list_bench import run, verify
from support import REDIS, ROOT, URING, running_server
from wakeup_bench import counters

CASES = [(1, 200000), (16, 640000)]


def snapshot(pid):
    # Match perf's main thread scope even when Redis runs background threads.
    fields = Path(f"/proc/{pid}/task/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    return dict(user_ticks=int(fields[11]), system_ticks=int(fields[12]), **counters(pid))


def measure(port, pid, cpu, depth, count, log):
    # Fill outside timing, warm up on the head of the FIFO, then verify
    # that the timed pass will only see hits and will remove the last key.
    run(port, cpu, 32, count + count // 5, "LPUSH")
    run(port, cpu, depth, count // 5, "RPOP")
    verify(port, count)
    prefix = ["perf", "stat", "--no-big-num", "-x,", "-o", log,
              "-e", "instructions:u", "-p", str(pid), "--"]
    busy, total = host_ticks()
    before = snapshot(pid)
    row = run(port, cpu, depth, count, "RPOP", prefix=prefix)
    diff = {k: v - before[k] for k, v in snapshot(pid).items()}
    end_busy, end_total = host_ticks()
    verify(port, 0)
    records = [line.split(",") for line in log.read_text().splitlines()]
    counter, = [r for r in records if len(r) >= 5 and r[2] == "instructions:u"]
    if not counter[0].isdigit() or float(counter[4]) < 99:
        raise RuntimeError(f"unavailable or multiplexed counter: {counter}")
    return dict(pipeline=depth, requests=count, user_instructions=int(counter[0]),
                host_busy_fraction=round((end_busy - busy) / (end_total - total), 4), **row, **diff)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    comparison = parser.add_mutually_exclusive_group(required=True)
    comparison.add_argument("--baseline", type=Path)
    comparison.add_argument("--uring", action="store_true", help="compare both experimental transports")
    comparison.add_argument("--multishot", action="store_true", help="compare single and multishot receive")
    parser.add_argument("--server-cpu", type=int, required=True)
    parser.add_argument("--client-cpu", type=int, required=True)
    parser.add_argument("--rounds", type=int, default=9)
    parser.add_argument("--output", type=Path, default=Path("build/rpop.json"))
    args = parser.parse_args()
    if args.server_cpu == args.client_cpu or args.rounds < 1:
        parser.error("choose distinct CPUs and at least one round")
    if "RATTLEKV_POLL_BUDGET" in os.environ:
        parser.error("unset RATTLEKV_POLL_BUDGET for the default comparison")
    if args.multishot and "RATTLEKV_URING_TRACE" in os.environ:
        parser.error("unset RATTLEKV_URING_TRACE while measuring multishot")
    servers = {"Redis": REDIS / "redis-server"}
    if args.baseline:
        servers["Baseline"] = args.baseline
    servers["RattleKV"] = ROOT / "bazel-bin/rattlekv"
    if args.uring:
        servers.update(JoinedEpoll=URING, Uring=URING)
    elif args.multishot:
        servers.update(Uring=URING, Multishot=URING)
    names = list(servers)
    samples = []
    info = Path("/proc/cpuinfo").read_text().splitlines()
    report = dict(cpu=next(line.split(":")[1].strip() for line in info if line.startswith("model name")),
                  kernel=platform.release(), server_cpu=args.server_cpu, client_cpu=args.client_cpu,
                  clients=CLIENTS, value_bytes=SIZE, ticks_per_second=os.sysconf("SC_CLK_TCK"),
                  redis=subprocess.check_output([servers["Redis"], "--version"], text=True).strip(),
                  sha256={k: hashlib.sha256(v.read_bytes()).hexdigest() for k, v in servers.items()},
                  samples=samples)
    for i in range(args.rounds):
        with ExitStack() as stack:
            log = Path(stack.enter_context(tempfile.TemporaryDirectory())) / "stat"
            peers = {n: stack.enter_context(running_server(n, args.server_cpu, args.baseline)) for n in names}
            order = names[i % len(names):] + names[:i % len(names)]
            if i // len(names) % 2:
                order.reverse()
            for depth, count in CASES:
                for name in order:
                    row = measure(*peers[name], args.client_cpu, depth, count, log)
                    samples.append(dict(round=i + 1, server=name, **row))
                    print(i + 1, name, depth, round(row["rps"]), round(row["user_instructions"] / count),
                          flush=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    for depth, _ in CASES:
        for name in names:
            rows = [s for s in samples if s["pipeline"] == depth and s["server"] == name]
            print(depth, name, round(statistics.median(s["rps"] for s in rows)),
                  round(statistics.median(s["user_instructions"] / s["requests"] for s in rows)))


if __name__ == "__main__":
    main()
