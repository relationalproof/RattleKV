"""Check GET and SISMEMBER scheduler accounting, paired order and generator exit handling."""
import copy
import os
import subprocess
import sys
import unittest
from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
from itertools import pairwise, permutations
from types import SimpleNamespace
from unittest.mock import patch

from get_wait import POLICIES, REDIS, SERVERS, capture, order, sample
from get_wait_report import groups, metrics, pooled, report


def dataset(sampled=False, sweep=False):
    rows = []
    for i, n, name in order(4, sampled, sweep):
        wall = 800 if name == "RattleKV" else 1000
        task = dict(cpu_ns=320, queue_ns=80, voluntary_ctxt_switches=3, nonvoluntary_ctxt_switches=1)
        clients = [dict(task, start_ns=0, end_ns=wall, GET={"rps": 500})]
        if sweep:
            clients[0]["GET"].update(p50_latency_ms=0.01, p99_latency_ms=0.02, max_latency_ms=0.03)
        if n == 2:
            clients.append(dict(task, start_ns=20, end_ns=wall - 100, GET={"rps": 500}))
        row = dict(round=i, generators=n, name=name, wall_ns=wall, host_busy_fraction=0.5,
                   server=task, clients=clients)
        if sampled:
            row["wchan"] = {"server": {"ep_poll": 2, "0": 6}, "client": {"0": 8}}
        rows.append(row)
    return dict(requests=80, connections=16, keys=10000, value_bytes=64, rounds=4,
                server_cpu=1, client_cpus=[2, 3], sample_epoll=sampled, samples=rows,
                sha256={"Redis": "a", "RattleKV": "b", "client": "c"})


