"""Measure FIFO throughput, verifying length and contents between push and pop."""
import argparse
import csv
import hashlib
import io
import json
import os
import platform
import statistics
import subprocess
from pathlib import Path

from bench import CLIENTS, SIZE, cpu_seconds, host_ticks
from get_bench import switches
from support import REDIS, ROOT, bulk, connect, frame, receive, running_server

KEY = b"bench:list"
VALUE = b"v" * SIZE
CASES = [(1, 160000), (16, 640000)]


def run(port, cpu, depth, count, command, *, prefix=()):
    cmd = ["taskset", "-c", str(cpu), REDIS / "redis-benchmark", "--csv",
           "-p", str(port), "-c", str(CLIENTS), "-P", str(depth), "-n", str(count),
           command, KEY]
    if command == "LPUSH":
        cmd.append(VALUE)
    text = subprocess.check_output([*prefix, *cmd], text=True, timeout=60)
    row, = csv.DictReader(io.StringIO(text))
    if row["test"].split()[0] != command:
        raise ValueError(text)
    return {k: float(v) for k, v in row.items() if k != "test"}


def verify(port, length):
    with connect(port) as s:
        s.sendall(frame(b"LLEN", KEY) + frame(b"TYPE", KEY))
        expected = b":%d\r\n" % length + (b"+list\r\n" if length else b"+none\r\n")
        if receive(s, len(expected)) != expected:
            raise ValueError("incorrect list length or key type")
        for i in range(0, length, 512):
            n = min(length - i, 512)
            s.sendall(frame(b"LRANGE", KEY, str(i).encode(), str(i + n - 1).encode()))
            expected = b"*%d\r\n" % n + bulk(VALUE) * n
            if receive(s, len(expected)) != expected:
                raise ValueError(f"incorrect payload near element {i}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-cpu", type=int, required=True)
    parser.add_argument("--client-cpu", type=int, required=True)
    parser.add_argument("--rounds", type=int, default=6)
    parser.add_argument("--compare-auto", action="store_true", help="also test adaptive polling")
    parser.add_argument("--depth-one", action="store_true", help="only run without pipelining")
    parser.add_argument("--output", type=Path, default=Path("build/list.json"))
    args = parser.parse_args()
    if args.server_cpu == args.client_cpu or args.rounds < 1:
        parser.error("choose distinct CPUs and at least one round")
    if args.compare_auto and "RATTLEKV_POLL_BUDGET" in os.environ:
        parser.error("unset RATTLEKV_POLL_BUDGET for a polling comparison")
    cases = CASES[:1] if args.depth_one else CASES
    samples = []
    info = Path("/proc/cpuinfo").read_text().splitlines()
    report = dict(cpu=next(line.split(":")[1].strip() for line in info if line.startswith("model name")),
                  kernel=platform.release(), server_cpu=args.server_cpu, client_cpu=args.client_cpu,
                  clients=CLIENTS, value_bytes=SIZE, key=KEY.decode(),
                  redis=subprocess.check_output([REDIS / "redis-server", "--version"], text=True).strip(),
                  rattlekv_sha256=hashlib.sha256((ROOT / "bazel-bin/rattlekv").read_bytes()).hexdigest(),
                  poll_budget_override=os.environ.get("RATTLEKV_POLL_BUDGET"), samples=samples)
    servers = ["Redis", "RattleKV"]
    if args.compare_auto:
        servers.append("Auto")
        report["auto_poll_budget"] = "auto"
    for i in range(args.rounds):
        for name in servers:
            with running_server(name, args.server_cpu) as (port, pid):
                for depth, count in cases:
                    for op in ("LPUSH", "RPOP"):
                        run(port, args.client_cpu, depth, count // 5, op)
                    verify(port, 0)
                    for op in ("LPUSH", "RPOP"):
                        busy, total = host_ticks()
                        start = switches(pid)
                        before = cpu_seconds(pid)
                        row = run(port, args.client_cpu, depth, count, op)
                        used = cpu_seconds(pid) - before
                        changes = {k: v - start[k] for k, v in switches(pid).items()}
                        end_busy, end_total = host_ticks()
                        verify(port, count if op == "LPUSH" else 0)
                        samples.append(dict(round=i + 1, server=name, pipeline=depth, requests=count,
                                            command=op, server_cpu_seconds=round(used, 3),
                                            host_busy_fraction=round((end_busy - busy) / (end_total - total), 4),
                                            **changes, **row))
                        print(i + 1, name, depth, op, round(row["rps"]), flush=True)
        servers = servers[1:] + servers[:1]
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    for depth, _ in cases:
        for op in ("LPUSH", "RPOP"):
            for name in servers:
                rates = [s["rps"] for s in samples if s["server"] == name
                         and s["command"] == op and s["pipeline"] == depth]
                print(depth, op, name, round(statistics.median(rates)))


if __name__ == "__main__":
    main()
