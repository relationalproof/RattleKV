"""Verify the layout rotation and the distinct deque growth windows."""
import unittest

from block_bench import (CLIENTS, COUNTS, CROSSINGS, DEPTH, MIXED, MODES, SIZE, SMALL,
                         main_ns, rotation, validate, workload_counts)


def fixture(modes=MODES, crossings=CROSSINGS, counts=COUNTS):
    samples = []
    for i, mode in rotation(4, modes):
        commands = [dict(command=op, pipeline=DEPTH, requests=n, seconds=1.0, huge_kib=0)
                    for op, n in counts.items()]
        windows = [dict(size=n, phase=p) for n in crossings for p in ("before", "cross", "after")]
        samples.append(dict(round=i, server=mode, commands=commands, windows=windows))
    return dict(rounds=4, samples=samples, sha256={m: m for m in modes if m != "Redis"},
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

    def test_split_study_requires_four_builds_and_mixed_lengths(self):
        self.assertEqual((len(MIXED), sum(MIXED)), (16, 16 * SIZE))
        modes = ("Hybrid", "Match", "Scalar", "Access")
        report = dict(fixture(modes, (), workload_counts(False, "split")),
                      candidate="split", small_keys=0, mixed_sizes=list(MIXED))
        validate(report)
        report["mixed_sizes"][0] = 1
        with self.assertRaisesRegex(ValueError, "mixed sizes"):
            validate(report)
        report["mixed_sizes"] = list(MIXED)
        del report["sha256"]["Scalar"]
        with self.assertRaisesRegex(ValueError, "different binaries"):
            validate(report)

    def test_joined_requires_counted_pop_workload(self):
        modes = ("Hybrid", "Access", "Joined", "Redis")
        report = dict(fixture(modes, (), workload_counts(True, "joined")), candidate="joined",
                      small_keys=0, mixed_sizes=list(MIXED), long_range=True)
        validate(report)
        last = report["samples"][0]["commands"][-1]
        self.assertEqual((last["command"], last["requests"]), ("RPOP 16", 80000))
        last["requests"] *= 16
        with self.assertRaisesRegex(ValueError, "workload"):
            validate(report)

    def test_access_rotation(self):
        modes = ("Flat", "Access", "Hybrid", "Redis")
        report = dict(fixture(modes, (512, *CROSSINGS)), candidate="Access")
        validate(report)
        report["samples"][1]["server"] = "Verified"
        with self.assertRaisesRegex(ValueError, "rotation"):
            validate(report)

    def test_only_timed_rattlekv_reads_and_pops_have_counters(self):
        modes = ("Flat", "Access", "Hybrid", "Redis")
        report = dict(fixture(modes, (512, *CROSSINGS)), candidate="Access", counters=True)
        for row in report["samples"]:
            if row["server"] != "Redis":
                for command in row["commands"][1:]:
                    command.update(instructions=[1024], cycles=[512])
        validate(report)
        commands = report["samples"][0]["commands"]
        for value in (None, 10, [], [0], [True], [1, 2]):
            commands[1]["cycles"] = value
            with self.assertRaisesRegex(ValueError, "positive server counter"):
                validate(report)
        commands[1]["cycles"] = [512]
        commands[0]["instructions"] = [100]
        with self.assertRaisesRegex(ValueError, "unexpected counter"):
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
