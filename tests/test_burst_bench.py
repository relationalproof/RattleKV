"""Check the polling comparison, including the original controlled set scan."""
import unittest
from copy import deepcopy

from burst_bench import BLOCK, BUDGETS, COMMANDS, LIMIT, prepare, validate
from burst_report import metrics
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
