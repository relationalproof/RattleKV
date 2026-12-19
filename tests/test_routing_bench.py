"""Regression tests for routing benchmark startup and round checkpoints."""
import json
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import call, patch

from balance_report import paired_rate, paired_wait, validate
from bench import OPTION_COMMANDS, REPLACEMENT, run_client
from dispatch_probe import summarize
from owner_bench import (DISPATCH_CASES, DISPATCH_HOT_CASES, DOUBLE_MODES, DOUBLE_PAIR,
                         EXECUTION_CASES, EXECUTION_LONG, EXECUTION_MODES, EXECUTION_PAIR, EXECUTION_SINGLE,
                         LOCK_CASES, LOCK_MODES, PARSE_MODES, PARSE_PAIR, PLACEMENT_CASES, PLACEMENT_MODES,
                         ADAPTIVE_CONTROL, ADAPTIVE_MODES, HANDOFF_CASES, ROLLING_MODES, ROLLING_PAIR,
                         observe_loops, resume, run, schedule)
from parse_instructions import counters
from recheck import GET, INTERSECTION, OPTIONS, PARSER, REGRESSIONS, ROLLING, requests
from recheck_report import paired_time, validate as validate_recheck
from shard_bench import pin_threads, thread_ns
from shard_writes import counter
from support import bulk


class Startup(unittest.TestCase):
    def test_main_thread_first(self):
        with tempfile.TemporaryDirectory() as root:
            paths = [Path(root) / tid / "schedstat" for tid in ("1000", "999", "7")]
            for path in paths:
                path.parent.mkdir()
                path.write_text("10 11 12")
            with patch("shard_bench.Path.glob", return_value=paths):
                self.assertEqual(list(thread_ns(999)), ["999", "7", "1000"])

    def test_delayed_worker(self):
        with (patch("shard_bench.thread_ns", side_effect=[{"14": ()}, {"14": (), "17": ()}]),
              patch("shard_bench.os.sched_setaffinity") as pin,
              patch("shard_bench.os.sched_getaffinity", side_effect=[{2}, {3}]),
              patch("shard_bench.time.sleep") as wait):
            pin_threads(14, [2, 3], "RattleKV")
        wait.assert_called_once()
        self.assertEqual(pin.call_args_list, [call(14, {2}), call(17, {3})])

    def test_missing_worker(self):
        with (patch("shard_bench.thread_ns", return_value={"14": ()}),
              patch("shard_bench.time.monotonic", side_effect=[0, 6]),
              patch("shard_bench.os.sched_setaffinity") as pin):
            with self.assertRaisesRegex(RuntimeError, "expected 2 request threads"):
                pin_threads(14, [2, 3], "RattleKV")
            pin.assert_not_called()


class Measurement(unittest.TestCase):
    def test_option_command_and_csv(self):
        for label, args in OPTION_COMMANDS.items():
            csv = "test,rps\n" + " ".join(args) + ",1234\n"
            with self.subTest(case=label), patch("bench.subprocess.check_output", return_value=csv) as run_csv:
                self.assertEqual(run_client(6380, 16, 640, 1, 4, [label]), {label: {"rps": 1234.0}})
                self.assertEqual(run_csv.call_args.args[0][-len(args):], list(args))
                run_csv.return_value = "test,rps\nSET,1234\n"
                with self.assertRaises(ValueError):
                    run_client(6380, 16, 640, 1, 4, [label])

    def test_option_reset_and_final_state(self):
        for label in OPTION_COMMANDS:
            with (self.subTest(case=label), patch("owner_bench.preload") as preload,
                  patch("shard_bench.measure", return_value={})):
                run(6380, 1, [], label, 16, 640)
                expected = (call(6380, check_only=True) if label in ("GETEX", "SET NX GET")
                            else call(6380, check_only=True, value=REPLACEMENT.encode()))
                self.assertEqual(preload.call_args_list, [call(6380), call(6380), expected])

    def test_exclude_warmup_and_preload(self):
        events = []

        @contextmanager
        def record():
            events.append("start")
            yield
            events.append("stop")

        def load(*args):
            events.append(args[-1])
            return {}

        for case in ("GET", "SET", "SINTERCARD", "INCR", "hot", "split", *OPTION_COMMANDS):
            events.clear()
            with (self.subTest(case=case), patch("owner_bench.populate"),
                  patch("owner_bench.limit_bench.configure", return_value=([], [], 0)),
                  patch("owner_bench.limit_bench.check", side_effect=load),
                  patch("owner_bench.preload", side_effect=lambda *a, **kw: events.append("preload")),
                  patch("owner_bench.verify_writes", side_effect=load),
                  patch("shard_bench.measure", side_effect=load),
                  patch("shard_writes.counter", side_effect=load),
                  patch("shard_writes.measure", side_effect=load)):
                run(0, 0, [], case, 16, 640, measurement=record())
                start = events.index("start")
                self.assertIn(64, events[:start])
                self.assertEqual(events[start:start + 3], ["start", 640, "stop"])


