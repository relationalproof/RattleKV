"""Compare stock and read-registration reuse clients across unpipelined commands."""
import argparse
import hashlib
import json
import os
import platform
import subprocess
from pathlib import Path

import limit_bench
from bench import (CLIENTS, KEYS, RANDOM_KEY, REPLACEMENT, SIZE, client_command, client_results,
                   hash_values, preload, set_values, verify_writes)
from get_immediate import REUSE
from get_wait import SERVERS, capture
from intersection_bench import populate
from support import REDIS, running_server

MODES = {"stock": REDIS / "redis-benchmark", "reuse": REUSE[0]}
BUILDS = [(server, mode) for server in SERVERS for mode in MODES]
LIMIT = "SINTERCARD"
# Each read follows the corresponding verified write on the same server.
GROUPS = (("SET", "GET"), ("HSET", "HGET"), ("SADD", "SISMEMBER"), ("MSET",), (LIMIT,))
REQUESTS = 80000
# glibc random() streams covering all 10,000 indices within 80,000 draws.
SEEDS = (67, 69, 162, 163, 180, 242, 276, 302)
RANK = 21


def order(rounds, first=1):
    if (first, rounds) not in ((1, 4), (1, 8), (5, 4)):
        raise ValueError("choose complete four-round rotations within rounds 1 through 8")
    for i in range(first - 1, first - 1 + rounds):
        for j in range(len(GROUPS)):
            index = (j + i) % len(GROUPS)
            for offset in (0, 1, 3, 2):
                # Each server/client pair appears in every position, and
                # follows each other pair once per block of four rounds.
                server, mode = BUILDS[(i + index + offset) % len(BUILDS)]
                yield i + 1, GROUPS[index], server, mode


def command(port, cpu, label, mode, count, seed):
    arguments = None
    if label == "MSET":
        arguments = ["MSET", *([RANDOM_KEY, REPLACEMENT] * 4)]
    elif label == LIMIT:
        arguments = list(limit_bench.COMMAND)
    return client_command(port, 1, count, cpu, CLIENTS, [label], binary=MODES[mode],
                          seed=seed, arguments=arguments)


def setup(port, group):
    if group[0] in ("SET", "MSET"):
        preload(port)
    elif group[0] == "HSET":
        hash_values(port, reset=True)
    elif group[0] == LIMIT:
        populate(port)
        items, hits, rank = limit_bench.configure(port, 2, stop_at_21=True)
        if rank != RANK:
            raise ValueError("unexpected tenth-hit position")
        limit_bench.check(port, items, hits)
        return items, hits


def reset(port, label):
    if label in ("SET", "MSET"):
        preload(port)
    elif label == "HSET":
        hash_values(port, reset=True)
    elif label == "SADD":
        set_values(port, reset=True)


def verify(port, label, overlap):
    if label in ("GET", "SET"):
        verify_writes(port)
    elif label == "MSET":
        preload(port, check_only=True, value=REPLACEMENT.encode())
    elif label in ("HSET", "HGET"):
        hash_values(port, reset=False)
    elif label in ("SADD", "SISMEMBER"):
        set_values(port, reset=False)
    elif label == LIMIT:
        limit_bench.check(port, *overlap)
    else:
        raise ValueError(label)


def sample(server_cpu, client_cpu, i, group, server, mode, *, binary=None):
    kind = "Baseline" if binary is not None else server
    with running_server(kind, server_cpu, binary) as (port, pid):
        overlap = setup(port, group)
        for label in group:
            seed = SEEDS[i - 1]
            warm = command(port, client_cpu, label, mode, REQUESTS // 5, seed)
            client_results(subprocess.check_output(warm, text=True, timeout=60), [label])
            reset(port, label)
            cmd = command(port, client_cpu, label, mode, REQUESTS, seed)
            row = capture(pid, [cmd], command=label)
            verify(port, label, overlap)
            yield dict(round=i, name=server, mode=mode, command=label, generators=1, seed=seed,
                       **row)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-cpu", required=True, type=int)
    parser.add_argument("--client-cpu", required=True, type=int)
    parser.add_argument("--rounds", type=int, choices=(4, 8), default=4)
    parser.add_argument("--repeat", action="store_true", help="run rounds 5 through 8 separately")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    cpus = {args.server_cpu, args.client_cpu}
    if len(cpus) != 2 or not cpus <= os.sched_getaffinity(0) or "RATTLEKV_POLL_BUDGET" in os.environ:
        parser.error("choose distinct available CPUs and unset RATTLEKV_POLL_BUDGET")
    rows = []
    data = dict(server_cpu=args.server_cpu, client_cpu=args.client_cpu, rounds=args.rounds,
                connections=CLIENTS, requests=REQUESTS, keys=KEYS, size=SIZE, pipeline=1,
                limit_rank=RANK, mset_pairs=4, kernel=platform.release(), samples=rows,
                redis=subprocess.check_output([SERVERS["Redis"], "--version"], text=True).strip(),
                sha256={k: hashlib.sha256(p.read_bytes()).hexdigest()
                        for k, p in {**SERVERS, **MODES}.items()})
    if args.repeat:
        if args.rounds != 4:
            parser.error("--repeat runs only rounds 5 through 8")
        data["first_round"] = 5
    for entry in order(args.rounds, data.get("first_round", 1)):
        for row in sample(args.server_cpu, args.client_cpu, *entry):
            rows.append(row)
            print(row["round"], row["command"], row["name"], row["mode"],
                  round(REQUESTS * 1e9 / row["wall_ns"]), flush=True)
    args.output.write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    main()
