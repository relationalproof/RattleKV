"""Compare RESP2 bytes from the same seeded command stream and check framing."""
import argparse
import random
import select
import socket
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from threading import Barrier
from expiry_bench import backlog
from hashes import hash_commands, hash_pairs, mixed_hashes
from lists import list_commands, mixed_lists, pop_commands
from sets import (UNORDERED, algebra_commands, cardinality_commands, member_set,
                  mixed_sets, move_commands, set_commands)
from support import REDIS, bulk, connect, frame, receive, running_server, server


def commands():
    rng = random.Random(723)
    keys = [b"", b"a\r\n", b"\0\xff"] + [rng.randbytes(7) for _ in range(80)]
    yield from [(b"TYPE",), (b"TYPE", b"key", b"extra"), (b"type", b"\0type"),
                (b"SET", b"\0type", b""), (b"tYpE", b"\0type"),
                (b"EXPIRE", b"\0type", b"0"), (b"TYPE", b"\0type"),
                (b"INCR", b"\0type"), (b"TYPE", b"\0type"), (b"DEL", b"\0type")]
    yield from [(b"PING",), (b"ping", b""), (b"ECHO", b"\r\n\0\xff"),
                (b"get",), (b"set", b"k"), (b"DEL",), (b"PING", b"a", b"b"),
                (b"ECHO",), (b"SET", b"", b""), (b"GET", b""),
                (b"SET", b"k", b"x"), (b"DEL", b"k", b"k"),
                (b"CONFIG", b"GET", b"save"), (b"CONFIG", b"GET", b"appendonly")]
    yield from [(b"MGET",), (b"mget", b"missing", b"", b"missing"),
                (b"mSeT", b"dup", b"a", b"dup", b"last", b"\xff", b"\x00\r\n"),
                (b"MGET", b"dup", b"\xff", b"missing", b"dup"),
                (b"MSET", b"dup", b"leak", b"lonely"), (b"GET", b"dup")]
    yield from [(b"EXISTS",), (b"EXISTS", b"absent"), (b"SET", b"\xff\x00", b""),
                (b"exIsts", b"\xff\x00", b"dup", b"absent", b"dup"),
                (b"EXISTS", *([b"dup"] * 31)), (b"DEL", b"\xff\x00"),
                (b"EXISTS", b"\xff\x00")]
    for power in range(7):
        for delta in (-1, 0, 1):
            yield (b"ECHO", b"x" * (10 ** power + delta))
    for mask in range(8):
        def mixed(verb):
            return bytes(c | (32 if mask & (1 << i) else 0) for i, c in enumerate(verb))

        yield (mixed(b"SET"), b"case", bytes([mask]))
        yield (mixed(b"GET"), b"case")
    yield (b"DEL", b"case")
    # Alternate payloads around the short-reply cutoff. Include a preceding
    # reply in the same array so a bad output offset cannot go unnoticed.
    for size in (0, 1, 9, 10, 99, 100, 127, 128, 129, 130, 1024, 128, 0):
        value = (b"\xff\0\r\n" * 256)[:size]
        yield (b"SET", b"bulk", value)
        yield (b"gEt", b"bulk")
        yield (b"MGET", b"missing-bulk", b"bulk", b"bulk")
        yield (b"HSET", b"bulk-hash", b"f", value)
        yield (b"HMGET", b"bulk-hash", b"f", b"other", b"f")
    yield (b"DEL", b"bulk", b"bulk-hash")
    # Exercise both buffer reuse and release on overwrite, plus unrelated keys.
    yield (b"SET", b"neighbor", b"\0\xff")
    for data in (b"x" * 8192, b"\0" * 4096, b"\xff", b"", b"\0\r\n"):
        yield (b"SET", b"row", data)
        yield (b"MGET", b"neighbor", b"row")
    yield (b"DEL", b"row")
    yield (b"MGET", b"row", b"neighbor")
    yield from [(b"TTL",), (b"TTL", b"x", b"extra"), (b"EXPIRE",), (b"EXPIRE", b"x"),
                (b"ttl", b"timed"), (b"EXPIRE", b"timed", b"1")]
    for seconds in (b"0", b"-1", b"01", b"+3", b"3\x00", b"9223372036854775808",
                    b"9223372036854775807", b"9223372036854775", b"-9223372036854776",
                    b"-9223372036854775"):
        yield (b"SET", b"timed", b"old")
        yield (b"exPire", b"timed", seconds)
        yield (b"TTL", b"timed")
        yield (b"GET", b"timed")
    for options in [(b"nx",), (b"xx",), (b"GT",), (b"LT",), (b"xx", b"gt"),
                    (b"lt", b"xx"), (b"nx", b"gt"), (b"nx", b"xx"), (b"lt", b"nx"),
                    (b"gt", b"lt"), (b"GT", b"gt"), (b"wrong",), (b"\r\nx\x00y",),
                    (b"nx\0foo",), (b"",)]:
        yield (b"SET", b"temp", b"v")
        yield (b"EXPIRE", b"temp", b"100", *options)
        yield (b"TTL", b"temp")
        yield (b"EXPIRE", b"temp", b"200")
        for seconds in (b"400", b"60", b"bad", b"0"):
            yield (b"EXPIRE", b"temp", seconds, *options)
            yield (b"TTL", b"temp")
        yield (b"DEL", b"temp")
    for options in [(b"NX",), (b"XX",), (b"nx", b"NX"), (b"XX", b"xx"),
                    (b"NX", b"XX"), (b"xx", b"nx"), (b"bad",), (b"NX", b"bad")]:
        yield (b"DEL", b"cond")
        for value in (b"", b"v", b"\x00\xff"):
            yield (b"SET", b"cond", value, *options)
            yield (b"GET", b"cond")
        yield (b"SET", b"cond", b"old")
        yield (b"SET", b"cond", b"new", *options)
        yield (b"GET", b"cond")
    for command in (b"incr", b"DeCr"):
        yield (command,)
        yield (command, b"counter", b"extra")
        yield (b"DEL", b"counter")
        yield (command, b"counter")
        yield (b"GET", b"counter")
        for value in (b"0", b"1", b"-1", b"", b" 1", b"1 ", b"01", b"-0", b"+1",
                      b"1.0", b"1\x00", b"\xff", b"-", b"-01", b"9" * 100,
                      b"-9223372036854775809", b"9223372036854775808",
                      b"-9223372036854775808", b"9223372036854775807",
                      b"-9223372036854775807", b"9223372036854775806"):
            yield (b"SET", b"counter", value)
            yield (command, b"counter")
            yield (b"GET", b"counter")
    for cmd in (b"incrby", b"DECRBY"):
        key = b"counter-by"
        yield (cmd, key)
        yield (cmd, key, b"0", b"extra")
        for initial in (None, b"-1", b"1", b"bad", b"-9223372036854775808", b"9223372036854775807"):
            for step in (b"-9223372036854775808", b"9223372036854775807", b"9223372036854775808",
                         b"bad", b"-0", b"01", b"0", b"2", b"-2"):
                yield (b"DEL", key)
                if initial is not None:
                    yield (b"SET", key, initial, b"EXAT", b"4102444800")
                yield (cmd, key, step)
                yield (b"GET", key)
                yield (b"EXPIRETIME", key)
    yield from [(b"SETNX",), (b"SETNX", b"a", b"b", b"c", b"d"),
                (b"setnx", b"taken", b"\x00"), (b"EXPIREAT", b"taken", b"4102444800"),
                (b"SETNX", b"taken", b"new"), (b"msetnx", b"free", b"x", b"taken", b"y"),
                (b"EXPIRETIME", b"taken"), (b"MGET", b"free", b"taken"),
                (b"MSETNX", b"free", b"x", b"free", b"last"), (b"GET", b"free")]
    for n in range(32):
        yield (b"MSETNX", *[b"pair:%d:%d" % (n, i) for i in range(n)])
    # Check every supported argument count, including the odd tails.
    for n in range(32):
        yield (b"MSET", *[str(i).encode() for i in range(n)])
        yield (b"MGET", *[str(i).encode() for i in range(31)])
    for _ in range(5000):
        key = rng.choice(keys)
        yield rng.choice([(b"sEt", key, rng.randbytes(rng.randrange(200))),
                          (b"GET", key), (b"DEL", key, rng.choice(keys))])
    for _ in range(1000):
        batch = rng.choices(keys, k=rng.randint(1, 15))
        pairs = [part for key in batch for part in (key, rng.randbytes(rng.randrange(65)))]
        yield (b"MSET", *pairs)
        yield (b"MGET", *reversed(batch), b"unknown", *batch)
    for key in keys:
        yield (b"GET", key)


def byte_ranges():
    key = b"grow\xff"
    yield (b"APPEND", key)
    yield (b"SETRANGE", key, b"0")
    for initial in (None, b"", b"1234", b"a\x00\xff"):
        for offset in (b"-1", b"-0", b"1", b"0", b"5", b"01", b"9223372036854775807"):
            for suffix in (b"", b"\x00\xff", b"abc"):
                yield (b"DEL", key)
                if initial is not None:
                    yield (b"SET", key, initial, b"EXAT", b"4102444800")
                yield (b"setrange", key, offset, suffix)
                yield (b"GET", key)
                yield (b"append", key, suffix)
                yield (b"GET", key)
                yield (b"EXPIRETIME", key)

    key = b"range"
    yield (b"STRLEN",)
    yield (b"STRLEN", key, b"x")
    positions = [b"-9223372036854775808", b"-99", b"-5", b"-3", b"-1", b"0", b"1",
                 b"4", b"5", b"99", b"9223372036854775807", b"01", b"-0", b"bad"]
    for value in (None, b"", b"a\x00\xff\r\n", b"12345"):
        if value is not None:
            yield (b"SET", key, value)
        yield (b"strlen", key)
        for command in (b"GETRANGE", b"substr"):
            yield (command, key)
            for first in positions:
                for last in positions:
                    yield (command, key, first, last)


