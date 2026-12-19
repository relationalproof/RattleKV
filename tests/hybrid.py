"""Observe actual hybrid handoffs and exercise mixed shared/owner pipelines."""
from contextlib import ExitStack
from owners import current, expiry, handoffs, pipeline, registrations, wait_empty
from shards import (binary_key, conditional_writes, deadlines, distinct_loops,
                    moves, race, snapshots)
from support import bulk, connect, frame, receive, running_server

OK = b"+OK\r\n"


def burst(sock, command, count, reply=OK):
    sock.sendall(command * count)
    assert receive(sock, len(reply) * count) == reply * count


def locality(port, pid):
    wait_empty(pid)
    a, b, c = [binary_key(i, b"locality") for i in (0, 3, 63)]
    one = frame(b"SET", b, b"v")
    both = frame(b"MSET", c, b"v", b, b"v")
    with connect(port) as s:
        burst(s, frame(b"SET", a, b"v"), 8)
        start = current(pid)
        # Same owner, changing masks. Neither these nor a stable mask
        # spanning two owners should qualify. Quiet runs need eight writes.
        burst(s, one + both, 16, OK * 2)
        assert current(pid) == start
        burst(s, frame(b"MSET", a, b"v", b, b"v"), 32)
        assert current(pid) == start
        burst(s, both, 7)
        assert current(pid) == start
        pair = b"*2\r\n" + bulk(b"v") * 2
        burst(s, both * 7 + frame(b"MGET", c, b), 4, OK * 7 + pair)
        assert current(pid) == start
        burst(s, both, 8)
        assert current(pid) != start
        # Switch command type and key order with the same mask. A read
        # must see the final state without blocking on our write guards.
        seq = (both + frame(b"MSETNX", b, b"x", c, b"y") + frame(b"DEL", b, c)
               + frame(b"MSETNX", c, b"v", b, b"v") + frame(b"MGET", b, c))
        burst(s, seq, 32, OK + b":0\r\n:2\r\n:1\r\n" + pair)


def malformed_tail(port):
    a, b, c = [binary_key(i, b"broken") for i in (0, 1, 5)]
    with connect(port) as s:
        burst(s, frame(b"SET", a, b"x"), 8)
        # The eighth write hands off the connection. A bad frame in the
        # tail must release both locks and preserve all previous replies.
        s.sendall(frame(b"MSET", b, b"x", c, b"y") * 9 + b"*0\r\n")
        expected = OK * 9 + b"-ERR Protocol error\r\n"
        assert receive(s, len(expected)) == expected
        assert not s.recv(1)
    with connect(port) as other:
        burst(other, frame(b"MGET", c, b), 1, b"*2\r\n" + bulk(b"y") + bulk(b"x"))


def contention(port, pid):
    wait_empty(pid)
    a, b, c = [binary_key(i, b"pressure") for i in (0, 1, 5)]
    with connect(port) as s, connect(port) as writer:
        burst(s, frame(b"SET", a, b"x"), 8)
        burst(writer, frame(b"SET", c, b"x"), 8)
        separate = registrations(pid)
        assert sorted(separate.values()) == [1, 1, 2, 2], separate
        cmd = frame(b"MSET", b, b"v", c, b"v")
        burst(s, cmd, 4)
        assert registrations(pid) == separate
        # Grow and delete a separate string on just the second shard.
        # Repeated zero-fills hold the lock much longer than tiny SETs.
        # Keep each probe in its own round trip so four writes can never
        # accumulate into an uncontended eight-command handoff.
        scratch = binary_key(5, b"scratch")
        flood = (frame(b"SETRANGE", scratch, b"1048575", b"x") + frame(b"DEL", scratch)) * 128
        replies = b":1048576\r\n:1\r\n" * 128
        for _ in range(8):
            writer.sendall(flood)
            for _ in range(8):
                burst(s, cmd, 4)
            assert receive(writer, len(replies)) == replies
            if sorted(registrations(pid).values()) == [1, 1, 1, 3]:
                return
        raise AssertionError("no handoff on a contended four-command pipeline")


def local_snapshots(clients):
    a, b = binary_key(3), binary_key(63)
    write = frame(b"MSET", a, b"a", b, b"a")
    burst(clients[0], write, 1)
    pair = [b"*2\r\n" + bulk(v) * 2 for v in (b"a", b"b")]
    race(clients, [(write, [OK]), (frame(b"MSET", b, b"b", a, b"b"), [OK]),
                   (frame(b"MGET", a, b), pair), (frame(b"MGET", b, a), pair)])
    burst(clients[0], frame(b"DEL", a, b), 1, b":2\r\n")


if __name__ == "__main__":
    with running_server("RattleKV", hybrid=4) as (port, pid):
        handoffs(port, pid, 8)
        locality(port, pid)
        contention(port, pid)
        malformed_tail(port)
        pipeline(port, 8)
        expiry(port, 8)
        print("PASS quiet and contended handoffs, changing masks, malformed tail, half-close, 8,192 increments and TTLs")
    with running_server("RattleKV", hybrid=4) as (port, pid), ExitStack() as stack:
        clients = distinct_loops(port, pid, stack)
        snapshots(clients)
        conditional_writes(clients)
        moves(clients)
        deadlines(clients)
        local_snapshots(clients)
        print("PASS shared and batched snapshots, conditional writes, moves and deadlines")
