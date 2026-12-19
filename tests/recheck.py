"""Rotate builds for specific workload and CPU combinations on a shared machine."""
import argparse
import hashlib
import json
import os
import platform
import subprocess
from pathlib import Path

import quiet
from bench import CLIENTS, KEYS, OPTION_COMMANDS, SIZE
from owner_bench import run, schedule
from parse_instructions import CACHE_EVENTS, CYCLE_EVENTS, sample
from shard_bench import pin_threads
from shard_writes import SPREAD_KEYS
from support import REDIS, connect, frame, running_server

# Workload, number of server CPUs, pipeline depth.
GET = [("GET", 1, depth) for depth in (1, 16)]
SPREAD = [("spread", 4, 16)]
LONG_SPLIT = [("split", 4, 16)]
MSET = [(layout, cores, 16) for cores in (1, 4) for layout in ("hot", "split")]
OPTIONS = [(cmd, 1, 16) for cmd in ("GET", *OPTION_COMMANDS)]
INTERSECTION = [("SINTERCARD", cores, depth) for depth in (1, 16) for cores in (1, 4)]
ROLLING = [(case, 4, 16) for case in ("GET", "split", "SINTERCARD")]
REGRESSIONS = [("GET", 1, 16), ("split", 4, 16), ("SINTERCARD", 4, 16)]
PARSER = [(case, 1, depth) for depth in (1, 16) for case in ("GET", "SET", "hot")] + [
    ("hot", 4, 16), ("split", 4, 16)]


def requests(case, depth, *, long_get=False, long_split=False):
    if case == "spread":
        return 30 * SPREAD_KEYS // 4
    if long_split:
        return 3200000
    if long_get:
        return 320000 if depth == 1 else 1920000
    # Random SET must visit all 10,000 keys for verify_writes.
    if depth == 16:
        return 640000
    return 320000 if case == "SET" else 64000


def background_ttl(port, *, seed):
    # Keep the deadline index populated while all measured keys remain persistent.
    key, deadline = b"outside:mset", b"4102444800123"
    if seed:
        request, expected = frame(b"SET", key, b"1", b"PXAT", deadline), b"+OK\r\n"
    else:
        request, expected = frame(b"PEXPIRETIME", key), b":" + deadline + b"\r\n"
    with connect(port) as sock, sock.makefile("rb") as stream:
        sock.sendall(request)
        if stream.readline(64) != expected:
            raise ValueError("unexpected MSET background deadline")


