"""Check perf parsing and case rotation in the storage diagnostic."""
import unittest

from map_probe import CASES, MODES, counters, order, summarize


class MapProbe(unittest.TestCase):
    def test_grouped_events(self):
        good = "901,,instructions:u,900,100.00,,\n385,,cycles:u,900,99.99,,\n"
        self.assertEqual(counters(good), dict(instructions=901, cycles=385))
        for bad in ("", good + good, good.splitlines()[0], good.replace("901", "0"),
                    good.replace("385", "<not counted>"), good.replace("99.99", "90.00")):
            with self.assertRaises(ValueError):
                counters(bad)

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
