"""Exercise opposing key orders on connections owned by different epoll loops."""
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from threading import Barrier

from check import read_reply
from support import bulk, connect, frame, receive, running_server

BATCH = 64
REPEATS = 64


def binary_key(index, prefix=b"\x00\xff"):
    # The low six bits of FNV-1a cover all shards in any 64 adjacent suffixes.
    for suffix in range(64):
        key = prefix + bytes([suffix])
        h = 2166136261
        for byte in key:
            h = ((h ^ byte) * 16777619) & 0xffffffff
        if h % 64 == index:
            return key
    raise AssertionError(index)


def request(sock, *args):
    sock.sendall(frame(*args))
    return read_reply(sock)


def distinct_loops(port, pid, stack, loops=4):
    # One descriptor is added to one epoll instance on each successful accept.
    # Keep earlier clients open so descriptor reuse cannot obscure ownership.
    def registrations():
        return {path.name: info.count("tfd:") for path in Path(f"/proc/{pid}/fdinfo").iterdir()
                if "tfd:" in (info := path.read_text())}

    # Wait until each loop has only its listener and the startup probe is gone.
    deadline = time.monotonic() + 5
    while True:
        try:
            before = registrations()
        except FileNotFoundError:  # probe closed between listing and reading
            before = {}
        if len(before) == loops and sum(before.values()) == loops:
            break
        if time.monotonic() >= deadline:
            raise AssertionError(before)
        time.sleep(0.005)
    clients = {}
    for _ in range(128):
        s = stack.enter_context(connect(port))
        assert request(s, b"PING") == b"+PONG\r\n"
        after = registrations()
        owner, = [k for k in after if after[k] > before[k]]
        clients.setdefault(owner, []).append(s)
        before = after
        pairs = [sockets[:2] for sockets in clients.values() if len(sockets) >= 2]
        if len(pairs) >= 2:
            # One reader and one writer on each of two distinct workers.
            return [pairs[0][0], pairs[1][0], pairs[0][1], pairs[1][1]]
    raise AssertionError("unable to exercise two separate epoll loops")


def race(clients, operations):
    gate = Barrier(len(clients), timeout=10)

    def run(sock, wire, valid):
        width = len(valid[0])
        assert all(len(reply) == width for reply in valid)
        for _ in range(REPEATS):
            gate.wait()
            sock.sendall(wire * BATCH)
            data = receive(sock, width * BATCH)
            for i in range(0, len(data), width):
                reply = data[i:i + width]
                assert reply in valid, reply

    with ThreadPoolExecutor(max_workers=len(clients)) as pool:
        tasks = [pool.submit(run, sock, *op) for sock, op in zip(clients, operations, strict=True)]
        for task in tasks:
            task.result()


def snapshots(clients):
    keys = [binary_key(i) for i in (0, 1, 31, 32, 63)] + [binary_key(0, b"collision")]
    values = [b"A", b"B"]

    def write(order, value):
        # A duplicate key must take its last value before any reader sees it.
        return frame(b"mSeT", order[0], b"X", *(arg for k in order for arg in (k, value)))

    assert request(clients[0], b"MSET", *(x for k in keys for x in (k, values[0]))) == b"+OK\r\n"
    expected = [b"*7\r\n" + bulk(v) * 7 for v in values]
    race(clients, [(write(keys, values[0]), [b"+OK\r\n"]),
                   (write(keys[::-1], values[1]), [b"+OK\r\n"]),
                   (frame(b"MGET", *keys, keys[0]), expected),
                   (frame(b"mget", *keys[::-1], keys[-1]), expected)])
    assert request(clients[1], b"DEL", *keys, *keys) == b":6\r\n"


def conditional_writes(clients):
    a, b, c = binary_key(0), binary_key(63), binary_key(0, b"other")
    # Neither writer may see a half-completed operation. Repeated keys
    # count once for DEL and once per occurrence for EXISTS.
    race(clients, [(frame(b"MSETNX", a, b"x", c, b"y", b, b"z", a, b"w"),
                     [b":0\r\n", b":1\r\n"]),
                   (frame(b"DEL", b, c, a, b), [b":0\r\n", b":3\r\n"]),
                   (frame(b"EXISTS", a, c, b, b), [b":0\r\n", b":4\r\n"]),
                   (frame(b"EXISTS", b, a, c), [b":0\r\n", b":3\r\n"])])
    assert request(clients[0], b"DEL", a, b, c) in (b":0\r\n", b":3\r\n")


