"""Compare depth-one polling policies with Redis on the same pair of cores."""
import argparse
import hashlib
import json
import os
from contextlib import ExitStack
from pathlib import Path

import limit_bench
from intersection_bench import populate
from list_tail import topology
from list_wakeup import BLOCK, CASES, run_case, setup
from list_wakeup_report import validate_row
from support import REDIS, ROOT, frame, running_server

BUDGETS = {"Fixed": None, "Auto": "auto", "Burst": "burst", "Redis": None}
PLANS = {
    "burst": BUDGETS,
    "gap": {"Fixed": None, "Gap": "gap", "Burst": "burst", "Redis": None},
    "gap-control": {"Short": "short", "Gap": "gap", "Burst": "burst", "Redis": None},
    "stage": {"Fixed": None, "Stage": "stage", "Burst": "burst", "Redis": None},
    "stage-control": {"Rate64": "rate64", "Stage64": "stage64", "Stage": "stage", "Burst": "burst"},
    "rate": {"Fixed": None, "Rate": "rate", "Burst": "burst", "Redis": None},
    "rate64": {"Fixed": None, "Rate64": "rate64", "Burst": "burst", "Redis": None},
}
LIMIT = "SINTERCARD LIMIT 10"
COMMANDS = (*CASES, LIMIT)


def prepare(sock, label, count):
    if label == LIMIT:
        return frame(*limit_bench.COMMAND), b":10\r\n"
    return setup(sock, label, count)


def collect(server, client, blocks, idle_us, *, plan="burst"):
    budgets = PLANS[plan]
    binary = ROOT / f"build/rattlekv-{plan.removesuffix('-control')}"
    paths = {m: REDIS / "redis-server" if m == "Redis" else binary for m in budgets}
    report = dict(server_cpu=server, client_cpu=client, blocks=blocks, block_size=BLOCK,
                  idle_us=idle_us, budgets=budgets, cases=[],
                  sha256={m: hashlib.sha256(p.read_bytes()).hexdigest() for m, p in paths.items()})
    os.sched_setaffinity(0, {client})
    with ExitStack() as stack:
        servers = {}
        for mode, budget in budgets.items():
            redis = mode == "Redis"
            servers[mode] = stack.enter_context(running_server(
                "Redis" if redis else "Baseline", server, paths[mode], poll_budget=budget, base_pages=not redis))
            if os.sched_getaffinity(servers[mode][1]) != {server}:
                raise RuntimeError(f"unexpected CPU affinity for {mode}")
        for label in COMMANDS:
            checks = {}
            if label == LIMIT:
                for port, _ in servers.values():
                    populate(port)
                    checks[port] = limit_bench.configure(port, 2, stop_at_21=True)
            case = run_case(servers, label, blocks, idle_us, control=True, prepare=prepare, track_switches=True)
            if checks:
                for port, (items, hits, rank) in checks.items():
                    if rank != 21:
                        raise ValueError("unexpected scan length")
                    limit_bench.check(port, items, hits)
                case["stop_rank"] = 21
            report["cases"].append(case)
            print(label, round(case["busy"], 3), [sum(r["batches"]) for r in case["rows"]], flush=True)
    return report


def validate(report):
    blocks = report["blocks"]
    if blocks < 4 or blocks % 4 or report["block_size"] != BLOCK or report["idle_us"] < 0:
        raise ValueError("invalid sample plan")
    budgets = next((b for b in PLANS.values() if b == report["budgets"]), None)
    if budgets is None or report["server_cpu"] == report["client_cpu"]:
        raise ValueError("invalid polling modes or CPU placement")
    hashes = report["sha256"]
    modes = tuple(budgets)
    if set(hashes) != set(modes):
        raise ValueError("missing or extra binary hash")
    binaries = {hashes[m] for m in modes if m != "Redis"}
    if len(binaries) != 1 or hashes.get("Redis") in binaries:
        raise ValueError("all polling modes must use one RattleKV binary")
    for label, case in zip(COMMANDS, report["cases"], strict=True):
        if case["case"] != label or not 0 <= case["busy"] <= 1:
            raise ValueError("invalid case")
        if label == LIMIT and case["stop_rank"] != 21:
            raise ValueError("invalid scan length")
        for mode, row in zip(modes, case["rows"], strict=True):
            if row["server"] != mode or row["case"] != label:
                raise ValueError("invalid server order")
            for key in ("voluntary_ctxt_switches", "nonvoluntary_ctxt_switches"):
                if type(row[key]) is not int or row[key] < 0:
                    raise ValueError("invalid context switch count")
            validate_row(row, blocks, control=True)
    return budgets


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-cpu", type=int, required=True)
    parser.add_argument("--client-cpu", type=int, required=True)
    policy = parser.add_mutually_exclusive_group()
    for name, modes in PLANS.items():
        if name == "burst":
            continue
        policy.add_argument(f"--{name}", dest="plan", action="store_const", const=name,
                            help="compare " + ", ".join(modes))
    parser.set_defaults(plan="burst")
    parser.add_argument("--blocks", type=int, default=32)
    parser.add_argument("--idle-us", type=int, default=0)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    server, client = args.server_cpu, args.client_cpu
    if not {server, client} <= os.sched_getaffinity(0) or topology(server) & topology(client):
        parser.error("choose different physical cores")
    if args.blocks < 4 or args.blocks % 4 or args.idle_us < 0 or "RATTLEKV_POLL_BUDGET" in os.environ:
        parser.error("choose whole rotations, nonnegative pacing and unset RATTLEKV_POLL_BUDGET")
    report = collect(server, client, args.blocks, args.idle_us, plan=args.plan)
    validate(report)
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
