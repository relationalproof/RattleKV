"""Validate the depth-one polling trials and compare each policy with Fixed and Redis."""
import argparse
import json
from pathlib import Path
from statistics import median

from burst_bench import BLOCK, BUDGETS, validate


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
    validate(report)
    count = report["blocks"] * BLOCK
    print("Server CPU", report["server_cpu"], "client CPU", report["client_cpu"],
          "idle us", report["idle_us"], "requests per row", count,
          "median busy %", round(100 * median(c["busy"] for c in report["cases"]), 1))
    print("Case / mode / p50 p99 p99.9 us / requests per s / CPU us per op / voluntary per 1k / >=1 ms")
    groups = {mode: [] for mode in BUDGETS}
    for case in report["cases"]:
        for row in case["rows"]:
            mode = row["server"]
            groups[mode].append(row)
            print(case["case"], mode, *(round(v, 3) for v in metrics([row], count).values()))
    print("Across commands, median percentiles, pooled rate and costs, total slow replies")
    for mode, rows in groups.items():
        print(mode, *(round(v, 3) for v in metrics(rows, count).values()))
    for name in ("Fixed", "Auto", "Redis"):
        paired = list(zip(groups["Burst"], groups[name], strict=True))
        wins = {key: sum(a["latency_ns"][key] < b["latency_ns"][key] for a, b in paired)
                for key in ("p50", "p99", "p999")}
        print("Burst lower than", name, wins)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", type=Path, nargs="+")
    for path in parser.parse_args().paths:
        print(path)
        summarize(json.loads(path.read_text()))
