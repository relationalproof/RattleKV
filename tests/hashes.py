"""RESP2 differential cases for hash commands and shared key semantics."""


def hash_commands():
    key, field = b"hash:\x00\xff", b"\xff\x00\r\n"
    yield from [(b"HSET",), (b"HSET", key), (b"HSET", key, field),
                (b"HSET", key, field, b"v", b"tail"), (b"TYPE", key),
                (b"HGET",), (b"HGET", key), (b"HGET", key, field, b"extra"),
                (b"HMGET",), (b"HMGET", key), (b"HGET", key, field),
                (b"HMGET", key, field, b"", field),
                (b"hSeT", key, field, b"v", b"", b"", field, b"\xff\x00"),
                (b"TYPE", key), (b"EXISTS", key, key), (b"TTL", key),
                (b"EXPIREAT", key, b"4102444800"), (b"HSET", key, field, b"new"),
                (b"HSET", key, field, b"leak", b"tail"), (b"hgEt", key, field),
                (b"hmGet", key, b"missing", b"", field, field), (b"EXPIRETIME", key)]
    for n in range(31):
        yield (b"HSET", key, *[bytes([i]) for i in range(n)])
    yield (b"HMGET", key, *[bytes([i]) for i in range(30)])
    yield (b"MGET", key, key)
    yield (b"SETNX", key, b"bad")
    yield (b"MSETNX", b"partial", b"bad", key, b"bad")
    yield (b"TYPE", b"partial")
    for cmd in [(b"GET",), (b"GETSET", b"bad"), (b"GETDEL",), (b"GETEX", b"PERSIST"),
                (b"GETEX", b"EX", b"bad"), (b"GETEX", b"bad"),
                (b"SET", b"bad", b"GET"), (b"SET", b"bad", b"NX"),
                (b"SET", b"bad", b"XX", b"GET"), (b"SET", b"bad", b"NX", b"GET"),
                (b"APPEND", b""), (b"STRLEN",), (b"SETRANGE", b"4", b""),
                (b"SETRANGE", b"-1", b"x"), (b"SETRANGE", b"bad", b"x"),
                (b"GETRANGE", b"-1", b"-2"), (b"GETRANGE", b"bad", b"4"),
                (b"SUBSTR", b"0", b"-1"), (b"INCR",), (b"DECR",),
                (b"DECRBY", b"7"), (b"INCRBY", b"bad")]:
        yield (cmd[0], key, *cmd[1:])
        yield (b"HGET", key, field)
        yield (b"EXPIRETIME", key)
    yield (b"SET", key, b"bytes", b"XX", b"KEEPTTL")
    yield (b"TYPE", key)
    yield (b"EXPIRETIME", key)
    yield (b"HSET", key, field, b"bad")
    yield (b"HSET", key, field, b"bad", b"tail")
    yield (b"HGET", key, field)
    yield (b"HMGET", key, field, field)
    yield (b"GET", key)
    for overwrite in [(b"SET", key, b"v"), (b"MSET", key, b"v"), (b"SETEX", key, b"10", b"v")]:
        yield (b"DEL", key, key)
        yield (b"HSET", key, field, b"value")
        yield (b"EXPIREAT", key, b"4102444800")
        yield overwrite
        yield (b"GET", key)
        yield (b"TTL", key)
    yield (b"DEL", key)
    yield from [(b"HDEL",), (b"HDEL", key), (b"HDEL", key, field),
                (b"HGETALL",), (b"hgetall", key), (b"HGETALL", key, b"x"),
                (b"SET", key, b"string"), (b"HGETALL", key), (b"HDEL", key, field),
                (b"GET", key), (b"DEL", key),
                (b"HSET", key, field, b"\x00", b"", b"x", b"dup", b"1"),
                (b"EXPIREAT", key, b"4102444800"), (b"HGETALL", key),
                (b"HDEL", key, b"missing", field, field), (b"EXPIRETIME", key),
                (b"HGETALL", key), (b"hdel", key, b"", b"dup", b"dup"),
                (b"TYPE", key), (b"PTTL", key), (b"HGETALL", key),
                (b"SET", key, b"new", b"NX"), (b"PTTL", key), (b"DEL", key)]
    # Cross Redis's compact-hash threshold, then resize by deleting fields.
    for i in range(640):
        yield (b"HSET", key, i.to_bytes(2, "big"), bytes([i % 256]) * 128)
    yield (b"HGETALL", key)
    for i in range(0, 640, 2):
        yield (b"HDEL", key, i.to_bytes(2, "big"))
    yield (b"HGETALL", key)
    yield (b"DEL", key)


    for cmd in (b"HLEN", b"HEXISTS", b"HSTRLEN", b"HSETNX", b"HMSET"):
        yield (cmd,)
        yield (cmd, key, b"one", b"two", b"three")
    for cmd in (b"HEXISTS", b"HSTRLEN"):
        yield (cmd, key)
    for kind in (b"missing", b"bytes", b"hash"):
        yield (b"DEL", key)
        if kind == b"bytes":
            yield (b"SET", key, b"bytes")
        if kind == b"hash":
            yield (b"hmset", key, field, b"1", b"", b"", field, b"\xff\x00")
        yield (b"EXPIREAT", key, b"4102444800")
        yield (b"hlen", key)
        yield (b"HEXISTS", key, b"")
        yield (b"HSTRLEN", key, field)
        yield (b"HSETNX", key, field, b"first")
        yield (b"hsetnx", key, field, b"second")
        yield (b"HMSET", key, b"other", b"v")
        yield (b"hexists", key, field)
        yield (b"hstrlen", key, field)
        yield (b"HLEN", key)
        yield (b"HGETALL", key)
        yield (b"EXPIRETIME", key)
    yield (b"DEL", key)


def hash_pairs(reply):
    # HGETALL guarantees field/value adjacency, but field order can vary.
    # Keep duplicates visible and check every RESP length and delimiter.
    header, data = reply.split(b"\r\n", 1)
    count = int(header[1:])
    assert header == b"*%d" % count and count >= 0 and count % 2 == 0
    parts = []
    pos = 0
    for _ in range(count):
        end = data.index(b"\r\n", pos)
        length = int(data[pos + 1:end])
        assert length >= 0 and data[pos:end] == b"$%d" % length
        pos = end + 2
        parts.append(data[pos:pos + length])
        pos += length
        assert data[pos:pos + 2] == b"\r\n"
        pos += 2
    assert pos == len(data)
    assert len(set(parts[::2])) == count // 2
    return sorted(zip(parts[::2], parts[1::2], strict=True))


def mixed_hashes():
    import random

    rng = random.Random(572)
    keys = [b"object:" + bytes([i]) for i in range(6)]
    fields = [b"", b"\xff\0", b"\r\n", b"count", b"x"]
    for _ in range(2048):
        key = rng.choice(keys)
        first, last = rng.choices(fields, k=2)
        value = rng.randbytes(rng.randrange(20))
        yield rng.choice([
            (b"HSET", key, first, value, last, b"123"),
            (b"HSETNX", key, last, value), (b"HMSET", key, first, value),
            (b"HDEL", key, first, last), (b"HMGET", key, last, first, last),
            (b"HEXISTS", key, first), (b"HLEN", key), (b"HSTRLEN", key, last),
            (b"SET", key, value), (b"SET", key, value, b"GET"),
            (b"EXPIRE", key, b"0"), (b"DEL", key), (b"GETDEL", key),
        ])
        yield (b"TYPE", key)
        yield (b"HGETALL", key)
        yield (b"MGET", key)
    yield (b"DEL", *keys)
