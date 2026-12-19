# Set operations vs Redis 7.2.4

At pipeline depth 16, adaptive RattleKV led Redis on SADD and SISMEMBER
in all six rounds. Results without pipelining varied more. We measured
set intersection separately and repeated the earlier GET workload to
check the cost of adding a third value type.

## Adding and finding members

The [first six rounds](sets.json) used a single set with 10,000 possible
64-byte members. The client picked a random member for each command.
The harness deleted the set after warmup and started every timed SADD
pass from empty. It then ran a separate SISMEMBER pass on the populated
set. After timing it checked SCARD and all 10,000 members individually.

**Most SADD requests are duplicates.** Each pass inserted exactly 10,000
new members. These accounted for 2.5% of requests at depth 1 and 0.5% at
depth 16. SISMEMBER only measured hits. CPU time per command combines
both passes.

| Depth | Server | SADD/s | SISMEMBER/s | CPU µs/cmd | SADD p99 (µs) | SISMEMBER p99 (µs) |
|---:|---|---:|---:|---:|---:|---:|
| 1 | Redis 7.2.4 | 317,068 | 319,899 | 2.019 | 51 | 47 |
| 1 | Default | 271,330 | 259,827 | 1.675 | 59 | 147 |
| 1 | Adaptive | 314,825 | 297,043 | 2.087 | 47 | 47 |
| 16 | Redis 7.2.4 | 2,766,781 | 2,747,880 | 0.301 | 179 | 163 |
| 16 | Default | 3,325,181 | 3,280,491 | 0.162 | 247 | 207 |
| 16 | Adaptive | 4,430,119 | 4,429,657 | 0.165 | 51 | 67 |

At depth 16, adaptive throughput exceeded Redis by 60.1% for SADD and
61.2% for SISMEMBER while using 45.2% less server CPU per command.
Default mode led by 20.2% and 19.4%, winning four of six rounds for each
command. Its p99 was higher than Redis for both.

At depth 1, adaptive mode trailed Redis by 0.7% for SADD and 7.1% for
SISMEMBER. It won two of six rounds for each command. Default mode
trailed by 14.4% and 18.8%. Host utilization ranged from 10% to 75%.
The samples show substantial variation, including default SISMEMBER
rates from 145,033 to 319,744 requests per second.

### Repeat without pipelining

We kept the original results and ran [another six rounds](sets-repeat.json)
at depth 1 with the same server executables and CPU placement.

| Depth | Server | SADD/s | SISMEMBER/s | CPU µs/cmd | SADD p99 (µs) | SISMEMBER p99 (µs) |
|---:|---|---:|---:|---:|---:|---:|
| 1 | Redis 7.2.4 | 335,733 | 333,806 | 1.925 | 39 | 39 |
| 1 | Default | 334,488 | 333,199 | 1.512 | 39 | 39 |
| 1 | Adaptive | 349,498 | 351,037 | 1.988 | 35 | 35 |

The repeat reversed the ordering. Adaptive mode led Redis by 4.1% on
SADD and 5.2% on SISMEMBER, with six and five wins respectively. It
used 31.4% more CPU per command than default and 3.2% more than Redis.
Default rates were within 0.4% of Redis. Host utilization ranged from
10% to 52%. Neither measurement establishes a reliable throughput lead
at depth 1. The default remains four probes during bursts.

## Intersection and early exit

The [four-round intersection experiment](intersection.json) used the default
polling mode without pipelining. The first set held 10,000 members and
the second held 1,000. Exactly 500 members were shared. The harness checked
the complete unordered intersection and both counts before measurement
and after each case.

| Command | Redis/s | RattleKV/s | Rate vs Redis | RattleKV wins | Redis p99 (µs) | RattleKV p99 (µs) |
|---|---:|---:|---:|---:|---:|---:|
| SINTER | 20,408 | 29,851 | +46.3% | 4/4 | 819 | 991 |
| SINTERCARD | 35,336 | 77,221 | +118.5% | 4/4 | 551 | 391 |
| LIMIT 10 | 356,507 | 346,622 | -2.8% | 1/4 | 43 | 39 |

