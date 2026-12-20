"""Compare stock and immediate GET scheduling with matched TCP phase controls."""
import argparse
import json
from pathlib import Path
from statistics import mean, median

from get_immediate import ALL_MODES, CASES, CLIENTS_BY_MODE, binaries, control_order, order
from get_stamps import CLIENTS, KEYS, PHASES, SERVERS, SIZE, SKIP
from get_stamps_report import check_trace
from get_wait_report import metrics, paired


def groups(data):
    if (data["connections"], data["keys"], data["value_bytes"], data["skip"]) != (CLIENTS, KEYS, SIZE, SKIP):
        raise ValueError("unexpected GET workload")
    count = data["requests"]
    reuse = data.get("reuse", False)
    schedule = control_order if reuse else order
    builds = binaries(reuse)
    if (data["server_cpu"] == data["client_cpu"] or not 16000 <= count <= 1000000
            or count % (CLIENTS * 5) or set(data["sha256"]) != set(builds)
            or len(set(data["sha256"].values())) != len(builds)):
        raise ValueError("invalid CPUs, request count or builds")
    series = {}
    for expected, row in zip(schedule(data["rounds"]), data["samples"], strict=True):
        if (row["round"], "trace" in row, row["name"], row["mode"]) != expected or row["generators"] != 1:
            raise ValueError("unexpected client rotation")
        i, traced, name, mode = expected
        item = metrics(row, count, False)
        item["internal"] = row["clients"][0]["GET"]
        if traced:
            trace = row["trace"]
            check_trace(trace, i, 1, count)
            item.update({k: v["total"] / trace["cycles"] for k, v in trace["ns"].items()})
            item.update(cycles=trace["cycles"], reissue_p50=trace["ns"]["reissue"]["p50"],
                        reissue_p99=trace["ns"]["reissue"]["p99"])
        series.setdefault((name, mode, traced), []).append(item)
    return series


def report(data):
    series = groups(data)
    print("server CPU", data["server_cpu"], "median host busy",
          f"{median(r['host_busy_fraction'] for r in data['samples']):.1%}")
    if data.get("reuse"):
        print("median GET/s, server and client CPU µs/GET, reuse vs immediate and stock")
        for name in SERVERS:
            for mode in ALL_MODES:
                rows = series[name, mode, False]
                print(name, mode, round(median(r["rps"] for r in rows)),
                      *(f"{median(r[k] for r in rows)/1000:.3f}" for k in ("cpu", "client_cpu")))
            for base in ("immediate", "stock"):
                print(name, "reuse vs", base, paired(series[name, "reuse", False], series[name, base, False]))
        for mode in ALL_MODES:
            print(mode, "RattleKV vs Redis", paired(series["RattleKV", mode, False],
                                                   series["Redis", mode, False]))
        print("reuse RattleKV vs Redis using redis-benchmark internal timing",
              paired([r["internal"] for r in series["RattleKV", "reuse", False]],
                     [r["internal"] for r in series["Redis", "reuse", False]]))
        return
    print("median GET/s, server and client CPU µs/GET, probe rate vs plain")
    for name, mode in CASES:
        plain = series[name, mode, False]
        print(name, mode, round(median(r["rps"] for r in plain)),
              *(f"{median(r[k] for r in plain)/1000:.3f}" for k in ("cpu", "client_cpu")),
              paired(series[name, mode, True], plain))
    for traced in (False, True):
        print("probe" if traced else "plain", "paired throughput changes and wins")
        for name in SERVERS:
            print(name, "immediate vs stock", paired(series[name, "immediate", traced],
                                                    series[name, "stock", traced]))
        for mode in CLIENTS_BY_MODE:
            print(mode, "RattleKV vs Redis", paired(series["RattleKV", mode, traced],
                                                   series["Redis", mode, traced]))
    fields = (*PHASES, "cycle")
    print("cycles, median reissue p50 and p99, mean µs", *fields)
    for name, mode in CASES:
        rows = series[name, mode, True]
        print(name, mode, sum(r["cycles"] for r in rows),
              *(f"{median(r[k] for r in rows)/1000:.2f}" for k in ("reissue_p50", "reissue_p99")),
              *(f"{mean(r[k] for r in rows)/1000:.2f}" for k in fields))
    for name in SERVERS:
        pairs = list(zip(series[name, "immediate", True], series[name, "stock", True], strict=True))
        print(name, "median paired phase changes in µs",
              *(f"{median(a[k]-b[k] for a, b in pairs)/1000:+.2f}" for k in fields),
              "faster reissues", sum(a["reissue"] < b["reissue"] for a, b in pairs))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", type=Path, nargs="+")
    for path in parser.parse_args().files:
        report(json.loads(path.read_text()))
