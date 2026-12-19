"""Compare single-loop LPUSH latency and isolate growth at power-of-two lengths."""
import argparse
import hashlib
import json
import os
import platform
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path
from statistics import median

from bench import CLIENTS, SIZE
from collection_bench import DEPTH, REQUESTS, aggregate, sample
from list_bench import KEY, VALUE, verify
from shard_bench import pin_threads
from support import REDIS, ROOT, connect, frame, receive, running_server

MODES = ("Flat", "Reserved", "Blocks", "Redis")
PAGES = ("Flat", "FlatBasePages", "Blocks", "BlocksBasePages")
COMPARISON = ("Flat", "FlatBasePages", "BlocksBasePages", "Redis")
SIZES = [1 << i for i in range(15, 21)]


def rotation(rounds, modes=MODES):
    # Balance all four positions and every ordered pair of neighbors.
    for i in range(rounds):
        for offset in (0, 1, 3, 2):
            yield i + 1, modes[(i + offset) % 4]


def exchange(sock, wire, expected):
    sock.sendall(wire)
    if receive(sock, len(expected)) != expected:
        raise ValueError("unexpected list reply")


def fill(sock, start, stop):
    # The first LPUSH has 16 values, so initial capacity is a power of two.
    if stop < start or (stop - start) % DEPTH:
        raise ValueError("fill to a whole pipeline")
    request = frame(b"LPUSH", KEY, *([VALUE] * DEPTH))
    for i in range(start, stop, 32 * DEPTH):
        end = min(i + 32 * DEPTH, stop)
        expected = b"".join(b":%d\r\n" % n for n in range(i + DEPTH, end + 1, DEPTH))
        exchange(sock, request * ((end - i) // DEPTH), expected)


def snapshot(pid):
    root = Path(f"/proc/{pid}/task/{pid}")
    faults = int((root / "stat").read_text().rsplit(")", 1)[1].split()[7])
    wait = int((root / "schedstat").read_text().split()[1])
    # Linux dynamic process clock (CPUCLOCK_SCHED), including Redis background threads.
    return time.clock_gettime_ns((~pid << 3) | 2), wait, faults


def boundaries(port, pid, sizes=SIZES):
    results = []
    wire = frame(b"LPUSH", KEY, VALUE) * DEPTH
    with connect(port) as sock:
        length = 0
        for size in sizes:
            fill(sock, length, size - DEPTH)
            length = size - DEPTH
            for phase in ("before", "cross", "after"):
                expected = b"".join(b":%d\r\n" % (length + i + 1) for i in range(DEPTH))
                cpu, wait, faults = snapshot(pid)
                start = time.perf_counter_ns()
                exchange(sock, wire, expected)
                elapsed = time.perf_counter_ns() - start
                end_cpu, end_wait, end_faults = snapshot(pid)
                results.append(dict(size=size, phase=phase, elapsed_ns=elapsed, cpu_ns=end_cpu - cpu,
                                    wait_ns=end_wait - wait, minor_faults=end_faults - faults))
                length += DEPTH
    verify(port, length)
    return results


def costs(pid):
    stats = Path(f"/proc/{pid}/task/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    return dict(minor_faults=int(stats[7]), major_faults=int(stats[9]),
                user_ticks=int(stats[11]), system_ticks=int(stats[12]))


@contextmanager
def account(pid, result):
    before = costs(pid)
    yield
    result.update({key: value - before[key] for key, value in costs(pid).items()})
    for line in Path(f"/proc/{pid}/smaps_rollup").read_text().splitlines():
        if line.startswith("Anonymous:"):
            result["final_anon_kib"] = int(line.split()[1])
        if line.startswith("AnonHugePages:"):
            result["huge_kib"] = int(line.split()[1])


def measure(port, pid, cpus):
    extra = {}
    row = sample(port, pid, cpus, "LPUSH", False, measurement=account(pid, extra))
    return dict(**row, **extra)


def tail(row, key):
    return max(g[key] for g in row["generators"])


def modes_for(compare, pages):
    if compare and pages:
        raise ValueError("choose one comparison")
    if compare:
        return COMPARISON
    return PAGES if pages else MODES


def summarize(data):
    modes = modes_for(data.get("compare"), data.get("pages"))
    rows = data["samples"]
    if not rows or data["rounds"] % 4:
        raise ValueError("expected complete rotations")
    for expected, row in zip(rotation(data["rounds"], modes), rows, strict=True):
        if expected != (row["round"], row["server"]):
            raise ValueError("out of order")
        if not data["boundaries"] and row["server"].endswith("BasePages") and row["huge_kib"] != 0:
            raise ValueError("unexpected huge pages")
        if data["boundaries"]:
            phases = [(r["size"], r["phase"]) for r in row["windows"]]
            if phases != [(n, p) for n in SIZES for p in ("before", "cross", "after")]:
                raise ValueError("missing boundary window")
        elif (row["requests"] != REQUESTS or row["pipeline"] != DEPTH or row["command"] != "LPUSH"
              or not row["seconds"] > 0 or len(row["generators"]) != 4):
            raise ValueError("unexpected LPUSH workload")
    if not data["boundaries"]:
        print(f"Median host busy {median(r['host_busy_fraction'] for r in rows):.1%}")
    for mode in modes:
        group = [r for r in rows if r["server"] == mode]
        if data["boundaries"]:
            for size in SIZES:
                windows = [w for r in group for w in r["windows"] if w["size"] == size]
                cpu = [median(w["cpu_ns"] for w in windows if w["phase"] == phase)
                       for phase in ("before", "cross", "after")]
                faults = median(w["minor_faults"] for w in windows if w["phase"] == "cross")
                print(mode, size, "CPU ns", *cpu, "cross faults", faults)
        else:
            print(mode, "aggregate/s", round(aggregate(group)), "median worst p99 and max ms",
                  *(round(median(tail(r, k) for r in group), 3) for k in ("p99_latency_ms", "max_latency_ms")),
                  "median final anon KiB", median(r["final_anon_kib"] for r in group))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-cpu", type=int, required=True)
    parser.add_argument("--client-cpus", type=int, required=True, nargs=4)
    control = parser.add_mutually_exclusive_group(required=True)
    control.add_argument("--reserved", type=Path)
    control.add_argument("--pages", action="store_true", help="compare Linux THP settings on both layouts")
    control.add_argument("--compare", action="store_true", help="compare base pages with release and Redis")
    parser.add_argument("--blocks", type=Path, required=True)
    parser.add_argument("--rounds", type=int, default=4)
    parser.add_argument("--boundaries", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    cpus = {args.server_cpu, *args.client_cpus}
    if len(cpus) != 5 or not cpus <= os.sched_getaffinity(0) or args.rounds <= 0 or args.rounds % 4:
        parser.error("use five distinct available CPUs and a positive multiple of four rounds")
    if "RATTLEKV_POLL_BUDGET" in os.environ:
        parser.error("unset RATTLEKV_POLL_BUDGET")
    modes = modes_for(args.compare, args.pages)
    builds = dict(Flat=ROOT / "bazel-bin/rattlekv", Blocks=args.blocks)
    if args.reserved:
        builds["Reserved"] = args.reserved
    hashes = {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in builds.items()}
    if len(set(hashes.values())) != len(builds):
        parser.error("expected different binaries")
    rows = []
    report = dict(kernel=platform.release(), ticks_per_second=os.sysconf("SC_CLK_TCK"),
                  server_cpu=args.server_cpu, client_cpus=args.client_cpus,
                  clients_per_generator=CLIENTS if not args.boundaries else 1, value_bytes=SIZE,
                  redis=subprocess.check_output([REDIS / "redis-server", "--version"], text=True).strip(),
                  sha256=hashes, compare=args.compare, pages=args.pages, rounds=args.rounds, boundaries=args.boundaries, samples=rows)
    if args.boundaries:
        os.sched_setaffinity(0, {args.client_cpus[0]})
    for i, name in rotation(args.rounds, modes):
        kind = "Redis" if name == "Redis" else "Baseline"
        binary = builds.get(name.removesuffix("BasePages"))
        base_pages = name.endswith("BasePages")
        with running_server(kind, args.server_cpu, binary, base_pages=base_pages) as (port, pid):
            if base_pages:
                status = Path(f"/proc/{pid}/status").read_text().splitlines()
                if not any(line.split() == ["THP_enabled:", "0"] for line in status):
                    raise RuntimeError("THP still enabled on child")
            pin_threads(pid, [args.server_cpu], kind)
            if args.boundaries:
                row = dict(windows=boundaries(port, pid))
                print(i, name, "last crossing ns", row["windows"][-2]["cpu_ns"], flush=True)
            else:
                row = measure(port, pid, args.client_cpus)
                print(i, name, round(row["rps"]), tail(row, "p99_latency_ms"), tail(row, "max_latency_ms"), flush=True)
            rows.append(dict(round=i, server=name, **row))
    summarize(report)
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
