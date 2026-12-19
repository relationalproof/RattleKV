"""Redis comparisons for unordered set replies and shared key semantics."""
from support import bulk_array

ALGEBRA = (b"SINTER", b"SUNION", b"SDIFF")
UNORDERED = {b"SMEMBERS", *ALGEBRA}


def member_set(reply):
    members = bulk_array(reply)
    unique = set(members)
    assert len(unique) == len(members), "duplicate set member"
    return unique


def set_commands():
    key, member = b"set:\xff\0", b"\0\r\n\xff"
    for cmd, arity in [(b"SADD", 3), (b"SREM", 3), (b"SISMEMBER", 3),
                       (b"SMISMEMBER", 3), (b"SCARD", 2), (b"SMEMBERS", 2)]:
        for n in range(arity - 1):
            yield (cmd, *[key] * n)
        if cmd in (b"SISMEMBER", b"SCARD", b"SMEMBERS"):
            yield (cmd, *[key] * arity)
    for setup in [None, (b"SET", key, b"x"), (b"HSET", key, b"f", b"x")]:
        yield (b"DEL", key)
        if setup:
            yield setup
            yield (b"SADD", key, member)
        yield (b"SCARD", key)
        yield (b"SMEMBERS", key)
        yield (b"SISMEMBER", key, member)
        yield (b"SMISMEMBER", key, member, b"", member)
        yield (b"SREM", key, member)
        yield (b"TYPE", key)
    yield (b"DEL", key)
    yield (b"sAdD", key, member, member, b"", b"1", b"01", b"-0", b"0")
    yield (b"TYPE", key)
    yield (b"EXPIREAT", key, b"4102444800")
    yield (b"SADD", key, b"", member, b"0")
    yield (b"smismember", key, member, b"", b"not here", b"0", member)
    yield (b"sismember", key, member)
    yield (b"srem", key, member, member, b"01")
    yield (b"scard", key)
    yield (b"smembers", key)
    for cmd in [(b"GET",), (b"GETDEL",), (b"GETSET", b"bad"), (b"GETEX", b"PERSIST"),
                (b"SET", b"x", b"GET"), (b"SETNX", b"x"), (b"GETRANGE", b"0", b"-1"),
                (b"STRLEN",), (b"APPEND", b"x"), (b"SETRANGE", b"1", b"x"),
                (b"INCR",), (b"HSET", b"f", b"x"), (b"HDEL", b"f"), (b"HGETALL",),
                (b"MGET", key), (b"MSETNX", b"x", b"untouched", b"x")]:
        yield (cmd[0], key, *cmd[1:])
        yield (b"SMEMBERS", key)
        yield (b"EXPIRETIME", key)
    yield (b"TYPE", b"untouched")
    yield (b"SREM", key, b"", b"1", b"-0", b"0")
    yield (b"TYPE", key)
    yield (b"PTTL", key)
    yield (b"SADD", key, b"x")
    yield (b"TTL", key)
    yield (b"EXPIREAT", key, b"4102444800")
    yield (b"SET", key, b"str", b"XX", b"KEEPTTL")
    yield (b"EXPIRETIME", key)
    yield (b"DEL", key)
    # Cross Redis's compact integer encoding threshold, then add binary data.
    for i in range(0, 600, 30):
        yield (b"SADD", key, *[str(j).encode() for j in range(i, i + 30)])
    yield (b"SMEMBERS", key)
    yield (b"SADD", key, member, b"123", b"0123")
    yield (b"SMISMEMBER", key, *[str(j).encode() for j in range(590, 620)])
    yield (b"SMEMBERS", key)
    yield (b"DEL", key)


def algebra_commands():
    a, b, c, dest = b"set:a", b"set:b", b"set:c", b"set:out"
    missing, bad = b"missing:set", b"set:bad"
    for op in ALGEBRA:
        store = op + b"STORE"
        yield (op,)
        yield (store,)
        yield (store, dest)
        yield (b"DEL", a, b, c, dest, bad)
        yield (b"SET", bad, b"invalid")
        yield (b"SADD", a, b"", b"1", b"01", b"x", b"\xff")
        yield (b"SADD", b, b"x", b"1", b"\0")
        yield (b"SADD", c, b"x", b"\r\n")
        for keys in [(a,), (missing,), (a, b, c), (a, c, b, a), (a, a), (b, a),
                     (a, missing), (missing, a), (missing, bad), (a, bad, b), (b,) * 31]:
            yield (op.lower(), *keys)
        yield (b"HSET", dest, b"old", b"value")
        yield (b"EXPIREAT", dest, b"4102444800")
        yield (store, dest, missing, bad)
        yield (b"HGET", dest, b"old")
        yield (b"EXPIRETIME", dest)
        yield (store.lower(), dest, a, b)
        yield (b"SMEMBERS", dest)
        yield (b"TTL", dest)
        yield (b"EXPIREAT", dest, b"4102444800")
        yield (store, dest, missing)
        yield (b"TYPE", dest)
        yield (b"TTL", dest)
        for target, sources in [(b, (a, b)), (a, (a, c, b)), (c, (c,) * 30)]:
            yield (b"EXPIREAT", target, b"4102444800")
            yield (store, target, *sources)
            yield (b"SMEMBERS", target)
            yield (b"TTL", target)
    yield (b"DEL", a, b, c, dest, bad)


