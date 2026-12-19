"""Isolate the adaptive reply check and immediate delivery in a disposable build."""
import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from itertools import permutations
from pathlib import Path
from statistics import median

from bench import CLIENTS, KEYS, SIZE
from owner_bench import HANDOFF_CASES, run
from rpop_probe import build
from shard_bench import pin_threads
from support import REDIS, ROOT, running_server

POLICIES = ("threshold", "deferred", "adaptive")
CONTROLS = ("RedisIO4", 2, "rolling", *POLICIES)
FOCUS = [("split", 16, 3840000)]


def trials(focus, rounds, *, policies=POLICIES, controls=CONTROLS, focused=FOCUS):
    if rounds <= 0 or rounds % 6:
        raise ValueError("use complete blocks of six rounds")
    orders = list(permutations(policies))
    for i in range(rounds):
        shift = i % 6
        modes = orders[shift] if focus else controls[shift:] + controls[:shift]
        cases = focused if focus else HANDOFF_CASES
        for case in (cases if i % 2 == 0 else cases[::-1]):
            for mode in modes:
                yield i + 1, mode, *case


def summarize(data, mode):
    turns = [tuple(map(int, line.split()[1:])) for line in data.splitlines()
             if line.startswith(b"turn ")][1:-1]
    if len(turns) < 30:
        raise ValueError("too few complete turns")
    empty, ready = [], []
    entries = batches = polls = productive = 0
    for first, second, poll, outcome, elapsed in turns:
        if (min(first, second, elapsed) < 0 or poll not in (0, 1) or (poll and first)
                or outcome not in (0, 1, 2) or (not outcome and elapsed)
                or (outcome and (not second or mode == "threshold"))):
            raise ValueError("inconsistent turn")
        entries += first + second
        batches += (first > 0) + (second > 0)
        polls += poll
        productive += poll and second > 0
        if outcome:
            (empty if outcome == 1 else ready).append(elapsed)
    return dict(turns=len(turns), entries=entries, batches=batches, polls=polls, productive=productive,
                empty_ns=empty, ready_ns=ready)


@contextmanager
def measure(log, row, pid=None):
    begin = log.tell()
    yield
    row.update(summarize(os.pread(log.fileno(), log.tell() - begin, begin), row["mode"]))


def validate_probe(data):
    if not data["focus"] or data["interval"] != 31:
        raise ValueError("unexpected probe workload")
    for expected, row in zip(trials(True, data["rounds"]), data["samples"], strict=True):
        if tuple(row[k] for k in ("round", "mode", "layout", "pipeline", "requests")) != expected:
            raise ValueError("unexpected probe order")
        times = row["empty_ns"] + row["ready_ns"]
        if (not 0 < row["batches"] <= row["entries"] or row["turns"] < 30
                or row["batches"] > row["turns"] * 2 - row["polls"]
                or row["productive"] > row["batches"]
                or not 0 <= row["productive"] <= row["polls"] <= row["turns"]
                or (row["mode"] == "threshold") != (not times) or len(times) > row["turns"]
                or any(ns < 0 for ns in times)):
            raise ValueError("inconsistent probe samples")


def probe_report(data):
    validate_probe(data)
    print("mode entries/batch polls/turn productive/poll ready/check empty_ns ready_ns check_ns/entry "
          "productive/100_entries unproductive/100_entries")

    for mode in POLICIES:
        rows = [r for r in data["samples"] if r["mode"] == mode]
        empty = [ns for r in rows for ns in r["empty_ns"]]
        ready = [ns for r in rows for ns in r["ready_ns"]]

        def total(key):
            return sum(r[key] for r in rows)

        print(mode, round(total("entries") / total("batches"), 2),
              f'{total("polls")/total("turns"):.1%}',
              f'{total("productive")/total("polls"):.1%}' if total("polls") else "-",
              f"{len(ready)/(len(empty)+len(ready)):.1%}" if ready or empty else "-",
              median(empty) if empty else "-", median(ready) if ready else "-",
              round((sum(empty) + sum(ready)) / total("entries"), 2),
              round(100 * total("productive") / total("entries"), 2),
              round(100 * (total("polls") - total("productive")) / total("entries"), 2))


