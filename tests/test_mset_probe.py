"""Check setup subtraction and the paired four-stage MSET schedule."""
import unittest
from contextlib import redirect_stdout
from io import StringIO

from mset_probe import SETUP, STAGES, order, report


class MsetProbe(unittest.TestCase):
    def test_rotation(self):
        rows = list(order(8))
        self.assertEqual(len(rows), 64)
        self.assertEqual([s for _, s, _ in rows[::8]], list(STAGES) * 2)
        for stage in STAGES:
            self.assertEqual([b for _, s, b in rows if stage == s],
                             ["before", "after", "after", "before"] * 4)
        for n in (0, -4, 6):
            with self.assertRaises(ValueError):
                list(order(n))

    def test_setup_and_counters(self):
        rows = []
        for i, stage, build in order(4):
            step = 10 if build == "before" else 8
            rows.append(dict(round=i, stage=stage, build=build,
                             instructions=900 + 64*step, cycles=400 + 128*step,
                             setup=dict(instructions=900, cycles=400)))
        data = dict(sha256=dict(before="a", after="b"), iterations=128, setup=SETUP, rounds=4, samples=rows)
        with redirect_stdout(StringIO()) as output:
            report(data)
        self.assertIn("full 10.0 8.0 -20.0% 4/4", output.getvalue())
        self.assertIn("parse 20.0 16.0 -20.0% 4/4", output.getvalue())
        for bad in (dict(setup=0), dict(iterations=127), dict(samples=rows[::-1]), dict(samples=rows[1:]),
                    dict(sha256=dict(before="a", after="a")), dict(samples=[dict(rows[0], cycles=400), *rows[1:]])):
            with self.assertRaises(ValueError):
                report({**data, **bad})


if __name__ == "__main__":
    unittest.main()
