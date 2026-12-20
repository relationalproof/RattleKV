"""Validate GET and SISMEMBER scheduler samples and compare paired P1 throughput."""
import argparse
import json
import math
from pathlib import Path
from statistics import mean, median

from get_wait import CLIENTS, KEYS, POLICIES, SERVERS, SIZE, order


def checked_times(row, duration):
    keys = ("cpu_ns", "queue_ns", "voluntary_ctxt_switches", "nonvoluntary_ctxt_switches")
    if any(type(row.get(k)) is not int or row[k] < 0 for k in keys):
        raise ValueError("invalid scheduler counter")
    cpu, queue = row["cpu_ns"], row["queue_ns"]
    if not cpu or cpu + queue > duration:
        raise ValueError("impossible scheduler interval")
    return cpu, queue, duration - cpu - queue


def epoll_share(counts):
    if not counts or any(type(n) is not int or n <= 0 for n in counts.values()):
        raise ValueError("invalid wait-channel samples")
    return counts.get("ep_poll", 0) / sum(counts.values())


def metrics(row, count, sampled, *, command="GET"):
    wall = row["wall_ns"]
    clients = row["clients"]
    if (len(clients) != row["generators"] or type(wall) is not int or wall <= 0
            or not 0 <= row["host_busy_fraction"] <= 1
            or max(c["end_ns"] for c in clients) != wall):
        raise ValueError("invalid generator count or measurement window")
    cpu, queue, other = checked_times(row["server"], wall)
    result = dict(rps=count * 1e9 / wall, elapsed=wall / count, cpu=cpu / count,
                  queue=queue / count, other=other / count,
                  switches=row["server"]["voluntary_ctxt_switches"] * 1000 / count)
    for client in clients:
        start, end = client["start_ns"], client["end_ns"]
        rate = client[command]["rps"]
        if (type(start) is not int or type(end) is not int or not 0 <= start < end <= wall
                or not math.isfinite(rate) or rate <= 0):
            raise ValueError("invalid generator interval or rate")
        checked_times(client, end - start)
    # Compare the mean client timeline to the same wall interval as the
    # server. Separate startup offsets and the tail after each client exits.
    gap = mean(c["start_ns"] + wall - c["end_ns"] for c in clients)
    client_cpu = mean(c["cpu_ns"] for c in clients)
    client_queue = mean(c["queue_ns"] for c in clients)
    result.update(client_switches=sum(c["voluntary_ctxt_switches"] for c in clients) * 1000 / count,
                  client_cpu=client_cpu / count, client_queue=client_queue / count,
                  client_other=(wall - gap - client_cpu - client_queue) / count,
                  gap=gap / count, total_client_cpu=client_cpu * len(clients) / count)
    if sampled != ("wchan" in row):
        raise ValueError("unexpected wait-channel mode")
    if sampled:
        server, client = row["wchan"]["server"], row["wchan"]["client"]
        result.update(server_epoll=epoll_share(server), client_epoll=epoll_share(client))
        if sum(server.values()) != sum(client.values()):
            raise ValueError("unpaired wait-channel samples")
    return result


def groups(data):
    command = data.get("command", "GET")
    if command not in ("GET", "SISMEMBER"):
        raise ValueError("unknown workload")
    if (data["connections"], data["keys"], data["value_bytes"]) != (CLIENTS, KEYS, SIZE):
        raise ValueError("unexpected workload")
    count = data["requests"]
    cpus = data["client_cpus"]
    if (count <= 0 or count % (CLIENTS * 5) or len(cpus) != 2 or len({data["server_cpu"], *cpus}) != 3
            or set(data["sha256"]) != {*SERVERS, "client"} or len(set(data["sha256"].values())) != 3):
        raise ValueError("invalid counts, CPUs or builds")
    sampled = data.get("sample_epoll", False)
    result = {}
    sweep = "policies" in data
    if sweep and data["policies"] != POLICIES:
        raise ValueError("unexpected polling policies")
    for expected, row in zip(order(data["rounds"], sampled, sweep), data["samples"], strict=True):
        if (row["round"], row["generators"], row["name"]) != expected:
            raise ValueError("unexpected rotation")
        if any([k for k in ("GET", "SISMEMBER") if k in c] != [command] for c in row["clients"]):
            raise ValueError("unexpected benchmark command")
        item = metrics(row, count, sampled, command=command)
        item["busy"] = row["host_busy_fraction"]
        if sweep:
            csv = row["clients"][0][command]
            if not 0 <= csv["p50_latency_ms"] <= csv["p99_latency_ms"] <= csv["max_latency_ms"]:
                raise ValueError("invalid latency percentiles")
            item.update(p99=1000 * csv["p99_latency_ms"], internal=csv)
        result.setdefault(expected[1:], []).append(item)
    return result


