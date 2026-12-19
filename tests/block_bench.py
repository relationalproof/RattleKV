"""Compare alternative and flat list storage with single-loop Redis."""
import argparse
import hashlib
import json
import os
import subprocess
from pathlib import Path
from statistics import median

from bench import CLIENTS, SIZE
from collection_bench import DEPTH, REQUESTS, aggregate
from list_bench import KEY, VALUE, verify
from lpush_bench import boundaries, exchange, fill, measure, rotation, tail
from parse_instructions import counting
from recheck import anonymous_kib
from shard_bench import measure_load, pin_threads
from shard_writes import run_write
from support import REDIS, ROOT, bulk, connect, frame, running_server

MODES = ("Flat", "Prototype", "Verified", "Redis")
# The new layout keeps the leading block outside the middle deque.
CROSSINGS = (1048576, 1048576 + 512)
SMALL = 65536
READS = {"LINDEX": (b"2048",), "LRANGE": (b"2040", b"2055")}
COUNTS = {"LPUSH": REQUESTS, "RPOP": REQUESTS, "LINDEX": 640000, "LRANGE": 128000}


STUDIES = {
    "split": ("Hybrid", "Match", "Scalar", "Access"),
    "joined": ("Hybrid", "Access", "Joined", "Redis"),
}
MIXED = (0, 1, 9, 10, 11, 23, 32, 63, 64, 65, 98, 99, 100, 128, 129, 192)


