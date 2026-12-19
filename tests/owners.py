"""Check live socket migration, ordering and cross-partition atomicity."""
import socket
import time
from contextlib import ExitStack
from pathlib import Path

from shards import (binary_key, conditional_writes, deadlines, distinct_loops,
                    moves, request, snapshots)
from support import bulk, connect, frame, receive, running_server


def registrations(pid):
    return {p.name: info.count("tfd:") for p in Path(f"/proc/{pid}/fdinfo").iterdir()
            if "tfd:" in (info := p.read_text())}


def current(pid):
    # Exactly one listener per epoll and a single connected client.
    seen = registrations(pid)
    assert sorted(seen.values()) == [1, 1, 1, 2], seen
    return next(loop for loop, count in seen.items() if count == 2)


def wait_empty(pid):
    deadline = time.monotonic() + 5
    while True:
        try:
            if sorted(registrations(pid).values()) == [1] * 4:
                break
        except FileNotFoundError:  # startup probe or previous test connection closing
            pass
        assert time.monotonic() < deadline
        time.sleep(0.005)


def handoffs(port, pid, threshold):
    wait_empty(pid)
    with connect(port) as s:
        assert request(s, b"PING") == b"+PONG\r\n"
        locations = {}
        for turn in range(8):
            target = turn % 4
            key = binary_key(target, b"location")
            before = current(pid)
            count = (turn // 4) * (2 * threshold if threshold > 1 else 1)
            if threshold > 1:
                # Separate round trips cannot trigger a burst handoff.
                for _ in range(threshold):
                    count += 1
                    assert request(s, b"INCR", key) == b":%d\r\n" % count
                    assert current(pid) == before
            s.sendall(frame(b"INCR", key) * threshold)
            replies = b"".join(b":%d\r\n" % (count + i + 1) for i in range(threshold))
            assert receive(s, len(replies)) == replies
            after = current(pid)
            if turn:
                assert after != before
            assert locations.setdefault(target, after) == after
            # Reading another partition must not move the connection.
            assert request(s, b"GET", binary_key((target + 1) % 4, b"missing")) == b"$-1\r\n"
            assert current(pid) == after
        assert len(set(locations.values())) == 4


def pipeline(port, threshold):
    keys = [binary_key(i, b"pipeline") for i in range(4)]
    wire = bytearray()
    expected = bytearray()
    # Alternate owners at every eligible command, carry earlier replies
    # through each move, and cross both input and output batch boundaries.
    for i in range(8192):
        key = keys[(i // threshold) % 4]
        wire.extend(frame(b"INCR", key))
        count = i // (threshold * 4) * threshold + i % threshold + 1
        expected.extend(b":%d\r\n" % count)
        if i % 512 == 0:
            data = i.to_bytes(2, "little") * 2048
            wire.extend(frame(b"ECHO", data))
            expected.extend(bulk(data))
    wire.extend(frame(b"MGET", *keys))
    expected.extend(b"*4\r\n" + bulk(b"2048") * 4)
    with connect(port) as s:
        s.sendall(wire)
        s.shutdown(socket.SHUT_WR)
        assert receive(s, len(expected)) == expected
        assert not s.recv(1)


def expiry(port, threshold=4):
    # Schedule on one loop, migrate, then close. A future wakeup still
    # belongs to the scheduling loop, and overwriting must cancel the timer.
    a, b, c = [binary_key(i, b"expiry") for i in range(3)]
    with connect(port) as s:
        s.sendall(frame(b"SET", a, b"a") * threshold)
        assert receive(s, 5 * threshold) == b"+OK\r\n" * threshold
        assert request(s, b"SET", b, b"b", b"PX", b"150") == b"+OK\r\n"
        assert request(s, b"SET", a, b"v", b"PX", b"150") == b"+OK\r\n"
        s.sendall(frame(b"SET", c, b"c") * threshold)
        assert receive(s, 5 * threshold) == b"+OK\r\n" * threshold
        assert request(s, b"MSET", a, b"new", c, b"ok") == b"+OK\r\n"
    time.sleep(0.25)
    with connect(port) as s:
        assert request(s, b"MGET", a, b, c) == b"*3\r\n" + bulk(b"new") + b"$-1\r\n" + bulk(b"ok")


if __name__ == "__main__":
    for threshold in [1, 4]:
        with running_server("RattleKV", owners=4, owner_streak=threshold) as (port, pid):
            handoffs(port, pid, threshold)
            pipeline(port, threshold)
            expiry(port)
            print(f"PASS streak {threshold}, four epoll owners, 8,192 increments, half-close and TTLs")
        with running_server("RattleKV", owners=4, owner_streak=threshold) as (port, pid), ExitStack() as stack:
            clients = distinct_loops(port, pid, stack)
            snapshots(clients)
            conditional_writes(clients)
            moves(clients)
            deadlines(clients)
            print(f"PASS streak {threshold}, cross-owner snapshots, conditional writes, moves and deadlines")
