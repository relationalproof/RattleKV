"""Validate a routing or dispatch run and print reproducible Markdown tables."""
import argparse
import json
from pathlib import Path
from statistics import median

from owner_bench import (BALANCE_CASES, DISPATCH_CASES, DISPATCH_HOT_CASES, DISPATCH_MODES,
                         DOUBLE_MODES, DOUBLE_PAIR, EXECUTION_CASES, EXECUTION_MODES, EXECUTION_PAIR,
                         EXECUTION_LONG, EXECUTION_SINGLE, LOCK_CASES, LOCK_GET_CASES, LOCK_GET_MODES, LOCK_MODES,
                         PARSE_MODES, PARSE_PAIR, schedule)


def validate(report):
    modes = report["modes"]
    names = [row[0] for row in modes]
    if not report["adjacent"]:
        raise ValueError("expected adjacent samples")
    if modes == [list(m) for m in DISPATCH_MODES]:
        workloads = DISPATCH_HOT_CASES if report.get("dispatch_hot") else DISPATCH_CASES
    elif modes in ([list(m) for m in DOUBLE_MODES], [list(m) for m in PARSE_MODES]):
        workloads = DISPATCH_CASES
    elif modes in ([list(m) for m in DOUBLE_PAIR], [list(m) for m in PARSE_PAIR]):
        workloads = DISPATCH_HOT_CASES
    elif modes == [list(m) for m in EXECUTION_MODES]:
        workloads = EXECUTION_CASES
    elif modes == [list(m) for m in EXECUTION_SINGLE]:
        workloads = EXECUTION_LONG
    elif modes == [list(m) for m in EXECUTION_PAIR]:
        workloads = DISPATCH_HOT_CASES
    elif modes == [list(m) for m in LOCK_MODES]:
        workloads = LOCK_CASES
    elif modes == [list(m) for m in LOCK_GET_MODES]:
        workloads = LOCK_GET_CASES
    elif (names[:2] in (["RedisIO4", "Shared"], ["Redis", "Hybrid1"])
          and names[2:] == ["Hybrid", "Balanced"]):
        workloads = BALANCE_CASES
    else:
        raise ValueError("unknown comparison")
    samples = report["samples"]
    rounds, partial = divmod(len(samples), len(workloads) * len(modes))
    if not rounds or partial:
        raise ValueError("expected complete rounds")
    rows = iter(samples)
    for i in range(rounds):
        for (name, _, cores, _), cases in schedule(modes, i, True, workloads):
            (case, depth, count), = cases
            sample = next(rows)
            actual = tuple(sample[k] for k in ("round", "server", "layout", "pipeline", "requests"))
            if actual != (i + 1, name, case, depth, count):
                raise ValueError(f"unexpected order or workload {actual}")
            if (len(sample["generators"]) != 4 or len(sample["thread_ms"]) < cores
                    or sum(sample["thread_ms"]) <= 0 or sample["rps"] != count / sample["seconds"]):
                raise ValueError(f"inconsistent counters {actual}")
    return names, rounds, workloads


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    report = json.loads(parser.parse_args().input.read_text())
    names, rounds, workloads = validate(report)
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
    if "Parsed" in names or "OldDouble" in names:
        metrics.append(("Main thread CPU in nanoseconds per command",
                        lambda s: s["thread_ms"][0] * 1e6 / s["requests"], ".1f", False))
    for mode in ("Dispatch", "OldDouble", "Double", "Parsed"):
        if mode not in names:
            continue
        print(f"\n### Store owner time in {mode}\n")
        print("| Workload | Depth | On CPU | Runnable wait |")
        print("|---|---:|---:|---:|")
        for case, depth, _ in workloads:
            samples = [s for s in rows if s["server"] == mode
                       and s["layout"] == case and s["pipeline"] == depth]
            label = f"MSET {case}" if case.islower() else case
            elapsed = [median(s[field][0] / (1000 * s["seconds"]) for s in samples)
                       for field in ("thread_ms", "runnable_wait_ms")]
            print(f"| {label} | {depth} | {elapsed[0]:.1%} | {elapsed[1]:.1%} |")
    for title, measure, fmt, higher in metrics:
        print(f"\n### {title}\n")
        baselines = ["Hybrid", "Balanced"] if "Locks" in names and "Balanced" in names else ["Hybrid"]
        if "OldDouble" in names:
            baselines = ["OldDouble"]
        elif "OldSingle" in names:
            baselines = ["OldSingle"]
        elif "Parsed" in names:
            baselines = ["Double"]
        elif "Double" in names:
            baselines = ["Dispatch"]
        elif "Dispatch" in names:
            baselines = ["Single", "Locks"]
        headings = ["Workload", "Depth", *names]
        for base in baselines:
            headings.extend([f"vs {base}", "Wins"])
        print("| " + " | ".join(headings) + " |")
        print("|---|" + "---:|" * (len(headings) - 1))
        for case, depth, _ in workloads:
            series = {n: [measure(s) for s in rows if s["layout"] == case and s["pipeline"] == depth
                          and s["server"] == n] for n in names}
            trial = series[names[-1]]
            label = f"MSET {case}" if case.islower() else case
            fields = [label, str(depth), *(format(median(series[n]), fmt) for n in names)]
            for base in baselines:
                original = series[base]
                wins = sum(b > a if higher else b < a for a, b in zip(original, trial, strict=True))
                change = median(trial) / median(original) - 1
                fields.extend([f"{change:+.1%}", f"{wins}/{rounds}"])
            print("| " + " | ".join(fields) + " |")


if __name__ == "__main__":
    main()
