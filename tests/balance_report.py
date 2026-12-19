"""Validate a --balance run and print reproducible Markdown tables."""
import argparse
import json
from pathlib import Path
from statistics import median

from owner_bench import BALANCE_CASES, schedule


def validate(report):
    modes = report["modes"]
    names = [row[0] for row in modes]
    if (names[:2] not in (["RedisIO4", "Shared"], ["Redis", "Hybrid1"])
            or names[2:] != ["Hybrid", "Balanced"] or not report["adjacent"]):
        raise ValueError("expected an adjacent --balance comparison")
    samples = report["samples"]
    rounds, partial = divmod(len(samples), len(BALANCE_CASES) * len(modes))
    if not rounds or partial:
        raise ValueError("expected complete rounds")
    rows = iter(samples)
    for i in range(rounds):
        for (name, _, cores, _), cases in schedule(modes, i, True, BALANCE_CASES):
            (case, depth, count), = cases
            sample = next(rows)
            actual = tuple(sample[k] for k in ("round", "server", "layout", "pipeline", "requests"))
            if actual != (i + 1, name, case, depth, count):
                raise ValueError(f"unexpected order or workload {actual}")
            if (len(sample["generators"]) != 4 or len(sample["thread_ms"]) < cores
                    or sum(sample["thread_ms"]) <= 0 or sample["rps"] != count / sample["seconds"]):
                raise ValueError(f"inconsistent counters {actual}")
    return names, rounds


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    report = json.loads(parser.parse_args().input.read_text())
    names, rounds = validate(report)
    rows = report["samples"]
    busy = [s["host_busy_fraction"] for s in rows]
    print(f"Host CPU utilization ranged from {min(busy):.1%} "
          f"to {max(busy):.1%} with a median of {median(busy):.1%}.")
    metrics = [
        ("Commands per second", lambda s: s["rps"], ",.0f", True),
        ("Busiest thread share of server CPU", lambda s: max(s["thread_ms"]) / sum(s["thread_ms"]), ".1%", False),
        ("Server CPU in microseconds per command", lambda s: sum(s["thread_ms"]) * 1000 / s["requests"], ".3f", False),
        ("Worst generator p99 in milliseconds", lambda s: max(g["p99_latency_ms"] for g in s["generators"]), ".3f", False),
    ]
    for title, measure, fmt, higher in metrics:
        print(f"\n### {title}\n")
        print("| Workload | Depth | " + " | ".join(names) + " | vs Hybrid | Wins |")
        print("|---|---:|---:|---:|---:|---:|---:|---:|")
        for case, depth, _ in BALANCE_CASES:
            series = {n: [measure(s) for s in rows if s["layout"] == case and s["pipeline"] == depth
                          and s["server"] == n] for n in names}
            original, balanced = series["Hybrid"], series["Balanced"]
            wins = sum(b > a if higher else b < a for a, b in zip(original, balanced, strict=True))
            change = median(balanced) / median(original) - 1
            label = f"MSET {case}" if case.islower() else case
            fields = [label, str(depth), *(format(median(series[n]), fmt) for n in names),
                      f"{change:+.1%}", f"{wins}/{rounds}"]
            print("| " + " | ".join(fields) + " |")


if __name__ == "__main__":
    main()
