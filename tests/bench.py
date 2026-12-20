"""Compare one server at a time, pinned to the same logical CPU."""
import argparse
import csv
import hashlib
import io
import json
import os
import platform
import statistics
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from support import REDIS, ROOT, bulk, connect, frame, receive, running_server

HASH_KEY = b"bench:hash"
KEYS = 10000
SIZE = 64
CLIENTS = 16
# redis-benchmark substitutes the same 12-digit suffix used by preload.
RANDOM_KEY = "key:__rand_int__"
REPLACEMENT = "y" * SIZE
OPTION_COMMANDS = {
    "GETEX": ("GETEX", RANDOM_KEY),
    "GETSET": ("GETSET", RANDOM_KEY, REPLACEMENT),
    "SET GET": ("SET", RANDOM_KEY, REPLACEMENT, "GET"),
    "SET NX GET": ("SET", RANDOM_KEY, REPLACEMENT, "NX", "GET"),
    "SET XX GET": ("SET", RANDOM_KEY, REPLACEMENT, "XX", "GET"),
    "SET KEEPTTL": ("SET", RANDOM_KEY, REPLACEMENT, "KEEPTTL"),
}
SET_KEY = b"bench:set"
MEMBER_PREFIX = b"member:".ljust(SIZE - 12, b"x")
CASES = [(1, 400000), (16, 2000000)]
DEEP = [(depth, 2560000) for depth in (32, 64, 128, 256, 512)]


def set_values(port, *, reset):
    with connect(port) as s:
        if reset:
            # Discard warmup writes. Each timed SADD pass starts empty.
            s.sendall(frame(b"DEL", SET_KEY) + frame(b"SCARD", SET_KEY))
            if receive(s, 8) != b":1\r\n:0\r\n":
                raise ValueError("set reset failed")
            return
        s.sendall(frame(b"SCARD", SET_KEY))
        expected = b":%d\r\n" % KEYS
        if receive(s, len(expected)) != expected:
            raise ValueError("unexpected set cardinality")
        for i in range(0, KEYS, 100):
            members = [MEMBER_PREFIX + b"%012d" % n for n in range(i, i + 100)]
            s.sendall(b"".join(frame(b"SISMEMBER", SET_KEY, member) for member in members))
            if receive(s, 400) != b":1\r\n" * 100:
                raise ValueError(f"missing members in range {i}..{i+99}")


def hash_values(port, *, reset):
    # One large hash with the same random field range as the client.
    # Reset after warmup to make skipped writes visible in the final read.
    value = (b"x" if reset else b"y") * SIZE
    with connect(port) as s:
        for i in range(0, KEYS, 100):
            fields = [b"field:%012d" % n for n in range(i, i + 100)]
            if reset:
                s.sendall(b"".join(frame(b"HSET", HASH_KEY, field, value) for field in fields))
                reply = receive(s, 400)
                if reply not in (b":0\r\n" * 100, b":1\r\n" * 100):
                    raise ValueError("hash preload failed")
            s.sendall(b"".join(frame(b"HGET", HASH_KEY, field) for field in fields))
            expected = bulk(value) * 100
            if receive(s, len(expected)) != expected:
                raise ValueError(f"unexpected hash values at fields {i}..{i+99}")
        s.sendall(frame(b"HLEN", HASH_KEY))
        expected = b":%d\r\n" % KEYS
        if receive(s, len(expected)) != expected:
            raise ValueError("unexpected hash cardinality")


def preload(port, *, check_only=False, value=b"x" * SIZE):
    # redis-benchmark -r uses a zero-padded 12 digit suffix.
    with connect(port) as s:
        for i in range(0, KEYS, 100):
            keys = [b"key:%012d" % j for j in range(i, i + 100)]
            if not check_only:
                s.sendall(b"".join(frame(b"SET", k, value) for k in keys))
                if receive(s, 500) != b"+OK\r\n" * 100:
                    raise ValueError("string preload failed")
            s.sendall(b"".join(frame(b"GET", k) for k in keys))
            expect = bulk(value) * 100
            if receive(s, len(expect)) != expect:
                raise ValueError(f"unexpected string values at keys {i}..{i+99}")


def verify_writes(port):
    # Redis 7.2.4 redis-benchmark generates the same payload on each run.
    # Check that the measured key range actually holds that data.
    state = 1234
    data = bytearray()
    for _ in range(SIZE):
        state = (1103515245 * state + 12345) & 0xffffffff
        data.append(48 + ((state >> 16) & 63))
    expected = bulk(bytes(data)) * 100
    with connect(port) as s:
        for i in range(0, KEYS, 100):
            s.sendall(b"".join(frame(b"GET", b"key:%012d" % j) for j in range(i, i + 100)))
            if receive(s, len(expected)) != expected:
                raise ValueError(f"unexpected benchmark values at keys {i}..{i+99}")


def cpu_seconds(pid):
    # Linux /proc/<pid>/stat, fields 14 and 15 following the command name.
    fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")