class HotCounter(unittest.TestCase):
    def test_reject_partial_pipeline(self):
        with self.assertRaisesRegex(ValueError, "whole pipelines"):
            counter(0, 0, [4, 5, 6, 7], 16, 127)

    def test_verify_final_value(self):
        with (patch("shard_writes.connect"), patch("shard_writes.measure_load", return_value={}),
              patch("shard_writes.receive", side_effect=[b"+OK\r\n", bulk(b"127"), b"+OK\r\n", bulk(b"128")])):
            with self.assertRaisesRegex(ValueError, "final INCR count"):
                counter(0, 0, [4, 5, 6, 7], 16, 128)
            self.assertEqual(counter(0, 0, [4, 5, 6, 7], 16, 128), {"layout": "INCR"})


class DispatchProbe(unittest.TestCase):
    def test_count_overlaps_and_discard_boundaries(self):
        edge = b"turn 1 1 50 50 0 4000\n"
        pair = b"turn 4 4 0 70 1 200\nturn 4 4 10 50 0 120\n"
        data = edge + pair * 15 + edge
        self.assertEqual(summarize(data, True), dict(
            turns=30, reads=240, splits=30, read_overlap=15, flush_overlap=30,
            late_start=15, median_overlap_ns=65, median_wait_ns=160, wait_ns_per_read=20))
        with self.assertRaisesRegex(ValueError, "single-buffer"):
            summarize(data, False)

    def test_single_batch_and_empty_halves(self):
        data = b"turn 0 7 0 0 0 70\nturn 4 0 0 0 0 40\n" * 16
        row = summarize(data, True)
        self.assertEqual(row["splits"], 0)
        self.assertIsNone(row["median_overlap_ns"])
        self.assertEqual(row["wait_ns_per_read"], 10)
        with self.assertRaisesRegex(ValueError, "too few"):
            summarize(b"", True)


class InstructionCounters(unittest.TestCase):
    def test_keep_owner_first(self):
        text = ("rattlekv-7,901,,instructions:u,10,100.00,,\n"
                "rattlekv-999,1200,,instructions:u,10,99.99,,\n")
        self.assertEqual(counters(text, ["999", "7"]), [1200, 901])

    def test_separate_grouped_events(self):
        text = ("rattlekv-4,901,,instructions:u,10,100.00,,\n"
                "rattlekv-4,427,,cycles:u,10,100.00,,\n"
                "rattlekv-4,0,,branch-misses:u,10,100.00,,\n")
        self.assertEqual(counters(text, ["4"]), [901])
        self.assertEqual(counters(text, ["4"], "cycles"), [427])
        self.assertEqual(counters(text, ["4"], "branch-misses"), [0])
        with self.assertRaises(ValueError):
            counters(text, ["4"], "branches")

    def test_require_complete_counters(self):
        good = "rattlekv-4,901,,instructions:u,10,100.00,,\n"
        for text in ("", good + good, good.replace("901", "<not counted>"),
                     good.replace("100.00", "95.00"), good.replace("-4", "-5")):
            with self.assertRaises(ValueError):
                counters(text, ["4"])


