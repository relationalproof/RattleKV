"""Check rotations and setup subtraction for the single-threaded intersection and GET probes."""
import unittest
from contextlib import redirect_stdout
from io import StringIO

from card_probe import CASES, FRONTEND, GET_CASES, OPTION_CASES, order, summarize
from map_probe import counters


class CardProbe(unittest.TestCase):
    def test_optional_group(self):
        log = "".join(f"100,,{event},900,100.00,,\n" for event in FRONTEND)
        self.assertEqual(counters(log, FRONTEND)["de_no_dispatch_per_slot.no_ops_from_frontend"], 100)
        with self.assertRaises(ValueError):
            counters(log.replace("L1-dcache-load-misses:u", "<not supported>"), FRONTEND)

    def test_rotation(self):
        names = ["old", "shared", "count"]
        rows = list(order(names, 3))
        for rank, _ in CASES:
            sequence = [n for _, r, _, n in rows if r == rank]
            self.assertEqual(sequence[::3], names)
        for builds, rounds in [(names, 2), (names, 0), (["old", "old"], 2)]:
            with self.assertRaises(ValueError):
                list(order(builds, rounds))

    def test_get_pipelines(self):
        builds = {"one": "a", "two": "b"}
        rows = []
        for i, depth, n, name in order(list(builds), 2, GET_CASES):
            rows.append(dict(round=i, pipeline=depth, iterations=n, build=name,
                             instructions=n * 80 + 9, cycles=n * 40 + 5,
                             setup=dict(instructions=9, cycles=5)))
        report = dict(sha256=builds, rounds=2, samples=rows, workload="GET")
        self.assertEqual([r["pipeline"] for r in rows[::2]], [1, 16, 16, 1])
        with redirect_stdout(StringIO()) as out:
            summarize(report)
        self.assertIn("16 80.0 80.0", out.getvalue())
        rows[-1]["pipeline"] = 8
        with self.assertRaisesRegex(ValueError, "rotation"):
            summarize(report)

    def test_option_replay(self):
        builds = {"a": "one", "b": "two"}
        rows = [dict(round=i, command=cmd, iterations=n, build=name,
                     instructions=101*n, cycles=51*n, setup=dict(instructions=n, cycles=n))
                for i, cmd, n, name in order(list(builds), 2, OPTION_CASES)]
        report = dict(sha256=builds, rounds=2, samples=rows, workload="options")
        with redirect_stdout(StringIO()) as out:
            summarize(report)
        self.assertIn("SET KEEPTTL 100.0 100.0", out.getvalue())
        rows[-1]["iterations"] -= 1
        with self.assertRaisesRegex(ValueError, "rotation"):
            summarize(report)

    def test_subtract_setup(self):
        builds = {"one": "a", "two": "b"}
        rows = []
        for i, rank, count, name in order(list(builds), 2):
            n = 9 if name == "one" else 8
            rows.append(dict(round=i, rank=rank, iterations=count, build=name,
                             instructions=n * count + 100000, cycles=n * count + 50000,
                             setup=dict(instructions=100000, cycles=50000)))
        report = dict(sha256=builds, rounds=2, samples=rows)
        with redirect_stdout(StringIO()) as out:
            summarize(report)
            self.assertEqual(out.getvalue().count("21 9.0 8.0"), 2)
            self.assertIn("paired -11.1%", out.getvalue())
            rows[-1]["instructions"] = 1
            with self.assertRaisesRegex(ValueError, "counter"):
                summarize(report)
            rows.pop()
            with self.assertRaisesRegex(ValueError, "rotation"):
                summarize(report)


if __name__ == "__main__":
    unittest.main()
