"""Compare RESP2 bytes from the same seeded command stream and check framing."""
import random
import socket
import subprocess
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from support import REDIS, bulk, connect, frame, receive, running_server, server


def commands():
    rng = random.Random(723)
    keys = [b"", b"a\r\n", b"\0\xff"] + [rng.randbytes(7) for _ in range(80)]
    yield from [(b"PING",), (b"ping", b""), (b"ECHO", b"\r\n\0\xff"),
                (b"get",), (b"set", b"k"), (b"DEL",), (b"PING", b"a", b"b"),
                (b"ECHO",), (b"SET", b"", b""), (b"GET", b""),
                (b"SET", b"k", b"x"), (b"DEL", b"k", b"k"),
                (b"CONFIG", b"GET", b"save"), (b"CONFIG", b"GET", b"appendonly")]
    for _ in range(5000):
        key = rng.choice(keys)
        yield rng.choice([(b"sEt", key, rng.randbytes(rng.randrange(200))),
                          (b"GET", key), (b"DEL", key, rng.choice(keys))])
    for key in keys:
        yield (b"GET", key)


def check_stream(port, requests):
    with connect(port) as s:
        for start in range(0, len(requests), 100):
            batch = requests[start:start + 100]
            wire = b"".join(frame(*args) for args in batch)
            s.sendall(wire)
            for _ in batch:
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


def boundaries(port):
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
        assert read_reply(s).startswith(b"-ERR")
        s.sendall(frame(b"GET", b"k"))
        assert read_reply(s) == bulk(b"v")


def idle_after_burst(port, pid):
    # A stalled client must not keep the event loop spinning. With no
    # other clients, wait for Linux to report interruptible sleep.
    with connect(port) as s:
        s.sendall(frame(b"PING") * 4096)
        assert receive(s, 4096 * 7) == b"+PONG\r\n" * 4096
        deadline = time.monotonic() + 2
        while Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "S":
            if time.monotonic() > deadline:
                raise AssertionError("server did not sleep after the burst")
            time.sleep(0.005)
        s.sendall(frame(b"PING"))
        assert read_reply(s) == b"+PONG\r\n"


def main():
    requests = list(commands())
    with server("Redis") as ref, running_server("RattleKV") as (port, pid):
        for i, (expected, actual) in enumerate(zip(check_stream(ref, requests),
                                                  check_stream(port, requests), strict=True)):
            assert expected == actual, (i, requests[i], expected, actual)
        print(f"PASS {len(requests)} RESP2 replies matched Redis 7.2.4")
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda i: peer(port, i), range(16)))
        print("PASS split writes, large pipelines, concurrent clients and reconnects")
        backpressure(port)
        print("PASS slow reader, half-close, pending-write disconnect and descriptor reuse")
        boundaries(port)
        print("PASS 1 MiB frame limit and unsupported SET option leaves data intact")
        for bad in [b"*\r\n", b"*33\r\n", b"*1\r\n$999999999999999999999",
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
