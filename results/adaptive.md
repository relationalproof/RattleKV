# RattleKV vs Redis OSS 7.2.4

The original single-client-thread workload now favors RattleKV in all 24
paired measurements. At depth 1, SET gained 3.4% and GET 5.5% over Redis.
The margin is small enough to warrant retesting on the intended hardware.
These results cover two operations in an in-memory RESP2 prototype.
They do not establish general performance or feature parity with Redis.

## Original workload

[Raw samples including the previous RattleKV build](adaptive.json).
All rates are median commands per second.

| Depth | Command | Redis rps | RattleKV rps | Change vs Redis | Wins | Redis p99 (ms) | RattleKV p99 (ms) |
|---:|---|---:|---:|---:|---:|---:|---:|
| 1 | SET | 348,891 | 360,880 | +3.4% | 6/6 | 0.043 | 0.035 |
| 1 | GET | 345,574 | 364,471 | +5.5% | 6/6 | 0.043 | 0.031 |
| 16 | SET | 2,793,318 | 4,790,481 | +71.5% | 6/6 | 0.155 | 0.039 |
| 16 | GET | 3,241,704 | 4,689,493 | +44.7% | 6/6 | 0.135 | 0.043 |

| Server | Depth | SET rps | GET rps | CPU µs/command |
|---|---:|---:|---:|---:|
| Redis | 1 | 348,891 | 345,574 | 1.837 |
| Baseline | 1 | 338,983 | 341,597 | 1.413 |
| RattleKV | 1 | 360,880 | 364,471 | 1.950 |
| Redis | 16 | 2,793,318 | 3,241,704 | 0.281 |
| Baseline | 16 | 4,448,157 | 4,397,270 | 0.130 |
| RattleKV | 16 | 4,790,481 | 4,689,493 | 0.158 |

RattleKV now probes epoll with a bounded retry budget during bursts.
When traffic stops it returns to blocking waits. The default of 128
attempts trades CPU for lower wakeup latency. At depth 1, server CPU
time per command rose about 38% from the previous build and was about
6% above Redis. Use `RATTLEKV_POLL_BUDGET=0` to disable polling.
At depth 16, RattleKV used about 44% less server CPU per command than Redis.

## Additional client capacity

With [two benchmark threads](two-client-threads.json), both servers reported
a median of 399,600 commands/s for SET and GET at depth 1. At depth 16
RattleKV led in all six rounds for each command. The threaded client can
[stop workers on a 250 ms timer](https://github.com/redis/redis/blob/7.2.4/src/redis-benchmark.c#L1691-L1696).
Many inferred runtimes landed within a few milliseconds of 0.50, 0.75 or
1.00 seconds. That limits the precision of the comparison.

For a cross-check, [two separate processes](split.json) each opened eight
connections on a dedicated client CPU. The server still ran on one CPU.
Throughput divides the combined request count by elapsed wall time from
launch through both exits, including connection setup. Compare servers
within this test only. Individual process percentiles are in the raw file.

| Depth | Command | Redis rps | RattleKV rps | Change vs Redis | Wins |
|---:|---|---:|---:|---:|---:|
| 1 | SET | 437,984 | 522,362 | +19.3% | 6/6 |
| 1 | GET | 446,141 | 528,655 | +18.5% | 6/6 |
| 16 | SET | 2,742,667 | 6,437,108 | +134.7% | 6/6 |
| 16 | GET | 3,182,070 | 6,495,258 | +104.1% | 6/6 |

## Method

Six rounds per comparison on a shared AMD Ryzen AI Max+ 395 running Linux.
The first group rotated the starting server among Redis OSS 7.2.4, RattleKV
and the previous blocking epoll build (`2cb31af`, labelled Baseline).
The second group alternated Redis and RattleKV. Each fresh server ran alone
on CPU 10 with persistence off. The load generator used CPU 12 in the original
test and CPUs 12 and 14 together in the extra test. These are distinct physical
cores. Both RattleKV binaries were built with O3. Redis used its default
optimized build with jemalloc.

All runs used the same redis-benchmark binary from Redis 7.2.4, loopback TCP,
16 persistent connections, 64-byte values and 10,000 preloaded keys verified
by reading them back. SET overwrites random keys and GET reads hits. Each
command had a 20% warmup followed by 400,000 measured requests at depth 1
or 2,000,000 at depth 16. Wins count rounds with strictly higher RattleKV
throughput. Percent changes compare the medians across all six rounds.

CPU time is the median server user + system time per command across SET and
GET together, from Linux process counters around each timed benchmark.
It includes benchmark connection setup, has clock-tick resolution and
excludes the client. The reported p99 is the median of per-run p99s.
[redis-benchmark](https://github.com/redis/redis/blob/7.2.4/src/redis-benchmark.c#L487-L490)
measures time to the first readable event in a batch. A batch can still
have replies outstanding at that point.

## Reproduce at `d533dee`

Run from the repository root with a bootstrapped Rattle checkout. See the
[setup instructions](../README.md) for paths and build dependencies.

```sh
unset RATTLEKV_POLL_BUDGET
./build.sh
./build-redis.sh
python3 tests/check.py
RATTLEKV_POLL_BUDGET=0 python3 tests/check.py
old=$(mktemp -d)
git archive 2cb31af | tar -x -C "$old"
RATTLE_DIR="$(realpath "${RATTLE_DIR:-../../rattle/rattle}")" "$old/build.sh"
python3 tests/bench.py --rounds 6 --baseline "$old/bazel-bin/rattlekv" --output build/repeat.json
python3 tests/bench.py --rounds 6 --extra-client-cpu 14 --output build/two.json
python3 tests/bench.py --rounds 6 --extra-client-cpu 14 --split-clients --output build/split.json
```

The [previous event loop comparison](epoll.md) and [initial threaded
comparison](threaded.md) use their own raw samples.
