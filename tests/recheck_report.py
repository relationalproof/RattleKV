"""Verify a recheck run and print Markdown tables for each metric."""
import argparse
import json
from pathlib import Path
from statistics import median

from owner_bench import schedule
from parse_instructions import CYCLE_EVENTS
from recheck import GET, INTERSECTION, PARSER, REGRESSIONS, ROLLING, requests


def validate(report):
    rows = report["samples"]
    names = list(report["sha256"])
    if "redis" in report:
        names.append("Redis")
    if not rows or len(names) < 2 or len(names) != len(set(names)):
        raise ValueError("need samples from distinct modes")
    if "buffers" in report and (report["buffers"] != "rolling" or "tenth_match" not in report):
        raise ValueError("unexpected buffer configuration")
    if "workload" in report:
        if report["workload"] != "long-get" or "tenth_match" in report:
            raise ValueError("unexpected workload")
        cases = GET
    elif "tenth_match" in report:
        if (report["set_sizes"], report["overlap"], report["limit"], report["tenth_match"]) != (
                [10000, 1000], 500, 10, 21):
            raise ValueError("unexpected intersection setup")
        cases = ROLLING if "buffers" in report else INTERSECTION
    else:
        cases = PARSER if any(r["pipeline"] == 1 for r in rows) else REGRESSIONS
    rounds, partial = divmod(len(rows), len(names) * len(cases))
    if partial or rounds % len(names):
        raise ValueError("incomplete rotation")
    counted = "instructions" in rows[0]
    events = CYCLE_EVENTS if "cycles" in rows[0] else ("instructions",)
    it = iter(rows)
    for i in range(rounds):
        for name, ((case, cores, depth),) in schedule(names, i, True, cases):
            row = next(it)
            key = tuple(row[k] for k in ("round", "server", "layout", "cores", "pipeline", "requests"))
            if key != (i + 1, name, case, cores, depth, requests(case, depth, long_get=cases == GET)):
                raise ValueError(f"unexpected order or workload {key}")
            threads = len(row["thread_ms"])
            if threads < cores or (name != "Redis" and threads != cores) or sum(row["thread_ms"]) <= 0:
                raise ValueError(f"unexpected CPU accounting {key}")
            if counted:
                for event in events:
                    counts = row.get(event, [])
                    if len(counts) != threads or any(not isinstance(n, int) or n < 0 for n in counts):
                        raise ValueError(f"missing {event} counters {key}")
                # A dispatch loop may receive no connections. perf reports
                # numeric zeros for an idle thread and rejects unavailable
                # events separately. A partially empty group is suspect.
                for tid, values in enumerate(zip(*(row[e] for e in events), strict=True)):
                    if tid and cores > 1 and len(events) > 1 and not any(values):
                        continue
                    if any(n == 0 and e != "branch-misses" for e, n in zip(events, values, strict=True)):
                        raise ValueError(f"inconsistent counters {key}")
            elif ("instructions" in row or len(row["generators"]) != 4 or row["seconds"] <= 0
                  or len(row["runnable_wait_ms"]) != threads or row["rps"] != row["requests"] / row["seconds"]):
                raise ValueError(f"inconsistent timing {key}")
    return names, cases, rounds, counted


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--matched", action="store_true", help="also compare same-round throughput ratios")
    args = parser.parse_args()
    report = json.loads(args.input.read_text())
    names, cases, rounds, counted = validate(report)
    rows = report["samples"]
    print(f'Median host CPU utilization was {median(r["host_busy_fraction"] for r in rows):.1%}.')
    if counted:
        metrics = [("User instructions per command", lambda r: sum(r["instructions"]) / r["requests"], ",.1f")]
        if "cycles" in rows[0]:
            metrics.extend([
                ("Main thread instructions per command", lambda r: r["instructions"][0] / r["requests"], ",.1f"),
                ("Main thread user cycles per command", lambda r: r["cycles"][0] / r["requests"], ",.1f"),
                ("Main thread CPU in ns per command", lambda r: r["thread_ms"][0] * 1e6 / r["requests"], ",.1f"),
                ("Main thread branches per command", lambda r: r["branches"][0] / r["requests"], ",.1f"),
                ("Main thread branch misses per command", lambda r: r["branch-misses"][0] / r["requests"], ".2f"),
            ])
    else:
        metrics = [
            ("Commands per second", lambda r: r["rps"], ",.0f"),
            ("Server CPU in ns per command", lambda r: sum(r["thread_ms"]) * 1e6 / r["requests"], ",.1f"),
            ("Main thread runnable wait as a percentage of elapsed time", lambda r: r["runnable_wait_ms"][0] / (10 * r["seconds"]), ".1f"),
            ("Worst generator p99 in ms", lambda r: max(g["p99_latency_ms"] for g in r["generators"]), ".3f"),
        ]
    before, after = names[0], list(report["sha256"])[-1]
    if before == after:
        before = "Redis"
    if args.matched and not counted:
        from balance_report import paired_rate
        print(f"\n### {after} throughput by matched round\n")
        for case, cores, depth in cases:
            group = [r for r in rows if (r["layout"], r["cores"], r["pipeline"]) == (case, cores, depth)]
            for base in names:
                if base != after:
                    ratio, wins = paired_rate(group, base, after)
                    print(case, cores, depth, "vs", base, f"{ratio:.3f}x", f"{wins}/{rounds}")
    for title, measure, fmt in metrics:
        print(f"\n### {title}\n")
        labels = ["Workload", "CPUs", "Depth", *names, f"{after} vs {before}", "Wins"]
        print("| " + " | ".join(labels) + " |")
        print("|---|" + "---:|" * (len(labels) - 1))
        for case, cores, depth in cases:
            group = [r for r in rows if (r["layout"], r["cores"], r["pipeline"]) == (case, cores, depth)]
            series = {n: [measure(r) for r in group if r["server"] == n] for n in names}
            mid = {n: median(series[n]) for n in names}
            delta = f"{mid[after] / mid[before] - 1:+.1%}" if mid[before] else "—"
            higher = title == "Commands per second"
            wins = sum(b > a if higher else b < a for a, b in zip(series[before], series[after], strict=True))
            label = f"MSET {case}" if case.islower() else case
            fields = [label, str(cores), str(depth), *(format(mid[n], fmt) for n in names), delta, f"{wins}/{rounds}"]
            print("| " + " | ".join(fields) + " |")


if __name__ == "__main__":
    main()
