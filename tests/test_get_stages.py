"""Check paired GET rotations and guard the archived per-command calculations."""
import unittest
from contextlib import redirect_stdout
from io import StringIO

from get_stages import STAGES, WIDTHS, order, report


def dataset():
    rows = []
    for i, depth, size, stage, name in order(4):
        cost = 10000 if name == "before" else 7500
        rows.append(dict(round=i, depth=depth, bytes=size, stage=stage, build=name,
                         instructions=cost, cycles=cost, branches=5000, **{"branch-misses": 0}))
    return dict(samples=rows, commands=10000, rounds=4, sha256={"before": "a", "after": "b"})


class GetStages(unittest.TestCase):
    def test_balanced_pairs(self):
        rows = list(order(4))
        for depth in (1, 16):
            stages = [s for _, d, n, s, b in rows if d == depth and n == 64 and b == "before"]
            self.assertEqual(stages[::4], list(STAGES))
            for stage in STAGES:
                names = [b for _, d, n, s, b in rows if (d, n, s) == (depth, 64, stage)]
                self.assertEqual(names, ["before", "after", "after", "before"] * 2)
        for width in WIDTHS:
            self.assertEqual([(d, s) for _, d, n, s, _ in rows if n == width], [(16, "full")] * 8)

    def test_per_command_and_zero_misses(self):
        with redirect_stdout(StringIO()) as output:
            report(dataset())
        self.assertIn("16 64 full 1.000 0.750 -25.0% 4/4", output.getvalue())
        self.assertIn("16 100 full 0.000 0.000 n/a 0/4", output.getvalue())

    def test_reject_broken_pairs_and_counters(self):
        data = dataset()
        rows = data["samples"]
        for change in (dict(commands=9999), dict(rounds=3), dict(samples=rows[:-1]),
                       dict(samples=rows[::-1]), dict(sha256={"before": "a", "after": "a"})):
            with self.assertRaises(ValueError):
                report(dict(data, **change))
        for change in ({"branch-misses": 5001}, dict(branches=10001), dict(cycles=0),
                       dict(instructions=True), dict(stage="full"), dict(depth=16), dict(bytes=9)):
            with self.assertRaises(ValueError):
                report(dict(data, samples=[dict(rows[0], **change), *rows[1:]]))
