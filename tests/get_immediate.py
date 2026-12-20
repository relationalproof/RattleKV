"""Isolate the effect of issuing a P1 GET from the client's read callback."""
import argparse
import hashlib
import json
import os
import platform
import subprocess
from pathlib import Path

from bench import CLIENTS, KEYS, SIZE
from get_stamps import PROBE, SKIP, sample
from get_wait import SERVERS
from support import REDIS, ROOT

CLIENTS_BY_MODE = {
    "stock": (REDIS / "redis-benchmark", PROBE),
    "immediate": (ROOT / "build/get-immediate", ROOT / "build/get-immediate-stamps"),
}
REUSE = (ROOT / "build/get-reuse", ROOT / "build/get-reuse-stamps")
ALL_MODES = {**CLIENTS_BY_MODE, "reuse": REUSE}
CASES = [(name, mode) for name in SERVERS for mode in CLIENTS_BY_MODE]


def order(rounds):
    if rounds <= 0 or rounds % CLIENTS:
        raise ValueError("rotate through all 16 connection positions")
    for i in range(rounds):
        # Williams design. Each case follows every other case once per
        # four rounds within each block of traced or untraced requests.
        for traced in ((False, True) if (i // 4) % 2 == 0 else (True, False)):
            for offset in (0, 1, 3, 2):
                name, mode = CASES[(i + offset) % len(CASES)]
                yield i + 1, traced, name, mode


def control_order(rounds):
    # Repeat the rate comparison without probes, adding a third client
    # that keeps its read registration when an immediate write succeeds.
    cases = [(name, mode) for name in SERVERS for mode in ALL_MODES]
    if rounds <= 0 or rounds % len(cases):
        raise ValueError("use six-round rotations for the reuse control")
    for i in range(rounds):
        for offset in (0, 1, 5, 2, 4, 3):
            name, mode = cases[(i + offset) % len(cases)]
            yield i + 1, False, name, mode


def binaries(reuse=False):
    if reuse:
        return {**SERVERS, **{mode: pair[0] for mode, pair in ALL_MODES.items()}}
    return {**SERVERS, **{mode + suffix: path for mode, pair in CLIENTS_BY_MODE.items()
                          for suffix, path in zip(("", "-probe"), pair, strict=True)}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-cpu", type=int, required=True)
    parser.add_argument("--client-cpu", type=int, required=True)
    parser.add_argument("--rounds", type=int)
    parser.add_argument("--reuse", action="store_true", help="run the untraced three-client control")
    parser.add_argument("--requests", type=int, default=64000)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    cpus = {args.server_cpu, args.client_cpu}
    if len(cpus) != 2 or not cpus <= os.sched_getaffinity(0):
        parser.error("choose distinct available CPUs")
    if not 16000 <= args.requests <= 1000000 or args.requests % (CLIENTS * 5):
        parser.error("use a multiple of 80 from 16000 to 1000000")
    if "RATTLEKV_POLL_BUDGET" in os.environ:
        parser.error("unset RATTLEKV_POLL_BUDGET")
    args.client_cpus = [args.client_cpu]
    if args.rounds is None:
        args.rounds = 12 if args.reuse else 16
    rows = []
    data = dict(server_cpu=args.server_cpu, client_cpu=args.client_cpu, rounds=args.rounds,
                requests=args.requests, connections=CLIENTS, keys=KEYS, value_bytes=SIZE,
                skip=SKIP, kernel=platform.release(), samples=rows,
                redis=subprocess.check_output([SERVERS["Redis"], "--version"], text=True).strip(),
                sha256={name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in binaries(args.reuse).items()})
    if args.reuse:
        data["reuse"] = True
    schedule = control_order if args.reuse else order
    for i, traced, name, mode in schedule(args.rounds):
        client, probe = ALL_MODES[mode]
        row = sample(args, i, 1, traced, name, client=client, probe=probe)
        rows.append(dict(round=i, generators=1, name=name, mode=mode, **row))
        print(i, traced, name, mode, round(args.requests * 1e9 / row["wall_ns"]), flush=True)
    args.output.write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    main()
