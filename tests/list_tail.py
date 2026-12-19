"""Time complete list replies on a single persistent loopback connection."""
import argparse
import hashlib
import json
import os
import socket
import subprocess
import time
from pathlib import Path
from statistics import median

from block_bench import MIXED, READS, load_list
from list_bench import KEY, VALUE
from lpush_bench import exchange, fill, rotation
from support import REDIS, ROOT, bulk, connect, frame, running_server

BUILDS = {"Flat": ROOT / "bazel-bin/rattlekv", "Hybrid": ROOT / "build/rattlekv-hybrid-lists",
          "Joined": ROOT / "build/rattlekv-joined", "Redis": REDIS / "redis-server"}
MODES = tuple(BUILDS)
CASES = ("LINDEX", "LRANGE", "LRANGE mixed", "RPOP", "RPOP 16")
WARM = 1024
RANKS = {"p50": 500, "p99": 990, "p999": 999, "max": 1000}


def distribution(times):
    # Exact nearest rank, including the slowest observation.
    if not times:
        raise ValueError("empty latency sample")
    times.sort()
    return {key: times[(len(times) * rank + 999) // 1000 - 1] for key, rank in RANKS.items()}


def topology(cpu):
    path = Path(f"/sys/devices/system/cpu/cpu{cpu}/topology/thread_siblings_list")
    result = set()
    for part in path.read_text().strip().split(","):
        bounds = list(map(int, part.split("-")))
        result.update(range(bounds[0], bounds[-1] + 1))
    return result


def ticks():
    result = {}
    for line in Path("/proc/stat").read_text().splitlines():
        if not line.startswith("cpu"):
            continue
        name, *fields = line.split()
        values = list(map(int, fields[:8]))
        result[name] = sum(values), values[3] + values[4]
    return result


def utilization(before, after, key):
    total = after[key][0] - before[key][0]
    idle = after[key][1] - before[key][1]
    if total <= 0:
        raise ValueError(f"no CPU time recorded for {key}")
    return (total - idle) / total


def choose_cores(groups, loads):
    # A busy SMT sibling can interfere even when the selected CPU is idle.
    ranked = sorted((max(loads[c] for c in group), min(allowed, key=lambda c: (loads[c], c)))
                    for group, allowed in groups.items() if allowed)
    if len(ranked) < 2:
        raise ValueError("need two physical cores")
    return ranked[:2]


def quiet_pair(available, timeout):
    groups = {}
    for cpu in available:
        siblings = topology(cpu)
        groups[tuple(sorted(siblings))] = siblings & available
    start = time.monotonic()
    while True:
        before = ticks()
        time.sleep(1)
        after = ticks()
        loads = {c: utilization(before, after, f"cpu{c}") for group in groups for c in group}
        pair = choose_cores(groups, loads)
        busy = utilization(before, after, "cpu")
        waited = time.monotonic() - start
        if busy <= 0.30 and pair[1][0] <= 0.15:
            return pair[0][1], pair[1][1], dict(host=busy, cores=[x[0] for x in pair], waited=waited)
        if waited >= timeout:
            raise TimeoutError(f"no quiet pair within {timeout}s")


def sched(pid):
    return tuple(map(int, Path(f"/proc/{pid}/schedstat").read_text().split()[:2]))


def measure(sock, pid, label, wire, reply, samples, depth, siblings, idle_us):
    wire *= depth
    reply *= depth
    for _ in range(WARM):
        exchange(sock, wire, reply)
    times = [0] * samples
    size = len(reply)
    before = ticks()
    server, client = sched(pid), sched("self")
    start = time.perf_counter_ns()
    pause = idle_us / 1e6
    # Elapsed throughput includes client think time and byte verification.
    # Batch latency runs from send through receipt of the final byte.
    for i in range(samples):
        if pause:
            time.sleep(pause)
        sent = time.perf_counter_ns()
        sock.sendall(wire)
        data = sock.recv(size)
        while len(data) < size:
            part = sock.recv(size - len(data))
            if not part:
                raise EOFError(label)
            data += part
        times[i] = time.perf_counter_ns() - sent
        if data != reply:
            raise ValueError(f"incorrect {label} batch {i}")
    elapsed = time.perf_counter_ns() - start
    server_end, client_end = sched(pid), sched("self")
    after = ticks()
    return dict(case=label, samples=samples, depth=depth, bytes_per_batch=size,
                elapsed_ns=elapsed, latency_ns=distribution(times),
                server_cpu_ns=server_end[0] - server[0], server_wait_ns=server_end[1] - server[1],
                client_cpu_ns=client_end[0] - client[0], client_wait_ns=client_end[1] - client[1],
                busy={k: utilization(before, after, k) for k in ["cpu", *siblings]})


def workload(port, pid, samples, depth, siblings, idle_us):
    rows = []
    with connect(port) as sock:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

        def record(label, wire, reply):
            rows.append(measure(sock, pid, label, wire, reply, samples, depth, siblings, idle_us))
            exchange(sock, frame(b"PING"), b"+PONG\r\n")

        values = [b"%064d" % i for i in range(4096)]
        load_list(sock, values)
        record("LINDEX", frame(b"LINDEX", KEY, *READS["LINDEX"]), bulk(values[2048]))
        for label in ("LRANGE", "LRANGE mixed"):
            if label == "LRANGE mixed":
                values[2040:2056] = [bytes([i]) * n for i, n in enumerate(MIXED)]
                load_list(sock, values)
            record(label, frame(b"LRANGE", KEY, *READS["LRANGE"]),
                   b"*16\r\n" + b"".join(map(bulk, values[2040:2056])))
            exchange(sock, frame(b"DEL", KEY), b":1\r\n")
        for count in (1, 16):
            fill(sock, 0, (samples + WARM) * depth * count)
            if count == 1:
                record("RPOP", frame(b"RPOP", KEY), bulk(VALUE))
            else:
                record("RPOP 16", frame(b"RPOP", KEY, b"16"), b"*16\r\n" + bulk(VALUE) * 16)
            exchange(sock, frame(b"TYPE", KEY), b"+none\r\n")
    return rows


def validate(report):
    n, depth, rounds = report["samples"], report["depth"], report["rounds"]
    if n < 16000 or n % 16 or depth not in (1, 16) or report["idle_us"] < 0 or report["warmup"] != WARM:
        raise ValueError("incorrect sampling plan")
    if rounds < 4 or rounds % 4 or len(report["placements"]) != rounds:
        raise ValueError("expected complete rotations")
    hashes = report["sha256"]
    if set(hashes) != set(MODES) or len(set(hashes.values())) != len(MODES):
        raise ValueError("expected four distinct binaries")
    # Per-command RESP sizes for the five known replies. Mixed has the
    # same total payload length but one additional header byte.
    sizes = (71, 1141, 1142, 71, 1141)
    for (i, name), trial in zip(rotation(rounds, MODES), report["trials"], strict=True):
        if (trial["round"], trial["server"]) != (i, name):
            raise ValueError("incorrect rotation")
        placement = report["placements"][i-1]
        if placement["server_cpu"] == placement["client_cpu"]:
            raise ValueError("expected separate CPUs")
        pre = placement["preflight"]
        if pre is not None and (not 0 <= pre["host"] <= 0.30 or len(pre["cores"]) != 2 or
                                any(not 0 <= v <= 0.15 for v in pre["cores"])):
            raise ValueError("incorrect quiet preflight")
        for label, size, row in zip(CASES, sizes, trial["rows"], strict=True):
            if (row["case"], row["samples"], row["depth"], row["bytes_per_batch"]) != (label, n, depth, size * depth):
                raise ValueError("incorrect workload")
            values = row["latency_ns"]
            ordered = [values[k] for k in RANKS]
            if any(type(t) is not int or t < 1 for t in ordered) or ordered != sorted(ordered) or ordered[-1] > row["elapsed_ns"]:
                raise ValueError("invalid latency distribution")
            for field in ("server_cpu_ns", "client_cpu_ns", "server_wait_ns", "client_wait_ns"):
                if row[field] < 0:
                    raise ValueError("negative scheduler counter")
            if set(row["busy"]) != {"cpu", *placement["siblings"]} or any(
                    not 0 <= value <= 1 for value in row["busy"].values()):
                raise ValueError("invalid utilization")


def summarize(report):
    validate(report)
    rows = [r for trial in report["trials"] for r in trial["rows"]]
    print(f"Median host busy {median(r['busy']['cpu'] for r in rows):.1%}, "
          f"median server CPU {median(r['server_cpu_ns']/r['elapsed_ns'] for r in rows):.1%}")
    print("All latencies in microseconds per complete batch, scheduler counters in ns/op")
    for label in CASES:
        for name in MODES:
            group = [r for t in report["trials"] if t["server"] == name for r in t["rows"] if r["case"] == label]
            requests = sum(r["samples"] * r["depth"] for r in group)
            rate = requests * 1e9 / sum(r["elapsed_ns"] for r in group)
            latencies = [median(r["latency_ns"][k] for r in group)/1000 for k in RANKS]
            costs = [sum(r[k] for r in group)/requests for k in ("server_cpu_ns", "server_wait_ns", "client_wait_ns")]
            print(label, name, round(rate), "p50 p99 p99.9 max", *(round(t, 2) for t in latencies),
                  "CPU server-wait client-wait", *(round(c) for c in costs))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-cpu", type=int)
    parser.add_argument("--client-cpu", type=int)
    parser.add_argument("--quiet", type=int, metavar="SECONDS",
                        help="wait up to this long for two quiet physical cores before each round")
    parser.add_argument("--samples", type=int, default=32000)
    parser.add_argument("--idle-us", type=int, default=0, help="sleep before each timed send, outside latency")
    parser.add_argument("--rounds", type=int, default=4)
    parser.add_argument("--depth", type=int, choices=(1, 16), default=1)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    available = os.sched_getaffinity(0)
    server, client = args.server_cpu, args.client_cpu
    if args.quiet is not None:
        if args.quiet < 1 or server is not None or client is not None:
            parser.error("--quiet requires a positive timeout and selects both cores automatically")
    elif not {server, client} <= available or topology(server) & topology(client):
        parser.error("choose separate physical cores from the available CPU set")
    if args.samples < 16000 or args.samples % 16 or args.rounds < 4 or args.rounds % 4:
        parser.error("use at least 16000 samples in multiples of 16 and complete four-round rotations")
    if args.idle_us < 0:
        parser.error("idle time must be nonnegative")
    if "RATTLEKV_POLL_BUDGET" in os.environ:
        parser.error("unset RATTLEKV_POLL_BUDGET")
    hashes = {key: hashlib.sha256(path.read_bytes()).hexdigest() for key, path in BUILDS.items()}
    if len(set(hashes.values())) != len(BUILDS):
        parser.error("expected distinct binaries")
    report = dict(placements=[], depth=args.depth, idle_us=args.idle_us,
                  rounds=args.rounds, samples=args.samples, warmup=WARM, sha256=hashes,
                  redis=subprocess.check_output([BUILDS["Redis"], "--version"], text=True).strip(),
                  trials=[])
    # Keep both CPU assignments fixed through all four servers in a round.
    for i, name in rotation(args.rounds, MODES):
        if i > len(report["placements"]):
            os.sched_setaffinity(0, available)
            preflight = None
            if args.quiet:
                server, client, preflight = quiet_pair(available, args.quiet)
            siblings = [f"cpu{c}" for c in sorted((topology(server) | topology(client)) - {server, client})]
            report["placements"].append(dict(server_cpu=server, client_cpu=client,
                                             siblings=siblings, preflight=preflight))
            print("round", i, server, client, preflight, flush=True)
            os.sched_setaffinity(0, {client})
        redis = name == "Redis"
        with running_server("Redis" if redis else "Baseline", server, BUILDS[name],
                            base_pages=not redis) as (port, pid):
            if os.sched_getaffinity(pid) != {server}:
                raise RuntimeError("server affinity changed")
            rows = workload(port, pid, args.samples, args.depth, siblings, args.idle_us)
        report["trials"].append(dict(round=i, server=name, rows=rows))
        print(i, name, "p999 us", *(round(r["latency_ns"]["p999"] / 1000) for r in rows),
              "busy", round(median(r["busy"]["cpu"] for r in rows), 2), flush=True)
    summarize(report)
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
