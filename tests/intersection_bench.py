"""Compare returning the intersection with counting all or just ten matches."""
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

from bench import CLIENTS, MEMBER_PREFIX, SIZE, cpu_seconds, host_ticks
from sets import member_set
from support import REDIS, ROOT, bulk, connect, frame, receive, running_server

LARGE, SMALL = b"large", b"small"
CASES = [
    ("SINTER", (b"SINTER", LARGE, SMALL), 2000),
    ("SINTERCARD", (b"SINTERCARD", b"2", LARGE, SMALL), 10000),
    ("LIMIT 10", (b"SINTERCARD", b"2", LARGE, SMALL, b"LIMIT", b"10"), 100000),
]


def member(i):
    return MEMBER_PREFIX + b"%012d" % i


def populate(port):
    with connect(port) as s:
        for key, start, count in [(LARGE, 0, 10000), (SMALL, 9500, 1000)]:
            for i in range(start, start + count, 20):
                s.sendall(frame(b"SADD", key, *(member(j) for j in range(i, i + 20))))
                if receive(s, 5) != b":20\r\n":
                    raise ValueError("failed set preload")


def verify(port):
    # Fixed-width bulk strings make the wire length independent of ordering.
    expected = {member(i) for i in range(9500, 10000)}
    length = len(b"*500\r\n") + sum(len(bulk(v)) for v in expected)
    with connect(port) as s:
        s.sendall(b"".join(frame(*cmd) for _, cmd, _ in CASES))
        if member_set(receive(s, length)) != expected:
            raise ValueError("wrong intersection")
        counts = b":500\r\n:10\r\n"
        if receive(s, len(counts)) != counts:
            raise ValueError("incorrect full or limited intersection size")


def run(port, cpu, command, requests):
    command_line = ["taskset", "-c", str(cpu), REDIS / "redis-benchmark", "--csv",
                    "-p", str(port), "-c", str(CLIENTS), "-P", "1", "-n", str(requests), *command]
    output = subprocess.check_output(command_line, text=True, timeout=60)
    row, = csv.DictReader(io.StringIO(output))
    if row["test"].split()[0] != command[0].decode():
        raise ValueError(output)
    return {k: float(v) for k, v in row.items() if k != "test"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-cpu", type=int, required=True)
    parser.add_argument("--client-cpu", type=int, required=True)
    parser.add_argument("--rounds", type=int, default=4)
    parser.add_argument("--output", type=Path, default=Path("build/intersection.json"))
    args = parser.parse_args()
    if args.server_cpu == args.client_cpu or args.rounds < 1:
        parser.error("choose distinct CPUs and at least one round")
    samples = []
    info = Path("/proc/cpuinfo").read_text().splitlines()
    report = dict(cpu=next(line.split(":")[1].strip() for line in info if line.startswith("model name")),
                  kernel=platform.release(), server_cpu=args.server_cpu, client_cpu=args.client_cpu,
                  clients=CLIENTS, pipeline=1, member_bytes=SIZE, sizes=[10000, 1000], overlap=500,
                  redis=subprocess.check_output([REDIS / "redis-server", "--version"], text=True).strip(),
                  rattlekv_sha256=hashlib.sha256((ROOT / "bazel-bin/rattlekv").read_bytes()).hexdigest(),
                  poll_budget_override=os.environ.get("RATTLEKV_POLL_BUDGET"), samples=samples)
    servers = ["Redis", "RattleKV"]
    for i in range(args.rounds):
        for name in servers:
            with running_server(name, args.server_cpu) as (port, pid):
                populate(port)
                verify(port)
                for label, command, count in CASES:
                    run(port, args.client_cpu, command, count // 5)
                    busy, total = host_ticks()
                    start = cpu_seconds(pid)
                    row = run(port, args.client_cpu, command, count)
                    used = cpu_seconds(pid) - start
                    end_busy, end_total = host_ticks()
                    verify(port)
                    samples.append(dict(round=i + 1, server=name, operation=label, requests=count,
                                        server_cpu_seconds=round(used, 3),
                                        host_busy_fraction=round((end_busy - busy) / (end_total - total), 4),
                                        **row))
                    print(i + 1, name, label, round(row["rps"]), flush=True)
        servers.reverse()
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    for label, _, _ in CASES:
        for name in servers:
            rates = [s["rps"] for s in samples if s["server"] == name and s["operation"] == label]
            print(f"{label} {name} median {statistics.median(rates):,.0f} requests/s")


if __name__ == "__main__":
    main()