def string_options():
    key = b"swap\x00"
    for cmd, duration in [(b"setex", b"120"), (b"PSETEX", b"120000")]:
        yield (cmd, key, b"1")
        yield (cmd, key, b"1", b"v", b"extra")
        yield (b"GETDEL", key)
        yield (b"GETSET", key, b"first")
        yield (cmd, key, duration, b"\xff")
        for invalid in (b"-1", b"0", b"01", b"9223372036854775807", b"bad"):
            yield (cmd, key, invalid, b"wrong")
            yield (b"TTL", key)
            yield (b"GET", key)
        yield (b"GETSET", key)
        yield (b"gEtSeT", key, b"renewed")
        yield (b"PTTL", key)
        yield (cmd, key, duration, b"")
        yield (b"GETDEL", key, b"extra")
        yield (b"getdel", key)
        yield (b"PTTL", key)

    key = b"options\x00"
    yield (b"GETEX",)
    common = [(b"EX",), (b"PX", b"0"), (b"PX", b"9223372036854775807"),
              (b"EX", b"-1"), (b"EX", b"01"), (b"EX", b"bad", b"EX", b"300"),
              (b"EX", b"10", b"PX", b"20"), (b"EXAT", b"1"),
              (b"EXAT", b"4102444800"), (b"PXAT", b"4102444800123"),
              (b"PX", b"60000"), (b"EX", b"60"), (b"EXAT", b"0"), (b"???",)]
    for prefix, extra in [
        ((b"GETEX", key), [(), (b"PERSIST",), (b"persist", b"PERSIST"),
                           (b"PERSIST", b"EX", b"3"), (b"KEEPTTL",), (b"GET",)]),
        ((b"sEt", key, b"\xff\x00"), [
            (b"nx", b"get", b"ex", b"30"), (b"xx", b"px", b"60000", b"GET"),
            (b"KEEPTTL", b"GET", b"XX"), (b"get", b"get"), (b"GET", b"PX", b"0"),
            (b"GET", b"NX", b"XX"), (b"NX", b"EX", b"bad"), (b"EX", b"1", b"KEEPTTL"),
            (b"KEEPTTL", b"px", b"2"), (b"NX\x00abc", b"GET"), (b"PERSIST",)])]:
        for opts in common + extra:
            for existing in (False, True):
                yield (b"DEL", key)
                if existing:
                    yield (b"SET", key, b"old", b"EX", b"120")
                yield prefix + opts
                yield (b"GET", key)
                # Use exact absolute queries only for non-relative deadlines.
                if b"EXAT" in opts or b"PXAT" in opts:
                    if opts[-1] != b"0":
                        yield (b"PEXPIRETIME", key)
                else:
                    yield (b"TTL", key)
    yield (b"DEL", key)


def option_lookups():
    # Keep the deadline exact across both servers. Check state after
    # failed conditions, malformed durations and old-value replies.
    key = b"option:lookup\0\xff"
    old, new = b"old\0\r\n" * 30, b"new\xff"
    for create in [None, (b"SET", key, old), (b"SET", key, b""),
                   (b"HSET", key, b"f", old), (b"SADD", key, old), (b"LPUSH", key, old)]:
        for request in [
            (b"GETEX", key), (b"GETEX", key, b"PX", b"bad"),
            (b"GETEX", key, b"PXAT", b"1"), (b"GETEX", key, b"PERSIST"),
            (b"GETSET", key, new), (b"SET", key, new, b"GET"),
            (b"SET", key, new, b"GET", b"XX", b"KEEPTTL"),
            (b"SET", key, new, b"GET", b"NX", b"PXAT", b"4102444800999"),
            (b"SET", key, new, b"GET", b"XX", b"PX", b"bad"),
            (b"SET", key, new, b"NX"), (b"SET", key, new, b"XX"),
            (b"SET", key, new, b"KEEPTTL"), (b"SET", key, new, b"PXAT", b"4102444800999"),
        ]:
            yield (b"DEL", key)
            if create:
                yield create
                yield (b"PEXPIREAT", key, b"4102444800123")
            yield request
            yield (b"TYPE", key)
            yield (b"GET", key)
            yield (b"PEXPIRETIME", key)
            if create and create[0] == b"HSET":
                yield (b"HGET", key, b"f")
            if create and create[0] == b"SADD":
                yield (b"SISMEMBER", key, old)
            if create and create[0] == b"LPUSH":
                yield (b"LINDEX", key, b"0")
    yield (b"DEL", key)


def deadline_commands():
    key = b"timer\0\xff"
    for cmd in (b"PTTL", b"EXPIRETIME", b"PEXPIRETIME", b"PERSIST"):
        yield (cmd,)
        yield (cmd, key, b"x")
        yield (cmd, key)
        yield (b"SET", key, b"data")
        yield (cmd, key)
        yield (b"DEL", key)
    for cmd in (b"PEXPIRE", b"expireat", b"PEXPIREAT"):
        yield (cmd, key)
        for value in (b"+1", b"-1", b"0", b"9223372036854775807", b"9223372036854775808"):
            yield (b"SET", key, b"data")
            yield (cmd, key, value)
            yield (b"GET", key)
            yield (b"PERSIST", key)
    yield (b"SET", key, b"data")
    yield (b"EXPIREAT", key, b"4102444800", b"NX")
    for value in (b"4102444800499", b"4102444800500", b"4102444800500"):
        yield (b"pexpireat", key, value, b"XX", b"GT")
        yield (b"pexpiretime", key)
        yield (b"expiretime", key)
    yield (b"PEXPIRE", key, b"120000", b"XX", b"LT")
    yield (b"TTL", key)
    yield (b"persist", key)
    yield (b"PERSIST", key)
    yield (b"PTTL", key)
    yield (b"GET", key)


def mixed_commands():
    # A small shared key space makes successive operations interact. Compare
    # state via GET and conditional expiry without comparing ticking clocks.
    rng = random.Random(1701)
    keys = [b"mix:" + rng.randbytes(5) for _ in range(8)]
    for _ in range(4096):
        key, other = rng.choices(keys, k=2)
        value = rng.choice([b"-1", b"0", b"3", b"+1", b"9223372036854775807",
                            b"-9223372036854775808", b"\x00\xff"])
        yield rng.choice([
            (b"SET", key, value, b"NX"), (b"SET", key, value, b"XX"),
            (b"DEL", key, other, key), (b"EXISTS", key, other, key),
            (b"INCR", key), (b"DECR", key), (b"GET", key),
            (b"MSET", key, value, other, b"7"), (b"MGET", other, key, other),
            (b"EXPIRE", key, b"3600"), (b"EXPIRE", key, b"0", b"XX"),
            (b"EXPIRE", key, b"0", b"NX"), (b"EXPIRE", key, b"bad"),
        ])
    yield (b"MGET", *keys)
    yield (b"DEL", *keys)


def mixed_strings():
    rng = random.Random(2302)
    keys = [b"str:" + rng.randbytes(3) for _ in range(8)]
    for _ in range(2048):
        key, other = rng.choices(keys, k=2)
        value = rng.choice([b"", b"1", b"-3", b"42", b"\xff\x00", rng.randbytes(8)])
        start, end = [str(rng.randint(-16, 16)).encode() for _ in range(2)]
        yield rng.choice([
            (b"SETRANGE", key, start, value), (b"APPEND", key, value),
            (b"INCRBY", key, value), (b"DECRBY", key, value),
            (b"GETDEL", key), (b"GETSET", key, value),
            (b"SETNX", key, value), (b"MSETNX", key, value, other, b"4"),
            (b"SET", key, value, b"PXAT", b"4102444800123"),
            (b"SETEX", key, b"600", value), (b"PSETEX", key, b"600000", value),
            (b"GETRANGE", key, start, end), (b"STRLEN", key),
        ])
        yield (b"MGET", key, other)
    yield (b"DEL", *keys)


def collection_counts():
    h, s, q = b"count:h", b"count:s", b"count:q"
    names = [bytes([i]) for i in range(30)]
    # Every attainable count, including zero on the repeated request.
    for n in range(1, 31):
        yield (b"DEL", h, s)
        if n <= 15:
            pairs = [arg for name in names[:n] for arg in (name, b"v")]
            yield (b"HSET", h, *pairs)
            yield (b"HSET", h, *pairs)
        yield (b"SADD", s, *names[:n])
        yield (b"SADD", s, *names[:n])
        yield (b"SREM", s, *names[:n])
        yield (b"SREM", s, *names[:n])
    # Cross decimal boundaries on both ends in a pipeline.
    for start, other in [(b"LPUSH", b"RPUSH"), (b"RPUSH", b"LPUSH")]:
        yield (b"DEL", q)
        length = 0
        for target in (9, 10, 11, 99, 100, 101, 999, 1000, 1001, 9999, 10000, 10001):
            while length < target:
                step = min(target - length, len(names))
                yield (start if target % 2 else other, q, *names[:step])
                length += step
    yield (b"DEL", h, s, q)


