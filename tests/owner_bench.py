"""Compare shared epoll, owner routing and hybrid handoff with Redis."""
import argparse
import hashlib
import json
import os
import platform
import statistics
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from pathlib import Path

import limit_bench
import shard_bench
import shard_writes
from bench import CLIENTS, KEYS, OPTION_COMMANDS, REPLACEMENT, SIZE, preload, verify_writes
from intersection_bench import populate
from support import REDIS, ROOT, running_server

MODES = [
    ("Redis", "Redis", 1, {}),
    ("Shared", "RattleKV", 4, {"workers": 4}),
    ("Immediate", "RattleKV", 4, {"owners": 4, "owner_streak": 1}),
    ("RedisIO4", "RedisIO4", 4, {}),
    ("Burst", "RattleKV", 4, {"owners": 4, "owner_streak": 4}),
]
CASES = [(case, depth, count if case in ("hot", "split", "cross") else 320000)
         for depth, count in ((1, 160000), (16, 480000))
         for case in ("hot", "split", "cross", "GET", "SET")]

BALANCE_CASES = [("hot", 1, 160000)] + [
    (case, 16, 640000) for case in ("hot", "skew", "colocated", "split", "cross", "GET", "SET")
]

LOCK_CASES = BALANCE_CASES + [("overlap", 16, 640000)]
LOCK_MODES = [
    ("Redis", "Redis", 1, {}),
    ("RedisIO4", "RedisIO4", 4, {}),
    ("Shared", "RattleKV", 4, {"workers": 4}),
    ("Hybrid", "RattleKV", 4, {"hybrid": 4}),
    ("Balanced", "RattleKV", 4, {"hybrid": 4, "balance": True}),
    ("Locks", "RattleKV", 4, {"hybrid": 4, "locks": True}),
]

DISPATCH_MODES = [*LOCK_MODES[:2], ("Single", "RattleKV", 1, {}), *LOCK_MODES[-2:],
                  ("Dispatch", "RattleKV", 4, {"dispatch": 4})]
DISPATCH_CASES = [("INCR", 1, 160000), ("hot", 1, 160000)] + [
    (case, 16, 640000) for case in ("INCR", "hot", "split", "GET", "SET")
]

DISPATCH_HOT_CASES = [("INCR", 16, 1920000), ("hot", 16, 1920000)]

DOUBLE_PAIR = [DISPATCH_MODES[-1], ("Double", "RattleKV", 4, {"dispatch": 4, "buffers": 2})]
DOUBLE_MODES = [*DISPATCH_MODES[:2], *DOUBLE_PAIR]

PLACEMENT_MODES = [*LOCK_MODES[:2], DOUBLE_PAIR[-1],
                   ("Least", "RattleKV", 4, {"dispatch": 4, "buffers": 2, "accept": "balanced"})]
PLACEMENT_CASES = [(case, 16, 640000) for case in ("GET", "split", "hot", "SINTERCARD")]

PARSE_PAIR = [DOUBLE_PAIR[-1], ("Parsed", "RattleKV", 4, {"dispatch": 4, "buffers": 2, "parse": "io"})]
PARSE_MODES = [*DISPATCH_MODES[:2], *PARSE_PAIR]

EXECUTION_PAIR = [("OldDouble", "Baseline", 4, {"dispatch": 4, "buffers": 2}), DOUBLE_PAIR[-1]]
ROLLING_MODES = [LOCK_MODES[1], *EXECUTION_PAIR,
                 ("Rolling", "RattleKV", 4, {"dispatch": 4, "buffers": "rolling"})]
ROLLING_PAIR = ROLLING_MODES[-2:]
ADAPTIVE_MODES = [LOCK_MODES[1], *ROLLING_PAIR,
                  ("Adaptive", "RattleKV", 4, {"dispatch": 4, "buffers": "adaptive"})]
ADAPTIVE_CONTROL = [LOCK_MODES[0], DISPATCH_MODES[2], LOCK_MODES[1], ADAPTIVE_MODES[-1]]
HANDOFF_CASES = [(case, depth, 640000 if depth == 16 else 96000)
                 for depth in (1, 16) for case in ("GET", "split", "SINTERCARD")]
EXECUTION_MODES = [*LOCK_MODES[:2], ("OldSingle", "Baseline", 1, {}), ("Single", "RattleKV", 1, {}),
                   *EXECUTION_PAIR]
EXECUTION_CASES = DISPATCH_CASES + [("SINTERCARD", 16, 320000)]
EXECUTION_SINGLE = [m for m in EXECUTION_MODES if m[2] == 1]
EXECUTION_LONG = [(case, 16, 1280000) for case in ("INCR", "hot", "SINTERCARD")]

LOCK_GET_CASES = [("GET", 16, 1280000)]
LOCK_GET_MODES = [m for m in LOCK_MODES if m[0] in ("Hybrid", "Locks")]

