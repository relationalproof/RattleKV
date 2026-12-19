# Hash and string performance vs Redis 7.2.4

See the [multishot comparison](multishot.md), [io_uring comparison](uring.md),
[RPOP profile](rpop.md), [wakeup comparison](wakeup.md), [List benchmarks](lists.md),
[set benchmarks](sets.md) and
[SINTERCARD LIMIT investigation](limit.md) for later measurements.

At depth 16, adaptive RattleKV led Redis in every round of HSET, HGET,
SET and GET. Throughput gains ranged from 51.0% to 80.2%. At depth 1,
the lead varied by workload and run. The default remains four probes
during bursts to limit CPU use.

The [follow-up GET profile](get.md) compares the next build with both
versions below, including user instructions and scheduling measurements.

## Hash field updates and reads

[Six rounds of raw samples](hash.json) cover one hash named `bench:hash`
with 10,000 fields. Each HSET replaces one existing value. Each HGET
reads one existing field. The two commands run in separate passes.
This workload excludes new field insertion, small hashes and HGETALL.

| Depth | Server | HSET/s | HGET/s | CPU µs/cmd | HSET p99 (µs) | HGET p99 (µs) |
|---:|---|---:|---:|---:|---:|---:|
| 1 | Redis 7.2.4 | 328,457 | 321,189 | 2.019 | 51 | 43 |
| 1 | Default | 321,938 | 322,451 | 1.625 | 43 | 39 |
| 1 | Adaptive | 337,133 | 334,188 | 2.062 | 39 | 39 |
| 16 | Redis 7.2.4 | 2,489,111 | 2,660,627 | 0.325 | 167 | 211 |
| 16 | Default | 4,348,155 | 4,270,700 | 0.156 | 63 | 51 |
| 16 | Adaptive | 4,484,305 | 4,464,308 | 0.166 | 55 | 47 |

- At depth 16, adaptive mode led Redis by 80.2% on HSET and 67.8% on
  HGET, winning six of six rounds for each and using 48.8% less server
  CPU per command. Default mode led by 74.7% and 60.5%, winning five
  of six rounds for each.
- Without pipelining, adaptive mode led Redis by 2.6% on HSET and 4.0%
  on HGET, winning four and five rounds respectively. That cost 26.9%
  more CPU per command than default and 2.2% more than Redis.
- At depth 1, default mode used 19.5% less CPU than Redis. HSET throughput
  was 2.0% lower and HGET throughput was 0.4% higher. Host CPU utilization
  across all hash measurements ranged from 15% to 88%, so small differences
  deserve caution.

## String performance after adding hashes

The [first four rounds](typed-strings.json) compare strings on the new
storage layer with the preceding string-only build and Redis. Each pass
uses 10,000 preloaded top-level keys.

| Depth | Build and mode | SET/s | GET/s | CPU µs/cmd | SET p99 (µs) | GET p99 (µs) |
|---:|---|---:|---:|---:|---:|---:|
| 1 | Redis 7.2.4 | 319,114 | 314,630 | 1.981 | 79 | 63 |
| 1 | Previous | 314,028 | 313,721 | 1.631 | 67 | 47 |
| 1 | Default | 285,320 | 299,412 | 1.688 | 59 | 51 |
| 1 | Adaptive | 324,847 | 318,968 | 2.025 | 43 | 47 |
| 16 | Redis 7.2.4 | 2,492,973 | 2,784,389 | 0.306 | 211 | 219 |
| 16 | Previous | 3,984,080 | 4,073,765 | 0.135 | 135 | 123 |
| 16 | Default | 4,104,468 | 4,029,729 | 0.139 | 59 | 51 |
| 16 | Adaptive | 4,181,376 | 4,203,536 | 0.166 | 83 | 67 |

At depth 16, both modes led Redis in all four rounds for each command.
Default throughput exceeded Redis by 64.6% for SET and 44.7% for GET.
Against the previous build, the changes were +3.0% and −1.1%. Adaptive
throughput exceeded Redis by 67.7% for SET and 51.0% for GET.

