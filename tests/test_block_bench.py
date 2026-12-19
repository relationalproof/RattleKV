"""Verify the layout rotation and the distinct deque growth windows."""
import unittest

from block_bench import CLIENTS, COUNTS, CROSSINGS, DEPTH, MODES, SIZE, SMALL, main_ns, rotation, validate


def fixture():
    samples = []
    for i, mode in rotation(4, MODES):
        commands = [dict(command=op, pipeline=DEPTH, requests=n, seconds=1.0, huge_kib=0)
                    for op, n in COUNTS.items()]
        windows = [dict(size=n, phase=p) for n in CROSSINGS for p in ("before", "cross", "after")]
        samples.append(dict(round=i, server=mode, commands=commands, windows=windows))
    return dict(rounds=4, samples=samples, sha256={m: m for m in MODES[:-1]},
                clients_per_generator=CLIENTS, small_keys=SMALL, value_bytes=SIZE)


class BlockBench(unittest.TestCase):
    def test_main_thread_cost_weights_requests_and_excludes_helpers(self):
        rows = [dict(requests=1000, thread_ms=[0.5, 4], runnable_wait_ms=[1, 5]),
                dict(requests=3000, thread_ms=[2.5], runnable_wait_ms=[4])]
        self.assertEqual(main_ns(rows, "thread_ms"), 750)
        self.assertEqual(main_ns(rows, "runnable_wait_ms"), 1250)

    def test_complete_comparison(self):
        report = fixture()
        validate(report)
        report["samples"].pop()
        with self.assertRaises(ValueError):
            validate(report)

    def test_hybrid_requires_promotion_window_and_distinct_binary(self):
        report = dict(fixture(), candidate="Hybrid")
        with self.assertRaisesRegex(ValueError, "different binaries"):
            validate(report)
        report["sha256"]["Hybrid"] = report["sha256"].pop("Prototype")
        for row in report["samples"]:
            if row["server"] == "Prototype":
                row["server"] = "Hybrid"
        with self.assertRaisesRegex(ValueError, "windows"):
            validate(report)
        for row in report["samples"]:
            row["windows"][:0] = [dict(size=512, phase=p) for p in ("before", "cross", "after")]
        validate(report)

    def test_include_outer_growth(self):
        report = fixture()
        report["samples"][0]["windows"] = report["samples"][0]["windows"][:3]
        with self.assertRaisesRegex(ValueError, "windows"):
            validate(report)

    def test_long_range_counts(self):
        report = dict(fixture(), long_range=True)
        with self.assertRaisesRegex(ValueError, "workload"):
            validate(report)
        for row in report["samples"]:
            row["commands"][-1]["requests"] *= 10
        validate(report)

    def test_reject_changed_controls(self):
        for edit in (dict(huge_kib=2048), dict(pipeline=1), dict(seconds=0), dict(requests=1)):
            report = fixture()
            report["samples"][0]["commands"][0].update(edit)
            with self.assertRaises(ValueError):
                validate(report)
        report = fixture()
        report["sha256"]["Prototype"] = report["sha256"]["Verified"]
        with self.assertRaisesRegex(ValueError, "different binaries"):
            validate(report)
