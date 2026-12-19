"""Check lock-aware placement, including real epoll handoffs and cleanup."""
from contextlib import ExitStack

from balance import concurrent_increments, counts
from hybrid import burst, contention, locality, malformed_tail, local_snapshots
from owners import expiry, handoffs, pipeline, wait_empty
from shards import (binary_key, conditional_writes, deadlines, distinct_loops,
                    moves, request, snapshots)
from support import connect, frame, running_server


def write(shards):
    return frame(b"MSET", *(arg for i in shards for arg in (binary_key(i, b"layout"), b"x")))


def overlaps(port, pid):
    wait_empty(pid)
    with ExitStack() as stack:
        def add(group, n):
            sock = stack.enter_context(connect(port))
            burst(sock, write(group), 8)
            return sock, counts(pid, n)

        # Every shard prefers loop zero. Two disjoint groups must separate.
        a, seen = add([0, 4, 8], 1)
        first, = [k for k, v in seen.items() if v]
        b, seen = add([12, 16, 20], 2)
        second, = [k for k, v in seen.items() if v and k != first]
        # A tie between two occupied loops prefers the home loop.
        c, seen = add([0, 12], 3)
        assert seen[first] == 2
        # A stronger match beyond the first key wins even in reverse order.
        d, seen = add([0, 16, 20], 4)
        assert seen[first] == seen[second] == 2
        burst(d, write([20, 16, 0]), 32)
        assert counts(pid, 4) == seen
        # Closing b must preserve d's claim on shard 20.
        b.close()
        assert counts(pid, 3)[second] == 1
        e, seen = add([20], 4)
        assert seen[second] == 2
        # d alone claims shard 16. Closing it must free that bit while
        # e stays on the same loop and keeps shard 20 assigned.
        d.sendall(b"*0\r\n")
        with d.makefile("rb") as stream:
            assert stream.readline() == b"-ERR Protocol error\r\n"
            assert not stream.read(1)
        assert counts(pid, 3)[second] == 1
        f, seen = add([16], 4)
        assert seen[first] == 2 and seen[second] == 1, seen
        f.close()
        e.close()
        assert counts(pid, 2)[second] == 0
        # Reusing shard 20 must now follow the new joint writer on loop 0.
        burst(c, write([0, 20]), 8)
        _, seen = add([20], 3)
        assert seen[first] == 3, seen
        # A cross-owner mask always takes the shared path.
        burst(a, write([0, 1]), 64)
        assert counts(pid, 3) == seen


def transition(port, pid):
    wait_empty(pid)
    with ExitStack() as stack:
        clients = [stack.enter_context(connect(port)) for _ in range(16)]
        key = binary_key(0, b"counter")
        for _ in range(2):
            concurrent_increments(clients, key)
            assert max(counts(pid, 16).values()) == 16
            assert request(clients[0], b"DEL", key) == b":1\r\n"
            # Keep the same 16 clients, but switch to four disjoint
            # masks with a common home. No sockets should stay stranded.
            for i, s in enumerate(clients):
                burst(s, write([4 * (i % 4) + j for j in (0, 16, 32, 48)]), 16)
            assert set(counts(pid, 16).values()) == {4}


if __name__ == "__main__":
    with running_server("RattleKV", hybrid=4, locks=True) as (port, pid):
        handoffs(port, pid, 8)
        locality(port, pid)
        contention(port, pid)
        overlaps(port, pid)
        transition(port, pid)
        malformed_tail(port)
        pipeline(port, 8)
        expiry(port, 8)
        print("PASS overlapping masks, claim cleanup, live transitions, handoffs and TTLs")
    with running_server("RattleKV", hybrid=4, locks=True) as (port, pid), ExitStack() as stack:
        clients = distinct_loops(port, pid, stack)
        snapshots(clients)
        conditional_writes(clients)
        moves(clients)
        deadlines(clients)
        local_snapshots(clients)
        print("PASS shared snapshots, conditional writes, moves and deadlines")
