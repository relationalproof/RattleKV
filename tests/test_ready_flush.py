"""Force a batch larger than epoll's 128 slots and check the small-reply boundary."""
import os
import signal
import socket
import unittest
from contextlib import ExitStack

from support import ROOT, bulk, connect, frame, receive, running_server

CANDIDATE = ROOT / "build/ready-flush"


class SimultaneousReplies(unittest.TestCase):
    def check_batch(self, binary):
        with running_server("Baseline", baseline=binary) as (port, pid), ExitStack() as stack:
            peers = []
            for i in range(144):
                sock = stack.enter_context(connect(port))
                key = b"batch:%03d" % i
                data = bytes([i]) * (1, 4086, 4087, 4088)[i % 4]
                sock.sendall(frame(b"SET", key, data))
                self.assertEqual(receive(sock, 5), b"+OK\r\n")
                peers.append((sock, frame(b"GET", key), bulk(data)))

            # Pause only the freshly spawned test server. Make every
            # connection readable before allowing the next epoll wait.
            os.kill(pid, signal.SIGSTOP)
            try:
                os.waitid(os.P_PID, pid, os.WSTOPPED)
                for i, (sock, request, _) in enumerate(peers):
                    if i % 9 == 0:
                        sock.sendall(request + frame(b"PING")[:-1])
                    else:
                        sock.sendall(request)
                    if i % 9 == 1:
                        sock.shutdown(socket.SHUT_WR)
            finally:
                os.kill(pid, signal.SIGCONT)

            for i, (sock, request, expected) in enumerate(peers):
                self.assertEqual(receive(sock, len(expected)), expected)
                if i % 9 == 1:
                    self.assertEqual(sock.recv(1), b"")
                    continue
                if i % 9 == 0:
                    sock.sendall(b"\n")
                    self.assertEqual(receive(sock, 7), b"+PONG\r\n")
                sock.sendall(request + frame(b"PING"))
                self.assertEqual(receive(sock, len(expected) + 7), expected + b"+PONG\r\n")

    @unittest.skipUnless(CANDIDATE.is_file(), "build the ready-flush experiment")
    def test_deferred(self):
        self.check_batch(CANDIDATE)

    @unittest.skipUnless((ROOT / "build/reverse-flush").is_file(), "build the reverse-flush experiment")
    def test_reverse(self):
        self.check_batch(ROOT / "build/reverse-flush")

    @unittest.skipUnless((ROOT / "bazel-bin/rattlekv").is_file(), "build the release")
    def test_release(self):
        self.check_batch(ROOT / "bazel-bin/rattlekv")