For the same fixed inputs, returning all 500 members with SINTER took
more work than counting them. RattleKV led Redis in all four rounds for
both commands. SINTER had a higher p99 on RattleKV despite the throughput
gain. SINTERCARD without a cap achieved 2.19 times Redis throughput.
With `LIMIT 10`, Redis led by a small margin. This last case measures
how soon ten matches appear in each server's iteration order. The
[follow-up investigation](limit.md) controls this position and measures
the client and polling costs separately.

The three cases used 2,000 SINTER, 10,000 SINTERCARD and 100,000
SINTERCARD LIMIT 10 requests per round. These are short trials on a
reused pair of sets. Host utilization ranged from 7% to 13%. The
results may differ with larger inputs, lower overlap or changing keys.

## String GET regression check

[Six rounds](set-strings.json) compare the default RattleKV build with
the previous version at `0ac08c8` and Redis. Each instance served GET
hits on 10,000 preloaded keys with 64-byte values and no expiry. Host
utilization ranged from 10% to 34%.

| Depth | Server | GET/s | p99 (µs) | CPU µs/GET | Voluntary switches/1k |
|---:|---|---:|---:|---:|---:|
| 1 | Redis | 332,124 | 43 | 1.925 | 128.5 |
| 1 | 0ac08c8 | 330,035 | 39 | 1.525 | 499.2 |
| 1 | RattleKV | 331,266 | 39 | 1.525 | 487.2 |
| 16 | Redis | 3,202,810 | 123 | 0.260 | 0.1 |
| 16 | 0ac08c8 | 4,362,097 | 47 | 0.128 | 33.5 |
| 16 | RattleKV | 4,376,388 | 43 | 0.125 | 33.7 |

GET throughput was within 0.4% of the previous build at both depths.
The new default trailed Redis by 0.3% at depth 1 and led by 36.6% at
depth 16. Small differences on a shared host may change on another run.

## Method and reproduction

RattleKV used the O3 server at `84ad12b`. Default uses four nonblocking
epoll probes during bursts. Adaptive uses the same binary with
`RATTLEKV_POLL_BUDGET=auto`. Redis OSS 7.2.4 was built with jemalloc
and default optimization. Persistence was disabled. Each server took
turns on CPU 9 of a shared AMD Ryzen AI Max+ 395, with one redis-benchmark
client process on CPU 14 and 16 persistent loopback connections. The
starting server rotated each round.

Each operation had a separate 20% warmup. The SADD, SISMEMBER and GET
passes used 400,000 requests at depth 1 and 2,000,000 at depth 16. Each
table shows medians across rounds. CPU time excludes the load generator.
For pipelined requests redis-benchmark measures latency to the first
readable event in a batch, so p99 does not measure the final reply.

Follow the [build instructions](../README.md). Select two logical CPUs
on separate physical cores. Run from the project root with Linux taskset
installed. The scripts write fresh results under `build/`.

```sh
unset RATTLEKV_POLL_BUDGET
./build.sh
./build-redis.sh
python3 tests/check.py
python3 tests/bench.py --server-cpu 9 --client-cpu 14 --compare-auto --set \
  --rounds 6 --pipelines 1 16 --output build/sets.json
old=$(mktemp -d)
git archive 0ac08c8 | tar -x -C "$old"
RATTLE_DIR="$(realpath "${RATTLE_DIR:-../../rattle/rattle}")" "$old/build.sh"
cp "$old/bazel-bin/rattlekv" "$old/0ac08c8"
python3 tests/get_bench.py --server-cpu 9 --client-cpu 14 --baseline "$old/0ac08c8" \
  --rounds 6 --pipelines 1 16 --output build/set-strings.json
python3 tests/intersection_bench.py --server-cpu 9 --client-cpu 14 \
  --rounds 4 --output build/intersection.json
python3 tests/bench.py --server-cpu 9 --client-cpu 14 --compare-auto --set \
  --rounds 6 --pipelines 1 --output build/sets-repeat.json
```
