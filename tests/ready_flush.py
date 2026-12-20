"""Compare a server candidate against the release and Redis using stock P1 clients."""
import argparse
import hashlib
import json
import os
import platform
import subprocess
from itertools import permutations
from pathlib import Path

from reuse_matrix import CLIENTS, KEYS, LIMIT, MODES, RANK, REQUESTS, SERVERS, SIZE, sample

NAMES = (*SERVERS, "Candidate")
GROUPS = (("SET", "GET"), ("SADD", "SISMEMBER"), (LIMIT,))
ORDERS = tuple(permutations(NAMES))


def order(reverse=False):
    # For three servers use all permutations. For four, balance both
    # positions and the preceding server in a four-round Williams design.
    orders = ORDERS
    if reverse:
        names = (*NAMES, "Reverse")
        orders = [tuple(names[(i + j) % 4] for j in (0, 1, 3, 2)) for i in range(4)]
    for i in range(len(orders)):
        for j in range(len(GROUPS)):
            index = (i + j) % len(GROUPS)
            for name in orders[(i + index) % len(orders)]:
                yield i + 1, GROUPS[index], name


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-cpu", type=int, required=True)
    parser.add_argument("--client-cpu", type=int, required=True)
    parser.add_argument("--candidate", required=True, type=Path)
    parser.add_argument("--reverse", type=Path, help="add the reverse-delivery variant")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    cpus = {args.server_cpu, args.client_cpu}
    if len(cpus) != 2 or not cpus <= os.sched_getaffinity(0) or "RATTLEKV_POLL_BUDGET" in os.environ:
        parser.error("choose distinct available CPUs and unset RATTLEKV_POLL_BUDGET")
    paths = {**SERVERS, "Candidate": args.candidate, "stock": MODES["stock"]}
    if args.reverse:
        paths["Reverse"] = args.reverse
    hashes = {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in paths.items()}
    if len(set(hashes.values())) != len(paths):
        parser.error("expected distinct builds")
    rows = []
    data = dict(server_cpu=args.server_cpu, client_cpu=args.client_cpu, connections=CLIENTS,
                keys=KEYS, size=SIZE, limit_rank=RANK, pipeline=1, requests=REQUESTS,
                kernel=platform.release(), samples=rows, sha256=hashes,
                redis=subprocess.check_output([SERVERS["Redis"], "--version"], text=True).strip())
    if args.reverse:
        data["reverse"] = True
    for i, group, name in order(bool(args.reverse)):
        candidate = None if name in SERVERS else paths[name]
        for row in sample(args.server_cpu, args.client_cpu, i, group, name, "stock", binary=candidate):
            rows.append(row)
            print(i, row["command"], name, round(REQUESTS * 1e9 / row["wall_ns"]), flush=True)
    args.output.write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    main()