CONTROL_CASES = CASES + [("SINTERCARD", depth, 320000) for depth in (1, 16)]


def check_layouts():
    for layout, owners, unique in [("hot", 1, 4), ("split", 1, 16), ("cross", 4, 4),
                                   ("skew", 1, 8), ("colocated", 1, 16), ("overlap", 1, 16)]:
        groups = shard_writes.groups(layout)
        assert len({key for group in groups for key in group}) == unique
        for keys in groups:
            shards = {shard_writes.shard(k) for k in keys}
            assert len(shards) == 4 and len({i % 4 for i in shards}) == owners
        if layout == "overlap":
            masks = [{shard_writes.shard(k) for k in group} for group in groups]
            assert set.intersection(*masks) == {60} and len(set.union(*masks)) == 13
        if layout == "colocated":
            shards = {shard_writes.shard(k) for group in groups for k in group}
            assert shards == set(range(0, 64, 4))
        if layout == "skew":
            assert groups[0] == groups[1] == groups[2] != groups[3]
            assert [shard_writes.shard(g[0]) % 4 for g in groups] == [0, 0, 0, 1]
        if layout == "split":
            assert len({shard_writes.shard(group[0]) % 4 for group in groups}) == 4


@contextmanager
def observe_loops(pid, counts):
    # Locate the three epoll descriptors outside the timed interval. Read
    # each once during load. A late generator can give a partial snapshot.
    root = Path(f"/proc/{pid}/fdinfo")
    loops = []
    for path in root.iterdir():
        try:
            if "tfd:" in path.read_text():
                loops.append(path)
        except FileNotFoundError:
            pass  # A warm-up client just disconnected.
    if len(loops) != 3:
        raise ValueError("expected three epoll loops")

    def snapshot():
        time.sleep(0.05)
        return sorted(path.read_text().count("tfd:") - 1 for path in loops)

    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(snapshot)
        yield
        counts.extend(pending.result())


