# Latency, CPU cost and expiry backlogs

On the single load generator workload at depth 1, RattleKV used 19.1%
less CPU time per command than its previous build and 17.7% less than
Redis. This came with a throughput tradeoff. SET lost all six rounds
against Redis and five against the previous build. GET's median rate
exceeded Redis's by 9.6% but won only two rounds. At depth 16 both
operations beat Redis in all six rounds.

## One load generator

[Raw samples](polling.json) include latency percentiles from the Redis
benchmark client. At depth 1 each connection has one outstanding command.
At larger depths latency measures time until the
[first readable event](https://github.com/redis/redis/blob/7.2.4/src/redis-benchmark.c#L487-L490).
The p99 columns are medians of the per-run percentiles.

| Depth | Server | SET/s | GET/s | CPU µs/cmd | SET p99 (µs) | GET p99 (µs) |
|---:|---|---:|---:|---:|---:|---:|
| 1 | Redis | 292,233 | 255,132 | 2.219 | 67 | 107 |
| 1 | Baseline | 301,316 | 284,827 | 2.256 | 51 | 55 |
| 1 | RattleKV | 247,474 | 279,556 | 1.825 | 55 | 51 |
| 16 | Redis | 2,001,422 | 2,733,715 | 0.383 | 371 | 235 |
| 16 | Baseline | 3,694,808 | 3,694,556 | 0.196 | 127 | 91 |
| 16 | RattleKV | 4,060,918 | 3,746,383 | 0.150 | 91 | 95 |

Host CPU utilization ranged from 11% to 83% across these measurements.
The median SET p99 increased from 51 to 55 µs against the previous build.
GET p99 decreased from 55 to 51 µs. These small changes do not establish
a general latency improvement. The previous poll budget is still available
with `RATTLEKV_POLL_BUDGET=128`.

## Two load generators

[Raw samples](polling-split.json) use two independent benchmark processes
with eight connections each, still 16 total. Rates count both clients'
commands over the wall time from launch until both exit. Worker percentiles
are kept separately. Compare rates within this table because timing includes
startup and shutdown.

| Depth | Server | SET/s | GET/s | CPU µs/cmd |
|---:|---|---:|---:|---:|
| 1 | Redis | 376,036 | 376,951 | 1.756 |
| 1 | Baseline | 449,377 | 475,955 | 1.256 |
| 1 | RattleKV | 392,904 | 412,827 | 1.462 |

With two generators, SET and GET each beat Redis in five out of six
rounds. Median throughput was 4.5% and 9.5% higher respectively. Against
the previous RattleKV build both medians fell, by 12.6% and 13.3%, and
CPU cost rose 16.4%. Host utilization ranged from 10% to 91%. The lower
cost observed with one generator did not carry over to this workload.

## First response with expired keys waiting for collection

[Raw samples](backlog.json) measure a separate overload scenario.
The [test](../tests/expiry_bench.py) loads 65,536 keys with one-second
deadlines, then pauses only its own child server with SIGSTOP. It queues
a PING followed by expired-key reads and conditional writes, waits 1.05 s
and resumes the child. The clock starts immediately before SIGCONT and
stops on receipt of the complete PONG. The pause is excluded. Scheduling,
queued work and client wakeup are included. The test checks that stale
values are invisible and new values survive.

| Server | Minimum (ms) | Median (ms) | Maximum (ms) |
|---|---:|---:|---:|
| Redis | 26.424 | 26.571 | 27.551 |
| Baseline | 13.238 | 16.632 | 23.391 |
| RattleKV | 0.148 | 0.159 | 0.667 |

The earlier build drained every due timer before dispatching a command.
The current build collects at most 64 timers before giving ready sockets
another turn, with on-access checks for commands that touch expired keys.
The median first response fell from 16.632 ms to 0.159 ms. Collection
continues after this reply. The test measures neither total cleanup time
nor ordinary PING latency.

## Conditions

All three servers ran sequentially on CPU 9 of a shared AMD Ryzen AI Max+
395. The load generator used CPU 14, and the split run also used CPU 11.
They are separate physical cores. Other work was active on CPU 12 during
the initial checks, so these runs use different affinities from the
[previous throughput report](throughput.md). Each comparison uses the
same affinities and workload across servers. The starting order rotated
over six rounds. The tables show medians over those rounds. The raw
samples record host utilization during each SET and GET case.

Baseline is RattleKV at `c760f6c` with the previous polling limit of 128.
The new build at `26baf6f` allows four polls. Both use O3. Other changes
include shorter RESP parsing for small arrays, new string and expiry
commands, and incremental expiry collection. The comparisons cover the
whole builds. Redis OSS 7.2.4 uses its optimized build with jemalloc.

Each throughput test used 16 persistent loopback TCP connections, disabled
persistence and 10,000 preloaded keys without expiry. Redis benchmark
randomly selected keys and used 64-byte values. Each operation ran for
400,000 commands at depth 1 or 2,000,000 at depth 16 after a separate 20%
warmup. The harness read back every value after each case. CPU time
combines both operations and excludes client CPU. These are short local
tests on a shared machine. Differences between small numbers of samples
can change substantially with scheduling.

## Reproduce

See the [build requirements](../README.md). Adjust all CPU arguments
together to select separate physical cores on another host.

```sh
unset RATTLEKV_POLL_BUDGET
./build.sh
./build-redis.sh
python3 tests/check.py
old=$(mktemp -d)
git archive c760f6c | tar -x -C "$old"
RATTLE_DIR="$(realpath "${RATTLE_DIR:-../../rattle/rattle}")" "$old/build.sh"
base="$old/bazel-bin/rattlekv"
python3 tests/bench.py --server-cpu 9 --client-cpu 14 --baseline "$base" \
  --rounds 6 --pipelines 1 16 --output build/polling.json
python3 tests/expiry_bench.py --server-cpu 9 --baseline "$base" --output build/backlog.json
python3 tests/bench.py --server-cpu 9 --client-cpu 14 --baseline "$base" \
  --extra-client-cpu 11 --split-clients --rounds 6 --pipelines 1 --output build/polling-split.json
```
