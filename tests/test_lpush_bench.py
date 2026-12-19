"""Check LPUSH rotations, exact fill lengths and child-only THP control."""
from itertools import permutations
from pathlib import Path
import unittest
from unittest.mock import patch

from lpush_bench import COMPARISON, MODES, PAGES, fill, rotation, summarize, tail
from list_bench import KEY, VALUE
from support import ROOT, frame, running_server


class LpushBench(unittest.TestCase):
    def test_balanced_neighbors_and_positions(self):
        for modes in (MODES, PAGES, COMPARISON):
            orders = [[name for r, name in rotation(4, modes) if r == i] for i in range(1, 5)]
            for position in zip(*orders, strict=True):
                self.assertCountEqual(position, modes)
            neighbors = [pair for order in orders for pair in zip(order, order[1:])]
            self.assertCountEqual(neighbors, permutations(modes, 2))

    def test_exact_lengths(self):
        with patch("lpush_bench.exchange") as send:
            fill(None, 32, 560)
            self.assertEqual(send.call_count, 2)
            self.assertEqual(send.call_args.args, (None, frame(b"LPUSH", KEY, *([VALUE] * 16)), b":560\r\n"))
            with self.assertRaises(ValueError):
                fill(None, 32, 561)

    def test_reject_missing_window(self):
        data = dict(rounds=4, boundaries=True, samples=[dict(round=1, server="Flat", windows=[])])
        with self.assertRaisesRegex(ValueError, "boundary"):
            summarize(data)

    def test_generator_max(self):
        self.assertEqual(tail(dict(generators=[dict(p99=n) for n in [1, 5, 4, 2]]), "p99"), 5)

    @unittest.skipUnless((ROOT / "bazel-bin/rattlekv").is_file(), "build RattleKV for launcher check")
    def test_launcher_is_process_local(self):
        def setting(pid):
            lines = Path(f"/proc/{pid}/status").read_text().splitlines()
            return next(line.split()[1] for line in lines if line.startswith("THP_enabled:"))

        before = setting("self")
        with running_server("RattleKV", base_pages=True) as (_, pid):
            self.assertEqual(setting(pid), "0")
            self.assertEqual(setting("self"), before)