class BufferComparison(unittest.TestCase):
    def test_wait_shares_and_ties(self):
        def row(name, wait, seconds, p99):
            return dict(server=name, runnable_wait_ms=[wait], seconds=seconds, rps=1 / seconds,
                        generators=[{"p99_latency_ms": n} for n in (1, p99)])

        rows = [row("Double", 30, 2, 5), row("Least", 20, 1, 6),
                row("Least", 10, 1, 7), row("Double", 40, 2, 6),
                row("Double", 20, 2, 7), row("Least", 10, 1, 5)]
        self.assertEqual(paired_wait(rows), (2, 1, 1, 1))

    def test_listener_excluded_from_snapshot(self):
        with tempfile.TemporaryDirectory() as root:
            paths = [Path(root) / str(n) for n in (25, 0, 37, 5)]
            for path in paths:
                path.write_text("tfd: 9\n" * int(path.name))
            counts = []
            with patch("owner_bench.Path.iterdir", return_value=paths), observe_loops(42, counts):
                self.assertEqual(counts, [])
            self.assertEqual(counts, [4, 24, 36])

    def test_paired_rates_follow_rounds_and_exclude_ties(self):
        rows = [dict(server=mode, rps=rate) for mode, rate in (
            ("Double", 10), ("Adaptive", 20), ("Adaptive", 100), ("Double", 100),
            ("Double", 90), ("Adaptive", 180))]
        self.assertEqual(paired_rate(rows, "Double", "Adaptive"), (2, 2))
        with self.assertRaises(ValueError):
            paired_rate(rows[:-1], "Double", "Adaptive")

    def test_rotations_and_counts(self):
        for modes, cases in [(DOUBLE_MODES, DISPATCH_CASES), (DOUBLE_PAIR, DISPATCH_HOT_CASES),
                             (PARSE_MODES, DISPATCH_CASES), (PARSE_PAIR, DISPATCH_HOT_CASES),
                             (EXECUTION_MODES, EXECUTION_CASES), (EXECUTION_PAIR, DISPATCH_HOT_CASES),
                             (EXECUTION_SINGLE, EXECUTION_LONG), (PLACEMENT_MODES, PLACEMENT_CASES),
                             (ROLLING_MODES, HANDOFF_CASES), (ROLLING_PAIR, HANDOFF_CASES),
                             (ADAPTIVE_MODES, HANDOFF_CASES), (ADAPTIVE_CONTROL, HANDOFF_CASES)]:
            rounds = len(modes)
            rows = [dict(round=i + 1, server=mode[0], layout=case, pipeline=depth, requests=count,
                         generators=[{}] * 4, thread_ms=[1] * mode[2], rps=count, seconds=1)
                    for i in range(rounds) for mode, batch in schedule(modes, i, True, cases)
                    for case, depth, count in batch]
            if modes in (ADAPTIVE_MODES, ADAPTIVE_CONTROL):
                for row in rows:
                    row.update(host_busy_fraction=0.6, runnable_wait_ms=[0] * len(row["thread_ms"]),
                               generators=[{"p99_latency_ms": 1}] * 4)
            if modes == PLACEMENT_MODES:
                for row in rows:
                    if row["server"] in ("Double", "Least"):
                        row["runnable_wait_ms"] = [0] * 4
                        row["loop_clients"] = [0, 1, 63]
            report = dict(adjacent=True, modes=[list(m) for m in modes], samples=rows)
            names, n, workloads = validate(report)
            self.assertEqual((n, workloads), (rounds, cases))
            for case, depth, _ in cases:
                order = [s["server"] for s in rows if (s["layout"], s["pipeline"]) == (case, depth)]
                self.assertEqual(order[::rounds], names)
            if modes in (ADAPTIVE_MODES, ADAPTIVE_CONTROL):
                with self.assertRaisesRegex(ValueError, "rotations"):
                    validate(dict(report, samples=rows[:len(modes) * len(cases)]))
                for key, bad in (("host_busy_fraction", 1.1), ("runnable_wait_ms", []),
                                 ("runnable_wait_ms", [-1] * 4), ("generators", [{}] * 4)):
                    with patch.dict(rows[-1], {key: bad}), self.assertRaisesRegex(ValueError, "scheduling"):
                        validate(report)
            if modes == PLACEMENT_MODES:
                with self.assertRaisesRegex(ValueError, "rotations"):
                    validate(dict(report, samples=rows[:len(modes) * len(cases)]))
                row = next(r for r in rows if r["server"] == "Least")
                for counts in ([], [0, 64], [-1, 23, 42], [0, 63, 1]):
                    row["loop_clients"] = counts
                    with self.assertRaisesRegex(ValueError, "snapshot"):
                        validate(report)
                row["loop_clients"] = [21, 21, 22]
            rows[-1]["requests"] += 1
            with self.assertRaisesRegex(ValueError, "workload"):
                validate(report)


