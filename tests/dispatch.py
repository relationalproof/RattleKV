"""Check single-store execution from independent, stationary epoll loops."""
import os
import signal
import socket
import subprocess
import time
from contextlib import ExitStack
from pathlib import Path

from balance import concurrent_increments
from owners import expiry, pipeline
from shards import conditional_writes, deadlines, distinct_loops, moves, request, snapshots
from support import ROOT, bulk, connect, frame, receive, running_server


def registrations(pid):
    # Counts alone would miss a swap between two loops.
    loops = {}
    for path in Path(f"/proc/{pid}/fdinfo").iterdir():
        sockets = {int(line.split()[1]) for line in path.read_text().splitlines() if line.startswith("tfd:")}
        if sockets:
            loops[path.name] = sockets
    return loops


def invalid_modes():
    env = {k: v for k, v in os.environ.items() if not k.startswith("RATTLEKV_")}
    conflicts = ["HYBRID", "OWNERS", "WORKERS", "HYBRID_BALANCE"]
    settings = [{"RATTLEKV_DISPATCH": count} for count in ("1", "65", "x")]
    settings += [{"RATTLEKV_DISPATCH": "4", "RATTLEKV_" + key: "4"} for key in conflicts]
    settings += [{"RATTLEKV_DISPATCH": "4", "RATTLEKV_DISPATCH_BUFFERS": n} for n in ("0", "3", "x")]
    settings.append({"RATTLEKV_DISPATCH_BUFFERS": "2"})
    settings.append({"RATTLEKV_DISPATCH_ACCEPT": "balanced"})
    settings.append({"RATTLEKV_DISPATCH": "4", "RATTLEKV_DISPATCH_ACCEPT": "bad"})
    settings.append({"RATTLEKV_DISPATCH_PARSE": "io"})
    settings.append({"RATTLEKV_DISPATCH": "4", "RATTLEKV_DISPATCH_PARSE": "bad"})
    for options in settings:
        result = subprocess.run([ROOT / "bazel-bin/rattlekv", "0"], timeout=5, capture_output=True,
                                env={**env, **options})
        assert result.returncode and b"dispatch" in result.stderr.lower(), result


def wait_counts(pid, counts):
    deadline = time.monotonic() + 5
    while True:
        try:
            loops = registrations(pid)
        except FileNotFoundError:
            loops = {}  # A socket closed between listing and reading fdinfo.
        # Each loop has one copy of the listener.
        if sorted(len(fds) - 1 for fds in loops.values()) == counts:
            return loops
        if time.monotonic() >= deadline:
            raise AssertionError((counts, loops))
        time.sleep(0.005)


def placement(parse, buffers, binary=None):
    target = "Baseline" if binary else "RattleKV"
    with running_server(target, baseline=binary, dispatch=4, buffers=buffers, parse=parse,
                        accept="balanced") as (port, pid), ExitStack() as stack:
        before = wait_counts(pid, [0, 0, 0])
        groups = {loop: [] for loop in before}
        for _ in range(12):
            peer = stack.enter_context(connect(port))
            assert request(peer, b"PING") == b"+PONG\r\n"
            after = registrations(pid)
            loop, = [key for key in before if after[key] != before[key]]
            groups[loop].append(peer)
            before = after
        assert sorted(map(len, groups.values())) == [4, 4, 4]
        # Empty one loop via both receive EOF and a final error reply.
        for i, peer in enumerate(next(iter(groups.values()))):
            if i % 2:
                assert request(peer, b"PING") == b"+PONG\r\n"
                peer.sendall(frame(b"PING")[:-2] + b"xx")
                assert receive(peer, 21) == b"-ERR Protocol error\r\n"
                assert peer.recv(1) == b""
            peer.close()
        wait_counts(pid, [0, 4, 4])
        # Idle sockets count before their first read. Close one unread
        # and fill the gap again while the other two loops stay occupied.
        idle = [stack.enter_context(connect(port)) for _ in range(4)]
        wait_counts(pid, [4, 4, 4])
        idle.pop().close()
        wait_counts(pid, [3, 4, 4])
        peers = idle + [stack.enter_context(connect(port)) for _ in range(53)]
        for i, peer in enumerate(peers):
            peer.sendall(frame(b"ECHO", bytes([i])) + frame(b"PING"))
        for i, peer in enumerate(peers):
            expected = bulk(bytes([i])) + b"+PONG\r\n"
            assert receive(peer, len(expected)) == expected
        wait_counts(pid, [21, 21, 22])


