"""Locate the first ready probe in Burst's 96-check windows."""
import argparse
import hashlib
import json
import os
import socket
import struct
import tempfile
from pathlib import Path

import limit_bench
from burst_bench import LIMIT, prepare
from intersection_bench import populate
from list_tail import topology
from support import ROOT, connect, running_server

BINARY = ROOT / "build/rattlekv-probes"
BINS = ("1-40", "41-64", "65-72", "73-80", "81-96", "miss")
EVENTS = 16384
WINDOWS = 4


def validate_window(window):
    if set(window) != {"sample", "other"}:
        raise ValueError("missing probe category")
    for counts in window.values():
        if len(counts) != len(BINS) or any(type(n) is not int or n < 0 for n in counts):
            raise ValueError("invalid probe counts")
    if sum(map(sum, window.values())) > EVENTS:
        raise ValueError("more long windows than wakes")


def parse_windows(text):
    lines = [line.split() for line in text.splitlines() if line.startswith(("sample ", "other "))]
    if len(lines) != 2 * (WINDOWS + 1):
        raise ValueError("missing or extra probe windows")
    windows = []
    for i in range(0, len(lines), 2):
        window = {}
        for label, line in zip(("sample", "other"), lines[i:i + 2], strict=True):
            if line[0] != label:
                raise ValueError("out-of-order probe counters")
            window[label] = list(map(int, line[1:]))
        validate_window(window)
        windows.append(window)
    # Startup, preload, acceptance and the first part of the run all fit
    # in the first reporting interval. Ignore it and any partial final interval.
    return windows[1:]


def collect_log(server, label, binary, budget):
    with tempfile.TemporaryFile() as log:
        with running_server("Baseline", server, binary, poll_budget=budget, base_pages=True,
                            stdout=log) as (port, pid):
            if os.sched_getaffinity(pid) != {server}:
                raise RuntimeError("unexpected server placement")
            if label == LIMIT:
                populate(port)
                items, hits, rank = limit_bench.configure(port, 2, stop_at_21=True)
                if rank != 21:
                    raise ValueError("unexpected scan length")
            with connect(port) as sock:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                sock.settimeout(None)
                for opt in (socket.SO_RCVTIMEO, socket.SO_SNDTIMEO):
                    sock.setsockopt(socket.SOL_SOCKET, opt, struct.pack("ll", 5, 0))
                wire, reply = prepare(sock, label, 0)
                for _ in range(EVENTS * (WINDOWS + 1)):
                    sock.sendall(wire)
                    if sock.recv(len(reply), socket.MSG_WAITALL) != reply:
                        raise ValueError("unexpected probe reply")
            if label == LIMIT:
                limit_bench.check(port, items, hits)
        log.seek(0)
        return log.read().decode()


def measure(server, label):
    return parse_windows(collect_log(server, label, BINARY, "burst"))


def summarize(report):
    if tuple(report["bins"]) != BINS or report["events_per_window"] != EVENTS:
        raise ValueError("unexpected probe layout")
    for expected, case in zip(("PING", LIMIT), report["cases"], strict=True):
        if case["case"] != expected or len(case["windows"]) != WINDOWS:
            raise ValueError("unexpected probe workload")
        for window in case["windows"]:
            validate_window(window)
        for label in ("sample", "other"):
            totals = [sum(col) for col in zip(*(w[label] for w in case["windows"]), strict=True)]
            print(case["case"], label, dict(zip(BINS, totals, strict=True)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-cpu", type=int, required=True)
    parser.add_argument("--client-cpu", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    server, client = args.server_cpu, args.client_cpu
    if not {server, client} <= os.sched_getaffinity(0) or topology(server) & topology(client):
        parser.error("choose different physical cores")
    os.sched_setaffinity(0, {client})
    cases = [dict(case=label, windows=measure(server, label)) for label in ("PING", LIMIT)]
    report = dict(server_cpu=server, client_cpu=client, bins=BINS, events_per_window=EVENTS,
                  sha256=hashlib.sha256(BINARY.read_bytes()).hexdigest(), cases=cases)
    summarize(report)
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
