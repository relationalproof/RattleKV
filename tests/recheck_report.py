"""Verify a recheck run and print Markdown tables for each metric."""
import argparse
import json
from pathlib import Path
from statistics import mean, median

import quiet
from owner_bench import schedule
from parse_instructions import CACHE_EVENTS, CYCLE_EVENTS, HITS, L1, L2
from recheck import GET, INTERSECTION, LONG_SPLIT, MSET, OPTIONS, PARSER, REGRESSIONS, ROLLING, SPREAD, requests
from shard_writes import SIZE, SPREAD_KEYS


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
        workloads = {"long-get": GET, "long-split": LONG_SPLIT, "options": OPTIONS,
                     "mset": MSET, "mset-ttl": MSET, "spread": SPREAD}
        if report["workload"] not in workloads or "tenth_match" in report:
            raise ValueError("unexpected workload")
        cases = workloads[report["workload"]]
        if cases == SPREAD and report["random_keys"] != SPREAD_KEYS:
            raise ValueError("unexpected random MSET key count")
    elif "tenth_match" in report:
        if (report["set_sizes"], report["overlap"], report["limit"], report["tenth_match"]) != (
                [10000, 1000], 500, 10, 21):
            raise ValueError("unexpected intersection setup")
        cases = ROLLING if "buffers" in report else INTERSECTION
    else:
        cases = PARSER if any(r["pipeline"] == 1 for r in rows) else REGRESSIONS
    # Every recheck records the default value size, including runs
    # predating memory sampling. Only custom widths require that mode.
    width = report.get("value_bytes", SIZE)
    if type(width) is not int or not 1 <= width <= SIZE:
        raise ValueError("unexpected value width")
    if ("memory" in report or width != SIZE
            or any("start_kib" in row or "final_kib" in row for row in rows)):
        if (cases != SPREAD or report.get("memory") != "anonymous_kib"
                or "value_bytes" not in report):
            raise ValueError("unexpected memory comparison")
        for row in rows:
            if any(type(row.get(k)) is not int or row[k] <= 0 for k in ("start_kib", "final_kib")):
                raise ValueError("missing memory measurement")
    rounds, partial = divmod(len(rows), len(names) * len(cases))
    if partial or rounds % len(names):
        raise ValueError("incomplete rotation")
    counted = "instructions" in rows[0]
    events = CYCLE_EVENTS if "cycles" in rows[0] else ("instructions",)
    if "counters" in report:
        if report["counters"] != "cache" or not counted:
            raise ValueError("unexpected counter group")
        events = CACHE_EVENTS
    it = iter(rows)
    for i in range(rounds):
        for name, ((case, cores, depth),) in schedule(names, i, True, cases):
            row = next(it)
            key = tuple(row[k] for k in ("round", "server", "layout", "cores", "pipeline", "requests"))
            count = requests(case, depth, long_get=cases == GET, long_split=cases == LONG_SPLIT)
            if key != (i + 1, name, case, cores, depth, count):
                raise ValueError(f"unexpected order or workload {key}")
            threads = len(row["thread_ms"])
            if threads < cores or (name != "Redis" and threads != cores) or sum(row["thread_ms"]) <= 0:
                raise ValueError(f"unexpected CPU accounting {key}")
            if counted:
                if cases in (MSET, LONG_SPLIT, SPREAD) and (row["seconds"] <= 0 or len(row["runnable_wait_ms"]) != threads
                                      or any(t < 0 for t in row["runnable_wait_ms"])):
                    raise ValueError(f"inconsistent scheduler data {key}")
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
                    if events == CACHE_EVENTS:
                        if values[0] == 0 or values[1] == 0 or row[HITS][tid] > row[L2][tid]:
                            raise ValueError(f"inconsistent cache counters {key}")
                    elif any(n == 0 and e != "branch-misses" for e, n in zip(events, values, strict=True)):
                        raise ValueError(f"inconsistent counters {key}")
            elif ("instructions" in row or len(row["generators"]) != 4 or row["seconds"] <= 0
                  or len(row["runnable_wait_ms"]) != threads or row["rps"] != row["requests"] / row["seconds"]):
                raise ValueError(f"inconsistent timing {key}")
    if "placement" in report:
        placement = report["placement"]
        cpus = placement["cpus"] + placement["siblings"]
        if (counted or cases != OPTIONS or len(report["server_cpus"]) != 1 or len(report["client_cpus"]) != 4
                or placement["cpus"] != report["server_cpus"] + report["client_cpus"]
                or len(cpus) != len(set(cpus)) or not 0 <= placement["peak_busy"] <= 1):
            raise ValueError("invalid automatic CPU placement")
        quiet.quiet_rounds(rows)
    return names, cases, rounds, counted


def elapsed_parts(row):
    # Wall time per completed command. The residual includes epoll sleep,
    # client startup and the small gap between the two clock snapshots.
    wall = row["seconds"] * 1e9 / row["requests"]
    run = row["thread_ms"][0] * 1e6 / row["requests"]
    wait = row["runnable_wait_ms"][0] * 1e6 / row["requests"]
    return wall, run, wait, wall - run - wait


def paired_time(rows, before, after):
    """Split wall time using only the main thread, even on four CPUs."""
    old, new = ([r for r in rows if r["server"] == name] for name in (before, after))
    groups = {"slower": [], "faster": [], "tied": []}
    for a, b in zip(old, new, strict=True):
        if a["round"] != b["round"] or a["cores"] != b["cores"]:
            raise ValueError("need matched rounds and CPU budgets")
        delta = tuple(y - x for x, y in zip(elapsed_parts(a), elapsed_parts(b), strict=True))
        groups["slower" if delta[0] > 0 else "faster" if delta[0] < 0 else "tied"].append(delta)
    for label, values in groups.items():
        if values:
            yield label, len(values), tuple(map(mean, zip(*values, strict=True)))