def burst(port, pid, size, empty=None, increments=32, *, closed_prefix=0):
    # A single frontend sees all ready sockets together. Queue the entire
    # burst before letting the disposable server return from epoll_wait.
    with ExitStack() as stack:
        peers = [stack.enter_context(connect(port)) for _ in range(size)]
        for peer in peers:
            assert request(peer, b"PING") == b"+PONG\r\n"
        expected = {}
        os.kill(pid, signal.SIGSTOP)
        try:
            assert os.WIFSTOPPED(os.waitpid(pid, os.WUNTRACED)[1])
            for i, peer in enumerate(peers):
                if (i < closed_prefix or (empty == "first" and i < size // 2)
                        or (empty == "last" and i >= size // 2)):
                    peer.shutdown(socket.SHUT_WR)
                    continue
                tag = bytes([i, 0, 255])
                key = b"burst" + tag
                peer.sendall(frame(b"SET", key, b"0") + frame(b"INCR", key) * increments + frame(b"ECHO", tag))
                expected[peer] = b"+OK\r\n" + b"".join(b":%d\r\n" % n for n in range(1, increments + 1)) + bulk(tag)
        finally:
            os.kill(pid, signal.SIGCONT)
        for peer in peers:
            if peer in expected:
                reply = expected[peer]
                assert receive(peer, len(reply)) == reply
                assert request(peer, b"PING") == b"+PONG\r\n"
            else:
                assert peer.recv(1) == b""


def adaptive_boundaries(port, pid):
    # Leave each input below the byte threshold while varying the client count.
    for size in (3, 4, 5, 3):
        burst(port, pid, size, increments=2)
    # Cross the byte threshold repeatedly on one socket. A complete command
    # before a partial frame lets us synchronize before sending the last byte.
    with connect(port) as peer:
        key = b"adaptive-counter"
        assert request(peer, b"SET", key, b"0") == b"+OK\r\n"
        add = frame(b"INCR", key)
        overhead = len(add + frame(b"ECHO", b"x" * 100)) - 100
        for i, size in enumerate((511, 512, 513, 512, 511), 1):
            tag = bytes([i]) * (size + 1 - overhead)
            pipeline_data = add + frame(b"ECHO", tag)
            assert len(pipeline_data[:-1]) == size
            peer.sendall(pipeline_data[:-1])
            expected = b":%d\r\n" % i
            assert receive(peer, len(expected)) == expected
            peer.sendall(pipeline_data[-1:] + frame(b"PING"))
            expected = bulk(tag) + b"+PONG\r\n"
            assert receive(peer, len(expected)) == expected


def rolling_tails(port, pid):
    # Every connection needs several turns. Its descriptor can still
    # be ready for writing while the owner has the client's next batch.
    data = b"v" * 65526
    reply = bulk(data)
    assert len(reply) == 65536
    with ExitStack() as stack:
        peers = [stack.enter_context(connect(port)) for _ in range(24)]
        assert request(peers[0], b"SET", b"rolling-value", data) == b"+OK\r\n"
        for peer in peers:
            assert request(peer, b"PING") == b"+PONG\r\n"
        os.kill(pid, signal.SIGSTOP)
        try:
            assert os.WIFSTOPPED(os.waitpid(pid, os.WUNTRACED)[1])
            for i, peer in enumerate(peers):
                key = b"counter" + bytes([i])
                pair = frame(b"GET", b"rolling-value") + frame(b"INCR", key)
                peer.sendall(frame(b"SET", key, b"0") + pair * 6 + frame(b"ECHO", key))
                peer.shutdown(socket.SHUT_WR)
        finally:
            os.kill(pid, signal.SIGCONT)
        for i, peer in enumerate(peers):
            assert receive(peer, 5) == b"+OK\r\n"
            for n in range(1, 7):
                expected = reply + b":%d\r\n" % n
                assert receive(peer, len(expected)) == expected
            tag = bulk(b"counter" + bytes([i]))
            assert receive(peer, len(tag)) == tag
            assert peer.recv(1) == b""


def parser_tails(port):
    key = b"count\0\xff"
    add = frame(b"INCR", key)
    ping = frame(b"PING")
    with connect(port) as s:
        assert request(s, b"SET", key, b"0") == b"+OK\r\n"
        # Land on both sides of a 256-argument budget, including a
        # two-argument command that cannot fit in the remaining slot.
        for value, n in enumerate((254, 255, 256, 257), 1):
            s.sendall(ping * n + add + frame(b"ECHO", b""))
            expected = b"+PONG\r\n" * n + b":%d\r\n" % value + bulk(b"")
            assert receive(s, len(expected)) == expected
        # An incomplete frame leaves no offsets behind in the next batch.
        pair = frame(b"MSET", b"a", b"v", b"b", b"w")
        s.sendall(add + pair[:-1])
        assert receive(s, 4) == b":5\r\n"
        s.sendall(pair[-1:] + frame(b"MGET", *([b"b"] * 31)) + add)
        expected = b"+OK\r\n*31\r\n" + bulk(b"w") * 31 + b":6\r\n"
        assert receive(s, len(expected)) == expected
        # Each GET alone fills the reply budget. Parsed tail commands
        # must resume exactly once, including the final protocol error.
        data = b"x" * 65526
        assert len(bulk(data)) == 65536
        assert request(s, b"SET", b"fill", data) == b"+OK\r\n"
        bad = frame(b"SET", key, b"wrong")[:-2] + b"xx"
        s.sendall((frame(b"GET", b"fill") + add) * 3 + bad + add)
        expected = b"".join(bulk(data) + b":%d\r\n" % i for i in (7, 8, 9))
        expected += b"-ERR Protocol error\r\n"
        assert receive(s, len(expected)) == expected
        assert s.recv(1) == b""
    with connect(port) as s:
        assert request(s, b"GET", key) == bulk(b"9")


def races(buffers, parse, binary=None):
    target = "Baseline" if binary else "RattleKV"
    with (running_server(target, baseline=binary, dispatch=4, buffers=buffers, parse=parse) as (port, pid),
          ExitStack() as stack):
        clients = distinct_loops(port, pid, stack, loops=3)
        assert len(list(Path(f"/proc/{pid}/task").iterdir())) == 4
        before = registrations(pid)
        assert len(before) == 3
        key = b"shared-counter"
        concurrent_increments(clients, key)
        assert request(clients[0], b"GET", key) == bulk(b"256")
        snapshots(clients)
        conditional_writes(clients)
        moves(clients)
        deadlines(clients)
        assert registrations(pid) == before
        print("PASS cross-loop increments, snapshots, conditional writes, moves and deadlines")
    with running_server(target, baseline=binary, dispatch=2, buffers=buffers, parse=parse) as (port, pid):
        parser_tails(port)
        print("PASS argument budget, partial frames and errors after full reply buffers")
        pipeline(port, 8)
        expiry(port, 8)
        print("PASS one frontend, large half-closed pipeline and idle expiry")

        if buffers == "adaptive":
            adaptive_boundaries(port, pid)
            print("PASS adaptive client and byte thresholds with incomplete frames")
        if buffers in ("rolling", "adaptive", "whole", "gather"):
            rolling_tails(port, pid)
            print("PASS overlapping reply-limited pipelines with half closes")
        if buffers in (2, "rolling", "adaptive", "whole", "gather"):
            if buffers == "gather":
                # Leave seven live reads among the first 128 notifications,
                # then queue more than one extra pass can accept.
                burst(port, pid, 249, closed_prefix=121)
                print("PASS closed prefix and more than 120 additional clients")
            for size in (1, 7, 8, 9, 128, 129):
                burst(port, pid, size)
            for empty in ("first", "last"):
                burst(port, pid, 16, empty)
            print("PASS split boundaries, both empty-half cases and batch reuse")


if __name__ == "__main__":
    invalid_modes()
    print("PASS invalid dispatch counts, buffer depths and conflicting modes")
    for parse in ("owner", "io"):
        for buffers in (1, 2, "rolling", "adaptive"):
            print(f"dispatch parser={parse} buffers={buffers}")
            placement(parse, buffers)
            print("PASS balanced idle, close, refill and burst placement")
            races(buffers, parse)
