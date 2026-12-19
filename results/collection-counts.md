# Encoding collection write counts directly

The store already looks up an existing collection once for HSET, SADD
and LPUSH. Each successful command then formatted its count through
`write!`. We replaced that step with [one RESP integer append](../src/integer.rt).
Counts below ten use four bytes. Larger counts share the decimal loop
used by INCR. Its signed callers supply the unsigned magnitude and sign
separately, including for the minimum signed 64-bit integer.

The [hash](../src/hashes.rt), [set](../src/sets.rt) and
[list](../src/lists.rt) handlers also use this path for HSETNX writes,
SREM and RPUSH. HMSET still returns OK. The storage functions and
their proofs are unchanged. The response encoder is covered by tests.

## Work per command

The [four-round run](counts-counters.json) alternated the two
release binaries on CPUs 10, 11, 8 and 9, with generators on 12–15.
Linux perf counted user instructions and cycles on each server
thread during the load. The table shows the store owner's median
instructions per command. Changes are medians of within-round
ratios. Wins count rounds with fewer cycles.

| Command | Old instructions | New instructions | Instruction change | Cycle change | Cycle wins |
|---|---:|---:|---:|---:|---:|
| HSET | 1,237.7 | 1,018.0 | −17.8% | −14.5% | 4/4 |
| SADD | 1,222.2 | 1,000.8 | −18.1% | +3.2% | 1/4 |
| LPUSH | 954.1 | 802.1 | −16.0% | −9.0% | 4/4 |

All 12 pairs retired fewer instructions. SADD still took more
cycles in three pairs. Utilization across the shared host was 98.5%
at the median. Counters exclude time waiting to run, but contention
can still affect cycles. Disassembly of the release builds confirmed
each handler replaced a call to `Write::write_fmt` with
`rattlekv::integer::count`.

## Throughput against Redis 7.2.4

The [driver](../tests/collection_bench.py) ran six rounds per CPU
budget without perf. Each round ran all three servers consecutively
for each workload. The starting server rotated and command order
reversed each round. All samples used fresh servers and loopback
TCP, with Redis persistence disabled. Four pinned redis-benchmark
processes each used 16 connections and pipeline depth 16. We timed
1,280,000 commands from generator launch to final exit after a
128,000-command warmup. Setup, reset and verification were excluded.

- HSET overwrote one random field in a hash of 10,000 fields with
  a 64-byte value. All fields were reset after warmup and read back
  after measurement.
- SADD started empty and sampled 10,000 distinct 64-byte members.
  Every member was verified. Only 10,000 calls added a member, so
  more than 99% of requests were duplicates.
- LPUSH started empty and pushed one 64-byte value per command.
  LLEN, TYPE and chunked LRANGE verified length and all payloads.

Rates are total commands divided by total timed seconds across all
six rounds, including outliers. The paired column gives the median
within-round throughput change against the old build. Wins compare
the new build against the old one.

| CPUs | Command | Old/s | New/s | Redis/s | New vs old | Paired | Wins | New / Redis |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | HSET | 1,115,209 | 1,282,007 | 715,079 | +15.0% | +8.2% | 4/6 | 1.79× |
| 1 | SADD | 1,321,588 | 1,394,489 | 845,746 | +5.5% | +10.5% | 4/6 | 1.65× |
| 1 | LPUSH | 1,041,149 | 1,326,366 | 987,559 | +27.4% | +24.8% | 3/6 | 1.34× |
| 4 | HSET | 1,551,221 | 1,645,047 | 248,888 | +6.0% | −7.2% | 2/6 | 6.61× |
| 4 | SADD | 1,752,658 | 2,013,312 | 387,856 | +14.9% | +21.1% | 5/6 | 5.19× |
| 4 | LPUSH | 1,758,014 | 2,323,250 | 478,166 | +32.2% | +31.5% | 4/6 | 4.86× |

The [single-CPU run](counts-single.json) pinned each server to
CPU 10 with generators on 12–15. Both servers used their default
single request loop. Host utilization was 99.5% at the median.
RattleKV beat Redis in 17 of 18 throughput pairs. It lost the
fifth LPUSH round. The median of the highest generator p99 per
round for LPUSH was 7.85 ms against 4.82 ms for Redis and 12.37 ms
for the old build. This statistic describes the slowest generator
in each round. The benchmark does not compute a pooled p99.

The [four-CPU run](counts-io4.json) used CPUs 2, 3, 0 and 1 with
generators on 4–7. RattleKV used a store owner and three I/O workers
with two buffers. Redis used four I/O threads with threaded reads.
The new build beat Redis in all 18 pairs. Median host utilization
was 97.8%. Redis IO4 was slower than single-thread Redis in these
runs. The two configurations used different CPUs at different
times. These ratios are specific to this shared host and workload.

Four-CPU HSET lost its first four rounds against the old build.
In the last round the new build reached 2.84 million commands/s
against 1.47 million, enough to reverse the aggregate result.
For SADD the mean elapsed saving was 73.9 ns per command. Owner CPU
time fell by 31.5 ns and runnable wait by 33.8 ns. Scheduling accounts
for a substantial part of the observed gain. The most consistent
benefit across commands is the reduction in instructions.

## Verification and reproduction

The [compatibility checks](../tests/check.py) add 867 comparisons
for counts, including repeated writes, every possible HSET and SADD
count under the 32-argument limit, and pushes across powers of ten
through 10,000. All 45,640 seeded replies and the integration checks
passed in the default loop, four-worker mode, two-buffer dispatch,
rolling dispatch and adaptive dispatch with balanced I/O parsing.

Use the [build prerequisites](../README.md#run-locally) and Linux
perf with access to user instructions and cycles. Run from this
revision with Bash and adjust affinity to separate physical cores.
The baseline in the saved runs was built at the root before editing.
The commands below rebuild its sources in a temporary package.

```sh
set -euo pipefail
./build-redis.sh
./build.sh
mkdir -p build
pkg=$(mktemp -d build/counts_XXXXXXXX)
git archive 4e2d4f1 BUILD.bazel src proofs | tar -x -C "$pkg"
rattle=$(realpath "${RATTLE_DIR:-../../rattle/rattle}")
bazel=${BAZEL:-"$rattle/build/bazel"}
if [[ ! -x "$bazel" ]]; then bazel=bazel; fi
"$bazel" build --override_module="rattle=$rattle" "//$pkg:rattlekv"
cp "bazel-bin/$pkg/rattlekv" "$pkg/baseline"
python3 -m unittest discover -s tests
python3 tests/check.py --dispatch 4 --buffers 2
run=(python3 tests/collection_bench.py --baseline "$pkg/baseline")
"${run[@]}" --server-cpus 10 11 8 9 --client-cpus 12 13 14 15 \
    --counters --rounds 4 --output "$pkg/counters.json"
"${run[@]}" --server-cpus 2 3 0 1 --client-cpus 4 5 6 7 \
    --rounds 6 --output "$pkg/io4.json"
"${run[@]}" --server-cpus 10 --client-cpus 12 13 14 15 \
    --rounds 6 --output "$pkg/single.json"
```

Validate the recorded rounds and print the results without starting servers.

```sh
PYTHONPATH=tests python3 - <<'PY'
import json
from pathlib import Path
from collection_bench import summarize
for name in ("counters", "io4", "single"):
    summarize(json.loads(Path(f"results/counts-{name}.json").read_text()))
PY
```
