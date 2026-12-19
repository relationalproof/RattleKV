"""Measure the first reply after a controlled backlog of expired keys."""
import argparse
import json
import os
from pathlib import Path
import signal
import statistics
import time

from support import bulk, connect, frame, receive, running_server


def backlog(port, pid, count, *, check_strings=False, check_sets=False):
    # Only the dedicated child created by running_server is stopped. Queue
    # work during the pause so the first reply includes any synchronous sweep.
    keys = [b"wave:%08d" % i for i in range(count)]
    # Drain replies between batches so the client and server cannot both
    # get stuck waiting for space in the peer's socket receive buffer.
    batch = 512
    wires = [b"".join(frame(b"SET", k, b"5") + frame(b"EXPIRE", k, b"1")
                      for k in keys[i:i + batch]) for i in range(0, count, batch)]
    with connect(port) as s:
        start = time.monotonic()
        for i, wire in enumerate(wires):
            s.sendall(wire)
            expected = b"+OK\r\n:1\r\n" * min(batch, count - i * batch)
            if receive(s, len(expected)) != expected:
                raise ValueError("failed to create expiration backlog")
        if time.monotonic() - start >= 1:
            raise RuntimeError("setup took longer than the expiry interval")
        a, b, c, d, e, f, g, h, i = keys[-9:]
        commands = [(b"PING",), (b"MGET", a, b), (b"DEL", c, d), (b"EXISTS", e, f),
                    (b"INCR", g), (b"SET", h, b"new", b"NX"), (b"SET", i, b"new", b"XX")]
        if check_strings:
            # These keys sort after the first 64 due timers. In particular
            # MSETNX has to check the second key, skipping the value argument.
            j, k, l, m = keys[-13:-9]
            commands.extend([(b"MSETNX", j, b"x", k, b"y"), (b"MGET", j, k),
                             (b"GETDEL", l), (b"APPEND", m, b"x"), (b"GET", m)])
        if check_sets:
            # A still-indexed expired string in a later source position
            # must behave like an empty set, never a WRONGTYPE error.
            live = b"wave:live"
            commands.extend([(b"SADD", live, b"x"), (b"SUNION", live, keys[-14]),
                             (b"SINTER", live, keys[-15]), (b"SDIFF", live, keys[-16]),
                             (b"SUNIONSTORE", keys[-17], live, keys[-18]),
                             (b"SMEMBERS", keys[-17]),
                             (b"SINTERCARD", b"2", live, keys[-20], b"LIMIT", b"1"),
                             (b"SMOVE", live, keys[-19], b"x")])
        try:
            os.kill(pid, signal.SIGSTOP)
            _, status = os.waitpid(pid, os.WUNTRACED)
            assert os.WIFSTOPPED(status)
            s.sendall(b"".join(frame(*args) for args in commands))
            time.sleep(1.05)
        finally:
            start = time.perf_counter_ns()
            os.kill(pid, signal.SIGCONT)
        assert receive(s, 7) == b"+PONG\r\n"
        elapsed = (time.perf_counter_ns() - start) / 1e6
        expected = b"*2\r\n$-1\r\n$-1\r\n:0\r\n:0\r\n:1\r\n+OK\r\n$-1\r\n"
        if check_strings:
            expected += b":1\r\n*2\r\n" + bulk(b"x") + bulk(b"y") + b"$-1\r\n:1\r\n" + bulk(b"x")
        if check_sets:
            one = b"*1\r\n" + bulk(b"x")
            expected += b":1\r\n" + one + b"*0\r\n" + one + b":1\r\n" + one + b":0\r\n:1\r\n"
        assert receive(s, len(expected)) == expected
        # Recreated values must survive collection of the old timers.
        s.sendall(frame(b"MGET", g, h, i))
        expected = b"*3\r\n" + bulk(b"1") + bulk(b"new") + b"$-1\r\n"
        assert receive(s, len(expected)) == expected
        return elapsed


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--server-cpu", type=int, default=9)
    parser.add_argument("--output", type=Path, default=Path("build/backlog.json"))
    args = parser.parse_args()
    names = ["Baseline", "RattleKV", "Redis"]
    count = 65536
    samples = []
    for i in range(6):
        offset = i % len(names)
        for name in names[offset:] + names[:offset]:
            with running_server(name, args.server_cpu, args.baseline) as (port, pid):
                latency = backlog(port, pid, count)
                samples.append(dict(round=i + 1, server=name, first_pong_ms=latency))
                print(i + 1, name, latency, flush=True)
    args.output.write_text(json.dumps(dict(server_cpu=args.server_cpu, keys=count,
                                           samples=samples), indent=2) + "\n")
    for name in names:
        print(name, statistics.median(s["first_pong_ms"] for s in samples if s["server"] == name))


if __name__ == "__main__":
    main()