def host_ticks():
    # Linux aggregate CPU counters. Include the benchmark itself so this
    # remains a utilization reading, without attributing load to processes.
    fields = Path("/proc/stat").read_text().splitlines()[0].split()
    user, nice, system, idle, iowait, irq, softirq, steal = map(int, fields[1:9])
    busy = user + nice + system + irq + softirq + steal
    return busy, busy + idle + iowait


def run_client(port, pipeline, count, cpu, clients, commands, extra_cpu=None, *, prefix=()):
    if commands in (["HSET", "HGET"], ["SADD", "SISMEMBER"]):
        # Custom redis-benchmark commands run in separate processes.
        return {cmd: run_client(port, pipeline, count, cpu, clients, [cmd], extra_cpu, prefix=prefix)[cmd]
                for cmd in commands}
    command = client_command(port, pipeline, count, cpu, clients, commands, extra_cpu)
    text = subprocess.check_output([*prefix, *command], text=True, timeout=60)
    return client_results(text, commands)


def client_command(port, pipeline, count, cpu, clients, commands, extra_cpu=None, *,
                   arguments=None, binary=REDIS / "redis-benchmark", seed=None):
    command = ["taskset", "-c", str(cpu) if extra_cpu is None else f"{cpu},{extra_cpu}",
               binary, "--csv",
               "-p", str(port), "-c", str(clients), "-d", str(SIZE),
               "-r", str(KEYS), "-P", str(pipeline), "-n", str(count)]
    if seed is not None:
        command.extend(["--seed", str(seed)])
    if extra_cpu is not None:
        command.extend(["--threads", "2"])
    custom = OPTION_COMMANDS.get(commands[0])
    if arguments is not None:
        command.extend(arguments)
    elif custom:
        command.extend(custom)
    elif commands[0] in ("SADD", "SISMEMBER"):
        command.extend([commands[0], SET_KEY.decode(), MEMBER_PREFIX.decode() + "__rand_int__"])
    elif commands[0] in ("HSET", "HGET"):
        command.extend([commands[0], HASH_KEY.decode(), "field:__rand_int__"])
        if commands[0] == "HSET":
            command.append("y" * SIZE)
    else:
        command.extend(["-t", ",".join(commands)])
    return command


def client_results(text, commands):
    custom = OPTION_COMMANDS.get(commands[0])
    rows = list(csv.DictReader(io.StringIO(text)))
    for row in rows:
        if custom:
            if row["test"] != " ".join(custom):
                raise ValueError(text)
            row["test"] = commands[0]
        else:
            row["test"] = row["test"].split()[0]
    if [row["test"] for row in rows] != commands:
        raise ValueError(text)
    return {r["test"]: {k: float(v) for k, v in r.items() if k != "test"} for r in rows}


