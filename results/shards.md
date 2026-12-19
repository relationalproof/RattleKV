# Scaling the standalone epoll server

**Four workers improved median throughput in all six workloads.** Across
64 loopback connections they delivered 1.66–2.20× the throughput of
default RattleKV. Compared with a single worker using the same sharded
storage, the range was 1.71–2.49×. Two workers captured much of the gain
on unpipelined GET and SET.

For `SINTERCARD 2 large small LIMIT 10`, all clients query the same two
shards. The workers hold both read locks while scanning the smaller set.
They can read concurrently, with no temporary store for this command.
Four workers reached 504,253 requests/s at depth 1 and 2,724,282 at depth
16. Default Redis OSS 7.2.4 reached 230,950 and 571,201 respectively.

**Keep the mode opt-in.** Four workers used more server CPU per operation
than default RattleKV on every workload. Unpipelined SINTERCARD had a
higher worst-generator p99 at four workers than at two, and also exceeded
default Redis. Cross-shard writes with many keys, hot-key updates,
expiry-heavy traffic and memory consumption need separate measurements.

## How to interpret the comparison

This was a busy shared host. Median aggregate utilization was 96.7%, with
a range of 26.2–99.8%. Thread affinity controls placement but cannot
reserve CPU time. Redis with four I/O threads showed particularly high
CPU costs. These ratios describe this run and will vary on dedicated
cores.

Load dropped during round six. Median host utilization across that
round's workloads was 98% for Redis and 54% for four RattleKV workers.
Excluding the whole round, four workers still led default Redis on
SINTERCARD by 2.12× at depth 1 and 4.27× at depth 16. The all-round
ratios were 2.18× and 4.77×. The last round alone reached 11.78× at
depth 16, which is poor evidence for a repeatable tenfold speedup.

## Median requests per second

Default means single-store RattleKV. W1, W2 and W4 share the same
64-shard implementation. Each cell is the median of six measurements.
SINTERCARD always uses LIMIT 10. Ratios divide medians, while wins compare
the two servers in the same round at the same depth.

| Command | Depth | Redis | Redis I/O 4 | Default | W1 | W2 | W4 |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 229,073 | 199,142 | 307,481 | 301,142 | 505,699 | 540,358 |
| SET | 1 | 231,697 | 222,195 | 318,858 | 304,296 | 488,967 | 528,398 |
| SINTERCARD | 1 | 230,950 | 195,249 | 290,256 | 294,728 | 422,557 | 504,253 |
| GET | 16 | 980,143 | 758,982 | 2,571,285 | 2,273,440 | 4,093,326 | 5,654,633 |
| SET | 16 | 945,381 | 744,853 | 3,107,774 | 2,154,966 | 4,545,990 | 5,296,997 |
| SINTERCARD | 16 | 571,201 | 468,595 | 1,446,789 | 1,392,497 | 2,402,232 | 2,724,282 |

## Scaling and paired wins

| Command | Depth | W4 / default | W4 / W1 | W4 / Redis | Wins vs Redis | W4 / Redis I/O 4 | Wins vs Redis I/O 4 |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 1.76× | 1.79× | 2.36× | 6/6 | 2.71× | 5/6 |
| SET | 1 | 1.66× | 1.74× | 2.28× | 6/6 | 2.38× | 5/6 |
| SINTERCARD | 1 | 1.74× | 1.71× | 2.18× | 6/6 | 2.58× | 6/6 |
| GET | 16 | 2.20× | 2.49× | 5.77× | 6/6 | 7.45× | 6/6 |
| SET | 16 | 1.70× | 2.46× | 5.60× | 6/6 | 7.11× | 6/6 |
| SINTERCARD | 16 | 1.88× | 1.96× | 4.77× | 6/6 | 5.81× | 6/6 |

## Server CPU time

Median microseconds of user plus system CPU per request, summed over all
server threads. Linux process counters have 10 ms granularity on this host.

| Command | Depth | Redis | Redis I/O 4 | Default | W1 | W2 | W4 |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 2.737 | 14.812 | 1.825 | 1.888 | 2.000 | 2.350 |
| SET | 1 | 2.694 | 13.512 | 1.775 | 1.887 | 2.019 | 2.294 |
| SINTERCARD | 1 | 2.953 | 15.750 | 2.031 | 2.000 | 2.234 | 2.469 |
| GET | 16 | 0.828 | 4.326 | 0.279 | 0.341 | 0.289 | 0.292 |
| SET | 16 | 0.872 | 4.440 | 0.229 | 0.365 | 0.263 | 0.294 |
| SINTERCARD | 16 | 1.453 | 6.703 | 0.508 | 0.562 | 0.578 | 0.648 |

## Tail latency

Each sample uses the largest of the four client-reported p99 latencies.
The table shows the median of those maxima in milliseconds. An aggregate
percentile would require combining the underlying histograms.