def run(port, pid, cpus, case, depth, count, *, measurement=None, spread_bytes=SIZE):
    if measurement is None:
        measurement = nullcontext()
    if case == "spread":
        return shard_writes.spread(port, pid, cpus, depth, count, measurement, spread_bytes)
    if case == "INCR":
        shard_writes.counter(port, pid, cpus, depth, count // 10)
        with measurement:
            return shard_writes.counter(port, pid, cpus, depth, count)
    if case == "SINTERCARD":
        populate(port)
        items, hits, _ = limit_bench.configure(port, 2, stop_at_21=True)
        limit_bench.check(port, items, hits)
        shard_bench.measure(port, pid, cpus, case, depth, count // 10)
        with measurement:
            row = shard_bench.measure(port, pid, cpus, case, depth, count)
        limit_bench.check(port, items, hits)
        return dict(layout=case, **row)
    if case not in ("GET", "SET") and case not in OPTION_COMMANDS:
        shard_writes.measure(port, pid, cpus, case, depth, count // 10)
        with measurement:
            return shard_writes.measure(port, pid, cpus, case, depth, count)
    preload(port)
    shard_bench.measure(port, pid, cpus, case, depth, count // 10)
    if case == "SET" or case in OPTION_COMMANDS:
        preload(port)
    with measurement:
        row = shard_bench.measure(port, pid, cpus, case, depth, count)
    if case == "SET":
        verify_writes(port)
    elif case in OPTION_COMMANDS and case not in ("GETEX", "SET NX GET"):
        preload(port, check_only=True, value=REPLACEMENT.encode())
    else:
        preload(port, check_only=True)
    return dict(layout=case, **row)


def schedule(modes, i, adjacent, workloads=CASES):
    cases = workloads if i % 2 == 0 else workloads[::-1]
    shift = i % len(modes)
    order = modes[shift:] + modes[:shift]
    if adjacent:
        # Rotate which mode goes first for each workload on every round.
        for case in cases:
            for mode in order:
                yield mode, [case]
    else:
        for mode in order:
            yield mode, cases


def resume(path, report, workloads, rounds):
    saved = json.loads(path.read_text())
    samples = saved.pop("samples")
    if saved != json.loads(json.dumps({k: v for k, v in report.items() if k != "samples"})):
        raise ValueError("benchmark configuration or binaries changed")
    modes = report["modes"]
    done, partial = divmod(len(samples), len(modes) * len(workloads))
    if partial or done > rounds:
        raise ValueError("expected complete rounds within requested total")
    rows = iter(samples)
    for i in range(done):
        for mode, cases in schedule(modes, i, report["adjacent"], workloads):
            for case, depth, count in cases:
                row = next(rows)
                if (row["round"], row["server"], row["layout"], row["pipeline"], row["requests"]) != (
                        i + 1, mode[0], case, depth, count):
                    raise ValueError("saved workload order changed")
    report["samples"].extend(samples)
    return done


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-cpus", type=int, nargs=4, required=True)
    parser.add_argument("--client-cpus", type=int, nargs=4, required=True)
    comparison = parser.add_mutually_exclusive_group()
    comparison.add_argument("--execution-baseline", type=Path, help="compare command changes on one and four CPUs")
    comparison.add_argument("--execution-single-baseline", type=Path, help="rotate one-CPU Redis and both builds")
    comparison.add_argument("--execution-hot-baseline", type=Path, help="alternate two builds on longer hot pipelines")
    comparison.add_argument("--parse-io", action="store_true", help="compare RESP parser placement and both Redis modes")
    comparison.add_argument("--parse-hot", action="store_true", help="alternate parser placement on longer hot pipelines")
    comparison.add_argument("--adaptive-control", action="store_true",
                            help="compare Redis and RattleKV on one and four server CPUs")
    comparison.add_argument("--adaptive", action="store_true", help="rotate RedisIO4, Double, Rolling and Adaptive")
    comparison.add_argument("--rolling-pair", action="store_true", help="alternate Double and Rolling on one build")
    comparison.add_argument("--rolling-baseline", type=Path, help="compare rolling buffers with both Double builds")
    comparison.add_argument("--placement", action="store_true", help="compare dispatch connection placement")
    comparison.add_argument("--double", action="store_true", help="compare dispatch buffer depths and both Redis modes")
    comparison.add_argument("--double-hot", action="store_true", help="alternate buffer depths on longer hot pipelines")
    comparison.add_argument("--dispatch-hot", action="store_true", help="triple depth-16 INCR and hot MSET run lengths")
    comparison.add_argument("--dispatch", action="store_true", help="compare one store owner and three I/O loops")
    comparison.add_argument("--locks-get", action="store_true", help="alternate Hybrid and Locks on random GET")
    comparison.add_argument("--locks", action="store_true", help="compare lock-aware routing with both Redis modes")
    comparison.add_argument("--balance-control", action="store_true", help="repeat balance cases with one-CPU controls")
    comparison.add_argument("--balance", action="store_true", help="compare hybrid handoff limits on four CPUs")
    comparison.add_argument("--equal-cpus", action="store_true", help="compare Redis and Hybrid on one and four CPUs")
    comparison.add_argument("--hybrid", action="store_true", help="rotate Redis, Shared, Burst and Hybrid per workload")
    comparison.add_argument("--paired", action="store_true", help="run Shared and Burst back to back per workload")
    comparison.add_argument("--connection-baseline", type=Path, help="earlier owner build carrying streaks across reads")
    parser.add_argument("--resume", action="store_true", help="continue complete rounds from --output")
    parser.add_argument("--rounds", type=int)
    parser.add_argument("--output", type=Path, default=Path("build/owners.json"))
    args = parser.parse_args()
    modes = [m for m in MODES if not args.paired or m[0] in ("Shared", "Burst")]
    if args.hybrid:
        modes = [m for m in MODES if m[0] in ("Redis", "Shared", "Burst")]
        modes.append(("Hybrid", "RattleKV", 4, {"hybrid": 4}))
    workloads = CASES
    if args.equal_cpus:
        modes = [("Redis", "Redis", 1, {}), ("Hybrid1", "RattleKV", 1, {"hybrid": 1}),
                 ("RedisIO4", "RedisIO4", 4, {}), ("Hybrid", "RattleKV", 4, {"hybrid": 4})]
        workloads = CONTROL_CASES
    if args.balance or args.balance_control:
        if args.balance_control:
            modes = [("Redis", "Redis", 1, {}), ("Hybrid1", "RattleKV", 1, {"hybrid": 1})]
        else:
            modes = [("RedisIO4", "RedisIO4", 4, {}), ("Shared", "RattleKV", 4, {"workers": 4})]
        modes.extend([("Hybrid", "RattleKV", 4, {"hybrid": 4}),
                      ("Balanced", "RattleKV", 4, {"hybrid": 4, "balance": True})])
        workloads = BALANCE_CASES
    if args.dispatch or args.dispatch_hot:
        modes = DISPATCH_MODES
        workloads = DISPATCH_HOT_CASES if args.dispatch_hot else DISPATCH_CASES
    baseline = (args.rolling_baseline or args.execution_baseline or args.execution_single_baseline
                or args.execution_hot_baseline or args.connection_baseline)
    if args.execution_single_baseline:
        modes, workloads = EXECUTION_SINGLE, EXECUTION_LONG
    if args.execution_baseline:
        modes, workloads = EXECUTION_MODES, EXECUTION_CASES
    if args.execution_hot_baseline:
        modes, workloads = EXECUTION_PAIR, DISPATCH_HOT_CASES
    if args.parse_io:
        modes, workloads = PARSE_MODES, DISPATCH_CASES
    if args.parse_hot:
        modes, workloads = PARSE_PAIR, DISPATCH_HOT_CASES
    if args.adaptive_control:
        modes, workloads = ADAPTIVE_CONTROL, HANDOFF_CASES
    if args.adaptive:
        modes, workloads = ADAPTIVE_MODES, HANDOFF_CASES
    if args.rolling_baseline or args.rolling_pair:
        modes = ROLLING_PAIR if args.rolling_pair else ROLLING_MODES
        workloads = HANDOFF_CASES
    if args.placement:
        modes, workloads = PLACEMENT_MODES, PLACEMENT_CASES
    if args.double:
        modes, workloads = DOUBLE_MODES, DISPATCH_CASES
    if args.double_hot:
        modes, workloads = DOUBLE_PAIR, DISPATCH_HOT_CASES
    if args.locks:
        modes, workloads = LOCK_MODES, LOCK_CASES
    if args.locks_get:
        modes, workloads = LOCK_GET_MODES, LOCK_GET_CASES
    adjacent = any((args.paired, args.hybrid, args.equal_cpus, args.balance, args.balance_control,
                    args.locks, args.locks_get, args.dispatch, args.dispatch_hot, args.double, args.double_hot,
                    args.parse_io, args.parse_hot, args.execution_baseline, args.execution_hot_baseline,
                    args.execution_single_baseline, args.placement, args.rolling_baseline, args.rolling_pair,
                    args.adaptive, args.adaptive_control))
    if args.connection_baseline:
        modes.append(("Connection", "Baseline", 4, {"owners": 4, "owner_streak": 4}))
    if args.rounds is None:
        if args.execution_hot_baseline:
            args.rounds = 12
        elif args.execution_baseline or args.execution_single_baseline:
            args.rounds = 6
        else:
            args.rounds = 8 if adjacent and not (args.locks or args.dispatch or args.dispatch_hot) else len(modes)
    cpus = {*args.server_cpus, *args.client_cpus}
    if len(cpus) != 8 or not cpus <= os.sched_getaffinity(0) or args.rounds < 1:
        parser.error("choose eight distinct available CPUs and at least one round")
    if "RATTLEKV_POLL_BUDGET" in os.environ:
        parser.error("unset RATTLEKV_POLL_BUDGET")
    if workloads in (PLACEMENT_CASES, HANDOFF_CASES) and args.rounds % len(modes):
        parser.error("use full mode rotations")
    check_layouts()
    samples = []
    info = Path("/proc/cpuinfo").read_text().splitlines()
    report = dict(cpu=next(line.split(":")[1].strip() for line in info if line.startswith("model name")),
                  kernel=platform.release(), server_cpus=args.server_cpus, client_cpus=args.client_cpus,
                  clients_per_generator=CLIENTS, random_keys=KEYS, value_bytes=SIZE,
                  redis=subprocess.check_output([REDIS / "redis-server", "--version"], text=True).strip(),
                  rattlekv_sha256=hashlib.sha256((ROOT / "bazel-bin/rattlekv").read_bytes()).hexdigest(),
                  modes=modes, paired=args.paired, adjacent=adjacent, samples=samples)
    if args.dispatch_hot:
        report["dispatch_hot"] = True
    if any(case == "SINTERCARD" for case, _, _ in workloads):
        report.update(set_sizes=[10000, 1000], overlap=500, limit=10, tenth_match=21)
    if baseline:
        report["baseline_sha256"] = hashlib.sha256(baseline.read_bytes()).hexdigest()
    if args.rolling_baseline and report["baseline_sha256"] == report["rattlekv_sha256"]:
        parser.error("choose a distinct earlier build")
    start = resume(args.output, report, workloads, args.rounds) if args.resume else 0
    for i in range(start, args.rounds):
        for (name, kind, cores, options), cases in schedule(modes, i, adjacent, workloads):
            cpus = args.server_cpus[:cores]
            with running_server(kind, ",".join(map(str, cpus)), baseline, **options) as (port, pid):
                shard_bench.pin_threads(pid, cpus, kind)
                for case, depth, count in cases:
                    if args.placement and kind == "RattleKV":
                        counts = []
                        row = run(port, pid, args.client_cpus, case, depth, count,
                                  measurement=observe_loops(pid, counts))
                        row["loop_clients"] = counts
                    else:
                        row = run(port, pid, args.client_cpus, case, depth, count)
                    samples.append(dict(round=i + 1, server=name, **row))
                    print(i + 1, name, case, depth, round(row["rps"]), flush=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n")
    for case, depth, _ in workloads:
        print(case, depth, {name: round(statistics.median(
            s["rps"] for s in samples if s["server"] == name and s["layout"] == case
            and s["pipeline"] == depth)) for name, *_ in modes})


if __name__ == "__main__":
    main()
