"""Separate stopping position and socket polling effects in SINTERCARD LIMIT."""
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
from intersection_bench import LARGE, SMALL, member, populate, verify
from support import REDIS, ROOT, bulk, bulk_array, connect, frame, receive, running_server

COMMAND = (b"SINTERCARD", b"2", LARGE, SMALL, b"LIMIT", b"10")


def order(port):
    with connect(port) as s:
        s.sendall(frame(b"SMEMBERS", SMALL))
        data = receive(s, len(b"*1000\r\n") + 1000 * len(bulk(member(0))))
        items = bulk_array(data)
        if set(items) != {member(i) for i in range(9500, 10500)}:
            raise ValueError("unexpected small set")
        return items


def configure(port, step, *, stop_at_21=False):
    # Both implementations iterate SMALL in SMEMBERS order. Change only
    # LARGE to fix the rank of the tenth match, even with randomized hashing.
    items = order(port)
    if not step:
        hits = {member(i) for i in range(9500, 10000)}
    else:
        hits = set(items[step - 1::step])
        if stop_at_21:
            # Start with every second element and postpone the tenth hit
            # one slot to match the original RattleKV scan at 50% overlap.
            hits.remove(items[19])
            hits.add(items[20])
        names = sorted(hits) + [member(20000 + i) for i in range(10000 - len(hits))]
        with connect(port) as s:
            s.sendall(frame(b"DEL", LARGE))
            if receive(s, 4) != b":1\r\n":
                raise ValueError("missing large set")
            for i in range(0, len(names), 20):
                s.sendall(frame(b"SADD", LARGE, *names[i:i + 20]))
                if receive(s, 5) != b":20\r\n":
                    raise ValueError("failed to set up controlled overlap")
    rank = [i for i, name in enumerate(items, 1) if name in hits][9]
    if step and rank != (21 if stop_at_21 else step * 10):
        raise ValueError("incorrect stop position")
    return items, hits, rank


def check(port, items, hits):
    if order(port) != items:
        raise ValueError("iteration order changed during measurement")
    length = len(b"*%d\r\n" % len(hits)) + sum(len(bulk(name)) for name in hits)
    with connect(port) as s:
        s.sendall(frame(b"SINTER", LARGE, SMALL) + frame(*COMMAND))
        result = bulk_array(receive(s, length))
        if len(result) != len(hits) or set(result) != hits or receive(s, 5) != b":10\r\n":
            raise ValueError("wrong intersection or count")


def run(port, cpu, depth, requests, clients=CLIENTS):
    cmd = ["taskset", "-c", str(cpu), REDIS / "redis-benchmark", "--csv",
           "-p", str(port), "-c", str(clients), "-P", str(depth), "-n", str(requests), *COMMAND]
    text = subprocess.check_output(cmd, text=True, timeout=60)
    row, = csv.DictReader(io.StringIO(text))
    if row["test"].split()[0] != "SINTERCARD":
        raise ValueError(text)
    return {k: float(v) for k, v in row.items() if k != "test"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-cpu", type=int, required=True)
    parser.add_argument("--client-cpu", type=int, required=True)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--output", type=Path, default=Path("build/limit.json"))
    args = parser.parse_args()
    if args.server_cpu == args.client_cpu or args.rounds < 1:
        parser.error("choose distinct CPUs and at least one round")
    if "RATTLEKV_POLL_BUDGET" in os.environ:
        parser.error("unset RATTLEKV_POLL_BUDGET before comparing modes")
    info = Path("/proc/cpuinfo").read_text().splitlines()
    samples = []
    report = dict(cpu=next(line.split(":")[1].strip() for line in info if line.startswith("model name")),
                  kernel=platform.release(), server_cpu=args.server_cpu, client_cpu=args.client_cpu,
                  clients=CLIENTS, member_bytes=SIZE, sizes=[10000, 1000], limit=10,
                  redis=subprocess.check_output([REDIS / "redis-server", "--version"], text=True).strip(),
                  baseline_sha256=hashlib.sha256(args.baseline.read_bytes()).hexdigest(),
                  rattlekv_sha256=hashlib.sha256((ROOT / "bazel-bin/rattlekv").read_bytes()).hexdigest(),
                  samples=samples)
    servers = ["Redis", "Baseline", "RattleKV", "Baseline-auto", "RattleKV-auto"]
    for i in range(args.rounds):
        start = i % len(servers)
        for name in servers[start:] + servers[:start]:
            kind, _, budget = name.partition("-")
            with running_server(kind, args.server_cpu, args.baseline, poll_budget=budget or None) as (port, pid):
                populate(port)
                verify(port)
                for step in (0, 1, 10):
                    items, hits, rank = configure(port, step)
                    check(port, items, hits)
                    for depth in (1, 16):
                        count = 200000 if depth == 1 else 400000
                        run(port, args.client_cpu, depth, count // 5)
                        busy, total = host_ticks()
                        before = switches(pid)
                        cpu = cpu_seconds(pid)
                        row = run(port, args.client_cpu, depth, count)
                        used = cpu_seconds(pid) - cpu
                        changes = {k: n - before[k] for k, n in switches(pid).items()}
                        end_busy, end_total = host_ticks()
                        check(port, items, hits)
                        samples.append(dict(round=i + 1, server=name, pipeline=depth, requests=count,
                                            overlap=len(hits), tenth_match=rank, server_cpu_seconds=round(used, 3),
                                            host_busy_fraction=round((end_busy - busy) / (end_total - total), 4),
                                            **changes, **row))
                    print(i + 1, name, len(hits), rank, *(round(s["rps"]) for s in samples[-2:]), flush=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    for name in servers:
        for overlap in (500, 1000, 100):
            group = [s for s in samples if s["server"] == name and s["overlap"] == overlap]
            print(name, overlap, *(round(statistics.median(s["rps"] for s in group if s["pipeline"] == d))
                                   for d in (1, 16)))


if __name__ == "__main__":
    main()
