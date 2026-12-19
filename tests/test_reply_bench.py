"""Check reply policy rotations, matched ratios and sampled poll outcomes."""
import unittest
from itertools import permutations

from reply_bench import POLICIES, compare_owner_wait, paired, summarize, trials, validate, validate_probe


class ReplyBenchmark(unittest.TestCase):
    def test_orders(self):
        rows = list(trials(True, 6))
        groups = [tuple(r[1] for r in rows if r[0] == i) for i in range(1, 7)]
        self.assertCountEqual(groups, permutations(POLICIES))
        self.assertEqual(len(list(trials(False, 6))), 216)
        for n in (-6, 0, 7):
            with self.assertRaises(ValueError):
                list(trials(True, n))

    def test_matched(self):
        self.assertEqual(paired([2, 100, 198], [1, 100, 99], float), (2, 2))
        with self.assertRaises(ValueError):
            paired([1], [1, 2], float)

    def test_compare_owner_wait(self):
        def row(i, delay, elapsed, rate):
            return dict(round=i, runnable_wait_ms=[delay, 0], seconds=elapsed, rps=rate)

        trial = [row(1, 3, 2, 100), row(2, 1, 1, 10), row(3, 2, 2, 12)]
        base = [row(1, 2, 1, 50), row(2, 2, 2, 10), row(3, 1, 2, 24)]
        self.assertEqual(compare_owner_wait(trial, base), dict(less=[2], equal=[1], more=[0.5]))
        with self.assertRaises(ValueError):
            compare_owner_wait(trial, base[::-1])

    def test_turns(self):
        edge = b"turn 0 1 0 0 0\n"
        data = (b"turn 4 5 0 2 51\nturn 0 0 1 0 0\nturn 0 3 1 1 29\n") * 10
        self.assertEqual(summarize(edge + data + edge, "adaptive"),
                         dict(entries=120, batches=30, turns=30, polls=20, productive=10,
                              empty_ns=[29]*10, ready_ns=[51]*10))
        with self.assertRaises(ValueError):
            summarize(data + data, "threshold")
        for bad in (b"1 1 1 0 0", b"0 0 0 2 9", b"0 1 0 0 9", b"0 1 0 1 -1"):
            with self.assertRaises(ValueError):
                summarize((b"turn " + bad + b"\n") * 32, "adaptive")
        with self.assertRaises(ValueError):
            summarize(data, "adaptive")

    def test_probe(self):
        rows = [dict(round=i, mode=m, layout=c, pipeline=d, requests=n, turns=40,
                     polls=20, productive=10, batches=30, entries=90, empty_ns=[],
                     ready_ns=[] if m == "threshold" else [50]) for i, m, c, d, n in trials(True, 6)]
        data = dict(focus=True, rounds=6, interval=31, samples=rows)
        validate_probe(data)
        for bad in (dict(ready_ns=[30]), dict(productive=21), dict(batches=61)):
            with self.assertRaises(ValueError):
                validate_probe(dict(data, samples=[dict(rows[0], **bad), *rows[1:]]))

    def test_reject_partial_or_inconsistent_data(self):
        for focus in (True, False):
            rows = [dict(round=i, mode=m, layout=c, pipeline=d, requests=n, seconds=1, rps=n,
                         thread_ms=[1]*4, runnable_wait_ms=[0]*4, host_busy_fraction=0.5,
                         generators=[dict(p99_latency_ms=1)]*4) for i, m, c, d, n in trials(focus, 6)]
            data = dict(focus=focus, rounds=6, samples=rows, server_cpus=[0, 1, 2, 3], client_cpus=[4, 5, 6, 7])
            validate(data)
            for bad in (rows[:-1], rows[::-1], [dict(rows[0], rps=0), *rows[1:]]):
                with self.assertRaises(ValueError):
                    validate(dict(data, samples=bad))


if __name__ == "__main__":
    unittest.main()
