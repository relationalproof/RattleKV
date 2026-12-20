"""Check the polling comparison, including the original controlled set scan."""
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO

from burst_bench import BLOCK, BUDGETS, COMMANDS, LIMIT, PLANS, prepare, validate
from burst_report import metrics, summarize
from list_wakeup import run_case
from support import frame


class BurstTest(unittest.TestCase):
    def setUp(self):
        rows = [dict(server=m, batches=[0] * 4, slow=[], elapsed_ns=20480000,
                     cpu_ns=4096000, voluntary_ctxt_switches=1024, nonvoluntary_ctxt_switches=1,
                     latency_ns=dict(p50=8000, p99=15000, p999=30000, max=40000))
                for m in BUDGETS]
        cases = [dict(case=c, busy=0.7, rows=[dict(deepcopy(row), case=c) for row in rows])
                 for c in COMMANDS]
        cases[-1]["stop_rank"] = 21
        self.report = dict(server_cpu=1, client_cpu=2, blocks=4, block_size=BLOCK, idle_us=0,
                           cases=cases, budgets=BUDGETS.copy(),
                           sha256={m: ("b" if m == "Redis" else "a") * 64 for m in BUDGETS})

    def test_valid_plan_and_limit_wire(self):
        validate(self.report)
        self.assertEqual(prepare(None, LIMIT, 2048),
                         (frame(b"SINTERCARD", b"2", b"large", b"small", b"LIMIT", b"10"), b":10\r\n"))

    def policy_report(self, plan):
        report = deepcopy(self.report)
        report["budgets"] = PLANS[plan].copy()
        report["sha256"] = {m: ("b" if m == "Redis" else "a") * 64 for m in report["budgets"]}
        for case in report["cases"]:
            for row, mode in zip(case["rows"], report["budgets"], strict=True):
                row["server"] = mode
        return report

    def test_compare_policies_against_same_binary_controls(self):
        for plan, mode in (("rate", "Rate"), ("rate64", "Rate64"), ("stage", "Stage"), ("gap", "Gap")):
            report = self.policy_report(plan)
            for case in report["cases"]:
                candidate = case["rows"][1]
                candidate["cpu_ns"] //= 2
                candidate["elapsed_ns"] *= 2
                candidate["latency_ns"]["p999"] -= 1
            output = StringIO()
            with redirect_stdout(output):
                summarize(report)
            self.assertIn(f"{mode} vs Burst rps -50.00% cpu -50.00%", output.getvalue())
            self.assertIn(f"{mode} lower than Fixed {{'p50': 0, 'p99': 0, 'p999': 5}}", output.getvalue())
            report["sha256"][mode] = report["sha256"]["Redis"]
            with self.assertRaises(ValueError):
                validate(report)

    def test_reject_crossed_rate_labels_and_extra_hash(self):
        report = self.policy_report("rate64")
        report["budgets"]["Rate64"] = "rate"
        with self.assertRaises(ValueError):
            validate(report)
        report = self.policy_report("rate")
        report["sha256"]["Auto"] = report["sha256"]["Fixed"]
        with self.assertRaises(ValueError):
            validate(report)

    def test_gap_control_compares_equal_probe_counts(self):
        report = self.policy_report("gap-control")
        for case in report["cases"]:
            case["rows"][0]["elapsed_ns"] *= 2
        output = StringIO()
        with redirect_stdout(output):
            summarize(report)
        self.assertIn("Gap vs Short rps +100.00% cpu +0.00%", output.getvalue())
        report["budgets"]["Short"] = "gap"
        with self.assertRaises(ValueError):
            validate(report)

    def test_stage_control_separates_sampling_from_follow_up(self):
        report = self.policy_report("stage-control")
        for case in report["cases"]:
            case["rows"][1]["cpu_ns"] *= 2
            case["rows"][2]["elapsed_ns"] *= 4
        output = StringIO()
        with redirect_stdout(output):
            summarize(report)
        self.assertIn("Stage64 vs Rate64 rps +0.00% cpu +100.00%", output.getvalue())
        self.assertIn("Stage vs Stage64 rps -75.00% cpu -50.00%", output.getvalue())
        self.assertIn("Stage vs Burst rps -75.00% cpu +0.00%", output.getvalue())

    def test_stage_control_requires_one_binary(self):
        for mode in PLANS["stage-control"]:
            report = self.policy_report("stage-control")
            report["sha256"][mode] = "b" * 64
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                validate(report)

    def test_stage_control_rejects_substituted_policy(self):
        report = self.policy_report("stage-control")
        report["budgets"]["Stage64"] = "rate64"
        with self.assertRaises(ValueError):
            validate(report)

    def test_rotation_needs_four_modes(self):
        with self.assertRaises(ValueError):
            run_case({}, "PING", 4, 0, True)

    def test_reject_different_binary_or_wrong_budget(self):
        for field in ("sha256", "budgets"):
            broken = deepcopy(self.report)
            broken[field]["Burst"] = "c" * 64
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate(broken)

    def test_reject_different_scan_or_incomplete_results(self):
        self.report["cases"][-1]["stop_rank"] = 20
        with self.assertRaises(ValueError):
            validate(self.report)
        self.report["cases"].pop()
        with self.assertRaises(ValueError):
            validate(self.report)

    def test_reject_swapped_modes_or_bad_switches(self):
        rows = self.report["cases"][0]["rows"]
        rows.reverse()
        with self.assertRaises(ValueError):
            validate(self.report)
        rows.reverse()
        rows[0]["voluntary_ctxt_switches"] = -1
        with self.assertRaises(ValueError):
            validate(self.report)

    def test_rate_uses_total_time_and_costs_use_total_commands(self):
        first, second = self.report["cases"][0]["rows"][:2]
        second["elapsed_ns"] *= 3
        second["voluntary_ctxt_switches"] = 0
        second["cpu_ns"] *= 2
        second["latency_ns"]["p50"] = 10000
        self.assertEqual(metrics([first, second], 2048),
                         dict(p50=9, p99=15, p999=30, rps=50000, cpu=3, switches=250, slow=0))
