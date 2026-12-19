"""Observe load-aware hybrid placement using live epoll registrations."""
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from threading import Barrier

from hybrid import burst, locality, malformed_tail
from owners import expiry, handoffs, pipeline, registrations, wait_empty
from shards import (binary_key, conditional_writes, deadlines, distinct_loops,
                    moves, request, snapshots)
from support import bulk, connect, frame, receive, running_server


def counts(pid, total):
    # A closed client can disappear between listing and reading fdinfo.
    deadline = time.monotonic() + 5
    while True:
        try:
            result = {k: v - 1 for k, v in registrations(pid).items()}
        except FileNotFoundError:
            result = {}
        if len(result) == 4 and sum(result.values()) == total:
            return result
        assert time.monotonic() < deadline, result
        time.sleep(0.005)


def place(port, pid, stack, owner, total):
    s = stack.enter_context(connect(port))
    burst(s, frame(b"SET", binary_key(owner, b"anchor"), b"x"), 8)
    return s, counts(pid, total)


def recovery(port, pid):
    wait_empty(pid)
    with ExitStack() as stack:
        # At five clients the minimum limit is four. Put one probe on
        # loop 1 and keep four connections idle on loop 0.
        probe, seen = place(port, pid, stack, 1, 1)
        source, = [k for k, count in seen.items() if count]
        for i in range(4):
            anchor, seen = place(port, pid, stack, 0, i + 2)
        target, = [k for k, count in seen.items() if count == 4]
        assert seen[source] == 1
        a, b = binary_key(0, b"busy"), binary_key(60, b"busy")
        # Long runs cross the 16-command guard limit and also exercise
        # single-store timer tracking after denied migration.
        inc = frame(b"INCR", a)
        probe.sendall(inc * 513)
        expected = b"".join(b":%d\r\n" % i for i in range(1, 514))
        assert receive(probe, len(expected)) == expected
        assert counts(pid, 5) == seen
        burst(probe, frame(b"SET", a, b"tmp", b"PX", b"150"), 33)
        assert counts(pid, 5) == seen
        time.sleep(0.25)
        assert request(anchor, b"GET", a) == b"$-1\r\n"
        pair = frame(b"MSET", a, b"x", b, b"y")
        burst(probe, pair, 65)
        assert counts(pid, 5) == seen
        # Closing one socket frees exactly one place for the next burst.
        anchor.close()
        assert counts(pid, 4)[target] == 3
        burst(probe, pair, 8)
        assert counts(pid, 4)[target] == 4
        assert request(probe, b"MGET", b, a) == b"*2\r\n" + bulk(b"y") + bulk(b"x")
        assert request(probe, b"DEL", a, b) == b":2\r\n"


def concurrent_increments(clients, key):
    gate = Barrier(len(clients), timeout=10)

    def increment(s):
        gate.wait()
        s.sendall(frame(b"INCR", key) * 64)
        with s.makefile("rb") as stream:
            lines = [stream.readline() for _ in range(64)]
            assert all(line.startswith(b":") and line.endswith(b"\r\n") for line in lines)
            return [int(line[1:]) for line in lines]

    with ThreadPoolExecutor(max_workers=len(clients)) as pool:
        replies = list(pool.map(increment, clients))
    assert all(group == sorted(group) for group in replies)
    assert sorted(v for group in replies for v in group) == list(range(1, len(clients) * 64 + 1))


def simultaneous(port, pid):
    wait_empty(pid)
    with ExitStack() as stack:
        clients = []
        for i in range(16):
            client, seen = place(port, pid, stack, i % 4, i + 1)
            clients.append(client)
            if i == 0:
                target, = [k for k, count in seen.items() if count]
        assert set(seen.values()) == {4}, seen
        # Twelve sockets compete for two places. Every command must run
        # exactly once, including the frame whose reservation lost a race.
        key = binary_key(0, b"claims")
        concurrent_increments(clients, key)
        seen = counts(pid, 16)
        assert seen[target] == max(seen.values()) == 6, seen
        assert request(clients[0], b"DEL", key) == b":1\r\n"
        # Change key placement without reconnecting. The two arrivals
        # should be able to return to their now lightly loaded loops.
        for i, client in enumerate(clients):
            burst(client, frame(b"SET", binary_key(i % 4, b"return"), b"x"), 8)
        assert set(counts(pid, 16).values()) == {4}


if __name__ == "__main__":
    with running_server("RattleKV", hybrid=4, balance=True) as (port, pid):
        handoffs(port, pid, 8)
        locality(port, pid)
        recovery(port, pid)
        simultaneous(port, pid)
        recovery(port, pid)
        malformed_tail(port)
        pipeline(port, 8)
        expiry(port, 8)
        print("PASS saturation, close and readmission, concurrent reservations, half-close and TTLs")
    with running_server("RattleKV", hybrid=4, balance=True) as (port, pid), ExitStack() as stack:
        clients = distinct_loops(port, pid, stack)
        snapshots(clients)
        conditional_writes(clients)
        moves(clients)
        deadlines(clients)
        print("PASS cross-loop snapshots, conditional writes, moves and expiration")
