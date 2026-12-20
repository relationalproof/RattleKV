"""Compare stock and timestamped P1 GET with 16 connections and one or two generators."""
import argparse
import hashlib
import json
import os
import platform
import struct
import subprocess
import tempfile
from itertools import pairwise
from pathlib import Path

from bench import CLIENTS, KEYS, SIZE, client_command, preload, run_client
from get_wait import SERVERS, capture
from list_tail import distribution
from support import REDIS, ROOT, running_server

PROBE = ROOT / "build/get-stamps"
PHASES = ("send", "turnaround", "receive", "reissue")
EVENT = struct.Struct("=4Q")
SKIP = 128


def summarize(raw):
    events = list(EVENT.iter_unpack(raw))
    if len(events) <= SKIP + 1:
        raise ValueError("too few completed GET cycles")
    for start, tx, rx, end in events:
        if not 0 < start <= tx <= rx <= end:
            raise ValueError("reversed GET timestamps")
    values = {key: [] for key in (*PHASES, "cycle")}
    for i, ((start, tx, rx, end), following) in enumerate(pairwise(events)):
        if following[0] < end:
            raise ValueError("overlapping GETs on a P1 connection")
        if i >= SKIP:
            times = (tx - start, rx - tx, end - rx, following[0] - end, following[0] - start)
            for key, duration in zip(values, times, strict=True):
                values[key].append(duration)
    return dict(cycles=len(events) - SKIP - 1,
                ns={k: dict(total=sum(v), **distribution(v)) for k, v in values.items()})


def order(rounds):
    if rounds <= 0 or rounds % CLIENTS:
        raise ValueError("use whole rotations through all connections")
    for i in range(rounds):
        # Each server sees the same lane under both generator counts.
        for n in ((1, 2) if i % 2 == 0 else (2, 1)):
            for traced in ((False, True) if (i // 2) % 2 == 0 else (True, False)):
                for name in SERVERS if (i // 4) % 2 == 0 else reversed(SERVERS):
                    yield i + 1, n, traced, name


def sample(args, i, n, traced, name, *, client=REDIS / "redis-benchmark", probe=PROBE):
    with running_server(name, args.server_cpu) as (port, pid), tempfile.TemporaryDirectory() as tmp:
        preload(port)
        run_client(port, 1, args.requests // 5, args.client_cpus[0], CLIENTS, ["GET"])
        commands = [client_command(port, 1, args.requests // n, cpu, CLIENTS // n, ["GET"])
                    for cpu in args.client_cpus[:n]]
        for cmd in commands:
            if cmd[3] != REDIS / "redis-benchmark":
                raise ValueError("unexpected redis-benchmark invocation")
            cmd[3] = client
        path = Path(tmp) / "stamps"
        if traced:
            lane, generator = divmod((i - 1) % CLIENTS, n)
            cmd = commands[generator]
            cmd[3] = probe
            commands[generator] = ["env", f"GET_TRACE={path}", f"GET_LANE={lane}", *cmd]
        row = capture(pid, commands)
        if traced:
            row["trace"] = dict(generator=generator, lane=lane, **summarize(path.read_bytes()))
        preload(port, check_only=True)
        return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-cpu", type=int, required=True)
    parser.add_argument("--client-cpus", type=int, nargs=2, required=True)
    parser.add_argument("--rounds", type=int, default=16)
    parser.add_argument("--requests", type=int, default=160000)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    cpus = {args.server_cpu, *args.client_cpus}
    if len(cpus) != 3 or not cpus <= os.sched_getaffinity(0):
        parser.error("choose three distinct available CPUs")
    if not 16000 <= args.requests <= 1000000 or args.requests % (CLIENTS * 5):
        parser.error("use a multiple of 80 from 16000 to 1000000")
    if "RATTLEKV_POLL_BUDGET" in os.environ:
        parser.error("unset RATTLEKV_POLL_BUDGET")
    binaries = {**SERVERS, "client": REDIS / "redis-benchmark", "probe": PROBE}
    rows = []
    data = dict(server_cpu=args.server_cpu, client_cpus=args.client_cpus, rounds=args.rounds,
                requests=args.requests, connections=CLIENTS, keys=KEYS, value_bytes=SIZE,
                skip=SKIP, kernel=platform.release(), samples=rows,
                redis=subprocess.check_output([SERVERS["Redis"], "--version"], text=True).strip(),
                sha256={name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in binaries.items()})
    for i, n, traced, name in order(args.rounds):
        row = sample(args, i, n, traced, name)
        rows.append(dict(round=i, generators=n, name=name, **row))
        print(i, n, traced, name, round(args.requests * 1e9 / row["wall_ns"]), flush=True)
    args.output.write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    main()
