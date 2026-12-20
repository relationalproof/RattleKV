"""Validate the client matrix and show same-round server comparisons."""
import argparse
import json
import math
from pathlib import Path
from statistics import median

from get_wait_report import metrics, paired
from reuse_matrix import (CLIENTS, GROUPS, KEYS, MODES, RANK, REQUESTS, SEEDS, SERVERS, SIZE,
                          order)

COMMANDS = tuple(label for group in GROUPS for label in group)


def groups(data):
    if (data["connections"], data["keys"], data["size"], data["pipeline"],
        data["requests"], data["mset_pairs"], data["limit_rank"]) != (CLIENTS, KEYS, SIZE, 1, REQUESTS, 4, RANK):
        raise ValueError("unexpected workload")
    builds = data["sha256"]
    if (data["server_cpu"] == data["client_cpu"] or set(builds) != {*SERVERS, *MODES}
            or len(set(builds.values())) != len(builds)):
        raise ValueError("invalid CPUs or duplicate binaries")
    blocks = order(data["rounds"], data.get("first_round", 1))
    schedule = ((i, label, name, mode) for i, group, name, mode in blocks for label in group)
    series = {}
    for expected, row in zip(schedule, data["samples"], strict=True):
        i, label, name, mode = expected
        if ((row["round"], row["command"], row["name"], row["mode"]) != expected
                or row["seed"] != SEEDS[i - 1] or row["generators"] != 1):
            raise ValueError("unexpected rotation, generator count or seed")
        item = metrics(row, REQUESTS, False, command=label)
        csv = row["clients"][0][label]
        p99 = csv["p99_latency_ms"]
        if not math.isfinite(p99) or not 0 <= csv["p50_latency_ms"] <= p99 <= csv["max_latency_ms"]:
            raise ValueError("invalid latency distribution")
        item.update(internal=csv, p99=p99 * 1000)
        series.setdefault((label, mode, name), []).append(item)
    return series


def compare(series, label, mode):
    a, b = (series[label, mode, name] for name in ("RattleKV", "Redis"))
    return dict(rates=[round(median(r["rps"] for r in rows)) for rows in (a, b)],
                change=paired(a, b), internal=paired([r["internal"] for r in a], [r["internal"] for r in b]),
                server_cpu=[median(r["cpu"] for r in rows)/1000 for rows in (a, b)],
                client_cpu=[median(r["client_cpu"] for r in rows)/1000 for rows in (a, b)],
                p99=[median(r["p99"] for r in rows) for rows in (a, b)],
                p99_delta=median(x["p99"] - y["p99"] for x, y in zip(a, b, strict=True)),
                p99_slower=sum(x["p99"] > y["p99"] for x, y in zip(a, b, strict=True)))


def combine(runs):
    """Pool whole, matched rotations without weighting a placement twice."""
    if not runs:
        raise ValueError("no archives")
    series, rotations = {}, {}
    for data in runs:
        if data["sha256"] != runs[0]["sha256"]:
            raise ValueError("mixed client or server builds")
        placement = data["server_cpu"], data["client_cpu"]
        seen = rotations.setdefault(placement, set())
        first = data.get("first_round", 1)
        block = set(range(first, first + data["rounds"]))
        if seen & block:
            raise ValueError("duplicate rounds on a placement")
        seen.update(block)
        for key, rows in groups(data).items():
            series.setdefault(key, []).extend(rows)
    if any(s != set(range(1, 9)) for s in rotations.values()):
        raise ValueError("expected all eight rounds on each placement")
    return series


def report(series):
    print("Each pair lists RattleKV then Redis. Rate changes use same-round ratios.")
    for mode in MODES:
        print(mode, "rates, paired change, internal change, server and client CPU µs, p99 µs, paired Δ and slower count")
        for label in COMMANDS:
            row = compare(series, label, mode)
            print(label, *row["rates"], row["change"], row["internal"],
                  *(f"{v:.3f}" for k in ("server_cpu", "client_cpu") for v in row[k]), *row["p99"],
                  f"{row['p99_delta']:+g}", row["p99_slower"])
    print("Reuse vs stock, RattleKV then Redis")
    for label in COMMANDS:
        print(label, *(paired(series[label, "reuse", name], series[label, "stock", name])
                       for name in ("RattleKV", "Redis")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--combine", action="store_true", help="require all eight rounds on each CPU pair")
    parser.add_argument("files", type=Path, nargs="+")
    args = parser.parse_args()
    runs = [json.loads(path.read_text()) for path in args.files]
    for data in runs:
        print("CPUs", data["server_cpu"], data["client_cpu"], "first round", data.get("first_round", 1),
              "median host busy", f"{median(r['host_busy_fraction'] for r in data['samples']):.1%}")
        if not args.combine:
            report(groups(data))
    if args.combine:
        report(combine(runs))