class Recheck(unittest.TestCase):
    @staticmethod
    def report(cases):
        names = ["old", "new"]
        rows = []
        for i in range(2):
            for name, ((case, cores, depth),) in schedule(names, i, True, cases):
                rows.append(dict(round=i + 1, layout=case, cores=cores, pipeline=depth, server=name,
                                 requests=requests(case, depth), instructions=[100] * cores,
                                 thread_ms=[1] * cores))
        return dict(sha256={"old": "a", "new": "b"}, samples=rows)

    def test_cpu_budget_and_complete_rotations(self):
        for cases in (REGRESSIONS, PARSER):
            report = self.report(cases)
            self.assertEqual(validate_recheck(report), (["old", "new"], cases, 2, True))
            report["samples"].pop()
            with self.assertRaisesRegex(ValueError, "rotation"):
                validate_recheck(report)

    def test_paired_time(self):
        def row(i, name, seconds, cpu, wait):
            return dict(round=i, server=name, cores=1, requests=1000000, seconds=seconds,
                        thread_ms=[cpu], runnable_wait_ms=[wait])

        rows = [row(1, "a", 1, 700, 100), row(1, "b", 2, 800, 800),
                row(2, "b", 1, 600, 300), row(2, "a", 2, 700, 500),
                row(3, "a", 1, 500, 100), row(3, "b", 1, 500, 200)]
        self.assertEqual(list(paired_time(rows, "a", "b")), [
            ("slower", 1, (1000, 100, 700, 200)), ("faster", 1, (-1000, -100, -200, -700)),
            ("tied", 1, (0, 0, 100, -100))])
        for change in (dict(round=4), dict(cores=4)):
            with patch.dict(rows[-1], change), self.assertRaisesRegex(ValueError, "matched"):
                list(paired_time(rows, "a", "b"))

    def test_option_controls(self):
        report = dict(self.report(OPTIONS), workload="options")
        self.assertEqual(validate_recheck(report)[1], OPTIONS)
        report["samples"][2]["layout"] = "GET"
        with self.assertRaisesRegex(ValueError, "workload"):
            validate_recheck(report)

    def test_long_get_controls(self):
        report = self.report(GET)
        report["workload"] = "long-get"
        with self.assertRaisesRegex(ValueError, "workload"):
            validate_recheck(report)
        for row in report["samples"]:
            row["requests"] = {1: 320000, 16: 1920000}[row["pipeline"]]
        self.assertEqual(validate_recheck(report)[1], GET)
        for change in (dict(workload="unknown"), dict(tenth_match=21)):
            with self.assertRaisesRegex(ValueError, "workload"):
                validate_recheck({**report, **change})

    def test_rolling_controls(self):
        report = self.report(ROLLING)
        report.update(buffers="rolling", set_sizes=[10000, 1000], overlap=500, limit=10, tenth_match=21)
        self.assertEqual(validate_recheck(report)[1], ROLLING)
        for change in (dict(buffers="adaptive"), dict(limit=12), dict(samples=report["samples"][1:])):
            with self.assertRaises(ValueError):
                validate_recheck({**report, **change})
        del report["tenth_match"]
        with self.assertRaisesRegex(ValueError, "buffer"):
            validate_recheck(report)

    def test_fixed_intersection(self):
        report = self.report(INTERSECTION)
        report.update(set_sizes=[10000, 1000], overlap=500, limit=10, tenth_match=21)
        self.assertEqual(validate_recheck(report)[1], INTERSECTION)
        for field in ("overlap", "limit", "tenth_match", "set_sizes"):
            with self.assertRaisesRegex(ValueError, "intersection"):
                validate_recheck(dict(report, **{field: 0}))

    def test_mislabeled_mode_and_missing_counter(self):
        for field, value in (("server", "new"), ("cores", 4), ("pipeline", 1), ("instructions", [])):
            with self.subTest(field=field):
                report = self.report(REGRESSIONS)
                report["samples"][0][field] = value
                with self.assertRaises(ValueError):
                    validate_recheck(report)

    def test_require_every_grouped_event(self):
        report = self.report(REGRESSIONS)
        for row in report["samples"]:
            for name in ("cycles", "branches", "branch-misses"):
                row[name] = [0 if name == "branch-misses" else 5] * row["cores"]
        self.assertTrue(validate_recheck(report)[-1])
        del report["samples"][-1]["cycles"]
        with self.assertRaisesRegex(ValueError, "cycles"):
            validate_recheck(report)

    def test_grouped_zero_requires_idle_worker(self):
        report = self.report(REGRESSIONS)
        events = ("instructions", "branches", "cycles", "branch-misses")
        for row in report["samples"]:
            for event in events:
                row[event] = [5] * row["cores"]
        worker = next(row for row in report["samples"] if row["cores"] == 4)
        worker["thread_ms"][-1] = 0
        for event in events:
            worker[event][-1] = 0
        self.assertTrue(validate_recheck(report)[-1])
        worker["cycles"][-1] = 2
        with self.assertRaisesRegex(ValueError, "inconsistent counters"):
            validate_recheck(report)
        worker["cycles"][-1] = 0
        for event in events:
            worker[event][0] = 0
        with self.assertRaisesRegex(ValueError, "inconsistent counters"):
            validate_recheck(report)

    def test_timed_samples(self):
        report = self.report(PARSER)
        for row in report["samples"]:
            row.pop("instructions")
            row.update(seconds=2, rps=row["requests"] / 2, generators=[{}] * 4,
                       runnable_wait_ms=[0] * row["cores"])
        self.assertFalse(validate_recheck(report)[-1])
        report["samples"][0]["rps"] += 1
        with self.assertRaisesRegex(ValueError, "timing"):
            validate_recheck(report)


