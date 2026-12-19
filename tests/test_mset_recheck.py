"""Validate the one- and four-CPU MSET comparisons."""
import unittest

from owner_bench import schedule
from parse_instructions import CYCLE_EVENTS
from recheck import MSET, requests
from recheck_report import validate


class MsetRecheck(unittest.TestCase):
    def test_counter_rotation(self):
        builds = {"before": "a", "after": "b"}
        rows = []
        for i in range(2):
            for name, ((case, cores, depth),) in schedule(list(builds), i, True, MSET):
                rows.append(dict(round=i + 1, server=name, layout=case, cores=cores, pipeline=depth,
                                 requests=requests(case, depth), thread_ms=[100] * cores,
                                 runnable_wait_ms=[0] * cores, seconds=0.15,
                                 **{event: [100] * cores for event in CYCLE_EVENTS}))
        report = dict(workload="mset", sha256=builds, samples=rows)
        self.assertEqual(validate(report), (list(builds), MSET, 2, True))
        self.assertEqual({(r["layout"], r["cores"]) for r in rows},
                         {("hot", 1), ("split", 1), ("hot", 4), ("split", 4)})
        for change in (dict(layout="split"), dict(cores=4), dict(seconds=0),
                       dict(runnable_wait_ms=[-1]), dict(runnable_wait_ms=[])):
            with self.assertRaises(ValueError):
                validate(dict(report, samples=[dict(rows[0], **change), *rows[1:]]))
