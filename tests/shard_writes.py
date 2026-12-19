"""Measure verified single-counter INCR and four-key MSET writes."""
import argparse
import csv
import hashlib
import io
import json
import os
import platform
import statistics
import subprocess
from functools import cache
from pathlib import Path

from bench import CLIENTS, SIZE
from shard_bench import measure_load, pin_threads
from support import REDIS, ROOT, bulk, connect, frame, receive, running_server

MODES = [("Redis", "Redis", None), ("Old1", "Baseline", 1), ("W1", "RattleKV", 1),
         ("RedisIO4", "RedisIO4", None), ("Old4", "Baseline", 4), ("W4", "RattleKV", 4)]
CASES = [(layout, depth, count) for depth, count in [(1, 120000), (16, 240000)]
         for layout in ("local", "split", "hot")]


def shard(key):
    h = 2166136261
    for byte in key:
        h = ((h ^ byte) * 16777619) & 0xffffffff
    return h % 64


@cache
def groups(layout):
    # Same wire length for every command. Each generator has four keys.
    pool = [[] for _ in range(64)]
    for i in range(4096):
        key = b"mset:%011d" % i
        pool[shard(key)].append(key)
    split = [[pool[16 * j + i][0] for j in range(4)] for i in range(4)]
    if layout == "local":
        return [pool[i][:4] for i in range(4)]
    if layout == "split":
        return split
    if layout == "overlap":
        # Each generator writes distinct keys. Only shard 60 overlaps.
        return [[pool[16 * j + 4 * i][0] for j in range(3)] + [pool[60][i]] for i in range(4)]
    if layout == "colocated":
        # Sixteen distinct shards all prefer loop zero with four loops.
        return [[pool[16 * j + 4 * i][0] for j in range(4)] for i in range(4)]
    if layout == "skew":
        return [split[0]] * 3 + [split[1]]
    if layout == "hot":
        return [split[0]] * 4
    if layout == "cross":
        # Same number of hot keys, but each maps to a different owner.
        return [[pool[j][0] for j in range(4)]] * 4
    raise ValueError(layout)


def pairs(keys, value):
    return [arg for key in keys for arg in (key, value)]


def run_write(port, cpu, depth, count, command, *args, random_keys=None):
    cmd = ["taskset", "-c", str(cpu), REDIS / "redis-benchmark", "--csv",
           "-p", str(port), "-c", str(CLIENTS), "-n", str(count),
           "-P", str(depth)]
    if random_keys is not None:
        cmd.extend(["-r", str(random_keys)])
    cmd.extend([command, *args])
    text = subprocess.check_output(cmd, text=True, timeout=60)
    row, = csv.DictReader(io.StringIO(text))
    if row["test"].split()[0] != command:
        raise ValueError(text)
    return {k: float(v) for k, v in row.items() if k != "test"}


# One 12-digit random suffix range per generator and argument position.
SUFFIXES = 16384
SPREAD_KEYS = 4 * 4 * SUFFIXES


def spread_prefix(writer, slot):
    return b"m%d%d:" % (writer, slot)


def spread_value(writer, slot, width=SIZE):
    return bytes([65 + writer * 4 + slot]) * width


@cache
def spread_batches(seed, width=SIZE):
    # Keep Python serialization outside the measurement. Group fixed-size
    # MSET/MGET requests into bounded pipelines and check every response.
    batches = []
    for writer in range(4):
        for slot in range(4):
            prefix = spread_prefix(writer, slot)
            value = spread_value(writer, slot, width)
            for start in range(0, SUFFIXES, 128):
                wire = bytearray()
                for i in range(start, start + 128, 8):
                    keys = [prefix + b"%012d" % j for j in range(i, i + 8)]
                    if seed:
                        wire.extend(frame(b"MSET", *pairs(keys, b"-" * width)))
                    else:
                        wire.extend(frame(b"MGET", *keys))
                expected = b"+OK\r\n" if seed else b"*8\r\n" + bulk(value) * 8
                batches.append((bytes(wire), expected * 16))
    return batches