def moves(clients):
    a, b = binary_key(0), binary_key(63)
    assert request(clients[0], b"SADD", a, b"x") == b":1\r\n"
    outcomes = [b":0\r\n", b":1\r\n"]
    race(clients, [(frame(b"SMOVE", a, b, b"x"), outcomes),
                   (frame(b"SMOVE", b, a, b"x"), outcomes),
                   (frame(b"EXISTS", a, b), [b":1\r\n"]),
                   (frame(b"SINTERCARD", b"2", b, a, b"LIMIT", b"10"), [b":0\r\n"])])
    # There is always one member across both sets, even while it moves.
    race(clients, [(frame(b"SMOVE", a, b, b"x"), outcomes),
                   (frame(b"SMOVE", b, a, b"x"), outcomes),
                   (frame(b"SUNION", b, a), [b"*1\r\n" + bulk(b"x")]),
                   (frame(b"SINTER", a, b), [b"*0\r\n"])])
    assert request(clients[1], b"DEL", a, b) == b":1\r\n"


def deadlines(clients):
    a, b = binary_key(0), binary_key(63)
    s, other = clients[:2]
    deadline = str(time.time_ns() // 1000000 + 60000).encode()
    assert request(s, b"SET", a, b"v", b"PXAT", deadline) == b"+OK\r\n"
    assert request(other, b"MSETNX", b, b"new", a, b"fail") == b":0\r\n"
    assert request(s, b"SADD", b, b"x") == b":1\r\n"
    assert request(other, b"PEXPIREAT", b, deadline) == b":1\r\n"
    assert request(s, b"SUNIONSTORE", b, b, a).startswith(b"-WRONGTYPE ")
    assert request(other, b"SMOVE", b, a, b"x").startswith(b"-WRONGTYPE ")
    assert request(s, b"SDIFF", b, binary_key(32)) == b"*1\r\n" + bulk(b"x")
    assert request(s, b"PEXPIRETIME", b) == b":" + deadline + b"\r\n"
    assert request(other, b"PEXPIRETIME", a) == b":" + deadline + b"\r\n"
    assert request(s, b"MGET", b, a) == b"*2\r\n$-1\r\n" + bulk(b"v")
    assert request(other, b"MSET", b, b"w", a, b"x") == b"+OK\r\n"
    assert request(s, b"PTTL", a) == b":-1\r\n"
    assert request(s, b"PTTL", b) == b":-1\r\n"
    assert request(s, b"DEL", a, b) == b":2\r\n"
    for key in (a, b):
        assert request(s, b"SADD", key, b"m") == b":1\r\n"
        assert request(s, b"PEXPIREAT", key, deadline) == b":1\r\n"
    assert request(other, b"SINTERSTORE", a, b, a, a) == b":1\r\n"
    assert request(s, b"PTTL", a) == b":-1\r\n"
    assert request(other, b"PEXPIRETIME", b) == b":" + deadline + b"\r\n"
    assert request(s, b"PEXPIRE", b, b"100") == b":1\r\n"
    time.sleep(0.2)
    assert request(other, b"EXISTS", a, b, a) == b":2\r\n"
    assert request(other, b"SINTERCARD", b"2", b, a) == b":0\r\n"


if __name__ == "__main__":
    with running_server("RattleKV", workers=4) as (port, pid), ExitStack() as stack:
        clients = distinct_loops(port, pid, stack)
        snapshots(clients)
        print("PASS opposing MSET orders and 8,192 cross-worker snapshots")
        conditional_writes(clients)
        print("PASS MSETNX and DEL races with 8,192 EXISTS snapshots")
        moves(clients)
        print("PASS opposing SMOVE orders and 16,384 EXISTS and set algebra observations")
        deadlines(clients)
        print("PASS cross-worker TTLs, failed writes, aliases and expiry")