def check_stream(port, requests):
    with connect(port) as s:
        # Drain large ECHO replies before sending another large request.
        # Otherwise both sides can block on their respective send buffers.
        wire = bytearray()
        pending = 0
        for args in requests:
            request = frame(*args)
            if pending and (pending == 100 or len(wire) + len(request) > 65536):
                s.sendall(wire)
                for _ in range(pending):
                    yield read_reply(s)
                wire.clear()
                pending = 0
            wire.extend(request)
            pending += 1
        if pending:
            s.sendall(wire)
            for _ in range(pending):
                yield read_reply(s)


def read_reply(s):
    line = bytearray()
    while not line.endswith(b"\r\n"):
        line += receive(s, 1)
        if len(line) > 4096:
            raise ValueError("long header")
    if line.startswith(b"$") and line != b"$-1\r\n":
        line.extend(receive(s, int(line[1:]) + 2))
    if line.startswith(b"*"):
        for _ in range(int(line[1:])):
            line.extend(read_reply(s))
    return bytes(line)


def peer(port, i):
    key = str(i).encode()
    value = b"abc\r\n\0\xff" * 20000
    with connect(port) as s:
        req = frame(b"SET", key, value)
        for b in req[:30]:
            s.sendall(bytes([b]))
        s.sendall(req[30:] + frame(b"GET", key) * 2)
        expected = b"+OK\r\n" + bulk(value) * 2
        assert receive(s, len(expected)) == expected
    with connect(port) as s:
        s.sendall(frame(b"GET", key))
        assert read_reply(s) == bulk(value)


def backpressure(port):
    # Queue more than a socket send buffer. Half-close while replies are
    # pending and verify both the resume offset and order across writes.
    key = b"large"
    value = bytes(range(256)) * 1024
    with connect(port) as slow, connect(port) as other:
        slow.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 65536)
        slow.sendall(frame(b"SET", key, value))
        assert read_reply(slow) == b"+OK\r\n"
        slow.sendall(frame(b"GET", key) * 80 + frame(b"PING"))
        slow.shutdown(socket.SHUT_WR)
        assert slow.recv(1, socket.MSG_PEEK) == b"$"
        other.sendall(frame(b"ECHO", b"alive"))
        assert read_reply(other) == bulk(b"alive")
        for _ in range(80):
            assert read_reply(slow) == bulk(value)
        assert read_reply(slow) == b"+PONG\r\n"
        assert slow.recv(1) == b""

    # Disconnect with unread replies, then exercise descriptor reuse.
    with connect(port) as s:
        s.sendall(frame(b"GET", key) * 80)
        assert s.recv(1) == b"$"
    for i in range(20):
        with connect(port) as fresh:
            token = bytes([i])
            fresh.sendall(frame(b"PING", token))
            assert read_reply(fresh) == bulk(token)


def multikey(port):
    write = frame(b"MSET", b"a", b"new", b"b", b"new")
    read = frame(b"MGET", b"a", b"b")
    with connect(port) as writer, connect(port) as reader:
        writer.sendall(frame(b"MSET", b"a", b"old", b"b", b"old"))
        assert read_reply(writer) == b"+OK\r\n"
        # Force a partial request on a separate turn by draining the PING.
        writer.sendall(frame(b"PING") + write[:-1])
        assert read_reply(writer) == b"+PONG\r\n"
        reader.sendall(read)
        assert read_reply(reader) == b"*2\r\n" + bulk(b"old") * 2
        writer.sendall(write[-1:] + read)
        assert read_reply(writer) == b"+OK\r\n"
        assert read_reply(writer) == b"*2\r\n" + bulk(b"new") * 2

        # Cross both the 64 KiB dispatch threshold and a socket buffer.
        value = bytes(range(256)) * 1024
        reader.sendall(frame(b"SET", b"big", value))
        assert read_reply(reader) == b"+OK\r\n"
        reader.sendall(frame(b"MGET", *([b"big"] * 31)) + frame(b"PING") + read[:5])
        assert read_reply(reader) == b"*31\r\n" + bulk(value) * 31
        assert read_reply(reader) == b"+PONG\r\n"
        reader.sendall(read[5:])
        assert read_reply(reader) == b"*2\r\n" + bulk(b"new") * 2


def concurrent_pairs(port, *, fields=False):
    # Each update writes one version twice. Readers must see both together.
    write = (b"HSET", b"versions") if fields else (b"MSET",)
    read = (b"HMGET", b"versions") if fields else (b"MGET",)
    updated = b":0\r\n" if fields else b"+OK\r\n"
    keys = (b"left", b"right")
    gate = Barrier(4, timeout=5)
    with connect(port) as s:
        s.sendall(frame(*write, keys[0], b"init", keys[1], b"init"))
        assert read_reply(s) == (b":2\r\n" if fields else updated)

    def worker(i):
        with connect(port) as s:
            gate.wait()
            for batch in range(16):
                if i < 2:
                    versions = [bytes([i, batch, j, 0xff]) for j in range(128)]
                    s.sendall(b"".join(frame(*write, keys[0], v, keys[1], v) for v in versions))
                    assert receive(s, len(updated) * 128) == updated * 128
                else:
                    s.sendall(frame(*read, *keys) * 128)
                    replies = receive(s, 24 * 128)
                    for offset in range(0, len(replies), 24):
                        v = replies[offset + 8:offset + 12]
                        assert replies[offset:offset + 24] == b"*2\r\n" + bulk(v) * 2

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(worker, range(4)))


def concurrent_lists(port):
    key = b"concurrent:list"
    gate = Barrier(8, timeout=10)

    def tokens(i, j):
        return [bytes([i, j, k, 255]) for k in range(3)]

    def worker(i):
        with connect(port) as s:
            gate.wait()
            s.sendall(b"".join(frame(b"LPUSH", key, *tokens(i, j)) for j in range(128)))
            lengths = [int(read_reply(s)[1:]) for _ in range(128)]
            gate.wait()
            s.sendall(frame(b"RPOP", key, b"3") * 128)
            return lengths, [read_reply(s) for _ in range(128)]

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(worker, range(8)))
    assert sorted(n for lengths, _ in results for n in lengths) == list(range(3, 3073, 3))
    # Each counted pop must return all three elements of one LPUSH, in
    # argument order. Every producer's binary token must appear once.
    expected = [b"*3\r\n" + b"".join(map(bulk, tokens(i, j))) for i in range(8) for j in range(128)]
    assert sorted(r for _, replies in results for r in replies) == sorted(expected)
    assert list(check_stream(port, [(b"TYPE", key)])) == [b"+none\r\n"]


def list_array_framing(port):
    # A missing or doubled CRLF must not be hidden by parsing replies
    # separately. Check the exact stream through the final PONG.
    key = b"array:framing"
    sizes = (0, 1, 9, 10, 99, 100, 127, 128, 129)
    values = [(b"\x00\r\n\xff" * 33)[:sizes[i % len(sizes)]] for i in range(513)]

    def array(items):
        return b"*%d\r\n" % len(items) + b"".join(map(bulk, items))

    # Exercise decimal carries in the longer bulk headers on both ends.
    for i, size in enumerate((999, 1000, 9999, 10000, 99999, 100000)):
        values[48 + i] = bytes([i]) * size
        values[-49 - i] = bytes([255 - i]) * size
    with connect(port) as sock:
        for pop in (b"LPOP", b"RPOP"):
            for start in range(0, len(values), 16):
                batch = values[start:start + 16]
                sock.sendall(frame(b"RPUSH", key, *batch))
                assert read_reply(sock) == b":%d\r\n" % (start + len(batch))
            remaining = values[:]
            requests, replies = [], []
            for n in (0, 1, 9, 10, 99, 100, 1000):
                requests.append(frame(b"LRANGE", key, b"0" if n else b"513", str(n - 1).encode()))
                replies.append(array(remaining[:n]))
                requests.append(frame(pop, key, str(n).encode()))
                if pop == b"LPOP":
                    replies.append(array(remaining[:n]))
                    remaining = remaining[n:]
                else:
                    replies.append(array(remaining[::-1][:n]))
                    remaining = remaining[:max(0, len(remaining) - n)]
            sock.sendall(b"".join(requests) + frame(b"PING"))
            expected = b"".join(replies) + b"+PONG\r\n"
            assert receive(sock, len(expected)) == expected


def large_list(port):
    key = b"large:list"
    values = [bytes([i]) * (256 * 1024) for i in range(6)]
    with connect(port) as s:
        for i, value in enumerate(values, 1):
            s.sendall(frame(b"RPUSH", key, value))
            assert read_reply(s) == b":%d\r\n" % i
        s.sendall(frame(b"LRANGE", key, b"0", b"-1") + frame(b"RPOP", key, b"9") + frame(b"PING"))
        assert read_reply(s) == b"*6\r\n" + b"".join(map(bulk, values))
        assert read_reply(s) == b"*6\r\n" + b"".join(map(bulk, reversed(values)))
        assert read_reply(s) == b"+PONG\r\n"


