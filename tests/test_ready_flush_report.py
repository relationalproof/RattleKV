"""Guard server permutations, placement pairing and scheduler fields."""
import unittest
from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
from itertools import pairwise, permutations

from ready_flush import CLIENTS, GROUPS, KEYS, NAMES, RANK, REQUESTS, SIZE, order
from ready_flush_report import combine, groups, report
from reuse_matrix import SEEDS


def dataset(reverse):
    task = dict(cpu_ns=20000000, queue_ns=5000000, voluntary_ctxt_switches=1, nonvoluntary_ctxt_switches=0)
    rows = []
    for i, group, name in order(reverse):
        wall = 80000000 if name == "Candidate" else 100000000
        for label in group:
            stats = dict(rps=1e9 * REQUESTS / wall, p50_latency_ms=0.04, p99_latency_ms=0.05, max_latency_ms=0.09)
            client = dict(task, start_ns=0, end_ns=wall, **{label: stats})
            rows.append(dict(round=i, name=name, mode="stock", command=label, seed=SEEDS[i - 1],
                             generators=1, wall_ns=wall, server=task, clients=[client], host_busy_fraction=0.5))
    builds = {k: k for k in (*NAMES, "stock")}
    if reverse:
        builds["Reverse"] = "Reverse"
    return dict(server_cpu=1, client_cpu=2, connections=CLIENTS, requests=REQUESTS, keys=KEYS,
                size=SIZE, pipeline=1, limit_rank=RANK, sha256=builds, samples=rows, reverse=reverse)


class FlushReport(unittest.TestCase):
    def test_placement_order(self):
        for group in GROUPS:
            blocks = [tuple(name for j, g, name in order() if i == j and g == group) for i in range(1, 7)]
            self.assertCountEqual(blocks, permutations(NAMES))
            blocks = [tuple(name for j, g, name in order(True) if i == j and g == group) for i in range(1, 5)]
            names = (*NAMES, "Reverse")
            self.assertEqual(Counter(pair for b in blocks for pair in pairwise(b)), Counter(permutations(names, 2)))
            for position in zip(*blocks, strict=True):
                self.assertCountEqual(position, names)

    def test_paired_report(self):
        for reverse in (False, True):
            data = dataset(reverse)
            other = dict(data, server_cpu=4, client_cpu=5)
            with redirect_stdout(StringIO()) as output:
                report([data, other])
            wins = 8 if reverse else 12
            self.assertIn(f"Candidate vs Redis +25.0% ({wins}/{wins})", output.getvalue())
            self.assertIn("server residual ns +0.0 +0.0 +0.0 -250.0 +0.0 -250.0", output.getvalue())
            self.assertEqual("Reverse vs Candidate" in output.getvalue(), reverse)
            with self.assertRaises(ValueError):
                combine([data, data])
            with self.assertRaises(ValueError):
                combine([data, dict(other, sha256=dict(data["sha256"], Candidate="other"))])

    def test_refuse_mismatched_clients_and_incomplete_runs(self):
        data = dataset(False)
        for change in (dict(reverse=True), dict(limit_rank=20), dict(samples=data["samples"][:-1])):
            with self.assertRaises(ValueError):
                groups(dict(data, **change))
        for change in (dict(mode="reuse"), dict(seed=1), dict(wall_ns=1), dict(name="Reverse")):
            with self.assertRaises(ValueError):
                groups(dict(data, samples=[dict(data["samples"][0], **change), *data["samples"][1:]]))
