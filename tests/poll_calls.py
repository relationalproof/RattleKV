"""Count epoll_wait calls and returns from blocking waits in depth-one traffic."""
import argparse
import hashlib
import json
import os
from pathlib import Path

from burst_bench import LIMIT
from list_tail import topology
from poll_probes import EVENTS, WINDOWS, collect_log
from support import ROOT

BINARY = ROOT / "build/rattlekv-gap-counts"
MODES = {"Fixed": None, "Short": "short", "Gap": "gap", "Burst": "burst"}
CASES = ("PING", LIMIT)
FIELDS = ("ready", "calls", "blocking", "extra", "interrupted")


def validate_counts(row):
    if set(row) != set(FIELDS) or any(type(n) is not int or n < 0 for n in row.values()):
        raise ValueError("invalid epoll counters")
    if row["ready"] != EVENTS or row["extra"] or row["blocking"] > EVENTS:
        raise ValueError("unexpected readiness count or multiple descriptors")
    # A return from a blocking wait follows at least one unsuccessful check.
    if row["calls"] < EVENTS + row["blocking"] + row["interrupted"]:
        raise ValueError("insufficient calls for measured waits")


def parse_counts(text):
    lines = [line.split()[1:] for line in text.splitlines() if line.startswith("waits ")]
    if len(lines) != WINDOWS + 1:
        raise ValueError("unexpected number of counter windows")
    # Ignore startup, including connection setup and set construction.
    rows = [dict(zip(FIELDS, map(int, line), strict=True)) for line in lines[1:]]
    for row in rows:
        validate_counts(row)
    return rows


def summarize(report):
    if report["budgets"] != MODES or report["server_cpu"] == report["client_cpu"]:
        raise ValueError("unexpected polling modes or placement")
    print("Command / server / calls per ready wait / blocking % / interrupts")
    for label, case in zip(CASES, report["cases"], strict=True):
        if case["case"] != label or set(case["rows"]) != set(MODES):
            raise ValueError("missing workload or policy")
        for mode in MODES:
            rows = case["rows"][mode]
            if len(rows) != WINDOWS:
                raise ValueError("missing counter windows")
            for row in rows:
                validate_counts(row)
            counts = {k: sum(row[k] for row in rows) for k in FIELDS}
            print(label, mode, round(counts["calls"] / counts["ready"], 2),
                  round(100 * counts["blocking"] / counts["ready"], 2), counts["interrupted"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-cpu", type=int, required=True)
    parser.add_argument("--client-cpu", type=int, required=True)
    parser.add_argument("--reverse", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    server, client = args.server_cpu, args.client_cpu
    if not {server, client} <= os.sched_getaffinity(0) or topology(server) & topology(client):
        parser.error("choose different physical cores")
    if "RATTLEKV_POLL_BUDGET" in os.environ:
        parser.error("unset RATTLEKV_POLL_BUDGET")
    os.sched_setaffinity(0, {client})
    report = dict(server_cpu=server, client_cpu=client, budgets=MODES, reverse=args.reverse,
                  sha256=hashlib.sha256(BINARY.read_bytes()).hexdigest(), cases=[])
    for label in CASES:
        rows = {}
        for mode in reversed(MODES) if args.reverse else MODES:
            rows[mode] = parse_counts(collect_log(server, label, BINARY, MODES[mode]))
        report["cases"].append(dict(case=label, rows=rows))
    summarize(report)
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
