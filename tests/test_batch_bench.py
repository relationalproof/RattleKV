"""Verify bounded gather accounting, order and handoff denominators."""
import io
import unittest
from contextlib import redirect_stdout
from itertools import permutations

from batch_bench import (CONTROLS, POLICIES, WINDOW, report_pooled, summarize, trials,
                         validate_counts, validate_hardware)


class BatchBenchmark(unittest.TestCase):
    def test_focus_permutations(self):
        rows = list(trials(True, 6))
        for depth in (1, 16):
            order = [tuple(m for i, m, _, d, _ in rows if i == n and d == depth) for n in range(1, 7)]
            self.assertCountEqual(order, list(permutations(POLICIES)))
        with self.assertRaisesRegex(ValueError, "six rounds"):
            list(trials(True, 5))

    def test_control_order(self):
        rows = list(trials(False, 6))
        self.assertEqual(len(rows), 216)
        for case in ("GET", "split", "SINTERCARD"):
            for depth in (1, 16):
                modes = [m for _, m, c, d, _ in rows if (c, d) == (case, depth)]
                for pos in range(6):
                    self.assertCountEqual(modes[pos::6], CONTROLS)

    def test_windows(self):
        # Both discarded windows overlap work outside the measured interval.
        edge = b"work 0 0 0 0 0\n"
        data = edge + b"work 512 8192 100 50 112\n" * 10 + edge
        self.assertEqual(summarize(data, "gather"),
                         dict(batches=1280, entries=5120, commands=81920,
                              extra=1000, useful=500, added=1120))
        with self.assertRaisesRegex(ValueError, "insufficient"):
            summarize(edge * 11, "whole")
        with self.assertRaisesRegex(ValueError, "counts"):
            summarize(data, "rolling")

    def test_gather_limits(self):
        # Seven first-pass clients and 120 additional clients are valid.
        data = b"work 16256 16256 128 128 15360\n" * 12
        self.assertEqual(summarize(data, "gather")["added"], 153600)
        for record in (b"127 127 0 0 0", b"512 0 0 0 0", b"512 512 129 0 0",
                       b"512 512 10 11 20", b"512 512 1 1 121", b"1024 1024 128 0 0",
                       b"128 128 1 1 1", b"512 512 1 1 0"):
            with self.subTest(record=record), self.assertRaises(ValueError):
                summarize((b"work " + record + b"\n") * 12, "gather")

    def test_pool_only_matched_focus_trials(self):
        rows = [dict(round=i, mode=m, layout=c, pipeline=d, requests=n, seconds=1, rps=n,
                     generators=[dict(p99_latency_ms=1)] * 4, host_busy_fraction=0.4,
                     thread_ms=[1] * 4, runnable_wait_ms=[0] * 4) for i, m, c, d, n in trials(True, 6)]
        run = dict(experiment="batch", sha256="a", server_cpus=[0, 1, 2, 3], client_cpus=[4, 5, 6, 7],
                   focus=True, rounds=6, samples=rows)
        with redirect_stdout(io.StringIO()) as out:
            report_pooled([run, run])
        self.assertIn("16 gather/rolling rate 1.000x wins 0/12", out.getvalue())
        for bad in (dict(sha256="b"), dict(interval=128), dict(focus=False),
                    dict(hardware=True), dict(samples=rows[1:])):
            with self.assertRaises(ValueError):
                report_pooled([run, {**run, **bad}])

    def test_hardware_threads_and_counts(self):
        rows = [dict(round=i, mode=m, layout=c, pipeline=d, requests=n,
                     instructions=[1, 2, 3, 4], cycles=[10]*4) for i, m, c, d, n in trials(True, 6)]
        data = dict(focus=True, rounds=6, samples=rows)
        validate_hardware(data)
        for invalid in (dict(instructions=[1]*3), dict(cycles=[1, 1, 0, 1]), dict(cycles=[1.1]*4)):
            with self.assertRaisesRegex(ValueError, "hardware"):
                validate_hardware(dict(data, samples=[dict(rows[0], **invalid), *rows[1:]]))

    def test_reject_mismatched_probe_data(self):
        rows = [dict(round=i, mode=m, layout=c, pipeline=d, requests=n, batches=1280,
                     entries=2560, commands=d*2560, extra=0, useful=0, added=0)
                for i, m, c, d, n in trials(True, 6)]
        data = dict(interval=WINDOW, focus=True, rounds=6, samples=rows)
        validate_counts(data)
        for invalid in (dict(interval=31), dict(focus=False), dict(samples=rows[:-1]),
                        dict(samples=rows[::-1]), dict(samples=[dict(rows[0], batches=1281), *rows[1:]])):
            with self.assertRaises(ValueError):
                validate_counts({**data, **invalid})


if __name__ == "__main__":
    unittest.main()
