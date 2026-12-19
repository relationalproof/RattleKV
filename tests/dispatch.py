"""Check single-store execution from independent, stationary epoll loops."""
import os
import signal
import socket
import subprocess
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
    assert len(loops) == 3
    return loops


def invalid_modes():
    env = {k: v for k, v in os.environ.items() if not k.startswith("RATTLEKV_")}
    conflicts = ["HYBRID", "OWNERS", "WORKERS", "HYBRID_BALANCE"]
    settings = [{"RATTLEKV_DISPATCH": count} for count in ("1", "65", "x")]
    settings += [{"RATTLEKV_DISPATCH": "4", "RATTLEKV_" + key: "4"} for key in conflicts]
    settings += [{"RATTLEKV_DISPATCH": "4", "RATTLEKV_DISPATCH_BUFFERS": n} for n in ("0", "3", "x")]
    settings.append({"RATTLEKV_DISPATCH_BUFFERS": "2"})
    for options in settings:
        result = subprocess.run([ROOT / "bazel-bin/rattlekv", "0"], timeout=5, capture_output=True,
                                env={**env, **options})
        assert result.returncode and b"dispatch" in result.stderr.lower(), result


def burst(port, pid, size, empty=None):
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
                if (empty == "first" and i < size // 2) or (empty == "last" and i >= size // 2):
                    peer.shutdown(socket.SHUT_WR)
                    continue
                tag = bytes([i, 0, 255])
                key = b"burst" + tag
                peer.sendall(frame(b"SET", key, b"0") + frame(b"INCR", key) * 32 + frame(b"ECHO", tag))
                expected[peer] = b"+OK\r\n" + b"".join(b":%d\r\n" % n for n in range(1, 33)) + bulk(tag)
        finally:
            os.kill(pid, signal.SIGCONT)
        for peer in peers:
            if peer in expected:
                reply = expected[peer]
                assert receive(peer, len(reply)) == reply
                assert request(peer, b"PING") == b"+PONG\r\n"
            else:
                assert peer.recv(1) == b""


def races(buffers):
    with running_server("RattleKV", dispatch=4, buffers=buffers) as (port, pid), ExitStack() as stack:
        clients = distinct_loops(port, pid, stack, loops=3)
        assert len(list(Path(f"/proc/{pid}/task").iterdir())) == 4
        before = registrations(pid)
        key = b"shared-counter"
        concurrent_increments(clients, key)
        assert request(clients[0], b"GET", key) == bulk(b"256")
        snapshots(clients)
        conditional_writes(clients)
        moves(clients)
        deadlines(clients)
        assert registrations(pid) == before
        print("PASS cross-loop increments, snapshots, conditional writes, moves and deadlines")
    with running_server("RattleKV", dispatch=2, buffers=buffers) as (port, pid):
        pipeline(port, 8)
        expiry(port, 8)
        print("PASS one frontend, large half-closed pipeline and idle expiry")

        if buffers == 2:
            for size in (7, 8, 9, 128, 129):
                burst(port, pid, size)
            for empty in ("first", "last"):
                burst(port, pid, 16, empty)
            print("PASS split boundaries, both empty-half cases and batch reuse")


if __name__ == "__main__":
    invalid_modes()
    print("PASS invalid dispatch counts, buffer depths and conflicting modes")
    for buffers in (1, 2):
        races(buffers)