def workload_counts(long_range, candidate=None):
    counts = dict(COUNTS, LRANGE=REQUESTS) if long_range else dict(COUNTS)
    if candidate in STUDIES:
        counts.update({"LRANGE mixed": 320000, "RPOP 16": REQUESTS // 16})
    return counts


def singletons(port, pid):
    with connect(port) as sock:
        before = anonymous_kib(pid)
        for start in range(0, SMALL, 128):
            keys = [b"single:%08d" % i for i in range(start, start + 128)]
            exchange(sock, b"".join(frame(b"LPUSH", k, VALUE) for k in keys), b":1\r\n" * 128)
            exchange(sock, b"".join(frame(b"LINDEX", k, b"0") for k in keys), bulk(VALUE) * 128)
        return anonymous_kib(pid) - before


def load_list(sock, values):
    if len(values) % 16:
        raise ValueError("expected whole LPUSH batches")
    for end in range(len(values), 0, -16):
        exchange(sock, frame(b"LPUSH", KEY, *reversed(values[end - 16:end])),
                 b":%d\r\n" % (len(values) - end + 16))


def workload(port, pid, cpus, counts, counters=False):
    rows = [measure(port, pid, cpus)]

    def timed(label, count, *args, warmup=False):
        command = label.split()[0]

        def load(cpu):
            return run_write(port, cpu, DEPTH, count // len(cpus), command, KEY, *args)

        if not counters or warmup:
            return measure_load(pid, cpus, label, DEPTH, count, load)
        events = {}
        with counting(pid, events, ("instructions", "cycles")):
            row = measure_load(pid, cpus, label, DEPTH, count, load)
        return dict(row, **events)

    rows.append(timed("RPOP", REQUESTS))
    verify(port, 0)
    # Give every index a distinct 64-byte value. LPUSH in reverse order.
    values = [b"%064d" % n for n in range(4096)]
    with connect(port) as sock:
        load_list(sock, values)
        for command, args in READS.items():
            wire = frame(command.encode(), KEY, *args)
            reply = (bulk(values[2048]) if command == "LINDEX" else
                     b"*16\r\n" + b"".join(map(bulk, values[2040:2056])))
            exchange(sock, wire, reply)
            timed(command, counts[command] // 10, *args, warmup=True)
            rows.append(timed(command, counts[command], *args))
            exchange(sock, wire, reply)
        if "LRANGE mixed" in counts:
            exchange(sock, frame(b"DEL", KEY), b":1\r\n")
            # Keep the same two blocks and vary only the response payloads.
            mixed = [bytes([i]) * n for i, n in enumerate(MIXED)]
            values[2040:2056] = mixed
            load_list(sock, values)
            args = READS["LRANGE"]
            wire = frame(b"LRANGE", KEY, *args)
            reply = b"*16\r\n" + b"".join(map(bulk, mixed))
            exchange(sock, wire, reply)
            count = counts["LRANGE mixed"]
            timed("LRANGE mixed", count // 10, *args, warmup=True)
            rows.append(timed("LRANGE mixed", count, *args))
            exchange(sock, wire, reply)
            exchange(sock, frame(b"DEL", KEY), b":1\r\n")
            exchange(sock, frame(b"RPUSH", KEY, *mixed), b":16\r\n")
            exchange(sock, frame(b"RPOP", KEY, b"16"), b"*16\r\n" + b"".join(map(bulk, reversed(mixed))))
            fill(sock, 0, REQUESTS)
            rows.append(timed("RPOP 16", counts["RPOP 16"], b"16"))
            verify(port, 0)
    return rows


def layouts(candidate):
    if candidate in STUDIES:
        return STUDIES[candidate], ()
    if candidate == "Access":
        return ("Flat", "Access", "Hybrid", "Redis"), (512, *CROSSINGS)
    if candidate == "Hybrid":
        return ("Flat", "Hybrid", "Verified", "Redis"), (512, *CROSSINGS)
    if candidate == "Prototype":
        return MODES, CROSSINGS
    raise ValueError("unknown list layout")


def validate(report):
    modes, crossings = layouts(report.get("candidate", "Prototype"))
    hashes = report["sha256"]
    if set(hashes) != set(modes) - {"Redis"} or len(set(hashes.values())) != len(hashes):
        raise ValueError("expected different binaries for each RattleKV build")
    if not crossings and report.get("mixed_sizes") != list(MIXED):
        raise ValueError("unexpected mixed sizes")
    if (report["small_keys"], report["value_bytes"], report["clients_per_generator"]) != (SMALL if crossings else 0, SIZE, CLIENTS):
        raise ValueError("unexpected dataset")
    counts = workload_counts(report.get("long_range", False), report.get("candidate"))
    rows = report["samples"]
    if report["rounds"] <= 0 or report["rounds"] % 4:
        raise ValueError("expected complete rotations")
    for (i, mode), row in zip(rotation(report["rounds"], modes), rows, strict=True):
        if (i, mode) != (row["round"], row["server"]):
            raise ValueError("unexpected rotation")
        if mode != "Redis" and row["commands"][0]["huge_kib"] != 0:
            raise ValueError("unexpected huge pages")
        for (op, count), r in zip(counts.items(), row["commands"], strict=True):
            if (r["command"], r["requests"], r["pipeline"]) != (op, count, DEPTH) or not r["seconds"] > 0:
                raise ValueError("unexpected workload")
            counted = report.get("counters", False) and mode != "Redis" and op != "LPUSH"
            for event in ("instructions", "cycles"):
                if counted:
                    values = r.get(event)
                    if not isinstance(values, list) or len(values) != 1 or type(values[0]) is not int or values[0] <= 0:
                        raise ValueError("expected one positive server counter")
                elif event in r:
                    raise ValueError("unexpected counter")
        if [(w["size"], w["phase"]) for w in row.get("windows", [])] != [
                (n, p) for n in crossings for p in ("before", "cross", "after")]:
            raise ValueError("unexpected windows")


def main_ns(data, field):
    # The main thread is first for both the single-loop server and Redis.
    return sum(row[field][0] for row in data) * 1e6 / sum(row["requests"] for row in data)


def summarize(report):
    validate(report)
    rows = report["samples"]
    print(f"Median busy {median(r['host_busy_fraction'] for row in rows for r in row['commands']):.1%}")
    modes, crossings = layouts(report.get("candidate", "Prototype"))
    counts = workload_counts(report.get("long_range", False), report.get("candidate"))
    for mode in modes:
        group = [r for r in rows if r["server"] == mode]
        if crossings:
            print(mode, "KiB for singletons and large list process",
                  median(r["small_kib"] for r in group), median(r["commands"][0]["final_anon_kib"] for r in group))
            print("crossing CPU ns", *[median(w["cpu_ns"] for r in group for w in r["windows"]
                                             if w["size"] == n and w["phase"] == "cross") for n in crossings])
        else:
            print(mode)
        for j, op in enumerate(counts):
            data = [r["commands"][j] for r in group]
            if "instructions" in data[0]:
                total = sum(r["requests"] for r in data)
                print(op, "user instructions/op", round(sum(r["instructions"][0] for r in data) / total, 1),
                      "cycles/op", round(sum(r["cycles"][0] for r in data) / total, 1))
            print(op, round(aggregate(data)), "p99 ms", round(median(tail(r, "p99_latency_ms") for r in data), 3),
                  "main CPU ns/op", round(main_ns(data, "thread_ms"), 1),
                  "runnable wait ns/op", round(main_ns(data, "runnable_wait_ms"), 1))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    variant = parser.add_mutually_exclusive_group(required=True)
    variant.add_argument("--study", choices=STUDIES, help="use standard build paths for the list reply experiments")
    variant.add_argument("--prototype", type=Path)
    variant.add_argument("--hybrid", type=Path, help="compare hybrid lists and include the promotion window")
    control = parser.add_mutually_exclusive_group()
    control.add_argument("--verified", type=Path)
    control.add_argument("--access", type=Path, help="test list command changes with --hybrid as control")
    parser.add_argument("--counters", action="store_true", help="collect single-loop RattleKV user instructions and cycles for pops and reads")
    parser.add_argument("--server-cpu", type=int, required=True)
    parser.add_argument("--client-cpus", type=int, nargs=4, required=True)
    parser.add_argument("--rounds", type=int, default=4)
    parser.add_argument("--long-range", action="store_true", help="time ten times as many LRANGE requests")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    cpus = {args.server_cpu, *args.client_cpus}
    if len(cpus) != 5 or not cpus <= os.sched_getaffinity(0) or args.rounds <= 0 or args.rounds % 4:
        parser.error("choose five distinct CPUs and a positive multiple of four rounds")
    if "RATTLEKV_POLL_BUDGET" in os.environ:
        parser.error("unset RATTLEKV_POLL_BUDGET")
    if args.study:
        if args.access or args.verified:
            parser.error("--study uses standard build paths")
        candidate = args.study
        builds = {}
        for mode in STUDIES[candidate]:
            if mode != "Redis":
                name = "hybrid-lists" if mode == "Hybrid" else mode.lower()
                builds[mode] = ROOT / "build" / f"rattlekv-{name}"
    else:
        if args.access and not args.hybrid:
            parser.error("--access requires --hybrid")
        if not (args.access or args.verified):
            parser.error("choose --access or --verified")
        candidate = "Access" if args.access else "Hybrid" if args.hybrid else "Prototype"
        builds = {"Flat": ROOT / "bazel-bin/rattlekv"}
        for mode in layouts(candidate)[0][1:-1]:
            builds[mode] = getattr(args, mode.lower())
    modes, crossings = layouts(candidate)
    hashes = {k: hashlib.sha256(v.read_bytes()).hexdigest() for k, v in builds.items()}
    if len(set(hashes.values())) != len(builds):
        parser.error("expected different binaries")
    samples = []
    report = dict(candidate=candidate, counters=args.counters, sha256=hashes, server_cpu=args.server_cpu, client_cpus=args.client_cpus,
                  clients_per_generator=CLIENTS, value_bytes=SIZE, small_keys=SMALL if crossings else 0,
                  redis=subprocess.check_output([REDIS / "redis-server", "--version"], text=True).strip(),
                  rounds=args.rounds, long_range=args.long_range, samples=samples)
    cases = ("commands", "windows", "small_kib") if crossings else ("commands",)
    if args.study:
        report["mixed_sizes"] = list(MIXED)
    for i, mode in rotation(args.rounds, modes):
        kind = "Redis" if mode == "Redis" else "Baseline"
        row = dict(round=i, server=mode)
        for case in cases:
            with running_server(kind, args.server_cpu, builds.get(mode), base_pages=kind == "Baseline") as (port, pid):
                pin_threads(pid, [args.server_cpu], kind)
                if case == "commands":
                    row[case] = workload(port, pid, args.client_cpus, workload_counts(args.long_range, candidate),
                                         counters=args.counters and mode != "Redis")
                elif case == "windows":
                    row[case] = boundaries(port, pid, crossings)
                else:
                    row[case] = singletons(port, pid)
        samples.append(row)
        rates = [round(r["rps"]) for r in row["commands"]]
        print(i, mode, *rates, *([row["small_kib"]] if crossings else []), flush=True)
    summarize(report)
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
