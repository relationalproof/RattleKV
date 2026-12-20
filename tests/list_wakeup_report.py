"""Validate a wakeup probe and summarize matching packet and scheduler delays."""
import argparse
import json
from collections import Counter
from pathlib import Path
from statistics import median

from list_tail import RANKS
from list_wakeup import BLOCK, CASES, FIELDS, MODES, SLOW

CATEGORIES = ("server", "client-after", "client-before", "unresolved", "uncertain")
MAX_BRACKET = 50_000


def classify(event, *, percent=80, max_bracket=MAX_BRACKET):
    """Require agreement on a dominant fraction of the same RTT.

    The client and server may wait at the same time. Never add their
    schedstat deltas to one another or to the packet intervals.
    """
    _, send, turnaround, receive, server, client, bracket = event
    elapsed = send + turnaround + receive
    if bracket > max_bracket or max(server, client) > elapsed + bracket:
        return "uncertain"
    for label, phase, wait in (("server", turnaround, server),
                               ("client-after", receive, client),
                               ("client-before", send, client)):
        if 100 * min(phase, wait) >= percent * elapsed:
            return label
    return "unresolved"


def validate_row(row, blocks, control):
    counts = row["batches"]
    if len(counts) != blocks or any(type(x) is not int or not 0 <= x <= BLOCK for x in counts):
        raise ValueError("invalid block counts")
    if row["elapsed_ns"] <= 0 or row["cpu_ns"] <= 0:
        raise ValueError("invalid runtime")
    if control and row["slow"]:
        raise ValueError("control should not have packet records")
    totals = []
    reconstructed = [0] * blocks
    last = -1
    for event in row["slow"]:
        if len(event) != 1 + len(FIELDS) or any(type(n) is not int or n < 0 for n in event):
            raise ValueError("invalid event")
        index = event[0]
        if not last < index < blocks * BLOCK:
            raise ValueError("duplicate or out-of-order index")
        last = index
        reconstructed[index // BLOCK] += 1
        elapsed = sum(event[1:4])
        if elapsed < SLOW:
            raise ValueError("subthreshold event")
        totals.append(elapsed)
    if not control and reconstructed != counts:
        raise ValueError("inconsistent block counts")
    totals.sort()
    n = blocks * BLOCK
    prev = 0
    for label, rank in RANKS.items():
        value = row["latency_ns"][label]
        pos = (n * rank + 999) // 1000 - 1
        in_tail = pos >= n - sum(counts)
        if not 0 < value <= row["elapsed_ns"] or value < prev or in_tail != (value >= SLOW):
            raise ValueError("invalid latency distribution")
        if not control and in_tail and totals[pos - n] != value:
            raise ValueError("percentile inconsistent with slow events")
        prev = value


def validate(report):
    blocks = report["blocks"]
    if type(report["control"]) is not bool or type(blocks) is not int:
        raise ValueError("invalid mode or block count")
    if blocks < 4 or blocks % 4 or report["block_size"] != BLOCK or report["idle_us"] < 0:
        raise ValueError("invalid sample plan")
    if report["server_cpu"] == report["client_cpu"] or report["fields"] != ["index", *FIELDS]:
        raise ValueError("invalid placement or event layout")
    hashes = report["sha256"]
    if set(hashes) != set(MODES) or len(set(hashes.values())) != 3 or hashes["Sleep"] != hashes["Joined"]:
        raise ValueError("polling controls must use the same binary")
    for label, case in zip(CASES, report["cases"], strict=True):
        if case["case"] != label or not 0 <= case["busy"] <= 1:
            raise ValueError("unexpected workload")
        for mode, row in zip(MODES, case["rows"], strict=True):
            if row["server"] != mode or row["case"] != label:
                raise ValueError("unexpected server or case")
            validate_row(row, blocks, report["control"])


def summarize(report):
    validate(report)
    requests = report["blocks"] * BLOCK
    print("Requests per row", requests, "idle us", report["idle_us"], "control", report["control"])
    print("Median host busy %", round(100 * median(c["busy"] for c in report["cases"]), 2))
    print("Case / server / p99 us / p99.9 us / main CPU ns per request / >=1 ms /", *CATEGORIES)
    classes, by_mode = Counter(), Counter()
    for case in report["cases"]:
        for row in case["rows"]:
            latency = row["latency_ns"]
            slow = sum(row["batches"])
            by_mode[row["server"]] += slow
            counts = Counter(map(classify, row["slow"]))
            classes.update(counts)
            print(case["case"], row["server"], round(latency["p99"] / 1000, 1),
                  round(latency["p999"] / 1000, 1), round(row["cpu_ns"] / requests), slow,
                  *([] if report["control"] else [counts[k] for k in CATEGORIES]))
    print("By server >=1 ms", dict(by_mode))
    print("Total >=1 ms", by_mode.total(), dict(classes))


def aggregate(reports):
    """Count archived events only. Controls have counts but no packet data."""
    counts = Counter()
    ping = Counter()
    strict = Counter()
    for report in reports:
        for case in report["cases"]:
            for row in case["rows"]:
                for event in row["slow"]:
                    category = classify(event)
                    counts[category] += 1
                    if case["case"] == "PING":
                        ping[category] += 1
                    strict[classify(event, percent=90, max_bracket=10_000)] += 1
    for label, group in (("All", counts), ("PING", ping), ("Strict", strict)):
        if group:
            print(label, "matched", sum(group[k] for k in CATEGORIES[:3]), "of", group.total(), dict(group))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", type=Path, nargs="+")
    reports = []
    for path in parser.parse_args().paths:
        print(path)
        report = json.loads(path.read_text())
        summarize(report)
        reports.append(report)
    aggregate(reports)
