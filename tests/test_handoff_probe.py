"""Validate accounting for partial overlap with reply-channel waits."""
import unittest

from handoff_probe import HANDOFF_CASES, before_receive, decisions, schedule, summarize, validate


class HandoffProbe(unittest.TestCase):
    def test_split_wait(self):
        # Three positions for the start of recv, before execution,
        # during execution, and after a reply is already available.
        data = (b"handoff 1 20 50 15 50 10 75\n"
                b"handoff 3 20 50 0 20 10 30\n"
                b"handoff 2 20 50 0 0 5 5\n") * 10
        edge = b"handoff 9 10 11 9 11 0 20\n"
        row = summarize(edge + data + edge)
        self.assertAlmostEqual(before_receive(row), 1 - 850 / 2100)
        self.assertEqual(row,
                         dict(batches=30, entries=60, queued=600, execution=1500,
                              queue_wait=150, execution_wait=700, reply_wait=250, wait=1100))

    def test_choices(self):
        data = b"choice drain\nhandoff 1\nchoice poll\nchoice poll\n"
        self.assertEqual(decisions(data), dict(drain=1, ready=0, poll=2))
        for invalid in (b"", data + b"choice skip\n"):
            with self.assertRaises(ValueError):
                decisions(invalid)

    def test_schedule_and_totals(self):
        for modes in ([1, 2], [2, "rolling"], [2, "rolling", "adaptive"]):
            rows = [dict(round=i+1, layout=case, buffers=b, pipeline=depth, requests=count,
                         batches=30, entries=40, queued=10, execution=20, queue_wait=5,
                         execution_wait=15, reply_wait=5, wait=25)
                    for i in range(len(modes)) for b, ((case, depth, count),) in schedule(modes, i, True, HANDOFF_CASES)]
            data = dict(interval=31, samples=rows)
            for row in rows:
                if row["buffers"] == "adaptive":
                    row["decisions"] = dict(drain=9, ready=1, poll=12)
            self.assertEqual(validate(data), modes)
            if "adaptive" in modes:
                row = next(r for r in rows if r["buffers"] == "adaptive")
                counts = row["decisions"]
                for bad in ({}, dict.fromkeys(counts, 0), dict(counts, ready=-1), dict(counts, poll=1.5)):
                    row["decisions"] = bad
                    with self.assertRaisesRegex(ValueError, "decisions"):
                        validate(data)
                row["decisions"] = counts
            rows[0]["wait"] = 30
            with self.assertRaisesRegex(ValueError, "totals"):
                validate(data)
            rows.pop()
            with self.assertRaisesRegex(ValueError, "rotation"):
                validate(data)

    def test_reject_inconsistent_samples(self):
        for line in (b"1 10 11 10 11 4 24", b"1 10 11 11 11 4 26", b"1 10 11 0 12 0 12"):
            with self.assertRaises(ValueError):
                summarize((b"handoff " + line + b"\n") * 32)
        with self.assertRaises(ValueError):
            summarize(b"")


if __name__ == "__main__":
    unittest.main()
