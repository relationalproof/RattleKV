"""Check scheduling balance, P1 trace pairing and the server's observed GET count."""
import os
import re
import subprocess
import tempfile
import unittest
from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
from itertools import pairwise, permutations
from pathlib import Path

from bench import client_command, preload
from get_immediate import ALL_MODES, CASES, CLIENTS_BY_MODE, REUSE, binaries, control_order, order
from get_immediate_report import groups, report
from get_stamps import CLIENTS, KEYS, SIZE, SKIP, summarize
from support import REDIS, running_server
from test_get_stamps import trace


def dataset(reuse=False):
    task = dict(cpu_ns=200, queue_ns=50, voluntary_ctxt_switches=1, nonvoluntary_ctxt_switches=0)
    rows = []
    rounds = 12 if reuse else 16
    schedule = control_order if reuse else order
    for i, traced, name, mode in schedule(rounds):
        wall = 800 if mode == "immediate" else 1000
        client = dict(task, start_ns=0, end_ns=wall, GET={"rps": 1000})
        row = dict(round=i, name=name, mode=mode, generators=1, wall_ns=wall, server=task,
                   clients=[client], host_busy_fraction=0.5)
        if traced:
            row["trace"] = dict(summarize(trace()), lane=i-1, generator=0)
        rows.append(row)
    return dict(server_cpu=1, client_cpu=2, connections=CLIENTS, keys=KEYS, value_bytes=SIZE,
                requests=16000, skip=SKIP, rounds=rounds, reuse=reuse,
                sha256={k: k for k in binaries(reuse)}, samples=rows)


class Rotations(unittest.TestCase):
    def test_balanced_predecessors_and_positions(self):
        for probe in (False, True):
            blocks = [[(name, mode) for i, traced, name, mode in order(16)
                       if i == j and traced == probe] for j in range(1, 5)]
            self.assertEqual(Counter(pair for block in blocks for pair in pairwise(block)),
                             Counter(permutations(CASES, 2)))
            for position in zip(*blocks, strict=True):
                self.assertCountEqual(position, CASES)
        with self.assertRaises(ValueError):
            list(order(8))

    def test_control_has_all_pairs_and_no_probes(self):
        data = dataset(True)
        rows = data["samples"]
        self.assertTrue(all("trace" not in row for row in rows))
        self.assertEqual(len(groups(data)), 6)
        blocks = [[(r["name"], r["mode"]) for r in rows if r["round"] == i] for i in range(1, 7)]
        self.assertEqual(Counter(pair for block in blocks for pair in pairwise(block)),
                         Counter(permutations(blocks[0], 2)))
        with redirect_stdout(StringIO()) as output:
            report(data)
        self.assertIn("RattleKV reuse vs immediate -20.0% (0/12)", output.getvalue())
        self.assertIn("internal timing +0.0% (0/12)", output.getvalue())
        with self.assertRaises(ValueError):
            list(control_order(16))
        with self.assertRaises(ValueError):
            groups(dict(data, samples=rows[:-1]))

    def test_keep_clients_and_probes_separate(self):
        data = dataset()
        with redirect_stdout(StringIO()) as output:
            report(data)
        self.assertIn("RattleKV immediate vs stock +25.0% (16/16)", output.getvalue())
        for change in (dict(samples=data["samples"][:-1]), dict(client_cpu=1),
                       dict(sha256=dict(data["sha256"], stock="immediate"))):
            with self.assertRaises(ValueError):
                groups(dict(data, **change))
        for change in (dict(generators=2), dict(mode="immediate"), dict(trace={})):
            with self.assertRaises(ValueError):
                groups(dict(data, samples=[dict(data["samples"][0], **change), *data["samples"][1:]]))
        data["samples"][4]["trace"]["lane"] = 1
        with self.assertRaises(ValueError):
            groups(data)


@unittest.skipUnless(all(p.is_file() for p in (*binaries().values(), REDIS / "redis-cli")),
                     "build Redis, RattleKV and experiments/get --immediate for request counts")
class RequestCounts(unittest.TestCase):
    def test_non_divisible_final_batch(self):
        self.check_clients(CLIENTS_BY_MODE)

    @unittest.skipUnless(all(p.is_file() for p in REUSE), "build experiments/get --reuse")
    def test_reuse_final_batch(self):
        self.check_clients({"reuse": ALL_MODES["reuse"]})

    def check_clients(self, modes):
        with running_server("Redis") as (port, _), tempfile.TemporaryDirectory() as tmp:
            preload(port)

            def gets():
                stats = subprocess.check_output([REDIS / "redis-cli", "-p", str(port), "INFO", "commandstats"])
                return int(re.search(rb"cmdstat_get:calls=(\d+)", stats)[1])

            for mode, paths in modes.items():
                for probe, path in enumerate(paths):
                    # Leave a partial last group of 16. No client may send
                    # an extra request after the global quota is exhausted.
                    cmd = client_command(port, 1, 16003, min(os.sched_getaffinity(0)), CLIENTS, ["GET"])
                    cmd[3] = path
                    trace_path = Path(tmp) / mode
                    env = dict(os.environ, GET_LANE="15", GET_TRACE=str(trace_path))
                    before = gets()
                    subprocess.run(cmd, env=env, check=True, stdout=subprocess.PIPE, timeout=30)
                    self.assertEqual(gets() - before, 16003)
                    if probe:
                        self.assertGreater(summarize(trace_path.read_bytes())["cycles"], 0)
            preload(port, check_only=True)
