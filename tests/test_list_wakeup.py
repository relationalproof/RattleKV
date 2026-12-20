"""Guard packet pairing, delay classification and sparse tail archives."""
import socket
import struct
import unittest
from copy import deepcopy

from list_wakeup import BLOCK, CASES, FIELDS, IP_RECVERR, MODES, ORIGIN_TIMESTAMP, SO_TIMESTAMPING, stamp
from list_wakeup_report import classify, validate, validate_row


class TimestampTest(unittest.TestCase):
    def setUp(self):
        self.rx = (socket.SOL_SOCKET, SO_TIMESTAMPING, struct.pack("=6q", 3, 42, 0, 0, 0, 0))
        self.tx = (socket.IPPROTO_IP, IP_RECVERR,
                   struct.pack("=IBBBBII", 42, ORIGIN_TIMESTAMP, 0, 0, 0, 0, 19))

    def test_timestamp_and_tcp_byte_id(self):
        self.assertEqual(stamp([self.rx], 0), 3_000_000_042)
        self.assertEqual(stamp([self.tx, self.rx], 0, 19), 3_000_000_042)

    def test_missing_mismatched_or_truncated(self):
        for messages, flags, expected in (([self.rx], 0, 19), ([self.tx], 0, 19),
                                          ([self.rx, self.tx], 0, 18), ([self.rx, self.tx], 0, None),
                                          ([self.rx], socket.MSG_CTRUNC, None),
                                          ([self.rx], socket.MSG_TRUNC, None)):
            with self.subTest(flags=flags, expected=expected), self.assertRaises(ValueError):
                stamp(messages, flags, expected)


class DelayTest(unittest.TestCase):
    def test_match_phase_and_wait_including_boundary(self):
        self.assertEqual(classify([0, 100000, 800000, 100000, 800000, 0, 50000]), "server")
        self.assertEqual(classify([0, 100000, 100000, 800000, 0, 800000, 0]), "client-after")
        self.assertEqual(classify([0, 800000, 100000, 100000, 0, 800000, 0]), "client-before")

    def test_stricter_filter(self):
        event = [0, 0, 899999, 100001, 900000, 0, 4000]
        self.assertEqual(classify(event), "server")
        self.assertEqual(classify(event, percent=90), "unresolved")
        self.assertEqual(classify(event, max_bracket=3999), "uncertain")

    def test_no_match_from_one_signal_or_combined_waits(self):
        for server, client in [(799999, 0), (0, 900000), (500000, 500000)]:
            self.assertEqual(classify([0, 100000, 800000, 100000, server, client, 0]), "unresolved")
        self.assertEqual(classify([0, 100001, 799999, 100000, 900000, 0, 0]), "unresolved")

    def test_uncertain_bracket_or_wait(self):
        self.assertEqual(classify([0, 0, 1000000, 0, 900000, 0, 50001]), "uncertain")
        self.assertEqual(classify([0, 0, 1000000, 0, 900000, 1000002, 1]), "uncertain")


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        self.row = dict(batches=[1, 2, 0, 0], elapsed_ns=100000000, cpu_ns=1000000,
                        slow=[[i, 0, t, 0, 0, 0, 0] for i, t in
                              [(511, 1000001), (512, 1000000), (513, 1000002)]],
                        latency_ns=dict(p50=10000, p99=20000, p999=1000000, max=1000002))

    def test_case_order_and_identical_polling_binary(self):
        cases = [dict(case=c, busy=0.5, rows=[dict(self.row, server=m, case=c) for m in MODES])
                 for c in CASES]
        hashes = dict(zip(MODES, ("a" * 64, "b" * 64, "b" * 64, "c" * 64)))
        report = dict(blocks=4, block_size=BLOCK, idle_us=0, server_cpu=0, client_cpu=1,
                      fields=["index", *FIELDS], control=False, sha256=hashes, cases=cases)
        validate(report)
        with self.assertRaises(ValueError):
            validate(dict(report, sha256=dict(hashes, Sleep="d" * 64)))
        with self.assertRaises(ValueError):
            validate(dict(report, cases=cases[::-1]))

    def test_nearest_rank_and_control(self):
        validate_row(self.row, 4, False)
        with self.assertRaises(ValueError):
            validate_row(self.row, 4, True)
        self.row["slow"] = []
        validate_row(self.row, 4, True)
        with self.assertRaises(ValueError):
            validate_row(self.row, 4, False)

    def test_bad_indices_counts_or_values(self):
        for field, value in [(0, 511), (0, 2048), (1, -1), (2, 999999)]:
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                row = deepcopy(self.row)
                row["slow"][1][field] = value
                validate_row(row, 4, False)
        self.row["batches"] = [2, 1, 0, 0]
        with self.assertRaises(ValueError):
            validate_row(self.row, 4, False)

    def test_percentile_must_match_archived_events(self):
        self.row["latency_ns"]["p999"] += 1
        with self.assertRaises(ValueError):
            validate_row(self.row, 4, False)
