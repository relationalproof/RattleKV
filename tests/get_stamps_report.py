"""Validate timestamp summaries and compare each rotation to the stock benchmark."""
import argparse
import json
from pathlib import Path
from statistics import mean, median

from get_stamps import CLIENTS, KEYS, PHASES, SERVERS, SIZE, SKIP, order
from get_wait_report import metrics, paired
from list_tail import RANKS


def check_distribution(values, count):
    ranks = [values[k] for k in RANKS]
    total = values["total"]
    if any(type(n) is not int or n < 0 for n in (*ranks, total)) or ranks != sorted(ranks):
        raise ValueError("invalid duration summary")
    # Each nearest-rank observation constrains the intervening sorted
    # durations. Small groups can have several ranks at the same position.
    previous = position = lower = upper = 0
    for rank, value in zip(RANKS.values(), ranks, strict=True):
        end = (count * rank + 999) // 1000
        if end == position:
            if value != previous:
                raise ValueError("conflicting quantiles")
            continue
        lower += (end - position - 1) * previous + value
        upper += (end - position) * value
        previous, position = value, end
    if not lower <= total <= upper:
        raise ValueError("duration sum incompatible with quantiles")


def check_trace(trace, i, n, requests):
    if (trace["lane"], trace["generator"]) != divmod((i - 1) % CLIENTS, n):
        raise ValueError("unexpected sampled connection")
    count, ns = trace["cycles"], trace["ns"]
    if type(count) is not int or not 0 < count <= requests // n - SKIP - 1:
        raise ValueError("invalid cycle count")
    if set(ns) != {*PHASES, "cycle"}:
        raise ValueError("missing phase")
    for values in ns.values():
        check_distribution(values, count)
    if (ns["cycle"]["total"] != sum(ns[k]["total"] for k in PHASES)
            or any(ns[key][rank] > ns["cycle"][rank] for key in PHASES for rank in RANKS)):
        raise ValueError("inconsistent phases")


def groups(data):
    if (data["connections"], data["keys"], data["value_bytes"], data["skip"]) != (CLIENTS, KEYS, SIZE, SKIP):
        raise ValueError("unexpected workload")
    if (len(data["client_cpus"]) != 2 or len({data["server_cpu"], *data["client_cpus"]}) != 3
            or set(data["sha256"]) != {*SERVERS, "probe", "client"} or len(set(data["sha256"].values())) != 4
            or not 16000 <= data["requests"] <= 1000000 or data["requests"] % (CLIENTS * 5)):
        raise ValueError("invalid CPUs, builds or request count")
    result = {}
    for expected, row in zip(order(data["rounds"]), data["samples"], strict=True):
        if (row["round"], row["generators"], "trace" in row, row["name"]) != expected:
            raise ValueError("unexpected sample order")
        i, n, traced, name = expected
        item = metrics(row, data["requests"], False)
        if traced:
            trace = row["trace"]
            check_trace(trace, i, n, data["requests"])
            item.update(cycles=trace["cycles"], p99=trace["ns"]["cycle"]["p99"])
            item.update({k: v["total"] / trace["cycles"] for k, v in trace["ns"].items()})
            item["post_rx"] = item["receive"] + item["reissue"]
        result.setdefault((n, traced, name), []).append(item)
    return result


def report(data):
    series = groups(data)
    print("server CPU", data["server_cpu"], "median host busy",
          f"{median(r['host_busy_fraction'] for r in data['samples']):.1%}")
    for n in (1, 2):
        for traced in (False, True):
            a, b = series[n, traced, "RattleKV"], series[n, traced, "Redis"]
            print(n, "probe" if traced else "stock", "RattleKV Redis median GET/s",
                  *(round(median(r["rps"] for r in rows)) for rows in (a, b)), paired(a, b))
        fields = (*PHASES, "cycle", "post_rx")
        print(n, "probe vs stock, cycles, median p99 and mean phases in µs", *fields)
        for name in SERVERS:
            rows = series[n, True, name]
            print(name, paired(rows, series[n, False, name]), sum(r["cycles"] for r in rows),
                  f"{median(r['p99'] for r in rows)/1000:.2f}",
                  *(f"{mean(r[k] for r in rows)/1000:.2f}" for k in fields))
        print("RattleKV minus Redis, mean and median paired µs")
        a, b = series[n, True, "RattleKV"], series[n, True, "Redis"]
        for stat in (mean, median):
            print(stat.__name__, *(f"{stat(x[k]-y[k] for x, y in zip(a, b, strict=True))/1000:+.2f}"
                                   for k in fields))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", type=Path, nargs="+")
    for path in parser.parse_args().files:
        report(json.loads(path.read_text()))
