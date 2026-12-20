"""Check boundaries and denominators in the separate reply counter probe."""
import unittest
from contextlib import redirect_stdout
from io import StringIO

from ready_counts import CLIENTS, GROUPS, INTERVAL, REQUESTS, parse, report


class ReadyCounts(unittest.TestCase):
    def test_window_deltas(self):
        text = ("group 1024 3000 20 60 200 900\n"
                "group 2048 5000 21 110 210 920\n"
                "group 3072 8000 25 260 300 1000\n")
        result = parse(text)
        self.assertEqual(result, dict(waits=2048, events=5000, alone=5,
                                     two_four=200, five_eight=100, nine_plus=100))
        rows = [dict(result, round=i, command=label)
                for i in range(1, 4) for group in GROUPS for label in group]
        data = dict(requests=REQUESTS, connections=CLIENTS, interval=INTERVAL, server_cpu=4, samples=rows)
        with redirect_stdout(StringIO()) as out:
            report(data)
        self.assertIn("GET 15000 2.44 8.0% 4.0% 2.0% 2.0%", out.getvalue())
        with self.assertRaises(ValueError):
            report(dict(data, samples=rows[1:]))

    def test_missing_or_impossible_windows(self):
        first = "group 1024 1500 15 30 60 200\n"
        for suffix in ("", "oops", "group 3072 5000 15 30 60 200",
                       "group 2048 3000 14 30 60 200", "group 2048 3000 20 30 61 200",
                       "group 2048 3000 20 30 60 2000", "group 2048 1600 20 30 60 200"):
            with self.assertRaises(ValueError):
                parse(first + suffix)
