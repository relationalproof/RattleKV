"""Validate a routing or dispatch run and print reproducible Markdown tables."""
import argparse
import json
from pathlib import Path
from statistics import median

from owner_bench import (BALANCE_CASES, DISPATCH_CASES, DISPATCH_HOT_CASES, DISPATCH_MODES,
                         DOUBLE_MODES, DOUBLE_PAIR, EXECUTION_CASES, EXECUTION_MODES, EXECUTION_PAIR,
                         EXECUTION_LONG, EXECUTION_SINGLE, LOCK_CASES, LOCK_GET_CASES, LOCK_GET_MODES, LOCK_MODES,
                         PARSE_MODES, PARSE_PAIR, PLACEMENT_CASES, PLACEMENT_MODES,
                         ADAPTIVE_CONTROL, ADAPTIVE_MODES, HANDOFF_CASES, ROLLING_MODES, ROLLING_PAIR, schedule)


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
    elif modes in ([list(m) for m in group] for group in
                   (ROLLING_MODES, ROLLING_PAIR, ADAPTIVE_MODES, ADAPTIVE_CONTROL)):
        workloads = HANDOFF_CASES
    elif modes == [list(m) for m in PLACEMENT_MODES]:
        workloads = PLACEMENT_CASES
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
    if workloads in (PLACEMENT_CASES, HANDOFF_CASES) and rounds % len(modes):
        raise ValueError("expected full mode rotations")
    rows = iter(samples)
    for i in range(rounds):
        for (name, _, cores, _), cases in schedule(modes, i, True, workloads):
            (case, depth, count), = cases
            sample = next(rows)
            actual = tuple(sample[k] for k in ("round", "server", "layout", "pipeline", "requests"))
            if actual != (i + 1, name, case, depth, count):
                raise ValueError(f"unexpected order or workload {actual}")
            if "Adaptive" in names:
                waits = sample.get("runnable_wait_ms", [])
                if (len(waits) != len(sample["thread_ms"]) or any(w < 0 for w in waits)
                        or not 0 <= sample.get("host_busy_fraction", -1) <= 1
                        or any(g.get("p99_latency_ms", -1) <= 0 for g in sample["generators"])):
                    raise ValueError(f"invalid scheduling or latency data {actual}")
            if workloads == PLACEMENT_CASES and name in ("Double", "Least"):
                if (len(sample.get("runnable_wait_ms", [])) != cores or len(sample["thread_ms"]) != cores
                        or any(wait < 0 for wait in sample["runnable_wait_ms"])):
                    raise ValueError(f"invalid thread timing {actual}")
                counts = sample.get("loop_clients", [])
                if (len(counts) != 3 or any(type(n) is not int or n < 0 for n in counts)
                        or counts != sorted(counts)):
                    raise ValueError(f"invalid connection snapshot {actual}")
            if (len(sample["generators"]) != 4 or len(sample["thread_ms"]) < cores
                    or sum(sample["thread_ms"]) <= 0 or sample["rps"] != count / sample["seconds"]):
                raise ValueError(f"inconsistent counters {actual}")
    return names, rounds, workloads


def paired_wait(samples):
    # Compare the same workload in the same round. Ties are uninformative.
    def wait(row):
        return row["runnable_wait_ms"][0] / row["seconds"]

    def tail(row):
        return max(g["p99_latency_ms"] for g in row["generators"])

    lower_wait = faster = lower_p99 = ties = 0
    shared, least = ([r for r in samples if r["server"] == name] for name in ("Double", "Least"))
    for a, b in zip(shared, least, strict=True):
        if wait(a) == wait(b):
            ties += 1
            continue
        if wait(b) < wait(a):
            lower_wait += 1
            a, b = b, a
        faster += a["rps"] > b["rps"]
        lower_p99 += tail(a) < tail(b)
    return len(shared) - ties, lower_wait, faster, lower_p99


def paired_rate(samples, baseline, trial):
    # validate() has already checked round order for each workload.
    original, candidate = ([s["rps"] for s in samples if s["server"] == mode]
                           for mode in (baseline, trial))
    ratios = [b / a for a, b in zip(original, candidate, strict=True)]
    return median(ratios), sum(r > 1 for r in ratios)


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
    if "Least" in names:
        print("\n### Connections per loop when all generators are present\n")
        print("| Mode | Full snapshots | Median busiest loop | Maximum on one loop |")
        print("|---|---:|---:|---:|")
        for name in ("Double", "Least"):
            snapshots = [s["loop_clients"] for s in rows if s["server"] == name]
            peak = [max(v) for v in snapshots if sum(v) == 4 * report["clients_per_generator"]]
            mid = median(peak) if peak else "—"
            print(f"| {name} | {len(peak)}/{len(snapshots)} | {mid} | {max(peak, default='—')} |")
        print("\n### Outcomes for the mode with less owner runnable wait as a share of elapsed time\n")
        print("| Workload | Pairs excluding ties in wait | Least waited less | Higher throughput | Lower p99 |")
        print("|---|---:|---:|---:|---:|")
        for case, _, _ in workloads:
            n, least, faster, lower = paired_wait([s for s in rows if s["layout"] == case])
            print(f"| {case} | {n} | {least} | {faster} | {lower} |")
    for mode in ("Dispatch", "OldDouble", "Double", "Parsed", "Least", "Rolling", "Adaptive"):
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
    if "Adaptive" in names:
        if "Single" in names:
            pairs = [("Single", "Redis"), ("Adaptive", "RedisIO4")]
        else:
            pairs = [("Adaptive", base) for base in names[:-1]]
        print("\n### Throughput by matched round and CPU budget\n")
        print("| Workload | Depth | " + " | ".join(f"{t} vs {b} | Wins" for t, b in pairs) + " |")
        print("|---|---:|" + "---:|---:|" * len(pairs))
        for case, depth, _ in workloads:
            samples = [s for s in rows if s["layout"] == case and s["pipeline"] == depth]
            fields = [f"MSET {case}" if case.islower() else case, str(depth)]
            for trial, base in pairs:
                ratio, wins = paired_rate(samples, base, trial)
                fields.extend([f"{ratio:.3f}×", f"{wins}/{rounds}"])
            print("| " + " | ".join(fields) + " |")
    for title, measure, fmt, higher in metrics:
        print(f"\n### {title}\n")
        baselines = ["Hybrid", "Balanced"] if "Locks" in names and "Balanced" in names else ["Hybrid"]
        if "Adaptive" in names:
            baselines = ["Double", "Rolling"] if "Rolling" in names else ["RedisIO4", "Single"]
        elif "Rolling" in names:
            baselines = [n for n in ("OldDouble", "Double") if n in names]
        elif "OldDouble" in names:
            baselines = ["OldDouble"]
        elif "OldSingle" in names:
            baselines = ["OldSingle"]
        elif "Parsed" in names or "Least" in names:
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
