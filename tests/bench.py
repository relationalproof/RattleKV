"""Compare one server at a time, pinned to the same logical CPU."""
import argparse
import csv
import hashlib
import io
import json
import platform
import statistics
import subprocess
from pathlib import Path
from support import REDIS, bulk, connect, frame, receive, server

KEYS = 10000
SIZE = 64
CLIENTS = 16
CASES = [(1, 400000), (16, 2000000)]


def preload(port):
    # redis-benchmark -r uses a zero-padded 12 digit suffix.
    value = b"x" * SIZE
    with connect(port) as s:
        for i in range(0, KEYS, 100):
            keys = [b"key:%012d" % j for j in range(i, i + 100)]
            s.sendall(b"".join(frame(b"SET", k, value) for k in keys))
            assert receive(s, 500) == b"+OK\r\n" * 100
            s.sendall(b"".join(frame(b"GET", k) for k in keys))
            expect = bulk(value) * 100
            assert receive(s, len(expect)) == expect


def measure(port, pipeline, count, cpu):
    command = ["taskset", "-c", str(cpu), REDIS / "redis-benchmark", "--csv",
               "-p", str(port), "-t", "set,get", "-c", str(CLIENTS), "-d", str(SIZE),
               "-r", str(KEYS), "-P", str(pipeline), "-n", str(count)]
    text = subprocess.check_output(command, text=True, timeout=60)
    rows = list(csv.DictReader(io.StringIO(text)))
    if [row["test"] for row in rows] != ["SET", "GET"]:
        raise ValueError(text)
    return {r["test"]: {k: float(v) for k, v in r.items() if k != "test"} for r in rows}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--server-cpu", type=int, default=10)
    parser.add_argument("--client-cpu", type=int, default=12)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--baseline", type=Path, help="include an older RattleKV binary")
    parser.add_argument("--output", type=Path, default=Path("build/bench.json"))
    args = parser.parse_args()
    if args.server_cpu == args.client_cpu or args.rounds < 1:
        parser.error("choose distinct CPUs and at least one round")
    servers = ["Redis", "RattleKV"]
    if args.baseline:
        servers.append("Baseline")
    samples = []
    cpu = next(line.split(":")[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
               if line.startswith("model name"))
    report = dict(cpu=cpu, kernel=platform.release(), server_cpu=args.server_cpu,
                  client_cpu=args.client_cpu, clients=CLIENTS, keys=KEYS, value_bytes=SIZE,
                  redis=subprocess.check_output([REDIS / "redis-server", "--version"], text=True).strip(),
                  samples=samples)
    if args.baseline:
        report["baseline_sha256"] = hashlib.sha256(args.baseline.read_bytes()).hexdigest()
    for i in range(args.rounds):
        # Rotate all candidates through the starting position.
        start = i % len(servers)
        for name in servers[start:] + servers[:start]:
            with server(name, args.server_cpu, args.baseline) as port:
                preload(port)
                for depth, count in CASES:
                    measure(port, depth, count // 5, args.client_cpu)
                    rows = measure(port, depth, count, args.client_cpu)
                    samples.append(dict(round=i + 1, server=name, pipeline=depth, requests=count, **rows))
                    print(i + 1, name, depth, *(round(r["rps"]) for r in rows.values()), flush=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print("Medians: pipeline command server requests/s p50_ms p99_ms")
    for depth, _ in CASES:
        for cmd in ("SET", "GET"):
            for name in servers:
                data = [s[cmd] for s in samples if s["server"] == name and s["pipeline"] == depth]
                print(depth, cmd, name, *(statistics.median(r[k] for r in data)
                                          for k in ("rps", "p50_latency_ms", "p99_latency_ms")))


if __name__ == "__main__":
    main()
