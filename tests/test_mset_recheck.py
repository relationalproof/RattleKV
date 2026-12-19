"""Validate the one- and four-CPU MSET comparisons."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import unittest
from unittest.mock import patch

from owner_bench import schedule
from parse_instructions import CACHE_EVENTS, CYCLE_EVENTS, HITS, L1
from recheck import LONG_SPLIT, MSET, SPREAD, background_ttl, requests
from recheck_report import main, paired_time, throughput_pairs, validate


class MsetRecheck(unittest.TestCase):
    def test_matched_pairs_include_middle_build(self):
        self.assertEqual(list(throughput_pairs(["a", "b", "c"], True)),
                         [("c", ["a", "b", "Redis"]), ("b", ["a", "Redis"])])
        self.assertEqual(list(throughput_pairs(["a", "b"], False)), [("b", ["a"])])
        self.assertEqual(list(throughput_pairs(["a"], True)), [("a", ["Redis"])])

    def test_three_build_timing_report(self):
        saved = Path(__file__).resolve().parents[1] / "results" / "short-direct-64.json"
        with patch("sys.argv", ["recheck_report", "--matched", str(saved)]), redirect_stdout(StringIO()) as out:
            main()
        for name in ("short-values", "direct-put"):
            self.assertIn(f"{name} throughput by matched round", out.getvalue())
            self.assertIn(f"{name} minus set-get", out.getvalue())
        self.assertEqual(out.getvalue().count("### Mean changes"), 2)

    def test_deadline_survives(self):
        with patch("recheck.connect") as connect:
            sock = connect.return_value.__enter__.return_value
            stream = sock.makefile.return_value.__enter__.return_value
            stream.readline.side_effect = [b"+OK\r\n", b":4102444800123\r\n", b":-1\r\n"]
            background_ttl(0, seed=True)
            background_ttl(0, seed=False)
            with self.assertRaisesRegex(ValueError, "deadline"):
                background_ttl(0, seed=False)

    def test_main_thread_partition(self):
        common = dict(round=1, cores=4, requests=1000000)
        a = dict(common, server="a", seconds=1.0, thread_ms=[600, 400, 300, 200],
                 runnable_wait_ms=[100, 50, 50, 50])
        b = dict(common, server="b", seconds=1.1, thread_ms=[590, 800, 500, 700],
                 runnable_wait_ms=[200, 100, 100, 100])
        self.assertEqual(list(paired_time([a, b], "a", "b")), [("slower", 1, (100, -10, 100, 10))])

    def test_memory_reading(self):
        from recheck import anonymous_kib

        with patch("recheck.Path.read_text", return_value="Rss: 100 kB\nAnonymous: 75 kB\n"):
            self.assertEqual(anonymous_kib(1), 75)
        with patch("recheck.Path.read_text", return_value="Rss: 100 kB\n"):
            with self.assertRaisesRegex(ValueError, "anonymous"):
                anonymous_kib(1)

    def test_random_cache_rotation(self):
        names = ["old", "new"]
        rows = []
        for i in range(2):
            for name, ((case, cores, depth),) in schedule(names, i, True, SPREAD):
                rows.append(dict(round=i + 1, server=name, layout=case, cores=cores, pipeline=depth,
                                 requests=1966080, thread_ms=[100] * cores, seconds=0.5,
                                 runnable_wait_ms=[0] * cores,
                                 **{event: [100, 50, 50, 0] for event in CACHE_EVENTS}))
        data = dict(workload="spread", random_keys=262144, counters="cache", samples=rows,
                    sha256={"old": "a", "new": "b"})
        self.assertEqual(validate(data), (names, SPREAD, 2, True))
        self.assertEqual(validate(dict(data, value_bytes=64)), (names, SPREAD, 2, True))
        with self.assertRaises(ValueError):
            validate(dict(data, value_bytes=16))
        mem = dict(data, memory="anonymous_kib", value_bytes=16,
                   samples=[dict(row, start_kib=12, final_kib=2048) for row in rows])
        self.assertEqual(validate(mem), (names, SPREAD, 2, True))
        with self.assertRaises(ValueError):
            validate(dict(data, value_bytes=64, samples=mem["samples"]))
        for key in ("memory", "value_bytes"):
            with self.assertRaises(ValueError):
                validate({k: v for k, v in mem.items() if k != key})
        for change in (dict(value_bytes=0), dict(value_bytes=65), dict(value_bytes=True),
                       dict(value_bytes=1.5), dict(samples=rows), dict(memory="unknown")):
            with self.assertRaises(ValueError):
                validate(dict(mem, **change))
        for change in (dict(random_keys=16), dict(counters="unknown")):
            with self.assertRaises(ValueError):
                validate(dict(data, **change))
        for change in ({HITS: [101, 50, 50, 0]}, {L1: [0]}, dict(requests=640000)):
            with self.assertRaises(ValueError):
                validate(dict(data, samples=[dict(rows[0], **change), *rows[1:]]))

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
        for workload in ("mset", "mset-ttl"):
            self.assertEqual(validate(dict(report, workload=workload)), (list(builds), MSET, 2, True))
            self.assertEqual(validate(dict(report, workload=workload, value_bytes=64)),
                             (list(builds), MSET, 2, True))
        self.assertEqual({(r["layout"], r["cores"]) for r in rows},
                         {("hot", 1), ("split", 1), ("hot", 4), ("split", 4)})
        split = [dict(r, requests=3200000) for r in rows if r["layout"] == "split" and r["cores"] == 4]
        extended = dict(report, workload="long-split", samples=split)
        self.assertEqual(validate(extended), (list(builds), LONG_SPLIT, 2, True))
        split[0]["requests"] = 640000
        with self.assertRaisesRegex(ValueError, "workload"):
            validate(extended)
        for change in (dict(layout="split"), dict(cores=4), dict(seconds=0),
                       dict(runnable_wait_ms=[-1]), dict(runnable_wait_ms=[])):
            with self.assertRaises(ValueError):
                validate(dict(report, samples=[dict(rows[0], **change), *rows[1:]]))
