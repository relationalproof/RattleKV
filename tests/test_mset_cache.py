"""Reject invalid cache samples and check balanced MSET probe rotations."""
import unittest
from contextlib import redirect_stdout
from io import StringIO

from mset_cache import KEYS, STAGES, order, report
from parse_instructions import CACHE_EVENTS, HITS


def dataset(paired):
    rows = []
    for i, keys, stage, name in order(4, paired):
        n = 65536 if name == "after" else 131072
        rows.append(dict(round=i, stage=stage, keys=keys, build=name, **dict.fromkeys(CACHE_EVENTS, n)))
    return dict(sha256={"before": "a", "after": "b"} if paired else "a",
                commands=65536, samples=rows, rounds=4)


class CacheProbe(unittest.TestCase):
    def test_stage_order(self):
        data = dataset(False)
        for keys in KEYS:
            group = [r for r in data["samples"] if r["keys"] == keys]
            self.assertEqual([r["stage"] for r in group[::4]], list(STAGES))
        with redirect_stdout(StringIO()) as output:
            report(data)
        self.assertIn("262144 full 2.000 2.000 2.000 2.000 0.000", output.getvalue())

    def test_paired_order_and_zero_misses(self):
        data = dataset(True)
        for keys in KEYS:
            group = [r for r in data["samples"] if r["keys"] == keys]
            self.assertEqual([r["build"] for r in group], ["before", "after", "after", "before"] * 2)
        with redirect_stdout(StringIO()) as output:
            report(data)
        self.assertIn("64 cycles 2.000 1.000 -50.0% 4/4", output.getvalue())
        self.assertIn("64 L2-misses 0.000 0.000 n/a", output.getvalue())

    def test_locality_uses_one_probe(self):
        data = dict(dataset(True), sha256="a", strides={"before": 7919, "after": 1})
        with redirect_stdout(StringIO()) as output:
            report(data)
        self.assertIn("insertion order", output.getvalue())
        for change in (dict(sha256={"before": "a", "after": "b"}), dict(strides={"before": 2, "after": 1})):
            with self.assertRaisesRegex(ValueError, "both strides"):
                report(dict(data, **change))

    def test_reject_partial_sweeps_and_bad_counts(self):
        data = dataset(True)
        rows = data["samples"]
        for change in (dict(commands=65537), dict(rounds=3), dict(samples=rows[1:]),
                       dict(samples=rows[:-1]), dict(sha256={"before": "a", "after": "a"})):
            with self.assertRaises(ValueError):
                report(dict(data, **change))
        for change in ({HITS: 200000}, dict(cycles=0), dict(instructions=-1), dict(stage="lookup")):
            with self.assertRaises(ValueError):
                report(dict(data, samples=[dict(rows[0], **change), *rows[1:]]))


class RandomMset(unittest.TestCase):
    def test_value_widths(self):
        from shard_writes import spread_batches
        from support import bulk
        from unittest.mock import patch

        self.addCleanup(spread_batches.cache_clear)
        with patch("shard_writes.SUFFIXES", 128):
            for width in (1, 16, 23, 24, 64):
                self.assertIn(bulk(b"-" * width), spread_batches(True, width)[0][0])
                self.assertEqual(spread_batches(False, width)[0][1],
                                 (b"*8\r\n" + bulk(b"A" * width) * 8) * 16)

    def test_disjoint_keys_and_replies(self):
        from shard_writes import spread_batches, spread_prefix, spread_value
        from support import bulk, frame
        from unittest.mock import patch

        self.addCleanup(spread_batches.cache_clear)
        with patch("shard_writes.SUFFIXES", 128):
            seeds, checks = spread_batches(True), spread_batches(False)
        self.assertEqual(len(seeds), 16)
        self.assertEqual(len(checks), 16)
        seen = set()
        for i, ((seed, ok), (check, reply)) in enumerate(zip(seeds, checks, strict=True)):
            prefix = spread_prefix(*divmod(i, 4))
            keys = [prefix + b"%012d" % k for k in range(128)]
            self.assertTrue(all(len(k) == 16 for k in keys))
            self.assertFalse(seen.intersection(keys))
            seen.update(keys)
            self.assertTrue(seed.startswith(frame(b"MSET", *[a for k in keys[:8] for a in (k, b"-" * 64)])))
            self.assertTrue(check.endswith(frame(b"MGET", *keys[-8:])))
            self.assertEqual(ok, b"+OK\r\n" * 16)
            self.assertEqual(reply, (b"*8\r\n" + bulk(spread_value(*divmod(i, 4))) * 8) * 16)
