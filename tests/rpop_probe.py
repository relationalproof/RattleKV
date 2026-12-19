"""Sample RPOP phases in a temporary instrumented build, separate from throughput."""
import argparse
import hashlib
import json
import os
import shutil
import statistics
import subprocess
import tempfile
from pathlib import Path

from bench import CLIENTS, SIZE
from list_bench import KEY, run, verify
from rpop_bench import CASES
from support import ROOT, frame, running_server


def build(work, patch="rpop-timers.patch", *extra_patches):
    # The patch only applies to the disposable copy, never to the release target.
    for name in ["src", "proofs"]:
        shutil.copytree(ROOT / name, work / name)
    shutil.copy2(ROOT / "BUILD.bazel", work)
    for name in (patch, *extra_patches):
        subprocess.run(["git", "apply", "--directory", work.relative_to(ROOT),
                        ROOT / "tests" / name], cwd=ROOT, check=True)
    rattle = (ROOT / os.environ.get("RATTLE_DIR", "../../rattle/rattle")).resolve()
    bazel = Path(os.environ.get("BAZEL", rattle / "build/bazel"))
    subprocess.run([bazel.resolve() if bazel.is_file() else "bazel", "build",
                    f"--override_module=rattle={rattle}", f"//build/{work.name}:rattlekv"],
                   cwd=ROOT, check=True)
    return ROOT / "bazel-bin/build" / work.name / "rattlekv"


def sample(binary, args, depth, count, budget):
    with tempfile.TemporaryFile() as log, running_server(
            "Baseline", args.server_cpu, binary, poll_budget=budget, stdout=log) as (port, _):
        run(port, args.client_cpu, 32, count + count // 5, "LPUSH")
        run(port, args.client_cpu, depth, count // 5, "RPOP")
        verify(port, count)
        begin = log.tell()
        run(port, args.client_cpu, depth, count, "RPOP")
        end = log.tell()
        verify(port, 0)
        records = os.pread(log.fileno(), end - begin, begin).decode().splitlines()
    # Drop boundary windows that might include connection setup or teardown.
    groups = [list(map(int, line.split()[1:])) for line in records if line.startswith("wait ")][1:-1]
    size = depth * len(frame(b"RPOP", KEY))
    phases = [list(map(int, line.split()[2:])) for line in records if line.startswith(f"io {size} ")][1:-1]
    if len(phases) < 20 or len(groups) < 20:
        raise ValueError(f"too few complete batches at depth {depth}")
    times = {name: statistics.median(values) for name, values in
             zip(["read_ns", "consume_ns", "flush_ns", "clock_ns"], zip(*phases, strict=True), strict=True)}
    return dict(pipeline=depth, budget=budget, requests=count, samples=len(phases),
                wait_windows=len(groups), wait_ns=statistics.median(g[3] for g in groups),
                epoll_calls=sum(g[1] for g in groups), ready_events=sum(g[2] for g in groups), **times)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-cpu", type=int, required=True)
    parser.add_argument("--client-cpu", type=int, required=True)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--output", type=Path, default=Path("build/rpop-probe.json"))
    args = parser.parse_args()
    if args.server_cpu == args.client_cpu or args.rounds < 1:
        parser.error("choose distinct CPUs and at least one round")
    (ROOT / "build").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / "build", prefix="probe_") as tmp:
        binary = build(Path(tmp))
        samples = []
        report = dict(server_cpu=args.server_cpu, client_cpu=args.client_cpu,
                      clients=CLIENTS, value_bytes=SIZE, interval=127,
                      sha256=hashlib.sha256(binary.read_bytes()).hexdigest(), samples=samples)
        budgets = ["0", "4", "auto"]
        for i in range(args.rounds):
            for depth, count in CASES:
                for budget in budgets:
                    row = sample(binary, args, depth, count, budget)
                    samples.append(dict(round=i + 1, **row))
                    print(i + 1, depth, budget, row["read_ns"], row["consume_ns"], row["flush_ns"], flush=True)
            budgets = budgets[1:] + budgets[:1]
        args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