def measure(port, pipeline, count, args):
    commands = args.commands
    if not args.split_clients:
        return run_client(port, pipeline, count, args.client_cpu, CLIENTS, commands, args.extra_client_cpu)
    # redis-benchmark --threads can wait for its 250 ms timer on shutdown.
    # Use two standalone clients and time both through the last exit.
    results = {}
    with ThreadPoolExecutor(max_workers=2) as pool:
        for cmd in commands:
            start = time.perf_counter()
            futures = [pool.submit(run_client, port, pipeline, count // 2, cpu, CLIENTS // 2, [cmd])
                       for cpu in (args.client_cpu, args.extra_client_cpu)]
            workers = [job.result()[cmd] for job in futures]
            elapsed = time.perf_counter() - start
            results[cmd] = dict(rps=count / elapsed, elapsed=elapsed, workers=workers)
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--server-cpu", type=int, default=10)
    parser.add_argument("--client-cpu", type=int, default=12)
    parser.add_argument("--extra-client-cpu", type=int, help="use two benchmark threads on distinct client CPUs")
    parser.add_argument("--split-clients", action="store_true", help="run two independent benchmark processes")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--deep", action="store_true", help="also measure pipeline depths 32 through 512")
    selection.add_argument("--pipelines", nargs="+", type=int, choices=list(dict(CASES + DEEP)),
                           help="measure only the listed pipeline depths")
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--baseline", type=Path, help="include an older RattleKV binary")
    parser.add_argument("--compare-auto", action="store_true",
                        help="also run this binary with adaptive polling enabled")
    workload = parser.add_mutually_exclusive_group()
    workload.add_argument("--hash", action="store_true",
                          help="measure HSET and HGET over 10,000 fields of one hash")
    workload.add_argument("--set", action="store_true",
                          help="measure SADD and SISMEMBER over 10,000 members of one set")
    parser.add_argument("--output", type=Path, default=Path("build/bench.json"))
    args = parser.parse_args()
    if args.set:
        args.commands = ["SADD", "SISMEMBER"]
    elif args.hash:
        args.commands = ["HSET", "HGET"]
    else:
        args.commands = ["SET", "GET"]
    if args.split_clients and args.extra_client_cpu is None:
        parser.error("--split-clients requires --extra-client-cpu")
    if len({args.server_cpu, args.client_cpu, args.extra_client_cpu}) < 3 or args.rounds < 1:
        parser.error("choose distinct CPUs and at least one round")
    cases = CASES + DEEP if args.deep else CASES
    if args.pipelines:
        if len(set(args.pipelines)) != len(args.pipelines):
            parser.error("choose each pipeline depth only once")
        cases = [(depth, dict(CASES + DEEP)[depth]) for depth in args.pipelines]
    servers = ["Redis", "RattleKV"]
    if args.baseline:
        servers.append("Baseline")
    if args.compare_auto:
        if os.environ.get("RATTLEKV_POLL_BUDGET") == "auto":
            parser.error("unset RATTLEKV_POLL_BUDGET or select a numeric budget for comparison")
        servers.append("Auto")
    samples = []
    cpu = next(line.split(":")[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
               if line.startswith("model name"))
    report = dict(cpu=cpu, kernel=platform.release(), server_cpu=args.server_cpu,
                  client_cpu=args.client_cpu, clients=CLIENTS, keys=KEYS, value_bytes=SIZE,
                  redis=subprocess.check_output([REDIS / "redis-server", "--version"], text=True).strip(),
                  samples=samples)
    report["rattlekv_sha256"] = hashlib.sha256((ROOT / "bazel-bin/rattlekv").read_bytes()).hexdigest()
    if args.set:
        report.update(keys=1, members=KEYS, verified_members_after_each_case=KEYS,
                      member_bytes=report.pop("value_bytes"), set_key=SET_KEY.decode(),
                      empty_before_timed_sadd=True)
    elif args.hash:
        report.update(keys=1, fields=KEYS, verified_fields_after_each_case=KEYS,
                      hash_key=HASH_KEY.decode())
    else:
        report["verified_keys_after_each_case"] = KEYS
    report["extra_client_cpu"] = args.extra_client_cpu
    report["poll_budget_override"] = os.environ.get("RATTLEKV_POLL_BUDGET")
    if args.compare_auto:
        report["auto_sha256"] = report["rattlekv_sha256"]
        report["auto_poll_budget"] = "auto"
    if args.split_clients:
        report["split_clients"] = True
    if args.baseline:
        report["baseline_sha256"] = hashlib.sha256(args.baseline.read_bytes()).hexdigest()
    for i in range(args.rounds):
        # Rotate all candidates through the starting position.
        start = i % len(servers)
        for name in servers[start:] + servers[:start]:
            with running_server(name, args.server_cpu, args.baseline) as (port, pid):
                if args.hash:
                    hash_values(port, reset=True)
                elif not args.set:
                    preload(port)
                for depth, count in cases:
                    measure(port, depth, count // 5, args)
                    if args.set:
                        set_values(port, reset=True)
                    elif args.hash:
                        hash_values(port, reset=True)
                    busy, total = host_ticks()
                    before = cpu_seconds(pid)
                    rows = measure(port, depth, count, args)
                    cpu_time = cpu_seconds(pid) - before
                    end_busy, end_total = host_ticks()
                    host_busy = (end_busy - busy) / (end_total - total)
                    if args.set:
                        set_values(port, reset=False)
                    elif args.hash:
                        hash_values(port, reset=False)
                    else:
                        verify_writes(port)
                    samples.append(dict(round=i + 1, server=name, pipeline=depth, requests=count,
                                        host_busy_fraction=round(host_busy, 4),
                                        server_cpu_seconds=round(cpu_time, 3), **rows))
                    print(i + 1, name, depth, *(round(r["rps"]) for r in rows.values()), flush=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    for depth, count in cases:
        per_server = {name: [s for s in samples if s["server"] == name and s["pipeline"] == depth]
                      for name in servers}
        for name, runs in per_server.items():
            micros = statistics.median(r["server_cpu_seconds"] for r in runs) * 1e6 / (2 * count)
            print(f"Pipeline {depth} {name} server CPU per command ({' + '.join(args.commands)}) {micros:.3f} us")
        comparisons = [("RattleKV", "Redis")]
        if args.compare_auto:
            comparisons.extend([("Auto", "Redis"), ("Auto", "RattleKV")])
        for current, reference in comparisons:
            for cmd in args.commands:
                wins = sum(a[cmd]["rps"] > b[cmd]["rps"]
                           for a, b in zip(per_server[current], per_server[reference], strict=True))
                print(f"Pipeline {depth} {cmd} {current} beat {reference} in {wins}/{args.rounds} rounds")
    fields = ["rps"] if args.split_clients else ["rps", "p50_latency_ms", "p99_latency_ms"]
    print("Medians: pipeline command server", *fields)
    for depth, _ in cases:
        for cmd in args.commands:
            for name in servers:
                data = [s[cmd] for s in samples if s["server"] == name and s["pipeline"] == depth]
                print(depth, cmd, name, *(statistics.median(r[k] for r in data)
                                          for k in fields))


if __name__ == "__main__":
    main()
