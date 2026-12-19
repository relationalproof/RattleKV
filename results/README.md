# RattleKV vs Redis OSS 7.2.4

Five rounds on an AMD Ryzen AI Max+ 395, Linux x86-64. Each entry is the
median of the five per-run statistics. Rates are commands per second.
Latency is in milliseconds as reported by Redis 7.2.4 redis-benchmark.

| Pipeline | Command | Redis rps | RattleKV rps | Relative rate | Redis p50 | RattleKV p50 | Redis p99 | RattleKV p99 |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | SET | 351,494 | 294,118 | 83.7% | 0.031 | 0.031 | 0.047 | 0.071 |
| 1 | GET | 354,925 | 293,040 | 82.6% | 0.031 | 0.031 | 0.039 | 0.055 |
| 16 | SET | 2,869,440 | 1,100,110 | 38.3% | 0.087 | 0.015 | 0.119 | 4.127 |
| 16 | GET | 3,300,330 | 1,024,590 | 31.0% | 0.071 | 0.015 | 0.127 | 3.815 |

## Method

[Raw samples](redis-7.2.4.json) are from [bench.py](../tests/bench.py).
Both servers run locally on CPU 10, one at a time, with redis-benchmark on
CPU 12. Five rounds alternate the starting server. Each fresh instance has
persistence disabled. The harness preloads and checks 10,000 keys. It uses
16 persistent connections, 64-byte values, random keys from that same range
and the built-in SET then GET workloads. SET overwrites and GET hits.
For each command the warmup is 20% of the measured count. The timed counts
are 400,000 at pipeline 1 and 2,000,000 at pipeline 16 per command per round.

Redis uses the default optimized source build with jemalloc. RattleKV uses
O3. The host is shared. No attempt was made to isolate interrupts or other
workloads. Redis 7.2.4 records latency at the first readable event for a
batch. Pipeline percentiles do not measure completion of each command.
See [redis-benchmark.c](https://github.com/redis/redis/blob/7.2.4/src/redis-benchmark.c#L487-L490).

The [initial shorter run](short.json) used CPUs 4 and 6 and a quarter of
the requests. Its pipeline 16 GET rates for RattleKV ranged from 0.91 to
3.11 million/s. The longer run on CPUs 10 and 12 ranged from 0.95 to 1.08
million/s. Both duration and affinity changed, so the cause is unresolved.
The table uses only the longer run.

## What to investigate next

Pipelining improves absolute throughput but widens the gap to Redis.
The low median and high p99 at depth 16 warrant measuring scheduling delays
and per-connection progress. Compare the current thread-per-connection
implementation with a single event loop under the same CPU budget before
attributing the gap to Rattle. This experiment covers a small in-memory
workload and gives no estimate for large datasets or persistent writes.