def spread(port, pid, cpus, depth, count, measurement, width=SIZE):
    def check(seed):
        with connect(port) as conn:
            for wire, expected in spread_batches(seed, width):
                conn.sendall(wire)
                if receive(conn, len(expected)) != expected:
                    raise ValueError("unexpected random MSET contents")

    def load(cpu, requests, warm):
        writer = cpus.index(cpu)
        args = []
        for slot in range(4):
            args.extend([spread_prefix(writer, slot) + b"__rand_int__",
                         b"-" * width if warm else spread_value(writer, slot, width)])
        return run_write(port, cpu, depth, requests // 4, "MSET", *args, random_keys=SUFFIXES)

    if len(cpus) != 4 or count % (40 * depth):
        raise ValueError("expected four generators and whole warmup pipelines")
    check(True)
    measure_load(pid, cpus, "MSET", depth, count // 10, lambda cpu: load(cpu, count // 10, True))
    with measurement:
        row = measure_load(pid, cpus, "MSET", depth, count, lambda cpu: load(cpu, count, False))
    check(False)
    return dict(layout="spread", **row)


def counter(port, pid, cpus, depth, count):
    if count % (len(cpus) * depth):
        raise ValueError("expected whole pipelines per generator")
    key = b"dispatch:counter"
    with connect(port) as conn:
        conn.sendall(frame(b"SET", key, b"0"))
        if receive(conn, 5) != b"+OK\r\n":
            raise ValueError("failed to reset INCR")

    def load(cpu):
        return run_write(port, cpu, depth, count // len(cpus), "INCR", key)

    sample = measure_load(pid, cpus, "INCR", depth, count, load)
    with connect(port) as conn:
        conn.sendall(frame(b"GET", key))
        expected = bulk(str(count).encode())
        if receive(conn, len(expected)) != expected:
            raise ValueError("wrong final INCR count")
    return dict(layout="INCR", **sample)


def measure(port, pid, cpus, layout, depth, count):
    keys = groups(layout)
    values = [bytes([65 + i]) * SIZE for i in range(4)]
    # Reset before both the warmup and the measured run.
    with connect(port) as conn:
        for group in keys:
            conn.sendall(frame(b"MSET", *pairs(group, b"-" * SIZE)))
            if receive(conn, 5) != b"+OK\r\n":
                raise ValueError("failed to seed MSET")

    def load(cpu):
        i = cpus.index(cpu)
        order = keys[i] if i % 2 == 0 else keys[i][::-1]
        return run_write(port, cpu, depth, count // len(cpus), "MSET", *pairs(order, values[i]))

    sample = measure_load(pid, cpus, "MSET", depth, count, load)
    with connect(port) as conn:
        for group in keys:
            allowed = [v for writer, v in zip(keys, values, strict=True) if writer == group]
            expected = [b"*4\r\n" + bulk(v) * 4 for v in allowed]
            conn.sendall(frame(b"MGET", *group))
            if receive(conn, len(expected[0])) not in expected:
                raise ValueError("missing or mixed MSET values")
    return dict(layout=layout, **sample)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument("--server-cpus", type=int, nargs=4, required=True)
    parser.add_argument("--client-cpus", type=int, nargs=4, required=True)
    parser.add_argument("--rounds", type=int, default=len(MODES))
    parser.add_argument("--hot-only", action="store_true", help="repeat just the shared hot keys")
    parser.add_argument("--paired", action="store_true", help="alternate only the two four-worker builds")
    parser.add_argument("--scale", type=int, default=1, help="multiply warmup and measured request counts")
    parser.add_argument("--output", type=Path, default=Path("build/shard-writes.json"))
    args = parser.parse_args()
    cpus = {*args.server_cpus, *args.client_cpus}
    if len(cpus) != 8 or not cpus <= os.sched_getaffinity(0) or args.rounds < 1:
        parser.error("choose eight distinct available CPUs and at least one round")
    if args.scale < 1:
        parser.error("scale must be positive")
    if "RATTLEKV_POLL_BUDGET" in os.environ:
        parser.error("unset RATTLEKV_POLL_BUDGET")
    cases = [case for case in CASES if not args.hot_only or case[0] == "hot"]
    modes = [mode for mode in MODES if not args.paired or mode[2] == 4]
    samples = []
    info = Path("/proc/cpuinfo").read_text().splitlines()
    report = dict(kernel=platform.release(), server_cpus=args.server_cpus, client_cpus=args.client_cpus,
                  cpu=next(line.split(":")[1].strip() for line in info if line.startswith("model name")),
                  clients_per_generator=CLIENTS, keys_per_command=4, value_bytes=SIZE,
                  baseline_sha256=hashlib.sha256(args.baseline.read_bytes()).hexdigest(),
                  rattlekv_sha256=hashlib.sha256((ROOT / "bazel-bin/rattlekv").read_bytes()).hexdigest(),
                  redis=subprocess.check_output([REDIS / "redis-server", "--version"], text=True).strip(),
                  samples=samples)
    for i in range(args.rounds):
        shift = i % len(modes)
        for name, kind, workers in modes[shift:] + modes[:shift]:
            cores = workers or (4 if kind == "RedisIO4" else 1)
            cpus = args.server_cpus[:cores]
            with running_server(kind, ",".join(map(str, cpus)), args.baseline, workers=workers) as (port, pid):
                pin_threads(pid, cpus, kind)
                for case, depth, count in cases if i % 2 == 0 else reversed(cases):
                    count *= args.scale
                    measure(port, pid, args.client_cpus, case, depth, count // 10)
                    row = measure(port, pid, args.client_cpus, case, depth, count)
                    samples.append(dict(round=i + 1, server=name, **row))
                    print(i + 1, name, case, depth, round(row["rps"]), flush=True)
            args.output.write_text(json.dumps(report, indent=2) + "\n")
    for case, depth, _ in cases:
        print(case, depth, {name: round(statistics.median(
            s["rps"] for s in samples if s["server"] == name and s["layout"] == case
            and s["pipeline"] == depth)) for name, *_ in modes})


if __name__ == "__main__":
    main()