def deep_pipeline(port, depth):
    # Unlike redis-benchmark, change every payload and validate every
    # reply. At depth 512 both request and reply batches cross 64 KiB.
    rng = random.Random(depth)
    with connect(port) as s:
        for _ in range(8192 // depth):
            items = [(rng.randbytes(16), rng.randbytes(256)) for _ in range(depth)]
            s.sendall(b"".join(frame(b"SET", k, v) for k, v in items))
            assert receive(s, 5 * depth) == b"+OK\r\n" * depth
            rng.shuffle(items)
            s.sendall(b"".join(frame(b"GET", k) for k, _ in items))
            expected = b"".join(bulk(v) for _, v in items)
            assert receive(s, len(expected)) == expected


def boundaries(port):
    key = b"max-value"
    limit = b"-ERR string exceeds maximum allowed size (proto-max-bulk-len)\r\n"
    commands = [(b"SETRANGE", key, b"1048575", b"z"), (b"APPEND", key, b"x"),
                (b"SETRANGE", key, b"1048575", b"xy"), (b"STRLEN", key),
                (b"GETRANGE", key, b"-2", b"-1"), (b"DEL", key)]
    assert list(check_stream(port, commands)) == [
        b":1048576\r\n", limit, limit, b":1048576\r\n", bulk(b"\0z"), b":1\r\n"]
    # A frame ending exactly at the byte limit must not consume the next one.
    size = 1048576 - len(b"*2\r\n$4\r\nECHO\r\n$0000000\r\n\r\n")
    data = b"x" * size
    wire = frame(b"ECHO", data)
    assert len(wire) == 1048576
    with connect(port) as s:
        s.sendall(wire + frame(b"PING"))
        assert read_reply(s) == bulk(data)
        assert read_reply(s) == b"+PONG\r\n"
        s.sendall(b"*2\r\n" + bulk(b"ECHO") + b"$%d\r\n" % (size + 1))
        assert read_reply(s) == b"-ERR Protocol error\r\n"
    with connect(port) as s:
        s.sendall(frame(b"SET", b"k", b"v") + frame(b"SET", b"k", b"other", b"NX"))
        assert read_reply(s) == b"+OK\r\n"
        assert read_reply(s) == b"$-1\r\n"
        s.sendall(frame(b"GET", b"k"))
        assert read_reply(s) == bulk(b"v")


def wait_for_sleep(pid):
    deadline = time.monotonic() + 2
    while Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "S":
        if time.monotonic() > deadline:
            raise AssertionError("server did not sleep after the burst")
        time.sleep(0.005)


def idle_after_burst(port, pid):
    with connect(port) as s:
        s.sendall(frame(b"PING") * 4096)
        assert receive(s, 4096 * 7) == b"+PONG\r\n" * 4096
        wait_for_sleep(pid)
        s.sendall(frame(b"PING"))
        assert read_reply(s) == b"+PONG\r\n"

    # Repeatedly alternate a burst across sockets with a lone wakeup.
    # Leave all the other clients stalled in the middle of a frame.
    with ExitStack() as stack:
        peers = [stack.enter_context(connect(port)) for _ in range(16)]
        for wave in range(3):
            for i, sock in enumerate(peers):
                sock.sendall(frame(b"PING") + frame(b"ECHO", bytes([wave, i]))[:-2])
            for sock in peers:
                assert read_reply(sock) == b"+PONG\r\n"
            wait_for_sleep(pid)
            peers[wave].sendall(b"\r\n")
            assert read_reply(peers[wave]) == bulk(bytes([wave, wave]))
            wait_for_sleep(pid)
            for i, sock in enumerate(peers):
                if i != wave:
                    sock.sendall(b"\r\n")
            for i, sock in enumerate(peers):
                if i != wave:
                    assert read_reply(sock) == bulk(bytes([wave, i]))


def millisecond_deadline(port):
    key = b"ms"
    before = time.time_ns() // 1_000_000
    replies = list(check_stream(port, [(b"SET", key, b"x"), (b"PEXPIRE", key, b"60000"),
                                       (b"PTTL", key), (b"PEXPIRETIME", key), (b"PERSIST", key)]))
    after = time.time_ns() // 1_000_000
    assert replies[:2] == [b"+OK\r\n", b":1\r\n"] and replies[-1] == b":1\r\n"
    assert 60000 - (after - before) <= int(replies[2][1:]) <= 60000
    assert before + 60000 <= int(replies[3][1:]) <= after + 60000


def expiration(ref, port, pid):
    setup = [(b"SET", b"lock", b"owner", b"NX", b"PX", b"400"),
             (b"SET", b"lock", b"updated", b"XX", b"KEEPTTL", b"GET"),
             (b"SET", b"extend", b"keep", b"PX", b"400"),
             (b"GETEX", b"extend", b"PX", b"60000"),
             (b"SET", b"clear", b"forever", b"PX", b"400"),
             (b"GETEX", b"clear", b"PERSIST"),
             (b"SET", b"shorten", b"gone", b"EX", b"60"),
             (b"GETEX", b"shorten", b"PX", b"400")]
    setup.extend([(b"HSET", b"expiring", b"a", b"1"), (b"PEXPIRE", b"expiring", b"500"),
                  (b"HSET", b"expiring", b"b", b"2"), (b"HDEL", b"expiring", b"a"),
                  (b"HSET", b"recycled", b"k", b"old"), (b"PEXPIRE", b"recycled", b"500"),
                  (b"HDEL", b"recycled", b"k"), (b"HSET", b"recycled", b"k", b"new")])
    for key in (b"vanish", b"retry", b"n", b"overwrite", b"pair", b"renew", b"reuse"):
        setup.extend([(b"SET", key, b"5"), (b"EXPIRE", key, b"1")])
    setup.extend([(b"SET", b"retry", b"x", b"nx"), (b"INCR", b"n"), (b"DECR", b"n"),
                  (b"SET", b"overwrite", b"x", b"XX"), (b"MSET", b"pair", b"y"),
                  (b"EXPIRE", b"renew", b"3600"), (b"DEL", b"reuse"),
                  (b"SET", b"reuse", b"new"), (b"TTL", b"n"), (b"TTL", b"retry"),
                  (b"TTL", b"overwrite"), (b"TTL", b"pair"), (b"TTL", b"renew")])
    expected = list(check_stream(ref, setup))
    assert list(check_stream(port, setup)) == expected
    assert expected[-5:] == [b":1\r\n"] * 2 + [b":-1\r\n"] * 2 + [b":3600\r\n"]

    def sleeps():
        # The accepting worker owns the wakeup, which may be off the main thread.
        return sum(int(line.split()[1]) for path in Path(f"/proc/{pid}/task").glob("*/status")
                   for line in path.read_text().splitlines() if line.startswith("voluntary_ctxt_switches:"))

    # An idle epoll wait must wake for the deadline and sleep again before
    # any new connection can trigger lazy expiration.
    time.sleep(0.05)
    before = sleeps()
    time.sleep(1.1)
    assert sleeps() > before
    after = [(b"TTL", b"vanish"), (b"GET", b"vanish"), (b"EXISTS", b"vanish", b"n"),
             (b"MGET", b"vanish", b"retry", b"n", b"overwrite", b"pair", b"renew", b"reuse"),
             (b"MGET", b"lock", b"extend", b"clear", b"shorten"),
             (b"SET", b"lock", b"next", b"NX", b"PX", b"60000"),
             (b"SET", b"retry", b"ok", b"NX"), (b"INCR", b"n"), (b"DEL", b"renew")]
    after.extend([(b"TYPE", b"expiring"), (b"SET", b"expiring", b"v", b"NX"),
                  (b"HGET", b"recycled", b"k"), (b"TTL", b"recycled")])
    expected = list(check_stream(ref, after))
    assert expected[-4:] == [b"+none\r\n", b"+OK\r\n", bulk(b"new"), b":-1\r\n"]
    assert expected[4] == b"*4\r\n$-1\r\n" + bulk(b"keep") + bulk(b"forever") + b"$-1\r\n"
    assert expected[5] == b"+OK\r\n"
    assert expected[:3] == [b":-2\r\n", b"$-1\r\n", b":0\r\n"]
    assert list(check_stream(port, after)) == expected


def concurrent_counters(port):
    workers, batch = 8, 512
    key = b"shared-counter"
    gate = Barrier(workers, timeout=5)

    def increment(_):
        with connect(port) as s:
            gate.wait()
            s.sendall(frame(b"INCR", key) * batch)
            replies = [read_reply(s) for _ in range(batch)]
            assert all(r.startswith(b":") for r in replies)
            values = [int(r[1:]) for r in replies]
            assert values == sorted(values)
            return values

    with ThreadPoolExecutor(max_workers=workers) as pool:
        values = [v for group in pool.map(increment, range(workers)) for v in group]
    assert sorted(values) == list(range(1, workers * batch + 1))
    assert list(check_stream(port, [(b"GET", key)])) == [bulk(str(workers * batch).encode())]


def multikey_race(port):
    gate = Barrier(12, timeout=5)

    def claim(i):
        token = str(i).encode()
        with connect(port) as s:
            gate.wait()
            s.sendall(frame(b"MSETNX", b"only:" + token, token, b"shared-lock", token))
            reply = read_reply(s)
            assert reply in (b":0\r\n", b":1\r\n")
            return token if reply == b":1\r\n" else None

    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(claim, range(12)))
    winner, = [r for r in results if r is not None]
    keys = [b"only:%d" % i for i in range(12)]
    responses = list(check_stream(port, [(b"GET", key) for key in keys + [b"shared-lock"]]))
    assert responses == [bulk(r) if r is not None else b"$-1\r\n" for r in results] + [bulk(winner)]


