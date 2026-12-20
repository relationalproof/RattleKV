"""Check the separate epoll syscall counter logs."""
import unittest
from contextlib import redirect_stdout
from io import StringIO

from poll_calls import CASES, EVENTS, MODES, WINDOWS, parse_counts, summarize


class CallTest(unittest.TestCase):
    startup = "Listening\nwaits 16384 30000 200 12 1\n"
    row = "waits 16384 32768 8192 0 0\n"

    def test_skip_setup_and_normalize(self):
        rows = parse_counts(self.startup + self.row * WINDOWS)
        self.assertEqual(len(rows), WINDOWS)
        self.assertEqual(rows[0]["ready"], EVENTS)
        report = dict(server_cpu=0, client_cpu=1, budgets=MODES,
                      cases=[dict(case=c, rows={m: rows for m in MODES}) for c in CASES])
        output = StringIO()
        with redirect_stdout(output):
            summarize(report)
        self.assertIn("PING Gap 2.0 50.0 0", output.getvalue())
        del report["cases"][1]["rows"]["Fixed"]
        with redirect_stdout(StringIO()), self.assertRaises(ValueError):
            summarize(report)

    def test_require_complete_single_descriptor_windows(self):
        for line in ("", self.row * 2, "waits 16383 23000 0 0 0\n", "waits 16384 30000 1 1 0\n",
                     "waits 16384 30000 1 0\n", "waits 16384 30000 1 0 -1\n"):
            with self.subTest(line=line), self.assertRaises(ValueError):
                parse_counts(self.startup + self.row * (WINDOWS - 1) + line)

    def test_account_for_empty_checks_and_interrupts(self):
        good = "waits 16384 16387 1 0 2\n"
        rows = parse_counts(self.startup + good * WINDOWS)
        self.assertEqual(rows[0]["interrupted"], 2)
        with self.assertRaises(ValueError):
            parse_counts(self.startup + good.replace("16387", "16386") * WINDOWS)
