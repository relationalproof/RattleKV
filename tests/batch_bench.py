"""Count dispatch handoffs and compare whole ready lists with one extra nonblocking read pass."""
import argparse
import json
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path
from statistics import median

from owner_bench import HANDOFF_CASES
from reply_bench import check, compare_owner_wait, cpu_ns, paired, sample, tail, trials as rotate, validate
from rpop_probe import build
from support import ROOT

POLICIES = ("rolling", "whole", "gather")
CONTROLS = ("RedisIO4", 2, "adaptive", *POLICIES)
FOCUS = [("split", 1, 192000), ("split", 16, 1920000)]


def trials(focus, rounds):
    return rotate(focus, rounds, policies=POLICIES, controls=CONTROLS, focused=FOCUS)


WINDOW = 128
COUNTERS = ("entries", "commands", "extra", "useful", "added")


def check_counts(row, batches, mode):
    if (not batches <= row["entries"] <= 128 * batches or row["commands"] <= 0
            or not 0 <= row["useful"] <= row["extra"] <= batches
            or not row["useful"] <= row["added"] <= 120 * row["useful"]
            or row["added"] > row["entries"] - batches
            or row["entries"] - row["added"] > 128 * (batches - row["extra"]) + 7 * row["extra"]
            or (mode != "gather" and row["extra"])):
        raise ValueError("inconsistent dispatch counts")


def summarize(data, mode):
    # Discard boundary windows that can overlap setup or verification.
    records = [line for line in data.splitlines() if line.startswith(b"work ")][1:-1]
    if len(records) < 10:
        raise ValueError("insufficient complete windows")
    total = dict.fromkeys(COUNTERS, 0)
    for record in records:
        row = dict(zip(COUNTERS, map(int, record.split()[1:]), strict=True))
        check_counts(row, WINDOW, mode)
        for key in COUNTERS:
            total[key] += row[key]
    return dict(batches=len(records) * WINDOW, **total)


@contextmanager
def count_handoffs(log, row, pid):
    begin = log.tell()
    yield
    row.update(summarize(os.pread(log.fileno(), log.tell() - begin, begin), row["mode"]))


EVENTS = ("instructions", "cycles")


def hardware_counters(log, row, pid):
    from parse_instructions import counting
    return counting(pid, row, EVENTS)


def probe_rows(data):
    if not data["focus"]:
        raise ValueError("unexpected counting workload")
    for expected, row in zip(trials(True, data["rounds"]), data["samples"], strict=True):
        if tuple(row[k] for k in ("round", "mode", "layout", "pipeline", "requests")) != expected:
            raise ValueError("unexpected policy order")
        yield row


def validate_hardware(data):
    for row in probe_rows(data):
        for event in EVENTS:
            values = row[event]
            if len(values) != 4 or any(type(n) is not int or n <= 0 for n in values):
                raise ValueError("invalid hardware counts")


def report_hardware(data):
    validate_hardware(data)
    print("depth policy user instructions/command (owner, frontends, total), user cycles/command")
    for _, depth, count in FOCUS:
        for mode in POLICIES:
            series = [r for r in data["samples"] if (r["pipeline"], r["mode"]) == (depth, mode)]
            owner = median(r["instructions"][0] for r in series)
            frontends = median(sum(r["instructions"][1:]) for r in series)
            total = median(sum(r["instructions"]) for r in series)
            cycles = median(sum(r["cycles"]) for r in series)
            print(depth, mode, *(round(n / count, 1) for n in (owner, frontends, total, cycles)))


def validate_counts(data):
    if data["interval"] != WINDOW:
        raise ValueError("unexpected counting interval")
    for row in probe_rows(data):
        if row["batches"] < 10 * WINDOW or row["batches"] % WINDOW:
            raise ValueError("incomplete counting window")
        check_counts(row, row["batches"], row["mode"])


def report_counts(data):
    validate_counts(data)
    print("depth policy commands/batch entries/batch batches/1000_commands extra/1000_commands "
          "useful/extra added/entries")
    for _, depth, _ in FOCUS:
        for mode in POLICIES:
            series = [r for r in data["samples"] if (r["pipeline"], r["mode"]) == (depth, mode)]
            c = {k: sum(r[k] for r in series) for k in (*COUNTERS, "batches")}
            print(depth, mode, round(c["commands"] / c["batches"], 2), round(c["entries"] / c["batches"], 2),
                  round(1000 * c["batches"] / c["commands"], 2), round(1000 * c["extra"] / c["commands"], 2),
                  f'{c["useful"]/c["extra"]:.1%}' if c["extra"] else "-", f'{c["added"]/c["entries"]:.1%}')


