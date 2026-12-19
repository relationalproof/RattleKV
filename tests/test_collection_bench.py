"""Check the collection write comparison and its rotation."""
import unittest

from collection_bench import COMMANDS, DEPTH, REQUESTS, aggregate, modes, validate
from owner_bench import schedule


def samples(counters=False, cores=4):
    counts = dict(instructions=[10] * 4, cycles=[20] * 4) if counters else {}
    return [dict(round=i + 1, server=name, command=cmd, pipeline=DEPTH, requests=REQUESTS,
                 seconds=1, host_busy_fraction=0.4, **counts)
            for i in range(3) for name, (cmd,) in schedule(modes(counters, cores), i, True, COMMANDS)]


class CollectionBench(unittest.TestCase):
    def test_complete_rounds(self):
        self.assertFalse(validate(samples(cores=1), cores=1))
        rows = samples()
        self.assertFalse(validate(rows))
        for broken in ([], rows[1:], rows[::-1], [*rows[:-1], rows[0]]):
            with self.assertRaises(ValueError):
                validate(broken)

    def test_workload_and_counters(self):
        rows = samples(True)
        self.assertTrue(validate(rows))
        for edit in (dict(pipeline=1), dict(requests=1), dict(seconds=0), dict(host_busy_fraction=1.1),
                     dict(instructions=[1]), dict(cycles=[0] * 4)):
            with self.assertRaises(ValueError):
                validate([*rows[:-1], dict(rows[-1], **edit)])

    def test_aggregate_preserves_slow_round(self):
        rows = [dict(requests=120, seconds=n) for n in (1, 1, 4)]
        self.assertEqual(aggregate(rows), 60)