def paired(a, b):
    ratios = [x["rps"] / y["rps"] for x, y in zip(a, b, strict=True)]
    return f"{median(ratios)-1:+.1%} ({sum(r > 1 for r in ratios)}/{len(ratios)})"


def report(data):
    series = groups(data)
    print("server CPU", data["server_cpu"], "host busy",
          f"{median(r['host_busy_fraction'] for r in data['samples']):.1%}")
    command = data.get("command", "GET")
    print(f"generators server median {command}/s and voluntary switches/1k, mean ns/{command}")
    fields = ("elapsed", "cpu", "queue", "other", "client_cpu", "client_queue",
              "client_other", "gap", "total_client_cpu")
    print("generators server rps switches client_switches", *fields)
    for (n, name), rows in sorted(series.items()):
        print(n, name, round(median(r["rps"] for r in rows)),
              f"{median(r['switches'] for r in rows):.1f}",
              f"{median(r['client_switches'] for r in rows):.1f}",
              *(f"{mean(r[k] for r in rows):.1f}" for k in fields))
        if data.get("sample_epoll"):
            print("median ep_poll shares (server, client)",
                  *(f"{median(r[k] for r in rows):.1%}" for k in ("server_epoll", "client_epoll")))
    for n in sorted({n for n, _ in series}):
        a, b = series[n, "RattleKV"], series[n, "Redis"]
        print(n, "RattleKV vs Redis", paired(a, b))
        for stat in (mean, median):
            print(stat.__name__, "change",
                  *(f"{stat(x[k]-y[k] for x, y in zip(a, b, strict=True)):+.1f}" for k in fields))
    if "policies" in data:
        for name in POLICIES:
            rows = series[1, name]
            print(name, "median server ns/op", round(median(r["cpu"] for r in rows)),
                  "median p99 µs", median(r["p99"] for r in rows))
            if name in SERVERS:
                continue
            for base in SERVERS:
                ref = series[1, base]
                print(name, "vs", base, paired(rows, ref),
                      "internal", paired([r["internal"] for r in rows], [r["internal"] for r in ref]),
                      "median paired CPU change",
                      f"{median(a['cpu']/b['cpu'] for a, b in zip(rows, ref, strict=True))-1:+.1%}")
    elif not data.get("sample_epoll"):
        for name in SERVERS:
            print(name, "two vs one", paired(series[2, name], series[1, name]))


def pooled(runs, max_busy=1.0):
    """Pool same-round ratios across placements, keeping or dropping complete pairs."""
    if not runs or not 0 <= max_busy <= 1:
        raise ValueError("expected runs and a busy fraction between zero and one")
    fields = ("rounds", "requests", "kernel", "sha256", "policies")
    placements, series = set(), {}
    first = runs[0]
    for run in runs:
        placement = (run["server_cpu"], *run["client_cpus"])
        if (placement in placements or any(run.get(k) != first.get(k) for k in fields)
                or run.get("command", "GET") != first.get("command", "GET")
                or run.get("sample_epoll", False) != first.get("sample_epoll", False)):
            raise ValueError("duplicate placement or incompatible measurements")
        placements.add(placement)
        for key, rows in groups(run).items():
            series.setdefault(key, []).extend(rows)
    for (n, name), rows in sorted(series.items()):
        if name == "Redis":
            continue
        for base in SERVERS:
            if base == name:
                continue
            pairs = [(x, y) for x, y in zip(rows, series[n, base], strict=True)
                     if max(x["busy"], y["busy"]) <= max_busy]
            result = paired(*zip(*pairs, strict=True)) if pairs else "no pairs"
            print(n, name, "vs", base, result, "from", len(rows), "pairs")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--pool", action="store_true", help="combine matched placements")
    parser.add_argument("--max-busy", type=float, help="pool pairs with both host busy fractions at or below this value")
    args = parser.parse_args()
    runs = [json.loads(path.read_text()) for path in args.files]
    if args.pool or args.max_busy is not None:
        pooled(runs, args.max_busy if args.max_busy is not None else 1.0)
    else:
        for run in runs:
            report(run)
