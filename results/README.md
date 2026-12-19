# RattleKV vs Redis OSS 7.2.4

RattleKV won all 12 paired SET rounds and all 12 paired GET rounds at
pipeline depth 512 on one server CPU. Across those rounds it recorded
a median of 17.10 million SETs/s and 15.89 million GETs/s. Redis reached
3.97 million and 5.01 million respectively. This is a 4.30× and 3.17×
ratio of medians. The previous RattleKV build reached 12.83 million
and 14.73 million. The new build led the previous one by 33.3%
and 7.9%. Neither operation consistently reached 20 million/s.

At depth 1 with one client process there was no consistent winner.
RattleKV won 7 of 12 SET rounds and 5 of 12 GET rounds. Its median rate
was lower than Redis's in both six-round sets. The results below show
the two sets separately because machine load varied substantially.

## One load generator

[Raw samples](commands.json) include Redis's latency percentiles. One
redis-benchmark process ran on CPU 12. For pipelines, its p99 measures
time until the [first readable event](https://github.com/redis/redis/blob/7.2.4/src/redis-benchmark.c#L487-L490).
It does not capture completion of the last reply.

| Depth | Command | Redis rps | Previous rps | RattleKV rps | vs Redis | vs previous | Wins vs Redis | RattleKV p99 (ms) |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | SET | 352,113 | 354,324 | 329,228 | -6.5% | -7.1% | 2/6 | 0.047 |
| 1 | GET | 353,202 | 353,911 | 314,231 | -11.0% | -11.2% | 2/6 | 0.051 |
| 16 | SET | 2,816,924 | 4,784,716 | 4,566,591 | +62.1% | -4.6% | 6/6 | 0.047 |
| 16 | GET | 3,289,482 | 4,717,086 | 4,498,835 | +36.8% | -4.6% | 5/6 | 0.051 |

Without pipelining, median server CPU time per command was 2.075 µs for
RattleKV and 1.806 µs for Redis. At depth 16 the figures were 0.163 µs
and 0.279 µs. RattleKV used more CPU per command at depth 1 and lost
four of six rounds on each operation.

## Two load generators

[Raw samples](throughput.json) include individual worker percentiles.
Two independent redis-benchmark processes on CPUs 12 and 14 each used
eight connections. Throughput divides the total command count by wall
time through both exits, including process launch and connection setup.
The server still used one CPU.

| Depth | Command | Redis rps | Previous rps | RattleKV rps | vs Redis | vs previous | Wins vs Redis | ≥20M runs |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | SET | 327,453 | 375,365 | 375,739 | +14.7% | +0.1% | 4/6 | 0/6 |
| 1 | GET | 340,416 | 380,572 | 347,264 | +2.0% | -8.8% | 3/6 | 0/6 |
| 128 | SET | 3,715,843 | 14,585,430 | 14,574,262 | +292.2% | -0.1% | 6/6 | 0/6 |
| 128 | GET | 4,358,943 | 14,545,916 | 14,103,874 | +223.6% | -3.0% | 6/6 | 0/6 |
| 256 | SET | 3,741,519 | 15,199,882 | 16,640,290 | +344.7% | +9.5% | 6/6 | 0/6 |
| 256 | GET | 4,793,205 | 16,461,704 | 16,027,344 | +234.4% | -2.6% | 6/6 | 0/6 |
| 512 | SET | 3,848,358 | 14,832,897 | 18,906,407 | +391.3% | +27.5% | 6/6 | 1/6 |
| 512 | GET | 5,010,913 | 16,766,451 | 18,225,867 | +263.7% | +8.7% | 6/6 | 0/6 |

At depth 512, median server CPU time per command was 0.045 µs for RattleKV
and 0.219 µs for Redis. Both SET and GET beat Redis in all six rounds.
The increase over the previous server was smaller, at 27.5% and 8.7%.
Changes include a 64 KiB read buffer, direct encoding of bulk reply lengths,
verified byte-map operations and new command handling. These measurements
compare complete builds, so they cannot isolate individual changes.

## Repeating the two extremes

An [initial smoke test](smoke-512.json) reached 27.83 million SETs/s
and 27.56 million GETs/s at depth 512. That check ran for just one round
against Redis. It is excluded from both six-round comparisons.

Throughput fluctuated enough to warrant another six rounds at each
extreme with the same binaries, CPU affinities and per-case request
counts. The repeat also recorded aggregate host CPU usage across all
logical CPUs during each case, including the benchmark itself.
This does not isolate interference on any individual core.

[Depth 1 repeat, one client process](recheck-1.json)

| Depth | Command | Redis rps | Previous rps | RattleKV rps | vs Redis | vs previous | Wins vs Redis | RattleKV p99 (ms) |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | SET | 286,783 | 304,481 | 256,195 | -10.7% | -15.9% | 5/6 | 0.051 |
| 1 | GET | 292,026 | 305,174 | 247,555 | -15.2% | -18.9% | 3/6 | 0.055 |

[Depth 512 repeat, two client processes](recheck-512.json)

| Depth | Command | Redis rps | Previous rps | RattleKV rps | vs Redis | vs previous | Wins vs Redis | ≥20M runs |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 512 | SET | 3,994,197 | 12,544,327 | 14,417,874 | +261.0% | +14.9% | 6/6 | 1/6 |
| 512 | GET | 5,089,138 | 13,726,882 | 14,906,939 | +192.9% | +8.6% | 6/6 | 1/6 |

The host was 8–81% busy during the depth 1 repeat and 7–85% busy during
the depth 512 repeat. For example, depth 1 SET won five of six pairs
while its median rate remained below Redis's. The individual servers
encountered different conditions within the same round. Across the 12
depth 1 pairs, the median of the RattleKV-to-Redis ratios was 1.01× for
SET and 0.96× for GET. At depth 512 these paired ratios were 4.23× and
3.09×. Only two SET rounds and one GET round crossed 20 million/s.

## How to read the results

Redis OSS 7.2.4 (jemalloc, default optimized build), RattleKV at
`590b730` (Previous) and RattleKV with the server changes through
`122b1d6` ran sequentially on logical CPU 10 of a shared AMD Ryzen AI
Max+ 395. Both RattleKV builds used O3 and the default adaptive poll budget.
The harness rotated the starting server for six rounds. Tables show medians of six rounds and the opening
summary combines both sets at depths 1 and 512. Wins count paired rounds against Redis. No sample
was dropped. Server CPU time per command combines SET and GET.

All tests used loopback TCP, 16 persistent connections, disabled persistence,
10,000 preloaded keys, random key selection and 64-byte values. Depths 1
and 16 used 400,000 and 2,000,000 commands per operation respectively.
Deeper pipelines used 2,560,000 per operation. A separate 20% warmup ran
first. After each case the harness checked all 10,000 values outside the
timed interval. Redis benchmark reuses a single payload. The correctness
suite additionally changes each value and checks every reply through
depth 512.

Throughput counts individual SETs or GETs. The timed keys have no expiry.
These tests say little about mixed commands, active expiration, durability
or performance over a remote network. The two client configurations use
different timing methods. Compare servers within the same table.

## Reproduce

From this repository, with the [build prerequisites](../README.md) installed,
run the following on three available physical cores.

```sh
unset RATTLEKV_POLL_BUDGET
./build.sh
./build-redis.sh
python3 tests/check.py
old=$(mktemp -d)
git archive 590b730 | tar -x -C "$old"
RATTLE_DIR="$(realpath "${RATTLE_DIR:-../../rattle/rattle}")" "$old/build.sh"
python3 tests/bench.py --rounds 6 --baseline "$old/bazel-bin/rattlekv" --output build/commands.json
python3 tests/bench.py --rounds 6 --baseline "$old/bazel-bin/rattlekv" \
  --split-clients --extra-client-cpu 14 --pipelines 1 128 256 512 --output build/throughput.json
python3 tests/bench.py --rounds 6 --baseline "$old/bazel-bin/rattlekv" --pipelines 1 --output build/recheck-1.json
python3 tests/bench.py --rounds 6 --baseline "$old/bazel-bin/rattlekv" \
  --split-clients --extra-client-cpu 14 --pipelines 512 --output build/recheck-512.json
```

Use `--server-cpu`, `--client-cpu` and `--extra-client-cpu` to adjust
affinity. Earlier measurements cover [pipeline depth](depths.md),
[adaptive polling](adaptive.md), [epoll](epoll.md) and
[the threaded baseline](threaded.md).