def sample(binary, args, *, schedule=trials, instrument=measure, interval=31):
    rows = []
    for i, mode, case, depth, count in schedule(args.focus, args.rounds):
        kind = "RedisIO4" if mode == "RedisIO4" else "Baseline"
        options = {} if kind == "RedisIO4" else dict(dispatch=4, buffers=mode)
        if args.balanced and kind == "Baseline":
            options["accept"] = "balanced"
        with (tempfile.TemporaryFile() as log,
              running_server(kind, ",".join(map(str, args.server_cpus)), binary, stdout=log, **options) as (port, pid)):
            pin_threads(pid, args.server_cpus, kind)
            if args.probe:
                info = dict(round=i, mode=mode, layout=case, pipeline=depth, requests=count)
                row = run(port, pid, args.client_cpus, case, depth, count, measurement=instrument(log, info, pid))
                rows.append(dict(host_busy_fraction=row["host_busy_fraction"], **info))
            else:
                row = run(port, pid, args.client_cpus, case, depth, count)
                rows.append(dict(round=i, mode=mode, **row))
        print(i, mode, case, depth, "sampled" if args.probe else round(row["rps"]), flush=True)
    info = Path("/proc/cpuinfo").read_text().splitlines()
    return dict(cpu=next(s.split(":")[1].strip() for s in info if s.startswith("model name")),
                kernel=platform.release(), server_cpus=args.server_cpus, client_cpus=args.client_cpus,
                clients_per_generator=CLIENTS, random_keys=KEYS, value_bytes=SIZE,
                redis=subprocess.check_output([REDIS / "redis-server", "--version"], text=True).strip(),
                sha256=hashlib.sha256(binary.read_bytes()).hexdigest(), focus=args.focus,
                rounds=args.rounds, samples=rows, **({"interval": interval} if args.probe and interval is not None else {}),
                **({"accept": "balanced"} if args.balanced else {}))


def validate(data, *, schedule=trials):
    servers, clients = data["server_cpus"], data["client_cpus"]
    if len(servers) != 4 or len(clients) != 4 or len(set(servers + clients)) != 8:
        raise ValueError("invalid CPU groups")
    order = schedule(data["focus"], data["rounds"])
    for expected, row in zip(order, data["samples"], strict=True):
        if tuple(row[k] for k in ("round", "mode", "layout", "pipeline", "requests")) != expected:
            raise ValueError("unexpected workload or policy order")
        if (row["seconds"] <= 0 or row["rps"] != row["requests"] / row["seconds"]
                or len(row["generators"]) != 4 or any(g["p99_latency_ms"] <= 0 for g in row["generators"])
                or len(row["thread_ms"]) < 4 or len(row["thread_ms"]) != len(row["runnable_wait_ms"])
                or min(row["thread_ms"] + row["runnable_wait_ms"]) < 0 or sum(row["thread_ms"]) <= 0
                or not 0 <= row["host_busy_fraction"] <= 1):
            raise ValueError("inconsistent measurement")


def paired(a, b, value):
    ratios = [value(x) / value(y) for x, y in zip(a, b, strict=True)]
    return median(ratios), sum(v > 1 for v in ratios)


def compare_owner_wait(trial, base):
    """Group matched rates by which store owner spent less wall time waiting for CPU."""
    groups = {"less": [], "equal": [], "more": []}
    for a, b in zip(trial, base, strict=True):
        if a["round"] != b["round"]:
            raise ValueError("round mismatch")
        x, y = (r["runnable_wait_ms"][0] / r["seconds"] for r in (a, b))
        groups["less" if x < y else "more" if x > y else "equal"].append(a["rps"] / b["rps"])
    return groups


def cpu_ns(row):
    return sum(row["thread_ms"]) * 1e6 / row["requests"]


def attribution(files):
    from balance_report import validate as validate_dispatch
    group = {}
    for path in files:
        data = json.loads(path.read_text())
        if "modes" in data:
            names, _, _ = validate_dispatch(data)
            if not {"Adaptive", "Double", "Rolling"} <= set(names):
                raise ValueError("expected a dispatch policy comparison")
            key, trial, others = "server", "Adaptive", ("Double", "Rolling")
        else:
            validate(data)
            if not data["focus"]:
                raise ValueError("expected a long MSET run")
            key, trial, others = "mode", "threshold", ("adaptive",)
        rows = [r for r in data["samples"] if r["layout"] == "split" and r["pipeline"] == 16]
        for mode in (trial, *others):
            series = [r for r in rows if r[key] == mode]
            group.setdefault(mode, []).extend(series)
            wait = median(r["runnable_wait_ms"][0] / (1000 * r["seconds"]) for r in series)
            print(path.name, mode, f"owner wait {wait:.1%}, CPU {median(map(cpu_ns, series)):.1f} ns/command")
    print("trial baseline owner_wait wins/pairs median_matched_rate")
    for a, b in (("Adaptive", "Double"), ("Adaptive", "Rolling"), ("threshold", "adaptive")):
        if a not in group:
            continue
        for label, ratios in compare_owner_wait(group[a], group[b]).items():
            if ratios:
                print(a, b, label, f"{sum(v > 1 for v in ratios)}/{len(ratios)}", f"{median(ratios):.3f}x")
        if a == "threshold":
            rate, wins = paired(group[a], group[b], lambda r: r["rps"])
            cost, _ = paired(group[a], group[b], cpu_ns)
            print(f"Threshold/Adaptive {wins}/{len(group[a])} rate {rate:.3f}x CPU/command {cost:.3f}x")


