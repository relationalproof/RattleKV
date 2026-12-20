"""Count ready events and actual groups of deferred replies in a separate binary."""
import argparse
import hashlib
import json
import os
import subprocess
import tempfile
from itertools import pairwise
from pathlib import Path

from bench import client_results
from ready_flush import GROUPS
from reuse_matrix import CLIENTS, REQUESTS, SEEDS, command, reset, setup, verify
from support import running_server

INTERVAL = 1024
FIELDS = ("waits", "events", "alone", "two_four", "five_eight", "nine_plus")


def validate(counts):
    waits, events, *bins = (counts[k] for k in FIELDS)
    if (any(type(n) is not int or n < 0 for n in (waits, events, *bins))
            or not waits or waits % INTERVAL or not waits <= events <= 128 * waits
            or sum(bins) > events or bins[0] > waits
            or any(0 < v < low for v, low in zip(bins, (1, 2, 5, 9), strict=True))):
        raise ValueError("invalid ready counts")


def parse(text):
    snapshots = []
    for line in text.splitlines():
        tag, *values = line.split()
        if tag != "group" or len(values) != len(FIELDS):
            raise ValueError("unexpected counter line")
        snapshot = tuple(map(int, values))
        validate(dict(zip(FIELDS, snapshot, strict=True)))
        snapshots.append(snapshot)
    if len(snapshots) < 2:
        raise ValueError("no full measurement intervals")
    totals = dict.fromkeys(FIELDS, 0)
    for a, b in pairwise(snapshots):
        delta = {k: y - x for k, x, y in zip(FIELDS, a, b, strict=True)}
        if delta["waits"] != INTERVAL:
            raise ValueError("missing counter window")
        validate(delta)
        for k, v in delta.items():
            totals[k] += v
    return totals


def run(args, i, group):
    with tempfile.TemporaryFile() as log, running_server(
            "Baseline", args.server_cpu, args.binary, stdout=log) as (port, _):
        overlap = setup(port, group)
        for label in group:
            for n in (REQUESTS // 5, REQUESTS):
                if n == REQUESTS:
                    reset(port, label)
                cmd = command(port, args.client_cpu, label, "stock", n, SEEDS[i])
                start = log.tell()
                result = subprocess.check_output(cmd, text=True, timeout=60)
                end = log.tell()
                client_results(result, [label])
            verify(port, label, overlap)
            # Cumulative counters remove the two partial edge windows.
            counts = parse(os.pread(log.fileno(), end - start, start).decode())
            yield dict(round=i + 1, command=label, **counts)


def report(data):
    if (data["requests"], data["connections"], data["interval"]) != (REQUESTS, CLIENTS, INTERVAL):
        raise ValueError("wrong workload")
    labels = [label for group in GROUPS for label in group]
    expected = [(i, label) for i in range(1, 4) for label in labels]
    for row, key in zip(data["samples"], expected, strict=True):
        if (row["round"], row["command"]) != key:
            raise ValueError("unexpected measurement order")
        validate(row)
    print("server CPU", data["server_cpu"], "events, events/wait, grouped share, 2-4, 5-8, 9+")
    for label in labels:
        rows = [row for row in data["samples"] if row["command"] == label]
        waits, events, _, *bins = [sum(r[k] for r in rows) for k in FIELDS]
        print(label, events, f"{events/waits:.2f}", f"{sum(bins)/events:.1%}",
              *(f"{n/events:.1%}" for n in bins))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-cpu", type=int)
    parser.add_argument("--client-cpu", type=int)
    parser.add_argument("--binary", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not args.binary:
        report(json.loads(args.output.read_text()))
        return
    cpus = {args.server_cpu, args.client_cpu}
    if len(cpus) != 2 or not cpus <= os.sched_getaffinity(0) or "RATTLEKV_POLL_BUDGET" in os.environ:
        parser.error("choose distinct available CPUs and unset RATTLEKV_POLL_BUDGET")
    rows = [row for i in range(3) for group in GROUPS for row in run(args, i, group)]
    data = dict(server_cpu=args.server_cpu, client_cpu=args.client_cpu, connections=CLIENTS,
                requests=REQUESTS, interval=INTERVAL, samples=rows,
                sha256=hashlib.sha256(args.binary.read_bytes()).hexdigest())
    report(data)
    args.output.write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    main()
