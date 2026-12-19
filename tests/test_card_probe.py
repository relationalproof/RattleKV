"""Check rotations and setup subtraction for the single-threaded intersection probe."""
import unittest
from contextlib import redirect_stdout
from io import StringIO

from card_probe import CASES, order, summarize


class CardProbe(unittest.TestCase):
    def test_rotation(self):
        names = ["old", "shared", "count"]
        rows = list(order(names, 3))
        for rank, _ in CASES:
            sequence = [n for _, r, _, n in rows if r == rank]
            self.assertEqual(sequence[::3], names)
        for builds, rounds in [(names, 2), (names, 0), (["old", "old"], 2)]:
            with self.assertRaises(ValueError):
                list(order(builds, rounds))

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
            rows[-1]["instructions"] = 1
            with self.assertRaisesRegex(ValueError, "counter"):
                summarize(report)
            rows.pop()
            with self.assertRaisesRegex(ValueError, "rotation"):
                summarize(report)


if __name__ == "__main__":
    unittest.main()