def conditional_race(port):
    gate = Barrier(12, timeout=5)

    def claim(i):
        with connect(port) as s:
            gate.wait()
            token = str(i).encode()
            s.sendall(frame(b"SET", b"claim", token, b"NX"))
            reply = read_reply(s)
            assert reply in (b"+OK\r\n", b"$-1\r\n")
            return token if reply == b"+OK\r\n" else None

    with ThreadPoolExecutor(max_workers=12) as pool:
        winners = [token for token in pool.map(claim, range(12)) if token is not None]
    assert len(winners) == 1
    with connect(port) as s:
        s.sendall(frame(b"GET", b"claim"))
        assert read_reply(s) == bulk(winners[0])


def swap_race(port):
    key = b"swap:race\0"
    initial = b"initial"
    gate = Barrier(12, timeout=5)
    assert list(check_stream(port, [(b"SET", key, initial, b"EXAT", b"4102444800")])) == [b"+OK\r\n"]

    def replace(i):
        token = bytes([i, 255]) * (1 if i % 3 == 0 else 128)
        args = ((b"GETSET", key, token) if i % 2 else
                (b"SET", key, token, b"XX", b"GET", b"KEEPTTL"))
        with connect(port) as s:
            gate.wait()
            s.sendall(frame(*args))
            return bulk(token), read_reply(s)

    # Walk backwards from the final value. Every replacement must
    # have observed its immediate predecessor, with no skipped writes.
    with ThreadPoolExecutor(max_workers=12) as pool:
        previous = dict(pool.map(replace, range(12)))
    current, ttl = check_stream(port, [(b"GETEX", key), (b"TTL", key)])
    assert ttl == b":-1\r\n"
    for _ in range(12):
        current = previous.pop(current)
    assert current == bulk(initial) and not previous


def hash_race(port):
    gate = Barrier(12, timeout=5)

    def claim(i):
        with connect(port) as s:
            gate.wait()
            token = str(i).encode()
            s.sendall(frame(b"HSETNX", b"claims", b"owner", token))
            reply = read_reply(s)
            assert reply in (b":0\r\n", b":1\r\n")
            return token if reply == b":1\r\n" else None

    with ThreadPoolExecutor(max_workers=12) as pool:
        winner, = [r for r in pool.map(claim, range(12)) if r is not None]
    assert list(check_stream(port, [(b"HGET", b"claims", b"owner"), (b"HLEN", b"claims")])) == [
        bulk(winner), b":1\r\n"]


def move_race(port):
    source = b"move:one"
    targets = [b"move:%d" % i for i in range(12)]
    assert list(check_stream(port, [(b"SADD", source, b"token")])) == [b":1\r\n"]
    gate = Barrier(len(targets), timeout=5)

    def move(target):
        with connect(port) as s:
            gate.wait()
            s.sendall(frame(b"SMOVE", source, target, b"token"))
            return read_reply(s)

    with ThreadPoolExecutor(max_workers=len(targets)) as pool:
        replies = list(pool.map(move, targets))
    assert replies.count(b":1\r\n") == 1 and replies.count(b":0\r\n") == len(targets) - 1
    checks = [(b"SISMEMBER", key, b"token") for key in targets] + [(b"EXISTS", source)]
    assert list(check_stream(port, checks)) == replies + [b":0\r\n"]


def counter_boundaries(port):
    # Check both consumers of the decimal digits, including sign changes,
    # every decimal width and the one asymmetric signed magnitude.
    key = b"decimal\x00\xff"
    limits = [-(1 << 63), (1 << 63) - 1]
    values = [0, *limits]
    for width in range(19):
        for sign in (1, -1):
            values.extend(sign * (10 ** width + offset) for offset in (-1, 0, 1))
    requests = []
    replies = []
    for value in values:
        digits = str(value).encode()
        for op, delta in ((b"INCR", 1), (b"DECR", -1)):
            start = value - delta
            if limits[0] <= start <= limits[1]:
                requests.extend([(b"SET", key, str(start).encode()), (op, key), (b"GET", key)])
                replies.extend([b"+OK\r\n", b":" + digits + b"\r\n", bulk(digits)])
        requests.extend([(b"DEL", key), (b"INCRBY", key, digits), (b"GET", key)])
        replies.extend([b":1\r\n", b":" + digits + b"\r\n", bulk(digits)])
    for req, expected, actual in zip(requests, replies, check_stream(port, requests), strict=True):
        assert expected == actual, (req, expected, actual)