def anonymous_kib(pid):
    # Process-wide anonymous resident pages. Sample outside the timed interval.
    for line in Path(f"/proc/{pid}/smaps_rollup").read_text().splitlines():
        if line.startswith("Anonymous:"):
            return int(line.split()[1])
    raise ValueError("missing anonymous memory accounting")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-cpus", type=int, nargs=4)
    parser.add_argument("--client-cpus", type=int, nargs=4)
    parser.add_argument("--auto-cpus", action="store_true", help="choose five cores sharing L3 by activity for option timings")
    parser.add_argument("--require-quiet", action="store_true", help="abort if the initial CPU check exceeds 10%% busy")
    parser.add_argument("--builds", type=Path, nargs="+", required=True)
    parser.add_argument("--redis", action="store_true")
    metrics = parser.add_mutually_exclusive_group()
    metrics.add_argument("--cache", action="store_true", help="count L1 misses and AMD L2 data access and hits")
    metrics.add_argument("--instructions", action="store_true")
    metrics.add_argument("--cycles", action="store_true", help="group cycles, instructions and branch counters")
    workloads = parser.add_mutually_exclusive_group()
    workloads.add_argument("--spread", action="store_true", help="random MSET over 262144 disjoint keys")
    workloads.add_argument("--long-split", action="store_true", help="run 3.2 million disjoint MSETs on four CPUs")
    workloads.add_argument("--mset", action="store_true", help="compare shared and disjoint MSET on one and four CPUs")
    workloads.add_argument("--options", action="store_true", help="compare GETEX, GETSET and SET options with GET")
    workloads.add_argument("--get", action="store_true", help="longer single-thread GET at depths 1 and 16")
    workloads.add_argument("--rolling", action="store_true", help="recheck GET, split MSET and SINTERCARD on rolling dispatch")
    workloads.add_argument("--intersection", action="store_true", help="control tenth hit on one and four CPUs")
    workloads.add_argument("--parser", action="store_true", help="test parser workloads instead of prior regressions")
    parser.add_argument("--value-bytes", type=int, help="use 1 to 64 byte values with --spread and sample memory")
    parser.add_argument("--background-ttl", action="store_true", help="keep an unrelated key expiring during --mset")
    parser.add_argument("--rounds", type=int, default=6)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.value_bytes is not None and (not args.spread or not 1 <= args.value_bytes <= SIZE):
        parser.error("--value-bytes needs --spread and a size from 1 to 64")
    if args.background_ttl and not args.mset:
        parser.error("--background-ttl needs --mset")
    if args.require_quiet and not args.auto_cpus:
        parser.error("--require-quiet needs --auto-cpus")
    if args.auto_cpus:
        if not args.options or args.cycles or args.cache or args.instructions or args.server_cpus or args.client_cpus:
            parser.error("--auto-cpus needs --options timing without manual CPUs")
        try:
            placement = quiet.select()
        except (ValueError, OSError) as error:
            parser.error(str(error))
        print("CPU preflight", placement, flush=True)
        if args.require_quiet and placement["peak_busy"] > quiet.MAX_BUSY:
            parser.error("CPU preflight exceeds the busy limit")
        args.server_cpus, args.client_cpus = placement["cpus"][:1], placement["cpus"][1:]
    else:
        cpus = set(args.server_cpus or []) | set(args.client_cpus or [])
        if len(cpus) != 8 or not cpus <= os.sched_getaffinity(0):
            parser.error("choose eight distinct available CPUs")
    modes = [(p.name, p) for p in args.builds]
    if args.redis:
        modes.append(("Redis", None))
    if len(modes) < 2 or args.rounds < 1 or args.rounds % len(modes):
        parser.error("use complete rotations of at least two modes")
    if any(p.name == "Redis" for p in args.builds) or len({name for name, _ in modes}) != len(modes):
        parser.error("use distinct build names other than Redis")
    if "RATTLEKV_POLL_BUDGET" in os.environ:
        parser.error("unset RATTLEKV_POLL_BUDGET")
    cases = INTERSECTION if args.intersection else PARSER if args.parser else REGRESSIONS
    if args.rolling:
        cases = ROLLING
    if args.get:
        cases = GET
    if args.options:
        cases = OPTIONS
    if args.mset:
        cases = MSET
    if args.long_split:
        cases = LONG_SPLIT
    if args.spread:
        cases = SPREAD
    hashes = {name: hashlib.sha256(p.read_bytes()).hexdigest() for name, p in modes if p}
    if len(set(hashes.values())) != len(hashes):
        parser.error("expected distinct builds")
    rows = []
    report = dict(server_cpus=args.server_cpus, client_cpus=args.client_cpus,
                  kernel=platform.release(), sha256=hashes, clients_per_generator=CLIENTS,
                  random_keys=KEYS, value_bytes=SIZE, samples=rows)
    if args.spread:
        report.update(workload="spread", random_keys=SPREAD_KEYS)
        if args.value_bytes is not None:
            report.update(value_bytes=args.value_bytes, memory="anonymous_kib")
    if args.auto_cpus:
        report["placement"] = placement
    if args.options:
        report["workload"] = "options"
    if args.mset:
        report["workload"] = "mset-ttl" if args.background_ttl else "mset"
    if args.long_split:
        report["workload"] = "long-split"
    if args.get:
        report["workload"] = "long-get"
    if args.rolling:
        report["buffers"] = "rolling"
    if args.intersection or args.rolling:
        report.update(set_sizes=[10000, 1000], overlap=500, limit=10, tenth_match=21)
    if args.redis:
        report["redis"] = subprocess.check_output([REDIS / "redis-server", "--version"], text=True).strip()
    collect = sample if args.instructions or args.cycles or args.cache else run
    counters = {}
    if args.cache:
        counters["events"] = CACHE_EVENTS
        report["counters"] = "cache"
    elif args.cycles:
        counters["events"] = CYCLE_EVENTS
    if args.value_bytes is not None:
        counters["spread_bytes"] = args.value_bytes
    for i in range(args.rounds):
        for (name, path), targets in schedule(modes, i, True, cases):
            (case, cores, depth), = targets
            cpus = args.server_cpus[:cores]
            kind = "Baseline" if path else ("Redis" if cores == 1 else "RedisIO4")
            options = dict(dispatch=4, buffers=report.get("buffers", 2)) if path and cores == 4 else {}
            with running_server(kind, ",".join(map(str, cpus)), path, **options) as (port, pid):
                pin_threads(pid, cpus, kind)
                if args.background_ttl:
                    background_ttl(port, seed=True)
                stats = {}
                if args.value_bytes is not None:
                    stats["start_kib"] = anonymous_kib(pid)
                metrics_args = counters
                if args.auto_cpus:
                    metrics_args = dict(measurement=quiet.observe(placement["siblings"], stats))
                count = requests(case, depth, long_get=args.get, long_split=args.long_split)
                row = collect(port, pid, args.client_cpus, case, depth, count, **metrics_args)
                if args.background_ttl:
                    background_ttl(port, seed=False)
                if args.value_bytes is not None:
                    stats["final_kib"] = anonymous_kib(pid)
                row.update(stats)
                rows.append(dict(round=i + 1, server=name, cores=cores, **row))
                print(i + 1, name, case, cores, depth, row.get("instructions", row.get("rps")), flush=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
