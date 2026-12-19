"""Check physical CPU selection and workload-level paired filtering."""
import unittest
from unittest.mock import patch

import quiet
from owner_bench import schedule
from recheck import OPTIONS, requests
from recheck_report import validate


class Placement(unittest.TestCase):
    def test_distinct_cores_one_cache(self):
        available = {i: (i // 12, (i & ~1, i | 1)) for i in range(24)}
        busy = {c: 0.4 if c < 12 else 0.01 for c in available}
        busy[12] = 1
        busy[14] = 0.02
        del available[12]  # Its activity still affects CPU 13.
        placement = quiet.choose(available, busy)
        self.assertEqual(placement["cpus"], [16, 18, 20, 22, 15])
        self.assertEqual(placement["siblings"], [17, 19, 21, 23, 14])
        self.assertEqual(placement["peak_busy"], 0.02)

    def test_small_cache_groups(self):
        with self.assertRaisesRegex(ValueError, "five"):
            quiet.choose({i: (i // 4, (i,)) for i in range(8)}, {i: 0 for i in range(8)})

    def test_tick_interval(self):
        start = {1: (20, 100), 2: (10, 100)}
        end = {1: (21, 120), 2: (15, 120)}
        with patch("quiet.ticks", side_effect=[start, end, start, end]):
            for siblings, peak in [([1, 2], 0.25), ([], 0)]:
                stats = {}
                with quiet.observe(siblings, stats):
                    self.assertFalse(stats)
                self.assertEqual(stats["max_sibling_busy"], peak)
        with self.assertRaises(ValueError):
            quiet.activity(start, start, [1])

    def test_all_builds_must_pass(self):
        group = [dict(round=i, layout="GET", server=name, seconds=1, max_sibling_busy=0.1, runnable_wait_ms=[20])
                 for i in range(3) for name in ("old", "new", "Redis")]
        group[2]["max_sibling_busy"] = 0.11
        group[3]["runnable_wait_ms"] = [21]
        self.assertEqual(quiet.quiet_rounds(group), group[6:])
        group[7]["runnable_wait_ms"] = [23]
        self.assertEqual(quiet.quiet_rounds(group), [])
        other = [dict(r, layout="GETEX", runnable_wait_ms=[5]) for r in group[6:]]
        self.assertEqual(quiet.quiet_rounds(group + other), other)
        group[7]["max_sibling_busy"] = -1
        with self.assertRaises(ValueError):
            quiet.quiet_rounds(group)

    def test_validate_before_filtering(self):
        builds = {"old": "a", "new": "b"}
        rows = []
        for i in range(2):
            for name, ((case, cores, depth),) in schedule(list(builds), i, True, OPTIONS):
                count = requests(case, depth)
                rows.append(dict(round=i + 1, server=name, layout=case, cores=cores, pipeline=depth, requests=count,
                                 thread_ms=[950], runnable_wait_ms=[10], seconds=1, generators=[{}] * 4,
                                 rps=count, max_sibling_busy=0.8))
        placement = dict(cpus=list(range(5)), siblings=[5], peak_busy=0.4)
        report = dict(sha256=builds, samples=rows, placement=placement, workload="options",
                      server_cpus=[0], client_cpus=[1, 2, 3, 4])
        self.assertEqual(validate(report), (list(builds), OPTIONS, 2, False))
        placement["siblings"] = [4]
        with self.assertRaisesRegex(ValueError, "placement"):
            validate(report)
        rows.pop()
        with self.assertRaisesRegex(ValueError, "rotation"):
            validate(report)
