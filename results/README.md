# Adaptive polling vs Redis 7.2.4

With a single load generator and no pipelining, adaptive polling beat Redis
and the default RattleKV mode in all four rounds of SET and GET. The tradeoff
was server CPU time. Adaptive polling used 34.6% more CPU per command than
the default mode and 3.7% more than Redis. The default remains four probes
during bursts. Try `RATTLEKV_POLL_BUDGET=auto` when latency matters more
than CPU use.

## One load generator

[Raw samples](auto.json) show median rates of 357,304 SETs/s and 358,423
GETs/s with adaptive polling at depth 1. These rates were 2.3% and 3.4%
above Redis and 5.0% and 4.2% above the default. The median p99 for both
operations fell from 39 µs with the default to 31 µs with adaptive polling.

| Depth | Build and mode | SET/s | GET/s | CPU µs/cmd | SET p99 (µs) | GET p99 (µs) |
|---:|---|---:|---:|---:|---:|---:|
| 1 | Redis 7.2.4 | 349,241 | 346,511 | 1.850 | 43 | 43 |
| 1 | Previous | 339,561 | 341,588 | 1.431 | 35 | 39 |
| 1 | Default | 340,136 | 343,938 | 1.425 | 39 | 39 |
| 1 | Adaptive | 357,304 | 358,423 | 1.919 | 31 | 31 |
| 16 | Redis 7.2.4 | 2,818,899 | 3,284,081 | 0.281 | 119 | 103 |
| 16 | Previous | 4,571,434 | 4,571,434 | 0.125 | 39 | 39 |
| 16 | Default | 4,561,152 | 4,571,434 | 0.125 | 39 | 39 |
| 16 | Adaptive | 4,750,594 | 4,705,882 | 0.158 | 39 | 39 |

At depth 16 the two RattleKV modes had the same median p99. Adaptive polling
raised SET and GET throughput by 4.2% and 2.9% at a 26.0% CPU cost increase.
For pipelines the Redis benchmark client times the
[first readable event](https://github.com/redis/redis/blob/7.2.4/src/redis-benchmark.c#L487-L490).
This can precede the last reply. Host utilization ranged from 6% to 23%.

## Two load generators

[Raw samples](auto-split.json) use two independent benchmark processes.
Each has eight connections and half the total request count. Throughput
includes both processes' startup and shutdown. Worker percentiles remain
separate. Compare modes within each table because timing methods differ.

| Depth | Build and mode | SET/s | GET/s | CPU µs/cmd |
|---:|---|---:|---:|---:|
| 1 | Redis 7.2.4 | 453,476 | 463,961 | 1.363 |
| 1 | Previous | 528,191 | 531,978 | 1.038 |
| 1 | Default | 531,811 | 523,618 | 1.050 |
| 1 | Adaptive | 532,648 | 521,037 | 1.056 |

Both modes beat Redis in every round for both commands. Default mode
led Redis by 17.3% for SET and 12.9% for GET. Switching to adaptive
polling changed the default rates by +0.2% and −0.5%, with 0.6% higher
CPU time per command. This run gives little reason to spend extra time
polling with two generators. Host utilization ranged from 8% to 22%.

## Method

- **Previous** is the published RattleKV build at `a4c8dfb`.
- **Default** and **Adaptive** use the same O3 executable built from
  `f610d3e`. The default budget is four probes during bursts. Adaptive
  polling doubles the window on a hit up to 128, then resets after sleeping.
  The [polling guide](../docs/internals.md#polling-and-cpu-usage) gives the
  precise rules and available overrides.
- **Redis** is Redis OSS 7.2.4 built with its default optimization and jemalloc.

All four ran sequentially on CPU 9 of a shared AMD Ryzen AI Max+ 395.
CPU 14 generated load, with CPU 11 added in the split run. All are on
different physical cores. Starting position rotated through all four
candidates. Each table reports medians of four rounds. CPU time combines
SET and GET and excludes the client. Small margins may vary on another run.

Every candidate used 16 persistent TCP loopback connections, 10,000
preloaded keys without expiry, 64-byte values and disabled persistence.
The client selected keys at random and sent 400,000 requests per operation
at depth 1 and 2,000,000 at depth 16 after a separate 20% warmup. The
harness checked the entire key space after each case outside the timed
interval. These measurements cover SET and GET only.

## Reproduce

See the [build requirements](../README.md). Select three logical CPUs
on distinct physical cores and run the following from the project root.

```sh
unset RATTLEKV_POLL_BUDGET
./build.sh
./build-redis.sh
python3 tests/check.py
old=$(mktemp -d)
git archive a4c8dfb | tar -x -C "$old"
RATTLE_DIR="$(realpath "${RATTLE_DIR:-../../rattle/rattle}")" "$old/build.sh"
base="$old/bazel-bin/rattlekv"
python3 tests/bench.py --server-cpu 9 --client-cpu 14 --baseline "$base" \
  --compare-auto --rounds 4 --pipelines 1 16 --output build/auto.json
python3 tests/bench.py --server-cpu 9 --client-cpu 14 --baseline "$base" \
  --compare-auto --rounds 4 --pipelines 1 --split-clients --extra-client-cpu 11 \
  --output build/auto-split.json
```

See the earlier [expiry backlog experiment](polling.md) and
[deep pipeline measurements](throughput.md) for other workloads.
