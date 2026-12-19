"""Force buffer depletion and cancellation on a real multishot socket."""
import os
import socket
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from check import ring_capacity
from support import bulk, connect, frame, receive, running_server


def exercise():
    # A fresh process lets us attribute diagnostic markers to this workload.
    with tempfile.TemporaryFile() as log, patch.dict(os.environ, RATTLEKV_URING_TRACE="1"):
        with running_server("Multishot", stdout=log) as (port, pid):
            key = b"blocked"
            value = bytes(range(256)) * 1024
            with ThreadPoolExecutor(max_workers=1) as pool, connect(port) as slow, connect(port) as other:
                slow.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 65536)
                other.sendall(frame(b"SET", key, value))
                assert receive(other, 5) == b"+OK\r\n"
                # Withhold reads while the server has 16 MiB of replies.
                # Follow with much more input than one slot can hold.
                slow.sendall(frame(b"GET", key) * 64)
                assert slow.recv(1, socket.MSG_PEEK) == b"$"
                # Ignore any depletion during the large SET on the other socket.
                offset = log.tell()
                tokens = [bytes([i]) * (16384 + i) for i in range(16)]

                def send_tail():
                    slow.sendall(frame(b"SET", b"queued", b"done"))
                    slow.sendall(b"".join(frame(b"ECHO", t) for t in tokens) + frame(b"PING"))
                    slow.shutdown(socket.SHUT_WR)

                tail = pool.submit(send_tail)
                deadline = time.monotonic() + 3
                while b"recv ENOBUFS\n" not in os.pread(log.fileno(), log.tell() - offset, offset):
                    if time.monotonic() > deadline:
                        raise AssertionError("receive buffers did not run out")
                    time.sleep(0.005)
                # The read-ahead must not execute against the pending output vector.
                other.sendall(frame(b"PING") + frame(b"GET", b"queued"))
                assert receive(other, 12) == b"+PONG\r\n$-1\r\n"
                reply = bulk(value)
                for _ in range(64):
                    assert receive(slow, len(reply)) == reply
                tail.result()
                assert receive(slow, 5) == b"+OK\r\n"
                for token in tokens:
                    expected = bulk(token)
                    assert receive(slow, len(expected)) == expected
                assert receive(slow, 7) == b"+PONG\r\n"
                assert slow.recv(1) == b""
                other.sendall(frame(b"GET", b"queued"))
                assert receive(other, 10) == bulk(b"done")

            # Leave the write side open so the server must cancel the
            # receive when it finishes writing the protocol error.
            for i in range(32):
                with connect(port) as client:
                    token = bytes([i]) + b"\0\xff"
                    client.sendall(frame(b"ECHO", token) + b"!\r\n")
                    expected = bulk(token) + b"-ERR Protocol error\r\n"
                    assert receive(client, len(expected)) == expected
                    assert client.recv(1) == b""
            assert b"cancel completed\n" in os.pread(log.fileno(), log.tell(), 0)
            # Even a single leaked cancellation slot prevents this from completing.
            ring_capacity(port, pid)
    print("PASS multishot ENOBUFS recovery, ordered half-close, cancellation and reuse")


if __name__ == "__main__":
    exercise()
