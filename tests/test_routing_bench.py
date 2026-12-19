"""Regression tests for routing benchmark startup and round checkpoints."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import call, patch

from owner_bench import LOCK_CASES, LOCK_MODES, resume, schedule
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
