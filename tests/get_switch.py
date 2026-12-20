"""Join single-generator GET packet timestamps with main-thread CPU switches."""
import argparse
import hashlib
import json
import math
import os
import re
import subprocess
import tempfile
from bisect import bisect_right
from pathlib import Path
from statistics import median

from bench import CLIENTS, client_command, client_results, host_ticks, preload, run_client
from get_stamps import EVENT, PROBE, SKIP, summarize
from get_wait import SERVERS
from get_stamps_report import check_distribution
from list_tail import distribution
from support import running_server

REQUESTS = 32000
STATES = ("running", "out", "preempt")
SWITCH = re.compile(r"\s*\S+\s+(\d+)\s+\[.*?\]\s+(\d+)\.(\d{9}): PERF_RECORD_SWITCH (IN|OUT)( preempt)?\s*")


def switches(text, pid):
    times, states = [], []
    for line in text.splitlines():
        match = SWITCH.fullmatch(line)
        if not match or int(match[1]) != pid or (match[4] == "IN" and match[5]):
            raise ValueError(f"unexpected switch record {line}")
        ns = int(match[2]) * 1000000000 + int(match[3])
        state = "running" if match[4] == "IN" else "preempt" if match[5] else "out"
        if times and (ns <= times[-1] or (state == "running") == (states[-1] == "running")):
            raise ValueError("missing or unordered switches")
        times.append(ns)
        states.append(state)
    if not times:
        raise ValueError("no server switches")
    return times, states


def join(raw, text, pid):
    trace = summarize(raw)
    times, states = switches(text, pid)
    groups = {state: [] for state in STATES}
    for _, tx, rx, _ in list(EVENT.iter_unpack(raw))[SKIP:-1]:
        index = bisect_right(times, tx)
        if index == 0:
            raise ValueError("no preceding server switch")
        state = states[index - 1]
        if state != "running" and (index == len(times) or times[index] > rx):
            raise ValueError("no server resume before reply")
        delay = 0 if state == "running" else times[index] - tx
        groups[state].append((delay, rx - tx - delay))
    result = {}
    for state, samples in groups.items():
        if samples:
            wait, rest = zip(*samples)
            result[state] = dict(count=len(samples), resume=dict(total=sum(wait), **distribution(list(wait))),
                                 rest=dict(total=sum(rest), **distribution(list(rest))))
    return dict(states=result, cycles=trace["cycles"], turnaround=trace["ns"]["turnaround"]["total"])


def sample(server_cpu, client_cpu, name, lane):
    with running_server(name, server_cpu) as (port, pid), tempfile.TemporaryDirectory() as tmp:
        preload(port)
        run_client(port, 1, REQUESTS // 5, client_cpu, CLIENTS, ["GET"])
        cmd = client_command(port, 1, REQUESTS, client_cpu, CLIENTS, ["GET"])
        cmd[3] = PROBE
        trace, log = Path(tmp) / "trace", Path(tmp) / "perf.data"
        env = dict(os.environ, GET_TRACE=str(trace), GET_LANE=str(lane), LC_ALL="C")
        prefix = ["perf", "record", "-q", "-o", log, "-e", "dummy:u", "--switch-events",
                  "--clockid", "realtime", "-t", str(pid), "--"]
        busy, total = host_ticks()
        output = subprocess.check_output([*prefix, *cmd], env=env, text=True, timeout=60)
        end_busy, end_total = host_ticks()
        rate = client_results(output, ["GET"])["GET"]["rps"]
        preload(port, check_only=True)
        text = subprocess.check_output(["perf", "script", "--show-switch-events", "--ns", "-i", log],
                                       text=True, env=env, timeout=60)
        return dict(name=name, lane=lane, rps=rate, host_busy_fraction=(end_busy - busy) / (end_total - total),
                    **join(trace.read_bytes(), text, pid))


def order():
    for lane in range(CLIENTS):
        for name in SERVERS if lane % 2 == 0 else reversed(SERVERS):
            yield lane, name


def report(data):
    if (data["server_cpu"] == data["client_cpu"] or data["requests"] != REQUESTS
            or data["connections"] != CLIENTS or data["skip"] != SKIP
            or set(data["sha256"]) != {*SERVERS, "probe"} or len(set(data["sha256"].values())) != 3):
        raise ValueError("invalid placement or workload")
    rows = data["samples"]
    for expected, row in zip(order(), rows, strict=True):
        if ((row["lane"], row["name"]) != expected or type(row["cycles"]) is not int
                or not 0 < row["cycles"] <= REQUESTS - SKIP - 1 or not 0 <= row["host_busy_fraction"] <= 1
                or not math.isfinite(row["rps"]) or row["rps"] <= 0):
            raise ValueError("invalid rotation or cycle count")
        states = row["states"]
        if (not set(states) <= set(STATES) or sum(v["count"] for v in states.values()) != row["cycles"]
                or sum(v["resume"]["total"] + v["rest"]["total"] for v in states.values()) != row["turnaround"]):
            raise ValueError("incomplete switch accounting")
        for state, values in states.items():
            if type(values["count"]) is not int or values["count"] <= 0:
                raise ValueError("invalid state count")
            for key in ("resume", "rest"):
                check_distribution(values[key], values["count"])
            if (state == "running") != (values["resume"]["total"] == 0):
                raise ValueError("unexpected resume delay")
    print("server CPU", data["server_cpu"], "host busy", f"{median(r['host_busy_fraction'] for r in rows):.1%}")
    for name in SERVERS:
        group = [r for r in rows if r["name"] == name]
        count = sum(r["cycles"] for r in group)
        print(name, count, "cycles, rate median", round(median(r["rps"] for r in group)))
        for state in STATES:
            cells = [r["states"][state] for r in group if state in r["states"]]
            n = sum(v["count"] for v in cells)
            if n:
                print(state, n, f"{n/count:.1%}", "mean resume, rest µs",
                      *(f"{sum(v[k]['total'] for v in cells)/n/1000:.2f}" for k in ("resume", "rest")))
        wait = sum(v["resume"]["total"] for r in group for v in r["states"].values())
        total = sum(r["turnaround"] for r in group)
        print("mean µs per GET until running, remaining, TX to RX",
              *(f"{v/count/1000:.2f}" for v in (wait, total-wait, total)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-cpu", type=int)
    parser.add_argument("--client-cpu", type=int)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.server_cpu is None and args.client_cpu is None:
        report(json.loads(args.output.read_text()))
        return
    cpus = {args.server_cpu, args.client_cpu}
    if len(cpus) != 2 or not cpus <= os.sched_getaffinity(0) or "RATTLEKV_POLL_BUDGET" in os.environ:
        parser.error("choose distinct available CPUs and unset RATTLEKV_POLL_BUDGET")
    rows = []
    data = dict(server_cpu=args.server_cpu, client_cpu=args.client_cpu, requests=REQUESTS,
                connections=CLIENTS, skip=SKIP, samples=rows,
                sha256={name: hashlib.sha256(path.read_bytes()).hexdigest()
                        for name, path in {**SERVERS, "probe": PROBE}.items()})
    for lane, name in order():
        rows.append(sample(args.server_cpu, args.client_cpu, name, lane))
        print(lane, name, rows[-1]["cycles"], flush=True)
    report(data)
    args.output.write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    main()
