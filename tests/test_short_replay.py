"""Check complete MSET comparisons and measurement boundaries."""
from contextlib import redirect_stdout
from io import StringIO
from itertools import permutations
import unittest

from short_replay import BUILDS, EVENTS, HITS, KEYS, TAG_BUILDS, WRITE_BUILDS, STAGES, report, schedule, validate


def dataset(builds=BUILDS, rounds=6):
    rows = []
    for i, keys, stage, name in schedule(rounds, builds):
        counts = dict.fromkeys(EVENTS, 65536)
        counts["cycles"] *= 2 if name == "retained" else 1
        rows.append(dict(round=i, keys=keys, stage=stage, build=name,
                         cpu_ns=65536, wait_ns=0, **counts))
    return dict(commands=65536, rounds=rounds, samples=rows, sha256={n: n for n in builds})


class Replay(unittest.TestCase):
    def test_permutations(self):
        rows = list(schedule(6))
        self.assertEqual(len(rows), 144)
        for keys in KEYS:
            for stage in STAGES:
                names = [name for _, k, s, name in rows if (k, s) == (keys, stage)]
                self.assertEqual({tuple(names[i:i+3]) for i in range(0, 18, 3)}, set(permutations(BUILDS)))

    def test_write_paths(self):
        data = dict(dataset(WRITE_BUILDS, 4), comparison="writes")
        self.assertEqual(len(data["samples"]), 32)
        for keys in KEYS:
            orders = [[r["build"] for r in data["samples"] if r["keys"] == keys and r["round"] == i]
                      for i in range(1, 5)]
            for column in zip(*orders, strict=True):
                self.assertEqual(set(column), set(WRITE_BUILDS))
            pairs = [(a, b) for order in orders for a, b in zip(order, order[1:])]
            self.assertCountEqual(pairs, permutations(WRITE_BUILDS, 2))
        with redirect_stdout(StringIO()) as output:
            report(data)
        self.assertIn("64 full first-minus-retained +0.0000 +0.0000 -50.0% 4/4", output.getvalue())
        self.assertIn("262144 full packed-first-minus-packed +0.0000 +0.0000 +0.0% 0/4", output.getvalue())
        with self.assertRaises(ValueError):
            validate(dict(data, rounds=6))
        data["samples"][0]["stage"] = "lookup"
        with self.assertRaises(ValueError):
            validate(data)

    def test_tag_comparison(self):
        data = dataset(TAG_BUILDS)
        with self.assertRaises(ValueError):
            validate(data)
        data["comparison"] = "tags"
        with redirect_stdout(StringIO()) as output:
            report(data)
        self.assertIn("262144 full byte-minus-word +0.0000 +0.0000 +0.0% 0/6", output.getvalue())
        self.assertNotIn("packed", output.getvalue())
        for group in ("strings", "other"):
            with self.assertRaises(ValueError):
                validate(dict(data, comparison=group))

    def test_paired_cycles(self):
        data = dataset()
        # Keep ratios identical despite swings in absolute cycle counts.
        for row in data["samples"]:
            row["cycles"] *= row["round"]
        with redirect_stdout(StringIO()) as output:
            report(data)
        self.assertEqual(output.getvalue().count("-50.0% 6/6"), 16)
        self.assertIn("262144 full packed 1.000 3.500", output.getvalue())

    def test_direct_comparison_uses_same_round(self):
        data = dataset()
        for row in data["samples"]:
            if row["build"] == "packed":
                row["instructions"] += 12 * data["commands"]
                row["cycles"] *= 3
            row["cycles"] *= row["round"]
        with redirect_stdout(StringIO()) as output:
            report(data)
        self.assertIn("262144 full packed-minus-direct +12.0000 +0.0000 +200.0% 0/6", output.getvalue())

    def test_require_whole_rotations(self):
        data = dataset()
        rows = data["samples"]
        for change in (dict(rounds=5), dict(commands=65537), dict(samples=rows[:-1]),
                       dict(samples=[rows[1], rows[0], *rows[2:]]),
                       dict(sha256=dict.fromkeys(BUILDS, "same"))):
            with self.assertRaises(ValueError):
                validate(dict(data, **change))

    def test_reject_partial_counters(self):
        data = dataset()
        rows = data["samples"]
        for change in (dict(wait_ns=-1), dict(cpu_ns=0), dict(cycles=False),
                       {"branch-misses": None}, {HITS: 65537}):
            with self.assertRaises(ValueError):
                validate(dict(data, samples=[dict(rows[0], **change), *rows[1:]]))
