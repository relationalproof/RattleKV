"""Account for both sides of unpipelined GET with one or two load generators."""
import argparse
import hashlib
import json
import os
import platform
import selectors
import subprocess
import tempfile
from contextlib import ExitStack
from pathlib import Path
from time import monotonic_ns

from bench import CLIENTS, KEYS, SIZE, client_command, client_results, host_ticks, preload, run_client
from get_bench import switches
from support import REDIS, ROOT, running_server

SERVERS = {"Redis": REDIS / "redis-server", "RattleKV": ROOT / "bazel-bin/rattlekv"}


def snapshot(pid):
    task = Path(f"/proc/{pid}/task/{pid}")
    cpu, queue, _ = map(int, (task / "schedstat").read_text().split())
    return dict(cpu_ns=cpu, queue_ns=queue, **switches(pid))


def stop(proc):
    if proc.poll() is None:
        proc.kill()
    proc.wait()


def capture(pid, commands):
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
        while poll.get_map():
            ready = poll.select(60)
            if not ready:
                raise TimeoutError("GET generator did not exit")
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
            client["GET"] = client_results(log.read(), ["GET"])["GET"]
        return dict(wall_ns=end, server=server, clients=clients,
                    host_busy_fraction=(busy_end - busy) / (ticks_end - ticks))


def order(rounds):
    if rounds <= 0 or rounds % 4:
        raise ValueError("use complete four-round rotations")
    for i in range(rounds):
        for generators in ((1, 2) if (i // 2) % 2 == 0 else (2, 1)):
            for name in SERVERS if i % 2 == 0 else reversed(SERVERS):
                yield i + 1, generators, name


def sample(args, generators, name):
    cpus = args.client_cpus[:generators]
    with running_server(name, args.server_cpu) as (port, pid):
        preload(port)
        run_client(port, 1, args.requests // 5, cpus[0], CLIENTS, ["GET"])
        commands = [client_command(port, 1, args.requests // generators, cpu,
                                   CLIENTS // generators, ["GET"]) for cpu in cpus]
        result = capture(pid, commands)
        preload(port, check_only=True)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-cpu", type=int, required=True)
    parser.add_argument("--client-cpus", nargs=2, type=int, required=True)
    parser.add_argument("--rounds", type=int, default=8)
    parser.add_argument("--requests", type=int, default=400000)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    cpus = {args.server_cpu, *args.client_cpus}
    if len(cpus) != 3 or not cpus <= os.sched_getaffinity(0):
        parser.error("choose three distinct available CPUs")
    if args.requests <= 0 or args.requests % (CLIENTS * 5):
        parser.error("choose a positive multiple of 80 requests")
    if "RATTLEKV_POLL_BUDGET" in os.environ:
        parser.error("unset RATTLEKV_POLL_BUDGET for the default server")
    samples = []
    data = dict(server_cpu=args.server_cpu, client_cpus=args.client_cpus, rounds=args.rounds,
                requests=args.requests, connections=CLIENTS, keys=KEYS, value_bytes=SIZE,
                kernel=platform.release(), samples=samples,
                redis=subprocess.check_output([SERVERS["Redis"], "--version"], text=True).strip(),
                sha256={name: hashlib.sha256(path.read_bytes()).hexdigest()
                        for name, path in {**SERVERS, "client": REDIS / "redis-benchmark"}.items()})
    for i, generators, name in order(args.rounds):
        row = sample(args, generators, name)
        samples.append(dict(round=i, generators=generators, name=name, **row))
        print(i, generators, name, round(args.requests * 1e9 / row["wall_ns"]), flush=True)
    args.output.write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    main()
