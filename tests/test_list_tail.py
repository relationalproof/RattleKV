"""Checks for complete-response timing, CPU placement and archived samples."""
import unittest
from unittest.mock import patch

import list_tail as tail


class Fragments:
    def __init__(self, *chunks):
        self.chunks = iter(chunks)
        self.sent = []

    def sendall(self, data):
        self.sent.append(data)

    def recv(self, size):
        return next(self.chunks)


def report_fixture():
    trials = []
    for i, name in tail.rotation(4, tail.MODES):
        rows = [dict(case=label, depth=16, samples=16000, bytes_per_batch=size*16,
                     elapsed_ns=10000000, latency_ns=dict(p50=11, p99=35, p999=90, max=200),
                     busy=dict(cpu=.2, cpu16=.1, cpu17=.1),
                     server_cpu_ns=100000, server_wait_ns=0, client_cpu_ns=200000, client_wait_ns=200)
                for label, size in zip(tail.CASES, (71, 1141, 1142, 71, 1141), strict=True)]
        trials.append(dict(round=i, server=name, rows=rows))
    return dict(placements=[dict(server_cpu=0, client_cpu=1, siblings=["cpu16", "cpu17"],
                                 preflight=dict(host=.3, cores=[.1, .15])) for _ in range(4)],
                depth=16, samples=16000, rounds=4, warmup=1024, idle_us=0, trials=trials,
                sha256={name: name for name in tail.MODES})


class ListTail(unittest.TestCase):
    def test_nearest_rank(self):
        self.assertEqual(tail.distribution(list(range(16000, 0, -1))),
                         dict(p50=8000, p99=15840, p999=15984, max=16000))
        self.assertEqual(tail.distribution(list(range(1, 1002)))["p999"], 1000)
        with self.assertRaises(ValueError):
            tail.distribution([])

    def test_avoid_busy_siblings_and_respect_affinity(self):
        groups = {(0, 4): {0, 4}, (1, 5): {5}, (2, 6): {2, 6}}
        busy = {0: 0, 4: .9, 1: .01, 5: .12, 2: .1, 6: .09}
        self.assertEqual(tail.choose_cores(groups, busy), [(.1, 6), (.12, 5)])
        with self.assertRaises(ValueError):
            tail.choose_cores({(0, 4): {0}}, busy)

    def test_quiet_timeout_does_not_fall_back_to_busy_cores(self):
        with patch.object(tail, "topology", side_effect=lambda c: {c}), \
                patch.object(tail, "ticks", return_value={}), \
                patch.object(tail, "utilization", return_value=.6), \
                patch.object(tail.time, "sleep"), \
                patch.object(tail.time, "monotonic", side_effect=[0, 1]):
            with self.assertRaises(TimeoutError):
                tail.quiet_pair({0, 1}, 1)

    def test_preflight_checks_both_cores_and_host(self):
        groups = {0: {0, 2}, 1: {1, 3}}
        start = {k: (0, 0) for k in ("cpu", "cpu0", "cpu1", "cpu2", "cpu3")}
        busy = dict.fromkeys(start, (100, 90))
        busy["cpu2"] = (100, 30)
        quiet = dict(busy, cpu=(100, 80), cpu1=(100, 100), cpu2=(100, 90), cpu3=(100, 95))
        with patch.object(tail, "topology", side_effect=groups.get), \
                patch.object(tail, "ticks", side_effect=[start, busy, start, quiet]), \
                patch.object(tail.time, "sleep"), \
                patch.object(tail.time, "monotonic", side_effect=[0, 1, 2]):
            server, client, pre = tail.quiet_pair({0, 1}, 3)
        self.assertEqual((server, client), (1, 0))
        self.assertEqual(pre, dict(host=.2, cores=[.05, .1], waited=2))

    def test_multi_read_and_wrong_reply(self):
        with patch.object(tail, "WARM", 0), patch.object(tail, "ticks",
                side_effect=[{"cpu": (10, 4)}, {"cpu": (20, 9)}] * 3), \
                patch.object(tail, "sched", return_value=(0, 0)):
            sock = Fragments(b"ab", b"c", b"abc")
            row = tail.measure(sock, 1, "test", b"x", b"abc", 1, 2, [], 0)
            self.assertEqual(sock.sent, [b"xx"])
            self.assertEqual(row["bytes_per_batch"], 6)
            self.assertEqual(row["busy"]["cpu"], 0.5)
            with self.assertRaisesRegex(ValueError, "incorrect"):
                tail.measure(Fragments(b"wrong!"), 1, "test", b"x", b"abc", 1, 2, [], 0)
            with self.assertRaises(EOFError):
                tail.measure(Fragments(b"abc", b""), 1, "test", b"x", b"abc", 1, 2, [], 0)

    def test_rotation_and_workload(self):
        report = report_fixture()
        tail.validate(report)
        report["trials"][0]["rows"][1]["bytes_per_batch"] = 1141
        with self.assertRaisesRegex(ValueError, "workload"):
            tail.validate(report)
        report = report_fixture()
        report["trials"][0]["server"] = "Redis"
        with self.assertRaisesRegex(ValueError, "rotation"):
            tail.validate(report)

    def test_inconsistent_tail_or_load(self):
        report = report_fixture()
        report["trials"][0]["rows"][0]["latency_ns"]["p999"] = 30
        with self.assertRaisesRegex(ValueError, "latency"):
            tail.validate(report)
        report = report_fixture()
        report["placements"][1]["preflight"]["cores"][1] = .95
        with self.assertRaisesRegex(ValueError, "preflight"):
            tail.validate(report)