class GetWait(unittest.TestCase):
    def test_split_timeline(self):
        row = groups(dataset())[2, "RattleKV"][0]
        self.assertEqual(row["total_client_cpu"], 8)
        self.assertEqual(row["gap"], 0.75)
        self.assertEqual(row["client_other"], 4.25)
        for fields in (("cpu", "queue", "other"), ("client_cpu", "client_queue", "client_other", "gap")):
            self.assertEqual(sum(row[k] for k in fields), row["elapsed"])

    def test_balanced_order_and_ratios(self):
        first = list(order(4))[::4]
        self.assertEqual([r[1:] for r in first],
                         [(1, "Redis"), (1, "RattleKV"), (2, "Redis"), (2, "RattleKV")])
        with redirect_stdout(StringIO()) as out:
            report(dataset())
            report(dataset(True))
        self.assertIn("2 RattleKV vs Redis +25.0% (4/4)", out.getvalue())
        self.assertIn("25.0% 0.0%", out.getvalue())

    @unittest.skipUnless(SERVERS["RattleKV"].is_file() and (REDIS / "redis-benchmark").is_file()
                         and hasattr(os, "sched_getaffinity"), "requires local builds and Linux")
    def test_stock_membership_streams(self):
        cpus = sorted(os.sched_getaffinity(0))
        if len(cpus) < 3:
            self.skipTest("requires three CPUs")
        args = SimpleNamespace(client_cpus=cpus[1:3], server_cpu=cpus[0], command="SISMEMBER",
                               requests=8000, sample_epoll=False)
        for n in (1, 2):
            with patch("get_wait.capture", wraps=capture) as measured:
                result = sample(args, n, "RattleKV")
            commands = measured.call_args.args[1]
            self.assertEqual(len(commands), n)
            for i, (cmd, row) in enumerate(zip(commands, result["clients"], strict=True)):
                self.assertEqual(cmd[3], REDIS / "redis-benchmark")
                self.assertEqual(cmd[2], str(args.client_cpus[i]))
                for flag, value in (("-c", 16 // n), ("-n", 8000 // n), ("-P", 1), ("--seed", i + 1)):
                    self.assertEqual(cmd[cmd.index(flag, 4) + 1], str(value))
                self.assertGreater(row["SISMEMBER"]["rps"], 0)

    def test_membership_and_archive_labels(self):
        for sampled in (False, True):
            data = dict(dataset(sampled), command="SISMEMBER")
            with self.assertRaises(ValueError):
                groups(data)
            for row in data["samples"]:
                for client in row["clients"]:
                    client["SISMEMBER"] = client.pop("GET")
            with redirect_stdout(StringIO()) as out:
                report(data)
            self.assertIn("median SISMEMBER/s", out.getvalue())
            with self.assertRaises(ValueError):
                groups(dict(data, command="SCARD"))
            with self.assertRaises(ValueError):
                groups(dict(data, command="GET"))

    def test_polling_order_and_results(self):
        blocks = [[name for i, n, name in order(4, compare_poll=True) if i == j and n == 1]
                  for j in range(1, 5)]
        for pos in zip(*blocks, strict=True):
            self.assertCountEqual(pos, POLICIES)
        self.assertEqual(Counter(pair for block in blocks for pair in pairwise(block)),
                         Counter(permutations(POLICIES, 2)))
        for sampled in (True, False):
            data = dict(dataset(sampled, True), policies=POLICIES)
            with redirect_stdout(StringIO()) as out:
                report(data)
            self.assertIn("Credit vs RattleKV -20.0% (0/4)", out.getvalue())
            self.assertIn("Auto vs Redis +0.0% (0/4)", out.getvalue())
            self.assertIn("median p99 µs 20.0", out.getvalue())
            with self.assertRaises(ValueError):
                groups(dict(data, policies=dict(POLICIES, Auto="credit")))
            data["samples"][0]["clients"][0]["GET"]["p99_latency_ms"] = 1
            with self.assertRaises(ValueError):
                groups(data)

    def test_pool_only_complete_pairs(self):
        a = dataset()
        b = dict(copy.deepcopy(a), server_cpu=4)
        b["samples"][0]["host_busy_fraction"] = 0.6
        with redirect_stdout(StringIO()) as out:
            pooled([a, b], 0.5)
            pooled([a, b], 0.0)
        self.assertIn("1 RattleKV vs Redis +25.0% (7/7) from 8 pairs", out.getvalue())
        self.assertIn("2 RattleKV vs Redis +25.0% (8/8) from 8 pairs", out.getvalue())
        self.assertIn("no pairs", out.getvalue())
        for wrong in (a, dict(b, sha256=dict(b["sha256"], client="z")), dict(b, requests=160),
                      dict(b, sample_epoll=True), dict(b, policies=POLICIES)):
            with self.assertRaises(ValueError):
                pooled([a, wrong])
        with self.assertRaises(ValueError):
            pooled([a], -0.1)

    def test_bad_samples(self):
        data = dataset()
        for change in (dict(rounds=3), dict(client_cpus=[1, 3]), dict(requests=81),
                       dict(samples=data["samples"][:-1]), dict(samples=data["samples"][::-1])):
            with self.assertRaises(ValueError):
                groups(dict(data, **change))
        row = data["samples"][0]
        client = row["clients"][0]
        for change in (dict(server=dict(row["server"], cpu_ns=999)), dict(wall_ns=1001),
                       dict(clients=[dict(client, start_ns=800)]), dict(clients=[]),
                       dict(clients=[dict(client, queue_ns=-1)]), dict(wchan={})):
            with self.assertRaises(ValueError):
                metrics(dict(row, **change), 80, False)
        for channel in ({"0": 7}, {"0": -2, "ep_poll": 10}, {}):
            row = dataset(True)["samples"][0]
            row["wchan"]["server"] = channel
            with self.assertRaises(ValueError):
                metrics(row, 80, True)

    @unittest.skipUnless(hasattr(os, "pidfd_open"), "Linux pidfds required")
    def test_get_final_counters_and_csv_before_reaping(self):
        cmd = [sys.executable, "-c", "print('test,rps\\nGET,123')"]
        result = capture(os.getpid(), [cmd, cmd])
        self.assertEqual(len(result["clients"]), 2)
        for c in result["clients"]:
            self.assertGreater(c["cpu_ns"], 0)
            self.assertEqual(c["GET"]["rps"], 123)
        with self.assertRaises(subprocess.CalledProcessError):
            capture(os.getpid(), [[sys.executable, "-c", "raise SystemExit(2)"]])