At depth 1, default throughput fell 9.1% for SET and 4.6% for GET against
the previous build. The new default won one of four rounds for each
command. Host utilization ranged from 15% to 65%.

### Repeat without pipelining

We repeated depth 1 for [four more rounds](typed-recheck.json) with
the same binaries and CPU placement. Host utilization ranged from 12%
to 43%.

| Depth | Build and mode | SET/s | GET/s | CPU µs/cmd | SET p99 (µs) | GET p99 (µs) |
|---:|---|---:|---:|---:|---:|---:|
| 1 | Redis 7.2.4 | 296,398 | 311,440 | 2.100 | 55 | 67 |
| 1 | Previous | 271,264 | 317,084 | 1.719 | 59 | 47 |
| 1 | Default | 310,250 | 294,708 | 1.650 | 47 | 51 |
| 1 | Adaptive | 294,780 | 300,999 | 2.075 | 51 | 51 |

Default SET throughput now exceeded the previous build by 14.4%, reversing
the first result. Default GET throughput was again lower, this time by
7.1%, with two wins in four rounds. Against Redis, default GET trailed by
4.8% in the first run and 5.4% in the repeat. This is a potential regression
worth profiling on an isolated host. These runs cannot establish its cause.

## Method

- **Default** and **Adaptive** use the same optimized RattleKV server
  built from `62968e6`. Adaptive mode sets `RATTLEKV_POLL_BUDGET=auto`.
  See the [polling guide](../docs/internals.md#polling-and-cpu-usage).
- **Previous** is the default RattleKV build at `46ecee3`. It has no hash
  support and only appears in string comparisons.
- **Redis** is Redis OSS 7.2.4 with its default optimization and jemalloc.
  Persistence is disabled for all comparisons.

The servers took turns on CPU 9 of a shared AMD Ryzen
AI Max+ 395. A single load generator ran on CPU 14 on another physical core.
The starting candidate rotated each round. The client used 16 persistent
TCP loopback connections, random keys or fields and 64-byte values. Each
operation had a separate 20% warmup before the measured passes of 400,000
requests at depth 1 or 2,000,000 requests at depth 16.

The [harness](../tests/bench.py) reads back all 10,000 values after each
case outside the timed interval. For hashes it resets and verifies every
field after warmup, then checks the final values and HLEN after timing.
The tables report medians across rounds. CPU time combines both commands
and excludes the client. The p99 columns show medians of redis-benchmark's
per-run p99 readings. For pipelines, the client measures time to the first
readable event, so these values do not measure completion of all replies.

## Reproduce

Follow the [build requirements](../README.md) and choose two logical CPUs
on different physical cores. Run from the project root with Linux taskset
installed. The harness writes fresh samples under `build/`.

```sh
unset RATTLEKV_POLL_BUDGET
./build.sh
./build-redis.sh
python3 tests/check.py
old=$(mktemp -d)
git archive 46ecee3 | tar -x -C "$old"
RATTLE_DIR="$(realpath "${RATTLE_DIR:-../../rattle/rattle}")" "$old/build.sh"
base="$old/bazel-bin/rattlekv"
python3 tests/bench.py --server-cpu 9 --client-cpu 14 --baseline "$base" \
  --compare-auto --rounds 4 --pipelines 1 16 --output build/typed-strings.json
python3 tests/bench.py --server-cpu 9 --client-cpu 14 --hash \
  --compare-auto --rounds 6 --pipelines 1 16 --output build/hash.json
python3 tests/bench.py --server-cpu 9 --client-cpu 14 --baseline "$base" \
  --compare-auto --rounds 4 --pipelines 1 --output build/typed-recheck.json
```

Earlier experiments cover [adaptive polling with one and two load generators](auto.md),
[expiry backlogs](polling.md) and [deep pipelines](throughput.md).
