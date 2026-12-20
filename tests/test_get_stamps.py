"""Keep GET timing partition, socket rotation and schedule joins reproducible."""
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
from pathlib import Path

from bench import client_command, preload
from get_stamps import CLIENTS, EVENT, PROBE, SKIP, order, summarize
from get_stamps_report import check_distribution, check_trace
from get_switch import REQUESTS, join, order as switch_order, report, switches
from support import ROOT, running_server


def trace():
    # Start, TX, RX, read completion, next start at +100.
    return b"".join(EVENT.pack(t, t+10, t+50, t+70)
                    for t in range(100, (SKIP+5)*100, 100))


def records():
    t = (SKIP + 1) * 100
    switches = [(t, "IN"), (t+80, "OUT"), (t+120, "IN"),
                (t+160, "OUT preempt"), (t+235, "IN")]
    return "".join(f"redis-server 42 [-01] 0.{ns:09}: PERF_RECORD_SWITCH {event}\n"
                   for ns, event in switches)


class PacketCycles(unittest.TestCase):
    def test_all_lanes_and_paired_controls(self):
        for n in (1, 2):
            for name in ("Redis", "RattleKV"):
                rows = [(i, probe) for i, count, probe, server in order(16)
                        if count == n and name == server]
                self.assertEqual(sorted(rows), [(i, mode) for i in range(1, 17) for mode in (False, True)])
                for i, probe in rows:
                    if probe:
                        lane, generator = divmod(i-1, n)
                        check_trace(dict(summarize(trace()), generator=generator, lane=lane), i, n, 16000)
        with self.assertRaises(ValueError):
            list(order(15))

    def test_exclude_warmup_and_last_incomplete_cycle(self):
        row = summarize(trace())
        self.assertEqual(row["cycles"], 3)
        self.assertEqual([v["total"] for v in row["ns"].values()], [30, 120, 60, 90, 300])
        self.assertEqual(row["ns"]["reissue"]["p99"], 30)
        for malformed in (trace()[:EVENT.size * (SKIP + 1)],
                          EVENT.pack(1, 3, 2, 4) + trace(),
                          EVENT.pack(1, 10, 20, 101) + trace()):
            with self.assertRaises(ValueError):
                summarize(malformed)

    def test_quantile_sum_bounds_and_repeated_ranks(self):
        row = dict(p50=10, p99=30, p999=30, max=30, total=60)
        check_distribution(row, 4)
        for change in (dict(total=49), dict(total=81), dict(p99=25)):
            with self.assertRaises(ValueError):
                check_distribution(dict(row, **change), 4)

    def test_reject_inconsistent_summaries(self):
        good = dict(summarize(trace()), lane=0, generator=0)
        for k, v in (("lane", 1), ("generator", 1), ("cycles", 0), ("cycles", 16000)):
            with self.assertRaises(ValueError):
                check_trace(dict(good, **{k: v}), 1, 1, 16000)
        for key in ("p50", "total", "max"):
            bad = deepcopy(good)
            bad["ns"]["receive"][key] += 100
            with self.assertRaises(ValueError):
                check_trace(bad, 1, 1, 16000)


class ServerSwitches(unittest.TestCase):
    def test_tx_state_and_first_resume(self):
        summary = join(trace(), records(), 42)
        self.assertEqual(summary["turnaround"], 120)
        for key, delay in (("running", 0), ("out", 10), ("preempt", 25)):
            state = summary["states"][key]
            self.assertEqual(state["count"], 1)
            self.assertEqual(state["resume"]["total"], delay)
            self.assertEqual(state["rest"]["total"], 40-delay)

    def test_reject_gaps_pid_and_unmatched_resume(self):
        lines = records().splitlines(keepends=True)
        for text in (records().replace("42 ", "43 "), "".join(lines[1:]), "".join(lines[:-1]),
                     records().replace("OUT preempt", "IN"), records() + "LOST\n"):
            with self.assertRaises(ValueError):
                join(trace(), text, 42)
        with self.assertRaises(ValueError):
            switches("", 42)

    def test_report_rejects_incomplete_accounting(self):
        data = dict(server_cpu=14, client_cpu=13, connections=CLIENTS, requests=REQUESTS, skip=SKIP,
                    sha256={"probe": "a", "Redis": "b", "RattleKV": "c"},
                    samples=[dict(join(trace(), records(), 42), name=name, lane=i,
                                  rps=100000, host_busy_fraction=0.5) for i, name in switch_order()])
        with redirect_stdout(StringIO()) as output:
            report(data)
        self.assertIn("out 16 33.3%", output.getvalue())
        data["samples"][0]["turnaround"] += 1
        with self.assertRaises(ValueError):
            report(data)


@unittest.skipUnless(PROBE.is_file() and (ROOT / "bazel-bin/rattlekv").is_file(),
                     "build RattleKV and experiments/get for loopback tests")
class LoopbackProbe(unittest.TestCase):
    def test_selected_socket_and_bad_reply(self):
        with running_server("RattleKV") as (port, _), tempfile.TemporaryDirectory() as tmp:
            cmd = client_command(port, 1, 16000, min(os.sched_getaffinity(0)), CLIENTS, ["GET"])
            cmd[3] = PROBE
            path = Path(tmp) / "events"
            env = dict(os.environ, GET_LANE="15", GET_TRACE=str(path))
            preload(port)
            subprocess.run(cmd, env=env, check=True, stdout=subprocess.PIPE, timeout=30)
            self.assertGreater(summarize(path.read_bytes())["cycles"], 0)
            preload(port, value=b"y" * 64)
            env["GET_TRACE"] = str(Path(tmp) / "bad")
            result = subprocess.run(cmd, env=env, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 2)
            self.assertIn(b"GET trace failed at GET value", result.stderr)
