"""Check stock-client server rotations, then report same-round changes."""
import argparse
import json
from pathlib import Path
from statistics import median

from get_wait_report import metrics, paired
from ready_flush import CLIENTS, GROUPS, KEYS, NAMES, RANK, REQUESTS, SIZE, order
from reuse_matrix import SEEDS

LABELS = [label for group in GROUPS for label in group]


def groups(data):
    if (data["connections"], data["keys"], data["size"], data["pipeline"],
        data["requests"], data["limit_rank"]) != (CLIENTS, KEYS, SIZE, 1, REQUESTS, RANK):
        raise ValueError("unexpected workload")
    builds = data["sha256"]
    expected_builds = {*NAMES, "stock"}
    if data.get("reverse"):
        expected_builds.add("Reverse")
    if (data["server_cpu"] == data["client_cpu"] or set(builds) != expected_builds
            or len(set(builds.values())) != len(builds)):
        raise ValueError("invalid placement or builds")
    schedule = ((i, label, name) for i, group, name in order(data.get("reverse", False)) for label in group)
    series = {}
    for expected, row in zip(schedule, data["samples"], strict=True):
        i, label, name = expected
        if ((row["round"], row["command"], row["name"]) != expected or row["mode"] != "stock"
                or row["seed"] != SEEDS[i - 1] or row["generators"] != 1):
            raise ValueError("wrong server, workload or client")
        item = metrics(row, REQUESTS, False, command=label)
        csv = row["clients"][0][label]
        if not 0 <= csv["p50_latency_ms"] <= csv["p99_latency_ms"] <= csv["max_latency_ms"]:
            raise ValueError("invalid latency distribution")
        item.update(internal=csv, p99=csv["p99_latency_ms"] * 1000)
        series.setdefault((label, name), []).append(item)
    return series


def combine(runs):
    result, placements = {}, set()
    for data in runs:
        placement = data["server_cpu"], data["client_cpu"]
        if placement in placements or data["sha256"] != runs[0]["sha256"]:
            raise ValueError("duplicate placement or different binaries")
        placements.add(placement)
        for key, values in groups(data).items():
            result.setdefault(key, []).extend(values)
    return result


def report(runs):
    series = combine(runs)
    for data in runs:
        print("CPUs", data["server_cpu"], data["client_cpu"], "host busy",
              f"{median(r['host_busy_fraction'] for r in data['samples']):.1%}")
    names = list(NAMES)
    pairs = [("RattleKV", "Redis"), ("Candidate", "Redis"), ("Candidate", "RattleKV")]
    if runs[0].get("reverse"):
        names.append("Reverse")
        pairs.extend(("Reverse", name) for name in NAMES)
    for label in LABELS:
        for name in names:
            rows = series[label, name]
            print(label, name, round(median(r["rps"] for r in rows)), "commands/s",
                  *(f"{k} {median(r[k] for r in rows):.1f}" for k in ("cpu", "client_cpu", "switches", "p99")))
        for a, b in pairs:
            x, y = series[label, a], series[label, b]
            print(a, "vs", b, paired(x, y), "internal", paired([v["internal"] for v in x],
                                                               [v["internal"] for v in y]),
                  "median paired Δ server CPU ns, client CPU ns, p99 µs, wall ns, server queue ns, server residual ns",
                  *(f"{median(u[k]-v[k] for u, v in zip(x, y, strict=True)):+.1f}"
                    for k in ("cpu", "client_cpu", "p99", "elapsed", "queue", "other")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="+", type=Path)
    report([json.loads(path.read_text()) for path in parser.parse_args().files])
