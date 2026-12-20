"""Account for both sides of unpipelined GET or SISMEMBER with one or two generators."""
import argparse
import hashlib
import json
import os
import platform
import random
import selectors
import subprocess
import tempfile
from collections import Counter
from contextlib import ExitStack
from pathlib import Path
from time import monotonic_ns, sleep

from bench import (CLIENTS, KEYS, MEMBER_PREFIX, SET_KEY, SIZE, client_command, client_results,
                   host_ticks, preload, run_client, set_values)
from get_bench import switches
from support import REDIS, ROOT, connect, frame, receive, running_server

SERVERS = {"Redis": REDIS / "redis-server", "RattleKV": ROOT / "bazel-bin/rattlekv"}


def snapshot(pid):
    task = Path(f"/proc/{pid}/task/{pid}")
    cpu, queue, _ = map(int, (task / "schedstat").read_text().split())
    return dict(cpu_ns=cpu, queue_ns=queue, **switches(pid))


def stop(proc):
    if proc.poll() is None:
        proc.kill()
    proc.wait()


def observe(poll, server, client):
    # Separate single-generator diagnostic. Vary the interval and alternate
    # read order since the snapshots of the two tasks cannot be simultaneous.
    paths = [Path(f"/proc/{pid}/wchan") for pid in (server, client)]
    counts = [Counter(), Counter()]
    rng = random.Random(7919)
    deadline = monotonic_ns() + 60_000_000_000
    i = 0
    while not poll.select(rng.uniform(0.0005, 0.0025)):
        if monotonic_ns() >= deadline:
            raise TimeoutError("benchmark generator did not exit")
        for index in ((0, 1) if i % 2 == 0 else (1, 0)):
            counts[index][paths[index].read_text().strip()] += 1
        i += 1
    return dict(server=dict(counts[0]), client=dict(counts[1]))


def capture(pid, commands, sample_epoll=False, *, command="GET"):
    # pidfds signal exit without reaping. The final client schedstat remains
    # readable until wait(), even if both clients finish before we wake up.
    with ExitStack() as stack:
        poll = stack.enter_context(selectors.DefaultSelector())
        files = [stack.enter_context(tempfile.TemporaryFile(mode="w+")) for _ in commands]
        procs, clients = [], []
        busy, ticks = host_ticks()
        initial = snapshot(pid)
        start = monotonic_ns()
        for i, cmd in enumerate(commands):
            clients.append(dict(start_ns=monotonic_ns() - start))
            proc = subprocess.Popen(cmd, stdout=files[i])
            procs.append(proc)
            stack.callback(stop, proc)
            fd = os.pidfd_open(proc.pid)
            stack.callback(os.close, fd)
            poll.register(fd, selectors.EVENT_READ, i)
        extra = {}
        if sample_epoll:
            extra["wchan"] = observe(poll, pid, procs[0].pid)
        while poll.get_map():
            ready = poll.select(60)
            if not ready:
                raise TimeoutError("benchmark generator did not exit")
            end = monotonic_ns() - start
            for key, _ in ready:
                clients[key.data]["end_ns"] = end
                poll.unregister(key.fd)
        server = {k: v - initial[k] for k, v in snapshot(pid).items()}
        busy_end, ticks_end = host_ticks()
        for proc, log, client in zip(procs, files, clients, strict=True):
            client.update(snapshot(proc.pid))
            if proc.wait():
                raise subprocess.CalledProcessError(proc.returncode, proc.args)
            log.seek(0)
            client[command] = client_results(log.read(), [command])[command]
        return dict(wall_ns=end, server=server, clients=clients,
                    host_busy_fraction=(busy_end - busy) / (ticks_end - ticks), **extra)


POLICIES = {"Redis": None, "RattleKV": None, "Auto": "auto", "Credit": "credit"}