def throughput_pairs(builds, redis):
    # Report each RattleKV pair once. The first build has its own
    # Redis section when at least two RattleKV builds participated.
    if len(builds) == 1 and redis:
        yield builds[0], ["Redis"]
    for i in range(len(builds) - 1, 0, -1):
        yield builds[i], builds[:i] + (["Redis"] if redis else [])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--matched", action="store_true", help="also compare same-round throughput ratios")
    args = parser.parse_args()
    report = json.loads(args.input.read_text())
    names, cases, rounds, counted = validate(report)
    rows = report["samples"]
    if report.get("workload") == "mset-ttl":
        print("One unrelated key has an active deadline throughout each sample.")
    print(f'Median host CPU utilization was {median(r["host_busy_fraction"] for r in rows):.1%}.')
    if counted:
        metrics = [("User instructions per command", lambda r: sum(r["instructions"]) / r["requests"], ",.1f")]
        if "cycles" in rows[0]:
            metrics.extend([
                ("Main thread instructions per command", lambda r: r["instructions"][0] / r["requests"], ",.1f"),
                ("Main thread user cycles per command", lambda r: r["cycles"][0] / r["requests"], ",.1f"),
                ("Main thread CPU in ns per command", lambda r: r["thread_ms"][0] * 1e6 / r["requests"], ",.1f"),
            ])
            if report.get("counters") == "cache":
                metrics.extend([
                    ("Main thread L1 data misses per command", lambda r: r[L1][0] / r["requests"], ".3f"),
                    ("Main thread L2 data accesses per command", lambda r: r[L2][0] / r["requests"], ".3f"),
                    ("Main thread L2 data misses per command",
                     lambda r: (r[L2][0] - r[HITS][0]) / r["requests"], ".3f"),
                ])
            else:
                metrics.extend([
                    ("Main thread branches per command", lambda r: r["branches"][0] / r["requests"], ",.1f"),
                    ("Main thread branch misses per command", lambda r: r["branch-misses"][0] / r["requests"], ".2f"),
                ])
        if cases in (MSET, LONG_SPLIT, SPREAD):
            metrics.append(("Main thread runnable wait in ns per command",
                            lambda r: r["runnable_wait_ms"][0] * 1e6 / r["requests"], ",.1f"))
    else:
        metrics = [
            ("Commands per second", lambda r: r["rps"], ",.0f"),
            ("Server CPU in ns per command", lambda r: sum(r["thread_ms"]) * 1e6 / r["requests"], ",.1f"),
            ("Main thread runnable wait as a percentage of elapsed time", lambda r: r["runnable_wait_ms"][0] / (10 * r["seconds"]), ".1f"),
            ("Worst generator p99 in ms", lambda r: max(g["p99_latency_ms"] for g in r["generators"]), ".3f"),
        ]
    if "memory" in report:
        print(f'Spread MSET used {report["value_bytes"]} bytes per value.')
        metrics.append(("Server anonymous memory after verification in MiB", lambda r: r["final_kib"] / 1024, ".2f"))
        metrics.append(("Anonymous memory growth in MiB",
                        lambda r: (r["final_kib"] - r["start_kib"]) / 1024, ".2f"))
    before, after = names[0], list(report["sha256"])[-1]
    if before == after:
        before = "Redis"
    if args.matched and not counted:
        from balance_report import paired_rate
        for trial, bases in throughput_pairs(list(report["sha256"]), "Redis" in names):
            print(f"\n### {trial} throughput by matched round\n")
            for case, cores, depth in cases:
                group = [r for r in rows if (r["layout"], r["cores"], r["pipeline"]) == (case, cores, depth)]
                for base in bases:
                    ratio, wins = paired_rate(group, base, trial)
                    print(case, cores, depth, "vs", base, f"{ratio:.3f}x", f"{wins}/{rounds}")
        if "Redis" in names and before != "Redis":
            print(f"\n### {before} throughput against Redis by matched round\n")
            for case, cores, depth in cases:
                group = [r for r in rows if (r["layout"], r["cores"], r["pipeline"]) == (case, cores, depth)]
                ratio, wins = paired_rate(group, "Redis", before)
                print(case, cores, depth, "vs Redis", f"{ratio:.3f}x", f"{wins}/{rounds}")
        if "placement" in report:
            print(f"\n### Matched throughput with at most {quiet.MAX_WAIT:.0%} runnable wait "
                  f"and {quiet.MAX_BUSY:.0%} sibling activity across all builds\n")
            accepted = quiet.quiet_rounds(rows)
            for case, _, _ in cases:
                group = [r for r in accepted if r["layout"] == case]
                count = len(group) // len(names)
                print(case, f"{count}/{rounds} rounds")
                if group:
                    for base in names:
                        if base != after:
                            ratio, wins = paired_rate(group, base, after)
                            print("  vs", base, f"{ratio:.3f}x", f"{wins}/{count}")
        for trial in report["sha256"]:
            if trial == before:
                continue
            print(f"\n### Mean changes in ns per command, {trial} minus {before}\n")
            print("| Workload | CPUs | Depth | Outcome | Rounds | Elapsed | Main CPU | Main runnable wait | Other |")
            print("|---|---:|---:|---|---:|---:|---:|---:|---:|")
            for case, cores, depth in cases:
                group = [r for r in rows if (r["layout"], r["cores"], r["pipeline"]) == (case, cores, depth)]
                for label, count, changes in paired_time(group, before, trial):
                    values = " | ".join(f"{v:+.1f}" for v in changes)
                    print(f"| {case} | {cores} | {depth} | {label} | {count} | {values} |")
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