def move_commands():
    a, b, bad = b"from", b"to", b"bad:set"
    x, y = b"\xff\0", b"\r\n"
    for n in (0, 1, 2, 4):
        yield (b"SMOVE", *[a] * n)
    yield (b"SET", bad, b"string")
    yield (b"SMOVE", a, bad, x)
    yield (b"SMOVE", bad, bad, x)
    yield (b"SADD", a, x, y)
    yield (b"SADD", b, y)
    yield (b"EXPIREAT", a, b"4102444800")
    yield (b"EXPIREAT", b, b"4102444900")
    for src, dest, member in [(a, bad, x), (a, bad, b"missing"), (a, a, x),
                              (a, a, b"missing"), (a, b, x), (a, b, y), (b, a, x)]:
        yield (b"smove", src, dest, member)
        for key in (a, b):
            yield (b"SMEMBERS", key)
            yield (b"EXPIRETIME", key)
    yield (b"DEL", a, b, bad)


def cardinality_commands():
    a, b, bad = b"card:a", b"card:b", b"card:bad"
    yield (b"SADD", a, b"x", b"", b"01", b"1", b"z")
    yield (b"SADD", b, b"1", b"x", b"", b"y")
    yield (b"SET", bad, b"x")
    yield (b"SINTERCARD",)
    yield (b"SINTERCARD", b"1")
    for count in (b"0", b"-1", b"01", b"+1", b"x", b"2", b"9223372036854775807", b"9223372036854775808"):
        yield (b"SINTERCARD", count, a)
    for tail in [(), (b"LIMIT",), (b"other", b"2"), (b"limit", b"2", b"LIMIT", b"1"),
                 (b"LIMIT\x00ignored", b"2"), (b"limit", b"1", b"x")]:
        yield (b"sintercard", b"2", a, b, *tail)
    for cap in (b"0", b"1", b"2", b"3", b"4", b"04", b"-1", b"x", b"9223372036854775807"):
        for keys in [(a,), (a, b), (b, a), (a, a), (a, b, a), (a, b"missing", bad),
                     (a, b"missing"), (b"missing", bad), (bad, a)]:
            yield (b"SINTERCARD", str(len(keys)).encode(), *keys, b"limit", cap)
    yield (b"SINTERCARD", b"30", *([a] * 30))
    # The smallest source changes several times. Repeating the first key after
    # a swap must still preserve its membership test and all type checks.
    c, d, missing = b"card:\0c", b"card:\0d", b"card:none"
    yield (b"SADD", c, b"1", b"x", b"y")
    yield (b"SADD", d, b"1", b"y")
    for keys in [(d,), (c, c), (d, d, d), (c, d), (d, c), (a, b, c, d, a),
                 (a, b, a, b, d), (a, a, missing), (missing, missing, bad),
                 (bad, bad), (missing, bad), (d, missing, a, d, bad)]:
        cmd = (b"SINTERCARD", str(len(keys)).encode(), *keys)
        yield cmd
        for cap in (b"0", b"1", b"2", b"3", b"9223372036854775807"):
            yield (*cmd, b"LIMIT", cap)
    yield (b"DEL", c, d)
    yield (b"DEL", a, b, bad)


def mixed_sets():
    import random

    rng = random.Random(57189)
    keys = [b"s:mix:" + bytes([i]) for i in range(8)]
    members = [b"", b"\0", b"\r\n", b"1", b"01", b"\xff", b"42"]
    for _ in range(2048):
        key, first, second = rng.choices(keys, k=3)
        x, y = rng.choices(members, k=2)
        op = rng.choice(ALGEBRA)
        yield rng.choice([
            (b"SADD", key, x, y, x), (b"SADD", key, y), (b"SREM", key, x, y),
            (b"SMOVE", first, key, x), (op, first, second, key),
            (op + b"STORE", key, first, second), (op + b"STORE", key, first, key),
            (b"SINTERCARD", b"3", first, second, key, b"LIMIT", b"1"),
            (b"SMISMEMBER", key, x, y, x), (b"SET", key, x, b"GET"),
            (b"SET", key, x), (b"HSET", key, x, y), (b"DEL", key),
            (b"EXPIREAT", key, b"4102444800"), (b"EXPIRE", key, b"0"),
        ])
        yield (b"TYPE", key)
        yield (b"SMEMBERS", key)
        yield (b"EXPIRETIME", key)
    yield (b"DEL", *keys)
