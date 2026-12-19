"""Rotate Redis and epoll configurations under the same four load generators."""
import argparse
import hashlib
import json
import os
import platform
import statistics
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import limit_bench
from bench import CLIENTS, KEYS, SIZE, cpu_seconds, host_ticks, preload, run_client, verify_writes
from intersection_bench import populate
from support import REDIS, ROOT, running_server

# Name, kind, CPU count, optional RattleKV worker count.
MODES = [
    ("Redis", "Redis", 1, None),
    ("RattleKV", "RattleKV", 1, None),
    ("W1", "RattleKV", 1, 1),
    ("W2", "RattleKV", 2, 2),
    ("W4", "RattleKV", 4, 4),
    ("RedisIO4", "RedisIO4", 4, None),
]
# Total requests, evenly divided between generators.
CASES = [("GET", 1, 400000), ("SET", 1, 800000), ("SINTERCARD", 1, 320000),
         ("GET", 16, 1920000), ("SET", 16, 1920000), ("SINTERCARD", 16, 640000)]


def thread_ns(pid):
    # CPU execution and runnable queue delay in nanoseconds. Sleeping on
    # an unavailable lock or in epoll does not count as run queue time.
    # Keep the main thread (the store owner in Dispatch) first even
    # when a worker TID has more digits or the kernel wraps the PID range.
    paths = Path(f"/proc/{pid}/task").glob("*/schedstat")
    ordered = sorted(paths, key=lambda path: (int(path.parent.name) != pid, int(path.parent.name)))
    return {path.parent.name: tuple(map(int, path.read_text().split()[:2])) for path in ordered}


def pin_threads(pid, cpus, kind):
    # A process-wide mask can leave two spinning Redis I/O threads on one
    # core. Pin the main loop and every additional request worker separately.
    # The first accepting loop can answer PING before the listener has
    # finished starting its sibling threads. Wait outside the timed run.
    deadline = time.monotonic() + 5
    while True:
        tids = sorted(int(t) for t in thread_ns(pid) if int(t) != pid)
        if kind.startswith("Redis"):
            tids = [t for t in tids if Path(f"/proc/{pid}/task/{t}/comm").read_text().startswith("io_thd_")]
        if len(tids) + 1 == len(cpus):
            break
        if len(tids) + 1 > len(cpus) or time.monotonic() >= deadline:
            raise RuntimeError(f"{kind} expected {len(cpus)} request threads, saw {[pid, *tids]}")
        time.sleep(0.005)
    for tid, cpu in zip([pid, *tids], cpus, strict=True):
        os.sched_setaffinity(tid, {cpu})
        if os.sched_getaffinity(tid) != {cpu}:
            raise RuntimeError("thread affinity mismatch")


def measure(port, pid, cpus, cmd, depth, requests):
    def load(cpu):
        count = requests // len(cpus)
        if cmd == "SINTERCARD":
            return limit_bench.run(port, cpu, depth, count)
        return run_client(port, depth, count, cpu, CLIENTS, [cmd])[cmd]

    return measure_load(pid, cpus, cmd, depth, requests, load)


def measure_load(pid, cpus, cmd, depth, requests, load):
    with ThreadPoolExecutor(max_workers=len(cpus)) as pool:
        busy, total = host_ticks()
        times = thread_ns(pid)
        before = cpu_seconds(pid)
        start = time.perf_counter()
        clients = list(pool.map(load, cpus))
        elapsed = time.perf_counter() - start
        server_cpu = cpu_seconds(pid) - before
        after = thread_ns(pid)
        end_busy, end_total = host_ticks()
    # Redis may start jemalloc background threads during its first burst.
    if not times.keys() <= after.keys():
        raise RuntimeError("server thread exited during sample")

    def thread_ms(field):
        return [round((v[field] - times.get(k, (0, 0))[field]) / 1e6, 2)
                for k, v in after.items()]

    return dict(command=cmd, pipeline=depth, requests=requests, seconds=elapsed,
                rps=requests / elapsed, server_cpu_seconds=round(server_cpu, 3),
                thread_ms=thread_ms(0), runnable_wait_ms=thread_ms(1),
                host_busy_fraction=round((end_busy - busy) / (end_total - total), 4),
                generators=clients)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-cpus", type=int, nargs=4, required=True)
    parser.add_argument("--client-cpus", type=int, nargs=4, required=True)
    parser.add_argument("--rounds", type=int, default=len(MODES))
    parser.add_argument("--sintercard-only", action="store_true", help="repeat the controlled hot-set workload")
    parser.add_argument("--output", type=Path, default=Path("build/shards.json"))
    args = parser.parse_args()
    cpus = {*args.server_cpus, *args.client_cpus}
    if len(cpus) != 8 or not cpus <= os.sched_getaffinity(0) or args.rounds < 1:
        parser.error("choose eight distinct available CPUs and at least one round")
    if "RATTLEKV_POLL_BUDGET" in os.environ:
        parser.error("unset RATTLEKV_POLL_BUDGET")
    cases = [case for case in CASES if not args.sintercard_only or case[0] == "SINTERCARD"]
    samples = []
    info = Path("/proc/cpuinfo").read_text().splitlines()
    report = dict(cpu=next(line.split(":")[1].strip() for line in info if line.startswith("model name")),
                  kernel=platform.release(), server_cpus=args.server_cpus, client_cpus=args.client_cpus,
                  clients_per_generator=CLIENTS, string_keys=KEYS, value_bytes=SIZE,
                  set_sizes=[10000, 1000], overlap=500, limit=10, tenth_match=21,
                  redis=subprocess.check_output([REDIS / "redis-server", "--version"], text=True).strip(),
                  rattlekv_sha256=hashlib.sha256((ROOT / "bazel-bin/rattlekv").read_bytes()).hexdigest(),
                  samples=samples)
    for i in range(args.rounds):
        shift = i % len(MODES)
        for name, kind, cores, workers in MODES[shift:] + MODES[:shift]:
            affinity = ",".join(map(str, args.server_cpus[:cores]))
            with running_server(kind, affinity, workers=workers) as (port, pid):
                pin_threads(pid, args.server_cpus[:cores], kind)
                populate(port)
                items, hits, _ = limit_bench.configure(port, 2, stop_at_21=True)
                limit_bench.check(port, items, hits)
                for cmd, depth, count in cases if i % 2 == 0 else reversed(cases):
                    if cmd != "SINTERCARD":
                        preload(port)
                    measure(port, pid, args.client_cpus, cmd, depth, count // 10)
                    if cmd == "SET":
                        preload(port)  # Verify only writes from the measured interval.
                    row = measure(port, pid, args.client_cpus, cmd, depth, count)
                    if cmd == "SINTERCARD":
                        limit_bench.check(port, items, hits)
                    elif cmd == "GET":
                        preload(port, check_only=True)
                    else:
                        verify_writes(port)
                    samples.append(dict(round=i + 1, server=name, **row))
                    print(i + 1, name, cmd, depth, round(row["rps"]), flush=True)
            args.output.write_text(json.dumps(report, indent=2) + "\n")
    for cmd, depth, _ in cases:
        print(cmd, depth, {name: round(statistics.median(
            s["rps"] for s in samples if s["server"] == name and s["command"] == cmd
            and s["pipeline"] == depth)) for name, *_ in MODES})


if __name__ == "__main__":
    main()