def comparison(trial, base):
    rate, wins = paired(trial, base, lambda r: r["rps"])
    cost, _ = paired(trial, base, cpu_ns)
    p99, _ = paired(trial, base, tail)
    return f"rate {rate:.3f}x wins {wins}/{len(base)} CPU {cost:.3f}x p99 {p99:.3f}x"


def report(data):
    if data["experiment"] != "batch":
        raise ValueError("expected batch experiment")
    if data.get("hardware"):
        return report_hardware(data)
    if "interval" in data:
        return report_counts(data)
    validate(data, schedule=trials)
    rows = data["samples"]
    busy = [r["host_busy_fraction"] for r in rows]
    print(f"Host busy {min(busy):.1%} to {max(busy):.1%}, median {median(busy):.1%}")
    modes = POLICIES if data["focus"] else CONTROLS
    for case, depth, _ in FOCUS if data["focus"] else HANDOFF_CASES:
        series = {mode: [r for r in rows if (r["layout"], r["pipeline"], r["mode"]) == (case, depth, mode)]
                  for mode in modes}
        print(case, depth, "cmd/s, server ns/command, worst generator p99 ms")
        for mode, group in series.items():
            print(mode, round(median(r["rps"] for r in group)), round(median(map(cpu_ns, group)), 1),
                  round(median(map(tail, group)), 3))
        pairs = [("whole", "rolling"), ("gather", "rolling"), ("gather", "whole")]
        if not data["focus"]:
            pairs.extend((mode, "RedisIO4") for mode in POLICIES)
        for a, b in pairs:
            print(f"{a}/{b}", comparison(series[a], series[b]))


def report_pooled(runs):
    rows = []
    for data in runs:
        if (data["experiment"] != "batch" or not data["focus"] or data.get("hardware")
                or "interval" in data or data["sha256"] != runs[0]["sha256"]):
            raise ValueError("pool only long timing trials from the same binary")
        validate(data, schedule=trials)
        rows.extend(data["samples"])
    for _, depth, _ in FOCUS:
        series = {mode: [r for r in rows if r["mode"] == mode and r["pipeline"] == depth] for mode in POLICIES}
        base = series["rolling"]
        for mode in ("whole", "gather"):
            group = series[mode]
            print(f"{depth} {mode}/rolling", comparison(group, base))
            for label, ratios in compare_owner_wait(group, base).items():
                if ratios:
                    print(f"  {label} owner wait, wins {sum(x > 1 for x in ratios)}/{len(ratios)}")


def check_build(binary):
    from dispatch import placement, races
    check(binary, POLICIES)
    for mode in POLICIES:
        for parser in ("owner", "io"):
            print(f"dispatch parser={parser} buffers={mode}", flush=True)
            placement(parser, mode, binary)
            races(mode, parser, binary)


def run_build(binary, args):
    if args.hardware:
        data = sample(binary, args, schedule=trials, instrument=hardware_counters, interval=None)
        data["hardware"] = True
    else:
        data = sample(binary, args, schedule=trials, instrument=count_handoffs, interval=WINDOW)
    data["experiment"] = "batch"
    report(data)
    args.output.write_text(json.dumps(data, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-cpus", nargs=4, type=int)
    parser.add_argument("--client-cpus", nargs=4, type=int)
    parser.add_argument("--rounds", type=int)
    parser.add_argument("--focus", action="store_true", help="measure long MSET trials at depths 1 and 16")
    diagnostic = parser.add_mutually_exclusive_group()
    diagnostic.add_argument("--hardware", action="store_true", help="measure user instructions and cycles with perf")
    diagnostic.add_argument("--probe", action="store_true", help="count handoffs on a separate MSET build")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--check", action="store_true")
    action.add_argument("--report", type=Path, nargs="+", help="validate saved data or pool matched focus trials")
    action.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.report:
        runs = [json.loads(path.read_text()) for path in args.report]
        if len(runs) == 1:
            report(runs[0])
        else:
            report_pooled(runs)
        return
    args.probe |= args.hardware
    args.focus |= args.probe
    args.balanced = False
    if args.rounds is None:
        args.rounds = 12 if args.focus and not args.probe else 6
    if not args.check:
        cpus = set(args.server_cpus or []) | set(args.client_cpus or [])
        if len(cpus) != 8 or not cpus <= os.sched_getaffinity(0):
            parser.error("choose eight distinct available CPUs")
        if args.rounds <= 0 or args.rounds % 6 or "RATTLEKV_POLL_BUDGET" in os.environ:
            parser.error("use a positive multiple of six rounds and unset RATTLEKV_POLL_BUDGET")
    (ROOT / "build").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / "build", prefix="batch_") as tmp:
        extra = ["probes/after-batch-policy.patch"] if args.probe and not args.hardware else []
        binary = build(Path(tmp), "batch-policy.patch", *extra)
        if args.check:
            check_build(binary)
        else:
            run_build(binary, args)


if __name__ == "__main__":
    main()