| Command | Depth | Redis | Redis I/O 4 | Default | W1 | W2 | W4 |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 1.475 | 3.379 | 1.243 | 1.443 | 1.051 | 1.303 |
| SET | 1 | 1.611 | 3.035 | 1.195 | 1.191 | 1.319 | 1.419 |
| SINTERCARD | 1 | 1.335 | 3.643 | 1.195 | 1.259 | 1.299 | 1.651 |
| GET | 16 | 3.455 | 5.431 | 1.743 | 1.967 | 2.047 | 1.951 |
| SET | 16 | 3.467 | 5.911 | 1.371 | 1.667 | 1.907 | 2.247 |
| SINTERCARD | 16 | 4.235 | 7.595 | 2.935 | 2.767 | 2.311 | 2.871 |

## SINTERCARD repeat under lighter load

A [second six-round run](shards-limit.json) isolated the same two SINTERCARD
workloads. It used the same binary, CPU placement, key pair and stopping
position. Median host utilization fell to 54.6%, ranging from 18.0% to 95.7%.
Four workers beat both Redis configurations in every round at both depths.
Against default Redis, the median throughput ratios were 2.83× and 5.45×.
Against default RattleKV, they were 2.03× and 1.96×.

| Command | Depth | Redis | Redis I/O 4 | Default | W1 | W2 | W4 |
|---|---:|---:|---:|---:|---:|---:|---:|
| SINTERCARD | 1 | 267,986 | 245,532 | 373,000 | 344,899 | 474,718 | 757,616 |
| SINTERCARD | 16 | 801,114 | 547,992 | 2,226,036 | 1,830,169 | 2,884,893 | 4,368,848 |

At depth 1, median server CPU per operation rose from 1.516 µs on default
RattleKV to 2.109 µs with four workers. At depth 16 it rose from 0.352
to 0.586 µs. Worst-generator p99 improved from 0.919 to 0.703 ms and
from 1.603 to 1.455 ms. The change in latency across runs reinforces
the need to check tail behavior under the intended load.

## Reproduce the comparison

Build the [standalone server](../README.md#run-locally) and the pinned
Redis reference. The [benchmark](../tests/shard_bench.py) requires eight
available physical cores. On this AMD Ryzen AI Max+ 395, CPUs 8–15 are
separate cores on the same L3 cache. Adjust both CPU lists for other hosts.

```sh
./build.sh
./build-redis.sh
python3 tests/check.py
python3 tests/check.py --workers 4
python3 tests/shards.py
python3 tests/shard_bench.py --server-cpus 8 9 10 11 --client-cpus 12 13 14 15 \
    --rounds 6 --output build/shards.json
python3 tests/shard_bench.py --server-cpus 8 9 10 11 --client-cpus 12 13 14 15 \
    --rounds 6 --sintercard-only --output build/shards-limit.json
```

The [raw samples](shards.json) include server binary identification,
individual generator latency statistics, per-thread CPU times and overall
host utilization. The server code is from [b84ee39](https://github.com/relationalproof/RattleKV/commit/b84ee39).
Every round rotates the starting configuration by one position and
alternates the order of the six workloads. Each configuration starts
with a new server. Redis persistence is disabled. RattleKV uses the
default poll budget of four.

- Redis and default RattleKV each use one core. Redis I/O 4 uses
  `--io-threads 4 --io-threads-do-reads yes`. W1, W2 and W4 use
  `RATTLEKV_WORKERS` with the corresponding count and 64 shards. Each
  request thread is pinned individually to a different core, starting at
  CPU 8. The CPUs are shared with other processes.
- Four independent Redis 7.2.4 benchmark processes use 16 connections
  each on CPUs 12–15. Throughput is total requests divided by elapsed
  wall time, including generator startup and the wait for the last
  process to exit. Each sample has a separate 10% warmup.
- GET and SET use 64-byte values across 10,000 random keys. Every key is
  loaded and checked before measurement and checked again afterward.
  SET starts from a different value after warmup. At depth 1 there are
  400,000 reads or 800,000 writes. At depth 16 each test has 1,920,000
  requests.
- Every SINTERCARD request targets the same two sets on shards 52 and 12.
  They have 10,000 and 1,000 members with 500 in common. The
  [controlled overlap](../tests/limit_bench.py) puts the tenth match at
  position 21 of the smaller set on each server. The harness checks the
  order, membership and limited count before and after measurement. It
  issues 320,000 requests at depth 1 and 640,000 at depth 16.

## Correctness scope

The default and all three worker counts passed the 44,099-reply
differential suite against Redis 7.2.4. A separate
[cross-worker test](../tests/shards.py) checks epoll registrations, then
races opposing MSET orders with 8,192 MGET snapshots. It also races
SMOVE in both directions with 8,192 EXISTS and SINTERCARD checks.
It exercises duplicate and colliding binary keys, expired sources,
failed conditional writes, type errors and overlapping destinations.
These tests provide evidence about specific interleavings. The
[locking protocol](../docs/internals.md#experimental-epoll-workers)
has no formal atomicity proof.