class Checkpoint(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "checkpoint.json"
        self.report = dict(modes=LOCK_MODES, adjacent=True, rattlekv_sha256="old", samples=[])
        self.rows = [dict(round=i + 1, server=mode[0], layout=case, pipeline=depth, requests=count)
                     for i in range(2) for mode, cases in schedule(LOCK_MODES, i, True, LOCK_CASES)
                     for case, depth, count in cases]
        self.path.write_text(json.dumps(dict(self.report, samples=self.rows)))

    def test_resume_after_two_rounds(self):
        self.assertEqual(resume(self.path, self.report, LOCK_CASES, 6), 2)
        self.assertEqual(self.report["samples"], self.rows)

    def test_reject_changed_binary(self):
        self.report["rattlekv_sha256"] = "new"
        with self.assertRaisesRegex(ValueError, "configuration"):
            resume(self.path, self.report, LOCK_CASES, 6)
        self.assertFalse(self.report["samples"])

    def test_reject_partial_or_reordered(self):
        for rows in [self.rows[:-1], self.rows[::-1]]:
            self.path.write_text(json.dumps(dict(self.report, samples=rows)))
            with self.assertRaises(ValueError):
                resume(self.path, self.report, LOCK_CASES, 6)
            self.assertFalse(self.report["samples"])


if __name__ == "__main__":
    unittest.main()
