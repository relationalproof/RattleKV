"""Redis differential cases for ordered binary list elements."""

MIN, MAX = b"-9223372036854775808", b"9223372036854775807"
BAD = [b"+1", b"-0", b"01", b"1\0", b"1.0", b"9223372036854775808", b"-9223372036854775809"]


def list_boundaries():
    key = b"ends:\x00"
    for push, pop, opposite in ((b"LPUSH", b"LPOP", b"RPOP"), (b"RPUSH", b"RPOP", b"LPOP")):
        # Cross three 512-element blocks with distinct binary values.
        for start in range(0, 1537, 29):
            values = [i.to_bytes(2, "big") for i in range(start, min(start + 29, 1537))]
            yield (push, key, *values)
        yield (b"EXPIREAT", key, b"4102444800")
        for i in (0, 1, 511, 512, 513, 1023, 1024, 1025, 1535, 1536, 1537):
            for index in (i, -i - 1):
                yield (b"LINDEX", key, str(index).encode())
        yield (b"LRANGE", key, b"0", b"-1")
        # Leave two partial ends, refill from both sides and drain
        # through a block boundary. Check order and the final deletion.
        yield (pop, key, b"2")
        yield (opposite, key, b"511")
        for i in range(36):
            values = [bytes([i, j, 0xff]) for j in range(30)]
            yield (b"RPUSH" if i % 2 else b"LPUSH", key, *values)
        yield (b"LRANGE", key, b"0", b"-1")
        for cmd, count in ((opposite, b"512"), (pop, b"513"), (opposite, b"0"), (pop, b"9999")):
            yield (cmd, key, count)
            yield (b"LLEN", key)
            yield (b"EXPIRETIME", key)
            yield (b"LRANGE", key, b"509", b"515")
            yield (b"TYPE", key)


def list_promotion():
    key = b"promote:\xff"
    for push, pop, opposite in ((b"LPUSH", b"LPOP", b"RPOP"), (b"RPUSH", b"RPOP", b"LPOP")):
        # Rotate the deque so the promoted full block spans both physical slices.
        for start in range(0, 512, 16):
            yield (push, key, *(i.to_bytes(2, "big") for i in range(start, start + 16)))
        yield (b"EXPIREAT", key, b"4102444800")
        yield (opposite, key, b"13")
        yield (push, key, *(bytes([i, 255]) for i in range(12)))
        for value in (None, b"", b"\0\r\n"):
            if value is not None:
                yield (push, key, value)
            yield (b"LLEN", key)
            yield (b"TYPE", key)
            yield (b"EXPIRETIME", key)
            yield (b"LRANGE", key, b"0", b"-1")
            yield (b"LRANGE", key, b"8", b"17")
            yield (b"LRANGE", key, b"-18", b"-9")
        yield (pop, key, b"510")
        yield (b"LRANGE", key, b"0", b"-1")
        for start in range(0, 512, 16):
            yield (push, key, *(i.to_bytes(2, "little") for i in range(start, start + 16)))
        yield (b"LRANGE", key, b"0", b"-1")
        yield (b"EXPIRETIME", key)
        yield (opposite, key, b"515")
        yield (b"TYPE", key)
        yield (b"EXPIRETIME", key)


def list_reply_sizes():
    # Cover every one- and two-digit bulk header, the generic fallback
    # and both physical ends of a promoted queue.
    key = b"reply:sizes"
    sizes = [*range(130), 255, 999, 1000]
    values = [(b"\xff\0\r\n" * 250)[:size] for size in sizes]
    for pop in (b"LPOP", b"RPOP"):
        for repeat in range(4):
            for start in range(0, len(values), 16):
                yield (b"RPUSH", key, *values[start:start + 16])
            if repeat in (0, 3):
                for i in range(len(values)):
                    yield (b"LINDEX", key, str(-i - 1).encode())
        yield (b"LRANGE", key, b"0", b"-1")
        for _ in values:
            yield (pop, key)
        yield (pop, key, b"1000")
        yield (b"TYPE", key)


def list_commands():
    yield from list_reply_sizes()
    yield from list_promotion()
    yield from list_boundaries()
    key = b"list:\x00\xff"
    for cmd, arity in [(b"LPUSH", 3), (b"RPUSH", 3), (b"LLEN", 2), (b"LINDEX", 3), (b"LRANGE", 4)]:
        for n in range(arity - 1):
            yield (cmd, *[key] * n)
        if cmd in (b"LLEN", b"LINDEX", b"LRANGE"):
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
        yield (b"LINDEX", key, b"bad")
        yield (b"LINDEX", key, b"0")
        yield (b"TYPE", key)
    yield (b"DEL", key)
    yield (b"lPuSh", key, b"", b"x", b"\r\n\xff", b"x")
    yield (b"EXPIREAT", key, b"4102444800")
    yield (b"rpush", key, b"\0", b"zz")
    yield (b"TYPE", key)
    yield (b"llen", key)
    indices = [MIN, b"-7", b"-6", b"-5", b"-1", b"0", b"1", b"5", b"6", b"7", MAX]
    for index in indices + BAD + [b"-3", b"2", b"4"]:
        yield (b"lInDeX", key, index)
    yield (b"EXPIRETIME", key)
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
    for index in (b"-967", b"-966", b"-1", b"0", b"965", b"966"):
        yield (b"LINDEX", key, index)
    yield (b"SET", key, b"bytes", b"XX", b"KEEPTTL")
    yield (b"EXPIRETIME", key)
    yield (b"GET", key)
    yield (b"DEL", key)


def pop_commands():
    key = b"queue:\xff\x00"
    for cmd in (b"LPOP", b"RPOP"):
        yield (cmd,)
        yield (cmd, key, b"1", b"1")
        for setup in [None, (b"SET", key, b"str"), (b"SADD", key, b"1"),
                      (b"HSET", key, b"f", b"v"),
                      (b"RPUSH", key, b"first", b"", b"\xff\0", b"\r\n", b"last")]:
            yield (b"DEL", key)
            if setup:
                yield setup
                yield (b"EXPIREAT", key, b"4102444800")
            for count in [*BAD, MIN, b"-1", b"0", None, b"1", b"2", MAX]:
                yield (cmd.lower(), key) if count is None else (cmd, key, count)
                yield (b"LRANGE", key, b"0", b"-1")
                yield (b"EXPIRETIME", key)
            yield (b"TYPE", key)
        yield (b"RPUSH", key, b"new")
        yield (b"TTL", key)
        yield (cmd, key)
        yield (b"EXISTS", key)


def mixed_lists():
    import random

    rng = random.Random(4132)
    key = b"list:mix"
    for i in range(2048):
        values = [rng.randbytes(rng.randrange(20)) for _ in range(3)]
        start, stop = [str(rng.randint(-20, 20)).encode() for _ in range(2)]
        count = str(rng.randint(0, 7)).encode()
        yield rng.choice([(b"LPUSH", key, *values), (b"RPUSH", key, *values),
                          (b"LPUSH", key, values[0]), (b"RPUSH", key, values[-1]),
                          (b"LPOP", key, count), (b"RPOP", key, count),
                          (b"LPOP", key), (b"RPOP", key), (b"LRANGE", key, start, stop)])
        yield (b"LLEN", key)
        yield (b"LRANGE", key, b"0", b"-1")
    yield (b"DEL", key)
