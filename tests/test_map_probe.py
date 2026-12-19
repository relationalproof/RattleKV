"""Check perf parsing and case rotation in the storage diagnostic."""
import unittest
from contextlib import redirect_stdout
from io import StringIO

from map_probe import CASES, DETAIL, LOOKUP, MODES, counters, order, summarize


class MapProbe(unittest.TestCase):
    def test_grouped_events(self):
        good = "901,,instructions:u,900,100.00,,\n385,,cycles:u,900,99.99,,\n"
        self.assertEqual(counters(good), dict(instructions=901, cycles=385))
        for bad in ("", good + good, good.splitlines()[0], good.replace("901", "0"),
                    good.replace("385", "<not counted>"), good.replace("99.99", "90.00")):
            with self.assertRaises(ValueError):
                counters(bad)

    def test_lookup_order(self):
        runs = list(order(3, LOOKUP))
        for keys, width in CASES:
            modes = [mode for _, k, w, mode in runs if (k, w) == (keys, width)]
            self.assertEqual(modes[::3], list(LOOKUP))
        rows = [dict(round=i, keys=k, width=w, mode=m, instructions=1000, cycles=500)
                for i, k, w, m in runs]
        report = dict(rounds=3, samples=rows, modes=list(LOOKUP), iterations=100)
        with redirect_stdout(StringIO()) as out:
            summarize(report)
        self.assertIn("4 16 hash 10.0 5.0", out.getvalue())
        for bad in (dict(modes=["get", "hash", "copy"]), dict(modes=MODES),
                    dict(samples=rows[::-1]), dict(rounds=2, samples=rows[:36])):
            with self.assertRaises(ValueError):
                summarize({**report, **bad})

    def test_detail_rotation(self):
        runs = list(order(6, DETAIL))
        for keys, width in CASES:
            modes = [mode for _, k, w, mode in runs if (k, w) == (keys, width)]
            self.assertEqual(modes[::6], list(DETAIL))
        rows = [dict(round=i, keys=k, width=w, mode=m, instructions=1000, cycles=500)
                for i, k, w, m in runs]
        report = dict(rounds=6, samples=rows, modes=list(DETAIL), iterations=100)
        with redirect_stdout(StringIO()) as out:
            summarize(report)
        self.assertIn("16 16 mutable 10.0 5.0", out.getvalue())
        with self.assertRaisesRegex(ValueError, "incomplete rounds"):
            summarize(dict(report, rounds=3, samples=rows[:len(rows)//2]))

    def test_each_mode_leads_once(self):
        rows = list(order(3))
        for keys, width in CASES:
            modes = [mode for _, k, w, mode in rows if (k, w) == (keys, width)]
            self.assertEqual(modes[::3], list(MODES))
            for i in range(0, 9, 3):
                self.assertCountEqual(modes[i:i+3], MODES)
        with self.assertRaisesRegex(ValueError, "incomplete rounds"):
            summarize(dict(rounds=3, samples=[]))


if __name__ == "__main__":
    unittest.main()
