"""Reject incomplete or contradictory epoll probe histograms."""
import unittest

from poll_probes import EVENTS, WINDOWS, parse_windows


class ProbeTest(unittest.TestCase):
    pair = "sample 0 1 2 3 4 5\nother 6 7 8 9 10 11\n"

    def test_skip_startup_and_preserve_misses(self):
        log = "RattleKV listening on 127.0.0.1\n" + self.pair.replace("sample 0", "sample 99")
        windows = parse_windows(log + self.pair * WINDOWS)
        self.assertEqual(len(windows), WINDOWS)
        self.assertEqual(windows[0]["sample"], list(range(6)))
        self.assertEqual(windows[-1]["other"], list(range(6, 12)))

    def test_reject_truncation_reordering_and_bad_counts(self):
        text = self.pair * (WINDOWS + 1)
        for bad in (text + self.pair, text[:-4], text.replace("sample", "other", 1),
                    text.replace("0 1", "-1 1", 1), text.replace("0 1", str(EVENTS), 1),
                    text.replace("0 1", f"{EVENTS} 1", 1)):
            with self.subTest(bad=bad[:24]), self.assertRaises(ValueError):
                parse_windows(bad)
