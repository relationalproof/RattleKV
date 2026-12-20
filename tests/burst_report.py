"""Validate depth-one polling trials and compare policies within each trial."""
import argparse
import json
from pathlib import Path
from statistics import median

from burst_bench import BLOCK, validate


def metrics(rows, count):
    latency = [r["latency_ns"] for r in rows]
    return dict(p50=median(t["p50"] for t in latency) / 1000,
                p99=median(t["p99"] for t in latency) / 1000,
                p999=median(t["p999"] for t in latency) / 1000,
                rps=len(rows) * count * 1e9 / sum(r["elapsed_ns"] for r in rows),
                cpu=sum(r["cpu_ns"] for r in rows) / (count * len(rows) * 1000),
                switches=sum(r["voluntary_ctxt_switches"] for r in rows) * 1000 / (count * len(rows)),
                slow=sum(sum(r["batches"]) for r in rows))


def summarize(report):
    budgets = validate(report)
    count = report["blocks"] * BLOCK
    print("Server CPU", report["server_cpu"], "client CPU", report["client_cpu"],
          "idle us", report["idle_us"], "requests per row", count,
          "median busy %", round(100 * median(c["busy"] for c in report["cases"]), 1))
    print("Case / mode / p50 p99 p99.9 us / requests per s / CPU us per op / voluntary per 1k / >=1 ms")
    groups = {mode: [] for mode in budgets}
    for case in report["cases"]:
        for row in case["rows"]:
            mode = row["server"]
            groups[mode].append(row)
            print(case["case"], mode, *(round(v, 3) for v in metrics([row], count).values()))
    print("Across commands, median percentiles, pooled rate and costs, total slow replies")
    totals = {mode: metrics(rows, count) for mode, rows in groups.items()}
    for mode, values in totals.items():
        print(mode, *(round(v, 3) for v in values.values()))
    candidate = next(m for m in ("Gap", "Stage", "Rate", "Rate64", "Burst") if m in budgets)
    comparisons = [(candidate, name) for name in groups if name != candidate]
    if "Stage64" in groups:
        # Isolate the initial window while keeping the 64–80 follow-up budget.
        comparisons.append(("Stage64", "Rate64"))
    for candidate, name in comparisons:
        paired = list(zip(groups[candidate], groups[name], strict=True))
        wins = {key: sum(a["latency_ns"][key] < b["latency_ns"][key] for a, b in paired)
                for key in ("p50", "p99", "p999")}
        print(candidate, "lower than", name, wins)
        current, reference = totals[candidate], totals[name]
        print(candidate, "vs", name, *(f"{k} {current[k] / reference[k] - 1:+.2%}"
                                       for k in ("rps", "cpu")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", type=Path, nargs="+")
    for path in parser.parse_args().paths:
        print(path)
        summarize(json.loads(path.read_text()))