def order(rounds, sample_epoll=False, compare_poll=False):
    if rounds <= 0 or rounds % 4:
        raise ValueError("use complete four-round rotations")
    for i in range(rounds):
        if compare_poll:
            # A Williams design balances position and previous policy per block.
            names = tuple(POLICIES)
            for offset in (0, 1, 3, 2):
                yield i + 1, 1, names[(i + offset) % len(names)]
            continue
        for generators in ((1, 2) if (i // 2) % 2 == 0 else (2, 1)):
            if sample_epoll and generators != 1:
                continue
            for name in SERVERS if i % 2 == 0 else reversed(SERVERS):
                yield i + 1, generators, name


def preload_members(port):
    with connect(port) as sock:
        for start in range(0, KEYS, 20):
            members = [MEMBER_PREFIX + b"%012d" % n for n in range(start, start + 20)]
            sock.sendall(frame(b"SADD", SET_KEY, *members))
            if receive(sock, 5) != b":20\r\n":
                raise ValueError("failed set preload")
    set_values(port, reset=False)


def sample(args, generators, name):
    cpus = args.client_cpus[:generators]
    kind = name if name in SERVERS else "RattleKV"
    with running_server(kind, args.server_cpu, poll_budget=POLICIES[name]) as (port, pid):
        if args.command == "GET":
            preload(port)
        else:
            preload_members(port)
        run_client(port, 1, args.requests // 5, cpus[0], CLIENTS, [args.command])
        commands = [client_command(port, 1, args.requests // generators, cpu,
                                   CLIENTS // generators, [args.command],
                                   seed=i + 1 if args.command == "SISMEMBER" else None)
                    for i, cpu in enumerate(cpus)]
        result = capture(pid, commands, args.sample_epoll, command=args.command)
        if args.command == "GET":
            preload(port, check_only=True)
        else:
            set_values(port, reset=False)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--command", choices=("GET", "SISMEMBER"), default="GET")
    parser.add_argument("--server-cpu", type=int, required=True)
    parser.add_argument("--client-cpus", nargs=2, type=int, required=True)
    parser.add_argument("--rounds", type=int, default=8)
    parser.add_argument("--requests", type=int, default=400000)
    parser.add_argument("--compare-poll", action="store_true",
                        help="compare default, Auto and Credit against Redis with one generator")
    parser.add_argument("--sample-epoll", action="store_true",
                        help="sample both wait channels in a separate one-generator run")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    cpus = {args.server_cpu, *args.client_cpus}
    if len(cpus) != 3 or not cpus <= os.sched_getaffinity(0):
        parser.error("choose three distinct available CPUs")
    if args.requests <= 0 or args.requests % (CLIENTS * 5):
        parser.error("choose a positive multiple of 80 requests")
    if "RATTLEKV_POLL_BUDGET" in os.environ:
        parser.error("unset RATTLEKV_POLL_BUDGET for the default server")
    if args.sample_epoll:
        # Confirm this kernel exposes symbolic epoll sleep locations.
        with running_server("RattleKV", args.server_cpu) as (_, pid):
            channel = Path(f"/proc/{pid}/wchan")
            deadline = monotonic_ns() + 2_000_000_000
            while channel.read_text().strip() != "ep_poll":
                if monotonic_ns() >= deadline:
                    parser.error("cannot read ep_poll for an idle RattleKV server")
                sleep(0.01)
    samples = []
    data = dict(command=args.command, server_cpu=args.server_cpu, client_cpus=args.client_cpus, rounds=args.rounds,
                requests=args.requests, connections=CLIENTS, keys=KEYS, value_bytes=SIZE,
                kernel=platform.release(), samples=samples,
                redis=subprocess.check_output([SERVERS["Redis"], "--version"], text=True).strip(),
                sha256={name: hashlib.sha256(path.read_bytes()).hexdigest()
                        for name, path in {**SERVERS, "client": REDIS / "redis-benchmark"}.items()})
    if args.sample_epoll:
        data["sample_epoll"] = True
    if args.compare_poll:
        data["policies"] = POLICIES
    for i, generators, name in order(args.rounds, args.sample_epoll, args.compare_poll):
        row = sample(args, generators, name)
        samples.append(dict(round=i, generators=generators, name=name, **row))
        print(i, generators, name, round(args.requests * 1e9 / row["wall_ns"]), flush=True)
    args.output.write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    main()
