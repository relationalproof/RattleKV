"""Verify matrix rotation, deterministic workloads and measured command totals."""
import os
import re
import subprocess
import unittest
from contextlib import redirect_stdout
from io import StringIO
from collections import Counter
from itertools import pairwise, permutations

from reuse_matrix import (BUILDS, CLIENTS, GROUPS, KEYS, LIMIT, MODES, RANK, REQUESTS, SEEDS,
                          SERVERS, SIZE, command, order, setup, verify)
from reuse_matrix_report import COMMANDS, combine, compare, groups, report
from support import REDIS, running_server


def dataset(first=1):
    rows = []
    task = dict(cpu_ns=200, queue_ns=100, voluntary_ctxt_switches=1, nonvoluntary_ctxt_switches=1)
    for i, group, name, mode in order(4, first):
        for label in group:
            wall = 800 if name == "RattleKV" else 1000
            stats = dict(rps=1e9 / wall, p50_latency_ms=0.04, p99_latency_ms=0.05, max_latency_ms=0.06)
            client = dict(task, start_ns=0, end_ns=wall, **{label: stats})
            rows.append(dict(round=i, name=name, mode=mode, command=label, seed=SEEDS[i - 1],
                             generators=1, wall_ns=wall, server=task, clients=[client], host_busy_fraction=0.5))
    return dict(server_cpu=1, client_cpu=2, connections=CLIENTS, requests=REQUESTS, keys=KEYS,
                first_round=first, size=SIZE, pipeline=1, limit_rank=RANK, mset_pairs=4, rounds=4, samples=rows,
                sha256={k: k for k in (*SERVERS, *MODES)})


class Matrix(unittest.TestCase):
    def test_balance(self):
        for group in GROUPS:
            blocks = [[(server, mode) for i, g, server, mode in order(4) if i == j and g == group]
                      for j in range(1, 5)]
            for position in zip(*blocks, strict=True):
                self.assertCountEqual(position, BUILDS)
            self.assertCountEqual([pair for block in blocks for pair in pairwise(block)], permutations(BUILDS, 2))
        with self.assertRaises(ValueError):
            list(order(5))

    def test_second_rotation_changes_seed(self):
        entries = list(order(8))
        self.assertEqual(len(entries), 8 * len(GROUPS) * len(BUILDS))
        self.assertEqual(len(set(SEEDS)), 8)
        self.assertEqual(entries, list(order(4)) + list(order(4, 5)))
        with self.assertRaises(ValueError):
            list(order(8, 5))

    def test_matching_clients_and_arguments(self):
        for label in COMMANDS:
            a, b = [command(6000, 2, label, mode, REQUESTS, 67) for mode in MODES]
            self.assertNotEqual(a[3], b[3])
            self.assertEqual(a[:3] + a[4:], b[:3] + b[4:])
            self.assertEqual(a[a.index("--seed") + 1], "67")
            if label == "MSET":
                self.assertEqual(a[-9:], ["MSET", *(["key:__rand_int__", "y" * 64] * 4)])
            if label == LIMIT:
                self.assertEqual(a[-6:], [b"SINTERCARD", b"2", b"large", b"small", b"LIMIT", b"10"])

    def test_pool_requires_matched_rotations(self):
        a, b = dataset(), dataset(5)
        second = dict(b, server_cpu=4, client_cpu=5)
        mixed = dict(b, sha256=dict(b["sha256"], Redis="other"))
        for archives in ([], [a], [a, a], [a, mixed], [a, b, second]):
            with self.assertRaises(ValueError):
                combine(archives)
        with redirect_stdout(StringIO()) as out:
            report(combine([a, second, b, dict(a, server_cpu=4, client_cpu=5)]))
        self.assertIn("+25.0% (16/16)", out.getvalue())

    def test_validate_summary_and_bad_samples(self):
        data = dataset()
        s = groups(data)
        self.assertEqual(len(s), 32)
        for label in COMMANDS:
            for mode in MODES:
                summary = compare(s, label, mode)
                self.assertEqual(summary["change"], "+25.0% (4/4)")
                self.assertEqual(summary["internal"], summary["change"])
                self.assertEqual(summary["p99_delta"], 0)
                self.assertEqual(summary["p99_slower"], 0)
        for change in (dict(pipeline=2), dict(limit_rank=20), dict(mset_pairs=10),
                       dict(samples=data["samples"][:-1]), dict(client_cpu=1)):
            with self.assertRaises(ValueError):
                groups(dict(data, **change))
        for change in (dict(seed=0), dict(mode="reuse"), dict(generators=2), dict(command="MSET")):
            with self.assertRaises(ValueError):
                groups(dict(data, samples=[dict(data["samples"][0], **change), *data["samples"][1:]]))
        data["samples"][0]["clients"][0]["SET"]["p99_latency_ms"] = 999
        with self.assertRaises(ValueError):
            groups(data)


@unittest.skipUnless(all(p.is_file() for p in (REDIS / "redis-cli", SERVERS["Redis"], *MODES.values())),
                     "build Redis and the reuse client to check actual command counts")
class RequestTotals(unittest.TestCase):
    def test_commands_seen_by_redis(self):
        cpu = min(os.sched_getaffinity(0))
        with running_server("Redis") as (port, _):
            def counts():
                stats = subprocess.check_output([REDIS / "redis-cli", "-p", str(port), "INFO", "commandstats"])
                return Counter({k.decode().upper(): int(n) for k, n in re.findall(rb"cmdstat_(\w+):calls=(\d+)", stats)})

            for group in GROUPS:
                overlap = setup(port, group)
                for label in group:
                    for mode in MODES:
                        before = counts()
                        subprocess.run(command(port, cpu, label, mode, 16003, 67),
                                       check=True, stdout=subprocess.PIPE, timeout=30)
                        self.assertEqual(counts()[label] - before[label], 16003, (label, mode))
                    if label == LIMIT:
                        verify(port, label, overlap)
