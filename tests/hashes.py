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