def counter_digits(port):
    # Validate every possible byte at the beginning, middle and end of
    # the fast path, then cross into the signed parser at 19 digits.
    key = b"decimal:validation"
    requests = [(b"SET", key, b"0")]
    replies = [b"+OK\r\n"]
    invalid = b"-ERR value is not an integer or out of range\r\n"
    for width in (1, 18, 19):
        for i in sorted({0, width // 2, width - 1}):
            for byte in range(256):
                token = b"1" * i + bytes([byte]) + b"1" * (width - i - 1)
                requests.append((b"INCRBY", key, token))
                if token.isdigit() and (width == 1 or not token.startswith(b"0")) and int(token) < 2**63:
                    replies.append(b":" + token + b"\r\n")
                elif token.startswith(b"-") and width > 1:
                    replies.append(b":" + token + b"\r\n")
                else:
                    replies.append(invalid)
                    continue
                requests.append((b"SET", key, b"0"))
                replies.append(b"+OK\r\n")
    requests.append((b"GET", key))
    replies.append(bulk(b"0"))
    for req, want, got in zip(requests, replies, check_stream(port, requests), strict=True):
        assert got == want, (req, want, got)


# Redis 7.2.4 can accept a valid command followed by a NUL byte. Keep
# strict length and state preservation checks for these frames on every
# RattleKV transport. Compare the other spellings against both servers.
def command_names(port, *, strict_length=True):
    # Only ASCII case can vary. Probe every possible byte at each position
    # and lengths on both sides of three without matching error text.
    key = b"command:sentinel"
    requests = [(b"SET", key, b"original")]
    for verb in (b"GET", b"SET"):
        args = (key,) if verb == b"GET" else (key, b"replaced")
        for i in range(3):
            for byte in range(256):
                cmd = verb[:i] + bytes([byte]) + verb[i + 1:]
                if cmd.upper() not in (b"GET", b"SET"):
                    requests.append((cmd, *args))
        if strict_length:
            requests.append((verb + b"\0", *args))
        for cmd in (b"", verb[:1], verb[:2], b" " + verb, verb + b" "):
            requests.append((cmd, *args))
    requests.append((b"GET", key))
    replies = list(check_stream(port, requests))
    assert len(replies) == len(requests)
    assert replies[0] == b"+OK\r\n" and replies[-1] == bulk(b"original")
    for request, reply in zip(requests[1:-1], replies[1:-1], strict=True):
        assert reply.startswith(b"-ERR unknown command"), (request, reply)


def write_names(port, *, strict_length=True):
    key = b"write:sentinel"
    requests = []
    expected = []
    for verb, delta in ((b"INCR", 1), (b"DECR", -1), (b"MSET", 0)):
        args = (key,) if delta else (key, b"7")
        for mask in range(16):
            cmd = bytes(c + 32 if mask & (1 << i) else c for i, c in enumerate(verb))
            requests.extend([(b"SET", key, b"0"), (cmd, *args), (b"GET", key)])
            expected.extend([b"+OK\r\n", b":%d\r\n" % delta if delta else b"+OK\r\n",
                             bulk(str(delta or 7).encode())])
        variants = [verb[:-1], b" " + verb, verb + b" "]
        if strict_length:
            variants.append(verb + b"\0")
        for i in range(4):
            for byte in range(256):
                cmd = verb[:i] + bytes([byte]) + verb[i + 1:]
                if cmd.upper() not in (verb, b"MGET"):
                    variants.append(cmd)
        requests.extend((cmd, *args) for cmd in variants)
        expected.extend([None] * len(variants))
        requests.append((b"GET", key))
        expected.append(bulk(str(delta or 7).encode()))
    for req, want, got in zip(requests, expected, check_stream(port, requests), strict=True):
        if want is None:
            assert got.startswith(b"-"), (req, got)
        else:
            assert got == want, (req, want, got)


def index_names(port, *, strict_length=True):
    verb = b"LINDEX"
    key = b"index:sentinel"
    requests = [(b"RPUSH", key, b"head", b"tail")]
    for mask in range(64):
        cmd = bytes(c + 32 if mask & (1 << i) else c for i, c in enumerate(verb))
        requests.append((cmd, key, b"-1"))
    invalid = [verb[:-1], b" " + verb, verb + b" "]
    if strict_length:
        invalid.append(verb + b"\0")
    for i in range(len(verb)):
        for byte in range(256):
            cmd = verb[:i] + bytes([byte]) + verb[i + 1:]
            if cmd.upper() != verb:
                invalid.append(cmd)
    requests.extend((cmd, key, b"0") for cmd in invalid)
    requests.append((b"LRANGE", key, b"0", b"-1"))
    replies = list(check_stream(port, requests))
    assert replies[:65] == [b":2\r\n"] + [bulk(b"tail")] * 64
    for req, reply in zip(requests[65:-1], replies[65:-1], strict=True):
        assert reply.startswith(b"-ERR unknown command"), (req, reply)
    assert replies[-1] == b"*2\r\n" + bulk(b"head") + bulk(b"tail")


def pop_names(port, *, strict_length=True):
    key = b"pop:sentinel"
    invalid = set()
    for verb in (b"LPOP", b"RPOP"):
        for mask in range(16):
            cmd = bytes(c + 32 if mask & (1 << i) else c for i, c in enumerate(verb))
            requests = [(b"RPUSH", key, b"head", b"tail"), (cmd, key), (cmd, key, b"1")]
            first, second = (b"head", b"tail") if verb == b"LPOP" else (b"tail", b"head")
            assert list(check_stream(port, requests)) == [b":2\r\n", bulk(first), b"*1\r\n" + bulk(second)]
        for i in range(4):
            for byte in range(256):
                cmd = verb[:i] + bytes([byte]) + verb[i + 1:]
                if cmd.upper() not in (b"LPOP", b"RPOP"):
                    invalid.add(cmd)
        if strict_length:
            invalid.add(verb + b"\0")
        invalid.update([verb[:-1], b" " + verb, verb + b" "])
    requests = [(b"RPUSH", key, b"head", b"tail")]
    requests.extend((cmd, key) for cmd in sorted(invalid))
    requests.append((b"LRANGE", key, b"0", b"-1"))
    replies = list(check_stream(port, requests))
    assert replies[0] == b":2\r\n"
    # Redis recognizes SPOP, but applying it to a list must still fail.
    for request, reply in zip(requests[1:-1], replies[1:-1], strict=True):
        assert reply.startswith(b"-"), (request, reply)
    assert replies[-1] == b"*2\r\n" + bulk(b"head") + bulk(b"tail")


def ring_capacity(port, pid):
    # Each confirmed PONG holds one slot with part of a binary ECHO.
    # The next connection can queue in TCP but has no receive buffer yet.
    with ExitStack() as stack:
        peers = [stack.enter_context(connect(port)) for _ in range(512)]
        for i, sock in enumerate(peers):
            sock.sendall(frame(b"PING") + frame(b"ECHO", i.to_bytes(2, "little"))[:-1])
        for sock in peers:
            assert read_reply(sock) == b"+PONG\r\n"
        wait_for_sleep(pid)
        for i in (0, 257, 511):
            queued = stack.enter_context(connect(port))
            queued.sendall(frame(b"PING"))
            # Synchronize with an already accepted socket while the new
            # socket is waiting, without relying on a fixed sleep.
            j = i ^ 1
            peers[j].sendall(b"\n")
            assert read_reply(peers[j]) == bulk(j.to_bytes(2, "little"))
            wait_for_sleep(pid)
            assert not select.select([queued], [], [], 0)[0], "extra connection serviced before a slot was released"
            peers[i].close()
            assert read_reply(queued) == b"+PONG\r\n"
            peers[i] = queued


def connection_churn(port):
    # More clients than one epoll batch. Keep partial frames on some sockets
    # while others close mid-frame and get replaced by fresh connections.
    with ExitStack() as stack:
        sockets = [stack.enter_context(connect(port)) for _ in range(160)]
        for wave in range(3):
            tokens = [bytes([wave, i, 0xff, 0]) * 32 for i in range(len(sockets))]
            for s, token in zip(sockets, tokens):
                s.sendall(frame(b"PING") + frame(b"ECHO", token)[:-2])
            for s in sockets:
                assert read_reply(s) == b"+PONG\r\n"
            for i in range(wave % 2, len(sockets), 2):
                sockets[i].close()
                sockets[i] = stack.enter_context(connect(port))
                tokens[i] = b"new" + tokens[i]
                sockets[i].sendall(frame(b"ECHO", tokens[i])[:-2])
            for s in reversed(sockets):
                s.sendall(b"\r\n")
            for s, token in zip(sockets, tokens):
                assert read_reply(s) == bulk(token)


def header_widths(port):
    # Cross both short decimal widths and the fallback with opaque data.
    payloads = [bytes(range(n)) for n in range(102)]
    requests = [(b"ECHO", value) for value in payloads]
    expected = [bulk(value) for value in payloads]
    # Alternate large and small arrays to expose stale argument slots.
    for width in range(32, 1, -1):
        keys = [b"header:absent"] * (width - 1)
        requests.extend([(b"MGET", *keys), (b"PING",)])
        expected.extend([b"*%d\r\n" % len(keys) + b"$-1\r\n" * len(keys), b"+PONG\r\n"])
    assert list(check_stream(port, requests)) == expected

    # Include enough trailing bytes to take the short header path.
    for prefix in (b"*", b"*1\r\n$"):
        for token in (b"01\r\n", b"0x\r\n", b"1\xff\r\n", b"\x001\r\n",
                      b"1\rX", b"10\rX", b"10X\n", b"+1\r\n", b"-1\r\n"):
            with connect(port) as sock:
                sock.sendall(frame(b"PING") + prefix + token + frame(b"PING"))
                assert read_reply(sock) == b"+PONG\r\n"
                assert read_reply(sock) == b"-ERR Protocol error\r\n", (prefix, token)
                assert sock.recv(1) == b""


def mset_expiry_frames(ref, port):
    a, b, c = b"batch:\0a", b"batch:b", b"batch:c"
    deadline = b"4102444800123"
    requests = [(b"DEL", a, b, c)]
    for keys in ((), (a,), (a, b, c), (b,), ()):
        requests.extend([(b"MSET", a, b"old", b, b"old", c, b"old"),
                         *((b"PEXPIREAT", key, deadline) for key in keys),
                         (b"MSETNX", a, b"blocked", b, b"blocked"),
                         (b"MSET", a, b"invalid", b),
                         (b"MGET", a, b, c), *((b"PEXPIRETIME", key) for key in (a, b, c)),
                         (b"MSET", a, b"one", b, b"two", a, b"last"),
                         (b"MGET", a, b, c), *((b"PEXPIRETIME", key) for key in (a, b, c)),
                         (b"PERSIST", c), (b"PERSIST", c), (b"DEL", a, b, c)])
    for req, want, got in zip(requests, check_stream(ref, requests), check_stream(port, requests), strict=True):
        assert want == got, (req, want, got)


def set_get_frames(ref, port):
    key = b"set-get:\0"
    flags = [
        (b"gEt",), (b"nX", b"GeT"), (b"GET", b"Nx"), (b"Xx", b"get"), (b"get", b"xx"),
        (b"GET", b"GET"), (b"NX", b"NX", b"GET"), (b"XX", b"GET", b"XX"),
        (b"NX", b"GET", b"XX"), (b"GET", b"KEEPTTL"), (b"GET", b"PXAT", b"4102444800123"),
        (b"GET", b"EX", b"bad"), (b"GET\0tail",), (b"NX\0x", b"GET"), (b"GET", b"XX\0"),
        (b"GET!",), (b"GET", b"NX!"), (b"QX", b"GET"), (b"X\0", b"GET"), (b"GET", b""),
    ]
    requests = []
    for setup in (None, (b"SET", key, b"old\0bytes"), (b"SADD", key, b"member")):
        for options in flags:
            requests.append((b"DEL", key))
            if setup:
                requests.extend([setup, (b"PEXPIREAT", key, b"4102444800000")])
            requests.extend([(b"SET", key, b"n\0w", *options), (b"GET", key),
                             (b"PEXPIRETIME", key), (b"SISMEMBER", key, b"member")])
    requests.append((b"DEL", key))
    for req, want, got in zip(requests, check_stream(ref, requests), check_stream(port, requests), strict=True):
        assert want == got, (req, want, got)


def keep_frames(port):
    key = b"keep-only:\0"
    deadline = b"4102444800123"
    # The direct path must require exactly one complete option. Check a
    # mixed-case token, extra options and Redis's NUL-terminated parsing.
    requests = [
        (b"DEL", key), (b"SET", key, b"a", b"KEEPTTL"), (b"TTL", key),
        (b"PEXPIREAT", key, deadline), (b"SET", key, b"b", b"kEePtTl"),
        (b"PEXPIRETIME", key), (b"SET", key, b"c", b"KEEPTTL", b"GET"),
        (b"SET", key, b"bad", b"KEEPTTL", b"EX", b"1"), (b"GET", key),
        (b"SET", key, b"bad", b"KEEPTTL!"), (b"GET", key),
        (b"SET", key, b"d", b"KEEPTTL\0tail"), (b"GET", key),
        (b"PEXPIRETIME", key), (b"DEL", key),
    ]
    expiry = b":" + deadline + b"\r\n"
    ok, invalid = b"+OK\r\n", b"-ERR syntax error\r\n"
    assert list(check_stream(port, requests)) == [
        b":0\r\n", ok, b":-1\r\n", b":1\r\n", ok, expiry, bulk(b"b"),
        invalid, bulk(b"c"), invalid, bulk(b"c"), ok, bulk(b"d"), expiry, b":1\r\n",
    ]


def short_string_frames(ref, port):
    key, other = b"short:\0", b"short:other"
    deadline = b"4102444800123"
    requests = [(b"DEL", key, other)]
    for size in (*range(26), 64, 23, 24, 0):
        value = bytes((i * 127) % 256 for i in range(size))
        requests.extend([
            (b"MSET", key, value, other, value[::-1]), (b"MGET", key, other),
            (b"STRLEN", key), (b"TYPE", key), (b"GETRANGE", key, b"-5", b"-1"),
            (b"GETEX", key, b"PXAT", deadline), (b"SET", key, b"blocked", b"NX", b"GET"),
            (b"PEXPIRETIME", key), (b"SET", key, value, b"KEEPTTL"),
            (b"APPEND", key, b"\0x"), (b"GET", key), (b"PEXPIRETIME", key),
            (b"SET", key, value, b"PXAT", deadline), (b"SETRANGE", key, b"23", b"z"),
            (b"GET", key), (b"PEXPIRETIME", key), (b"GETDEL", other), (b"GET", other),
            (b"SET", key, value), (b"GETSET", key, b"41"), (b"INCR", key),
            (b"SET", key, b"-1"), (b"INCR", key), (b"GET", key),
            (b"SET", key, value), (b"INCR", key), (b"GET", key),
        ])
    requests.append((b"DEL", key, other))
    for req, want, got in zip(requests, check_stream(ref, requests), check_stream(port, requests), strict=True):
        assert want == got, (req, want, got)


def replace_type_frames(ref, port):
    key, other = b"replace:\0", b"replace:other"
    deadline = b"4102444800123"
    requests = [(b"DEL", key, other), (b"SET", other, b"untouched")]
    for seed in [(b"HSET", key, b"field", b"x"), (b"SADD", key, b"x"),
                 (b"LPUSH", key, b"x"), (b"SET", key, b"x" * 23), (b"SET", key, b"x" * 64)]:
        for size in (0, 23, 24, 64, 256):
            value = bytes(range(size))
            requests.extend([
                (b"DEL", key), seed, (b"PEXPIREAT", key, deadline),
                (b"SET", key, value, b"NX"), (b"TYPE", key), (b"PEXPIRETIME", key),
                (b"SET", key, value, b"KEEPTTL"), (b"TYPE", key),
                (b"MGET", key, other), (b"PEXPIRETIME", key),
                (b"DEL", key), seed, (b"PEXPIREAT", key, deadline),
                (b"MSET", key, value), (b"TYPE", key), (b"PEXPIRETIME", key),
                (b"MGET", key, other), (b"MSET", key, value[::-1]), (b"GET", key),
            ])
    requests.append((b"DEL", key, other))
    for req, want, got in zip(requests, check_stream(ref, requests), check_stream(port, requests), strict=True):
        assert want == got, (req, want, got)


def overwrite_frames(port):
    # Exercise growth, equal widths, shrinking and zero in both maps.
    key, h, field = b"replace:string", b"replace:hash", b"\0field"
    commands = []
    expected = []
    for i, size in enumerate((0, 1, 7, 8, 16, 63, 64, 65, 128, 4096, 64, 1, 0)):
        old = bytes([i]) * size
        new = bytes([255 - i]) * size
        commands.extend([(b"SET", key, old), (b"MSET", key, new), (b"GET", key),
                         (b"HSET", h, field, old), (b"HSET", h, field, new), (b"HGET", h, field)])
        expected.extend([b"+OK\r\n", b"+OK\r\n", bulk(new),
                         b":1\r\n" if i == 0 else b":0\r\n", b":0\r\n", bulk(new)])
    commands.append((b"DEL", key, h))
    expected.append(b":2\r\n")
    assert list(check_stream(port, commands)) == expected


def get_replies(port):
    # Mix header widths, binary data and misses in one pipeline.
    key = b"get:width"
    commands, expected = [], []
    for size in (0, 1, 9, 10, 16, 63, 64, 99, 100, 128, 129, 256):
        value = (b"\0\xff\r\n$" * 52)[:size]
        commands.extend([(b"SET", key, value), (b"GET", key), (b"GETDEL", key), (b"GET", key)])
        expected.extend([b"+OK\r\n", bulk(value), bulk(value), b"$-1\r\n"])
    assert list(check_stream(port, commands)) == expected


def pair_frames(port):
    # Same framing for commands with different effects. The prefix alone
    # must never select an operation or bypass argument and type checks.
    for size in (0, 1, 9, *range(10, 100), 100, 1000):
        key = (b"\0\xff\r\n$" * 200)[:size]
        requests = [(b"SET", key, b"ok"), (b"gEt", key), (b"tTl", key), (b"DeL", key),
                    (b"GET", key), (b"LPUSH", key, b"v"), (b"GET", key), (b"DEL", key)]
        replies = list(check_stream(port, requests))
        assert replies[:6] == [b"+OK\r\n", bulk(b"ok"), b":-1\r\n", b":1\r\n", b"$-1\r\n", b":1\r\n"]
        assert replies[6].startswith(b"-WRONGTYPE ") and replies[7] == b":1\r\n"

    # Stop inside each part of a binary key and its delimiters. The
    # leading PING ensures the first write has reached the parser.
    for width in (10, 99):
        key = (b"bit\x00\xff\r\n" * 15)[:width]
        assert list(check_stream(port, [(b"SET", key, b"value")])) == [b"+OK\r\n"]
        request = frame(b"GET", key)
        with connect(port) as peer:
            for cut in range(13, len(request)):
                peer.sendall(frame(b"PING") + request[:cut])
                assert read_reply(peer) == b"+PONG\r\n"
                peer.sendall(request[cut:] + frame(b"PING"))
                assert read_reply(peer) == bulk(b"value"), cut
                assert read_reply(peer) == b"+PONG\r\n"
        assert list(check_stream(port, [(b"DEL", key)])) == [b":1\r\n"]

    key = b"pair:guard"
    assert list(check_stream(port, [(b"SET", key, b"ok")])) == [b"+OK\r\n"]
    wire = frame(b"DEL", key)
    # Break each framing byte individually. The second bulk has two
    # length digits. The preceding and following PINGs check error order.
    for i in (*range(8), *range(11, 18), len(wire) - 2, len(wire) - 1):
        bad = wire[:i] + b"!" + wire[i + 1:]
        with connect(port) as s:
            s.sendall(frame(b"PING") + bad + frame(b"PING"))
            assert read_reply(s) == b"+PONG\r\n"
            assert read_reply(s) == b"-ERR Protocol error\r\n", i
            assert s.recv(1) == b""
    assert list(check_stream(port, [(b"GET", key), (b"DEL", key)])) == [bulk(b"ok"), b":1\r\n"]

    # Frame offsets include the fixed prefix even after a pipelined PING.
    size = 1048576 - len(frame(b"GET", b"")) - 6
    exact = frame(b"GET", b"x" * size)
    assert len(exact) == 1048576
    with connect(port) as s:
        s.sendall(frame(b"PING") + exact + frame(b"PING"))
        assert receive(s, 19) == b"+PONG\r\n$-1\r\n+PONG\r\n"
        s.sendall(b"*2\r\n$3\r\nGET\r\n$%d\r\n" % (size + 1))
        assert read_reply(s) == b"-ERR Protocol error\r\n"


def two_digit_frames(port):
    # Exercise all valid widths with embedded CRLF, high bytes and NUL.
    key = b"opaque\0mset\xff"
    values = [(b"\r\n\xff$\0" * 20)[:n] for n in range(10, 100)]
    commands = [(verb, key, v) if verb == b"MSET" else (verb, key)
                for v in values for verb in (b"MSET", b"GET")]
    assert list(check_stream(port, commands)) == [reply for v in values for reply in (b"+OK\r\n", bulk(v))]

    # Fail the last value only. No earlier key in the command may change.
    prefix = b"*5\r\n" + bulk(b"MSET") + bulk(key) + bulk(b"modified") + bulk(b"other-key")
    for bad in (b"$09\r\n", b"$:0\r\n", b"$1/\r\n", b"$1:\r\n", b"$10\rX", b"$10X\n",
                b"!10\r\n", b"$10\r\n0123456789X\n", b"$10\r\n0123456789\rX"):
        with connect(port) as peer:
            peer.sendall(frame(b"PING") + prefix + bad + b"x" * 110)
            assert read_reply(peer) == b"+PONG\r\n"
            assert read_reply(peer) == b"-ERR Protocol error\r\n", bad
            assert peer.recv(1) == b""
    assert list(check_stream(port, [(b"GET", key), (b"DEL", key)])) == [bulk(values[-1]), b":1\r\n"]

    # The largest short bulk ends exactly at the frame limit. One byte
    # further must hit the regular parser's size check.
    for v in (values[-1], values[0]):
        size = 1048576 - len(frame(b"MSET", b"", v)) - 6
        large = b"x" * size
        exact = frame(b"MSET", large, v)
        assert len(exact) == 1048576
        with connect(port) as peer:
            peer.sendall(exact + frame(b"PING"))
            assert read_reply(peer) == b"+OK\r\n"
            assert read_reply(peer) == b"+PONG\r\n"
            peer.sendall(frame(b"MSET", large + b"x", v))
            assert read_reply(peer) == b"-ERR Protocol error\r\n"


def mixed_frames(port):
    # A reply to the leading PING ensures the server saw the prefix
    # before the rest of the next command arrives.
    requests = [(b"SET", b"f", b"1234567890"), (b"SET", b"f", b"", b"XX"),
                (b"GET", b"f"), (b"MGET", *([b"f"] * 31)), (b"PING",)]
    wire = b"".join(frame(*request) for request in requests)
    expected = b"+OK\r\n+OK\r\n$0\r\n\r\n*31\r\n" + bulk(b"") * 31 + b"+PONG\r\n"
    with connect(port) as sock:
        for cut in range(1, len(wire)):
            sock.sendall(frame(b"PING") + wire[:cut])
            assert read_reply(sock) == b"+PONG\r\n"
            sock.sendall(wire[cut:])
            assert receive(sock, len(expected)) == expected, cut


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--baseline", type=Path, help="check a separately built RattleKV binary")
    target.add_argument("--server", choices=["RattleKV", "Uring", "JoinedEpoll", "Multishot"], default="RattleKV")
    modes = parser.add_mutually_exclusive_group()
    routing = parser.add_mutually_exclusive_group()
    routing.add_argument("--locks", action="store_true", help="route sustained writes by lock overlap")
    routing.add_argument("--balance", action="store_true", help="limit handoffs to busy hybrid loops")
    parser.add_argument("--accept", choices=["shared", "balanced"], help="dispatch connection placement")
    parser.add_argument("--parse", choices=["owner", "io"], help="RESP parser placement for dispatch")
    parser.add_argument("--buffers", choices=["1", "2", "rolling", "adaptive", "threshold", "deferred", "whole", "gather"],
                        help="dispatch buffering policy (experimental modes require a probe build)")
    modes.add_argument("--dispatch", type=int, help="use one store owner plus I/O threads (total count)")
    modes.add_argument("--hybrid", type=int, help="exercise adaptive socket handoff across shared shards")
    modes.add_argument("--owners", type=int, help="exercise owner routing and socket handoff")
    parser.add_argument("--owner-streak", type=int, help="remote visits required for socket handoff")
    modes.add_argument("--workers", type=int, help="exercise the sharded epoll server")
    args = parser.parse_args()
    if args.baseline is not None:
        args.server = "Baseline"
    if args.buffers in ("threshold", "deferred", "whole", "gather") and args.baseline is None:
        parser.error("experimental buffers require --baseline")
    if args.accept is not None and args.dispatch is None:
        parser.error("--accept requires --dispatch")
    if args.parse is not None and args.dispatch is None:
        parser.error("--parse requires --dispatch")
    if args.buffers is not None and args.dispatch is None:
        parser.error("--buffers requires --dispatch")
    if (args.balance or args.locks) and args.hybrid is None:
        parser.error("--balance and --locks require --hybrid")
    requests = (list(commands()) + list(deadline_commands()) + list(string_options()) + list(option_lookups())
                + list(byte_ranges()) + list(mixed_commands()) + list(mixed_strings())
                + list(hash_commands()) + list(mixed_hashes()) + list(set_commands())
                + list(algebra_commands()) + list(move_commands()) + list(cardinality_commands())
                + list(mixed_sets()) + list(list_commands()) + list(pop_commands()) + list(mixed_lists())
                + list(collection_counts()))
    with server("Redis") as ref, running_server(
            args.server, baseline=args.baseline, workers=args.workers, owners=args.owners, hybrid=args.hybrid,
            owner_streak=args.owner_streak, balance=args.balance, locks=args.locks,
            dispatch=args.dispatch, buffers=args.buffers, parse=args.parse, accept=args.accept) as (port, pid):
        for i, (expected, actual) in enumerate(zip(check_stream(ref, requests),
                                                  check_stream(port, requests), strict=True)):
            if requests[i][0].upper() in UNORDERED and expected.startswith(b"*"):
                assert member_set(expected) == member_set(actual), (i, requests[i])
            elif requests[i][0].upper() == b"HGETALL" and expected.startswith(b"*"):
                assert hash_pairs(expected) == hash_pairs(actual), (i, requests[i])
            else:
                assert expected == actual, (i, requests[i], expected, actual)
        print(f"PASS {len(requests)} RESP2 replies matched Redis 7.2.4")
        short_string_frames(ref, port)
        print("PASS short binary strings, 23/24-byte transitions, ranges, counters and expiry against Redis")
        replace_type_frames(ref, port)
        print("PASS replacing every resident type with strings, deadlines and unrelated keys against Redis")
        mset_expiry_frames(ref, port)
        print("PASS MSET duplicate keys, failed writes and mixed expiry deadlines against Redis")
        set_get_frames(ref, port)
        print("PASS SET GET option order, conditions, syntax, value and exact deadline against Redis")
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda i: peer(port, i), range(16)))
        print("PASS split writes, large pipelines, concurrent clients and reconnects")
        for name, target in (("Redis", ref), (args.server, port)):
            try:
                keep_frames(target)
                overwrite_frames(target)
                counter_boundaries(target)
                counter_digits(target)
                command_names(target, strict_length=name != "Redis")
                write_names(target, strict_length=name != "Redis")
                index_names(target, strict_length=name != "Redis")
                pop_names(target, strict_length=name != "Redis")
            except AssertionError as error:
                raise AssertionError(f"{name} targeted compatibility check failed: {error}") from error
        print("PASS KEEPTTL alone, mixed options and exact deadlines")
        print("PASS string and hash overwrites across equal and changing lengths")
        print("PASS decimal counter replies and stored values across signed 64-bit widths")
        print("PASS all INCR/DECR/MSET casings and single-byte lookalikes")
        print("PASS all LINDEX/LPOP/RPOP casings and single-byte lookalikes preserve list semantics")
        print("PASS binary GET/SET lookalikes are rejected and preserve the stored value")
        if args.server in ("Uring", "Multishot"):
            ring_capacity(port, pid)
            print("PASS 512 occupied ring slots, queued accepts and slot reuse")
        connection_churn(port)
        print("PASS 160 interleaved clients with partial frames and mid-request reconnects")
        backpressure(port)
        print("PASS slow reader, half-close, pending-write disconnect and descriptor reuse")
        multikey(port)
        print("PASS partial MSET isolation, large MGET and fragmented pipeline tail")
        concurrent_pairs(port)
        print("PASS 4,096 concurrent MSET writes and 4,096 consistent MGET snapshots")
        concurrent_pairs(port, fields=True)
        print("PASS 4,096 concurrent HSET writes and 4,096 consistent HMGET snapshots")
        for depth in (128, 256, 512):
            deep_pipeline(port, depth)
            print(f"PASS 16,384 replies with changing binary values at depth {depth}")
        concurrent_lists(port)
        print("PASS 1,024 concurrent LPUSH and counted RPOP groups across eight clients")
        list_array_framing(port)
        print("PASS pipelined list array lengths, mixed bulk headers and trailing PONG")
        large_list(port)
        print("PASS pipelined 1.5 MiB LRANGE and reverse RPOP replies")
        concurrent_counters(port)
        print("PASS 4,096 distinct INCR results across eight clients")
        multikey_race(port)
        print("PASS one MSETNX winner and no partial writes from 11 losing clients")
        move_race(port)
        print("PASS exactly one SMOVE destination across 12 competing clients")
        hash_race(port)
        print("PASS one HSETNX winner across 12 clients")
        swap_race(port)
        print("PASS all 12 concurrent GETSET and SET XX GET replies form one sequence")
        conditional_race(port)
        print("PASS exactly one winner across 12 SET NX clients")
        for target in (ref, port):
            millisecond_deadline(target)
        expiration(ref, port, pid)
        print("PASS idle expiry, renewal, cancellation and TTL preservation")
        backlog(port, pid, 4096, check_strings=True, check_sets=True)
        print("PASS reads and conditional writes while 4,096 keys expire")
        boundaries(port)
        print("PASS 1 MiB frame limit and failed SET NX leaves data intact")
        header_widths(port)
        print("PASS all argument counts and short RESP header boundaries")
        get_replies(port)
        print("PASS pipelined binary GET and GETDEL across reply header widths")
        pair_frames(port)
        print("PASS two-argument frame delimiters, binary keys, command effects and limits")
        two_digit_frames(port)
        print("PASS two-digit bulks, rejected partial writes and exact frame limits")
        mixed_frames(port)
        print("PASS mixed command widths fragmented at every byte boundary")
        for bad in [b"*01\r\n", b"*1\r\n$04\r\nPING\r\n", b"*4\r\n$\r\n",
                    b"*1\r\n$0x", b"*1\r\n$00", b"*1\r\n$4\rX", b"*\r\n", b"*33\r\n", b"*1\r\n$999999999999999999999",
                    b"*1\r\n$4\r\nPINGxx", b"*1\r\n$-1\r\n", b"*x\r\n"]:
            with connect(port) as s:
                s.sendall(frame(b"PING") + bad)
                assert read_reply(s) == b"+PONG\r\n"
                assert read_reply(s) == b"-ERR Protocol error\r\n"
                assert s.recv(1) == b""
        cli = [REDIS / "redis-cli", "-p", str(port), "--raw"]
        assert subprocess.check_output(cli + ["PING"]) == b"PONG\n"
        print("PASS malformed requests and redis-cli")
        idle_after_burst(port, pid)
        print("PASS server sleeps after a burst and wakes for the next request")


if __name__ == "__main__":
    main()
