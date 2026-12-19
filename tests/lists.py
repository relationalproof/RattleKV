"""Redis differential cases for ordered binary list elements."""

MIN, MAX = b"-9223372036854775808", b"9223372036854775807"
BAD = [b"+1", b"-0", b"01", b"1\0", b"1.0", b"9223372036854775808", b"-9223372036854775809"]


def list_commands():
    key = b"list:\x00\xff"
    for cmd, arity in [(b"LPUSH", 3), (b"RPUSH", 3), (b"LLEN", 2), (b"LRANGE", 4)]:
        for n in range(arity - 1):
            yield (cmd, *[key] * n)
        if cmd in (b"LLEN", b"LRANGE"):
            yield (cmd, *[key] * arity)
    for setup in [None, (b"SET", key, b"str"), (b"HSET", key, b"f", b"v"), (b"SADD", key, b"x")]:
        yield (b"DEL", key)
        if setup:
            yield setup
            yield (b"LPUSH", key, b"x")
            yield (b"RPUSH", key, b"y")
        yield (b"LLEN", key)
        yield (b"LRANGE", key, b"0", b"-1")
        yield (b"LRANGE", key, b"bad", b"1")
        yield (b"TYPE", key)
    yield (b"DEL", key)
    yield (b"lPuSh", key, b"", b"x", b"\r\n\xff", b"x")
    yield (b"EXPIREAT", key, b"4102444800")
    yield (b"rpush", key, b"\0", b"zz")
    yield (b"TYPE", key)
    yield (b"llen", key)
    indices = [MIN, b"-7", b"-6", b"-5", b"-1", b"0", b"1", b"5", b"6", b"7", MAX]
    for start in indices:
        for stop in indices:
            yield (b"lrange", key, start, stop)
    for bad in BAD:
        yield (b"LRANGE", key, bad, b"0")
        yield (b"LRANGE", key, b"0", bad)
    for cmd in [(b"GET",), (b"GETDEL",), (b"GETEX", b"PERSIST"), (b"MGET", key),
                (b"SET", b"v", b"GET"), (b"SETNX", b"x"), (b"STRLEN",), (b"INCR",),
                (b"APPEND", b"z"), (b"SADD", b"x"), (b"SREM", b"x"), (b"SMEMBERS",),
                (b"HSET", b"f", b"x"), (b"HGET", b"f"), (b"HDEL", b"f")]:
        yield (cmd[0], key, *cmd[1:])
        yield (b"LRANGE", key, b"0", b"-1")
        yield (b"EXPIRETIME", key)
    for i in range(32):
        values = [bytes([i, j]) * 30 for j in range(30)]
        yield (b"LPUSH" if i % 2 else b"RPUSH", key, *values)
    yield (b"LRANGE", key, MIN, MAX)
    yield (b"SET", key, b"bytes", b"XX", b"KEEPTTL")
    yield (b"EXPIRETIME", key)
    yield (b"GET", key)
    yield (b"DEL", key)
