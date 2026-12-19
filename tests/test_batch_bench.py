"""Verify bounded gather accounting, order and handoff denominators."""
import unittest
from itertools import permutations

from batch_bench import CONTROLS, POLICIES, WINDOW, summarize, trials, validate_counts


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