def tail(row):
    return max(g["p99_latency_ms"] for g in row["generators"])


def report(data):
    if "interval" in data:
        return probe_report(data)
    validate(data)
    rows = data["samples"]
    busy = [r["host_busy_fraction"] for r in rows]
    print(f"Host utilization {min(busy):.1%} to {max(busy):.1%}, median {median(busy):.1%}")
    modes = POLICIES if data["focus"] else CONTROLS
    for case, depth, _ in FOCUS if data["focus"] else HANDOFF_CASES:
        series = {mode: [r for r in rows if (r["layout"], r["pipeline"], r["mode"]) == (case, depth, mode)]
                  for mode in modes}
        print(case, depth, "rate, worst-generator p99 ms, server CPU ns/command")
        for mode, group in series.items():
            print(mode, round(median(r["rps"] for r in group)), round(median(map(tail, group)), 3),
                  round(median(map(cpu_ns, group)), 1))
        pairs = [("deferred", "threshold"), ("adaptive", "deferred"), ("adaptive", "threshold")]
        if not data["focus"]:
            pairs.extend(("adaptive", base) for base in CONTROLS[:3])
        for a, b in pairs:
            rate, wins = paired(series[a], series[b], lambda r: r["rps"])
            p99, _ = paired(series[a], series[b], tail)
            print(f"{a}/{b}  rate {rate:.3f}x  wins {wins}/{data['rounds']}  p99 {p99:.3f}x")


def check(binary, policies=POLICIES):
    for mode in policies:
        for options in ([], ["--parse", "io", "--accept", "balanced"]):
            print("Checking", mode, *options, flush=True)
            subprocess.run([sys.executable, ROOT / "tests/check.py", "--baseline", binary,
                            "--dispatch", "4", "--buffers", mode, *options], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-cpus", nargs=4, type=int)
    parser.add_argument("--client-cpus", nargs=4, type=int)
    parser.add_argument("--rounds", type=int)
    parser.add_argument("--balanced", action="store_true", help="assign new sockets to the least populated loop")
    parser.add_argument("--probe", action="store_true", help="sample turns and channel timings on long MSET")
    parser.add_argument("--focus", action="store_true", help="rotate all six orders on long split MSET pipelines")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--check", action="store_true", help="run Redis compatibility checks on the temporary build")
    action.add_argument("--output", type=Path)
    action.add_argument("--report", type=Path)
    action.add_argument("--owner-wait", nargs="+", type=Path, help="group saved MSET results by owner scheduling delay")
    args = parser.parse_args()
    if args.owner_wait:
        attribution(args.owner_wait)
        return
    if args.report:
        report(json.loads(args.report.read_text()))
        return
    (ROOT / "build").mkdir(exist_ok=True)
    if args.check:
        with tempfile.TemporaryDirectory(dir=ROOT / "build", prefix="reply_") as tmp:
            binary = build(Path(tmp), "reply-policy.patch")
            check(binary)
        return
    args.focus |= args.probe
    if args.rounds is None:
        args.rounds = 18 if args.focus and not args.probe else 6
    cpus = set(args.server_cpus or []) | set(args.client_cpus or [])
    if len(cpus) != 8 or not cpus <= os.sched_getaffinity(0):
        parser.error("choose eight distinct available CPUs")
    if args.rounds <= 0 or args.rounds % 6 or "RATTLEKV_POLL_BUDGET" in os.environ:
        parser.error("use a positive multiple of six rounds and unset RATTLEKV_POLL_BUDGET")
    with tempfile.TemporaryDirectory(dir=ROOT / "build", prefix="reply_") as tmp:
        extra = ["probes/after-reply-policy.patch"] if args.probe else []
        data = sample(build(Path(tmp), "reply-policy.patch", *extra), args)
    report(data)
    args.output.write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    main()
