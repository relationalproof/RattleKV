# Why did SINTERCARD LIMIT 10 trail Redis?

In the [original test](sets.md#intersection-and-early-exit), RattleKV
served 346,622 requests/s and Redis 356,507, a 2.8% gap. The answer was
always ten. Those four trials recorded neither the position of the tenth
hit nor how often the server slept. We cannot attribute that exact
historical difference to one cause.

The follow-up points to **client pacing and server wakeups for short
requests**. Early exit removes most of the set work where RattleKV has
an advantage. A single load generator and one outstanding request per
connection can leave the server waiting between bursts. With enough work
per batch, RattleKV handled more membership checks per second than Redis.

The [polling comparison](wakeup.md) repeats the fixed-position test
with the same RattleKV executable in three modes, reporting CPU time,
run queue delay and voluntary switches alongside p99.

## Is set iteration slower?

[Five rounds of samples](limit.json) compare Redis 7.2.4 with the original
RattleKV server at `ce7957d` and a two-input specialization at `95f621e`.
The table shows the original default build and Redis. All rates are
medians in requests per second. P1 and P16 denote pipeline depths.

| Overlap | Position of tenth hit | Redis P1 | Original P1 | Redis P16 | Original P16 |
|---:|---|---:|---:|---:|---:|
| 500 | Natural order | 334,448 | 299,401 | 1,084,011 | 2,739,726 |
| 1,000 | 10 on both | 327,332 | 326,797 | 1,418,440 | 3,149,606 |
| 100 | 100 on both | 200,401 | 314,961 | 378,788 | 1,223,242 |

The [harness](../tests/limit_bench.py) uses two sets of 10,000 and 1,000
64-byte members. Both servers scan the smaller set in SMEMBERS order.
The harness reads that order and checks that it stays stable and the
intersection has exactly the expected members. With the original data,
the tenth hit was at position 21 on RattleKV and between 14 and 23 on
Redis. For the controls we changed only the larger set, selecting all
or every tenth member of the smaller set in each server's own order.

At ten probes the P1 rates were within 0.2%. At 100 probes RattleKV led
by 57.2% and won all five P1 rounds. At P16 the original build won every
round in all three cases. Different iteration orders can affect the work
required, but there is no evidence here of a general scanning deficit.

## What changed when we varied polling?

With natural overlap and P1, the original build used 1.75 µs of server
CPU per query and gave up the CPU voluntarily 358 times per 1,000
queries. Redis used 2.10 µs and yielded 13 times per 1,000. With the same
RattleKV binary and `RATTLEKV_POLL_BUDGET=auto`, voluntary switches
fell to 33 per 1,000 and the rate rose 10.4% to 330,578 requests/s.
CPU cost increased to 2.10 µs. At depth 16, both polling modes reached
2,739,726 requests/s with almost no voluntary switches.

These counters include any voluntary sleep, so they are a proxy for
waiting rather than a direct count of epoll calls. Adaptive polling won
only three of five P1 rounds against default at natural overlap. Host
utilization ranged from 14% to 88%. The CPU tradeoff and variability
give little reason to change the default for all clients.

We also tested removing the temporary input vector and the general
inner loop in two-set queries. This helped the natural P1 median by
5.2% but lost about 10% in both P1 controls. P16 differences across the
three cases were within 1.4%. The shared intersection code remains in
use. The `RattleKV` rows of this first file refer to the experimental
binary. The `Baseline` rows refer to the original build.

## Can the client keep up?

The [second experiment](limit-load.json) held overlap at 500 and placed
the tenth match at position 21 for **both** servers. We ran eight rounds
with one load generator using 16 connections and two independent
generators using eight each. The order alternated every round. Every
connection had only one outstanding request. Rates include client startup
through the last process exit in both cases. A core value of 1.0 means one
CPU-second per second of wall time. Client cores sum across generators.

| Build | Generators | Requests/s | Client cores | Server cores | Server CPU µs/op | Voluntary switches/1k |
|---|---:|---:|---:|---:|---:|---:|
| Redis | 1 | 183,402 | 0.65 | 0.61 | 3.283 | 58.2 |
| Original | 1 | 195,651 | 0.63 | 0.48 | 2.333 | 361.7 |
| Original auto | 1 | 183,252 | 0.61 | 0.53 | 2.867 | 210.8 |
| With lists | 1 | 180,143 | 0.61 | 0.47 | 2.517 | 453.2 |
| Redis | 2 | 227,588 | 0.92 | 0.68 | 2.867 | 5.2 |
| Original | 2 | 287,579 | 1.11 | 0.57 | 1.950 | 39.6 |
| Original auto | 2 | 283,228 | 1.13 | 0.59 | 2.033 | 14.6 |
| With lists | 2 | 292,262 | 1.14 | 0.57 | 1.967 | 47.1 |

With two generators the original RattleKV gained 47.0%, Redis gained
24.1% and the build with lists (`57e76c0`) gained 62.2%. Each improved
in all eight paired rounds. On the original build, voluntary switches
fell from 362 to 40 per thousand requests. Server CPU per query fell
from 2.33 to 1.95 µs. The original build led Redis by 6.7% with one
generator and 26.4% with two. The build with lists trailed Redis by
1.8% with one generator and led it by 28.4% with two.

This is evidence that increasing client capacity and changing arrival
timing can change the outcome with identical server code, connection
count and scan length. The single client used only 0.63 cores on the
original server test. It could spend time waiting or being descheduled.
The data cannot separate those effects. Host utilization reached 99%
and ranged down to 29%, so rates here should only be compared within
this experiment. Adaptive polling did not consistently improve throughput.

For a single generator at P1, keep the default and measure application
latency. To measure server capacity, also report a run with independent
client cores or pipelining. Keep the overlap and stopping position in
the report. A short LIMIT query alone is a poor estimate of the cost
of scanning a whole set.

## Reproduce

These runs used an AMD Ryzen AI Max+ 395 with CPU 9 for the server and
CPUs 14 and 11 for the client processes. All used 16 loopback connections,
Redis OSS 7.2.4 with persistence disabled and a separate 20% warmup.
The first study issued 200,000 requests per depth-1 case and 400,000
per depth-16 case. The [generator comparison](../tests/limit_load.py)
issued 300,000 per case. Server order rotated. All rates and costs in
the tables are medians. See the [original experiment](sets.md) for the
short run that motivated these controls.

Build the [prerequisites](../README.md) and run from the repository root.
The experiment uses two archived servers. The first comparison runs from
the experimental checkout so its candidate binary is the one tested.

```sh
unset RATTLEKV_POLL_BUDGET
./build.sh
./build-redis.sh
old=$(mktemp -d)
for rev in ce7957d 95f621e; do
  mkdir "$old/$rev"
  git archive "$rev" | tar -x -C "$old/$rev"
  RATTLE_DIR="$(realpath "${RATTLE_DIR:-../../rattle/rattle}")" "$old/$rev/build.sh"
done
base="$old/ce7957d/bazel-bin/rattlekv"
mkdir -p "$old/95f621e/build"
ln -s "$PWD/build/redis-7.2.4" "$old/95f621e/build/redis-7.2.4"
python3 "$old/95f621e/tests/limit_bench.py" --server-cpu 9 --client-cpu 14 \
  --baseline "$base" --rounds 5 --output build/limit.json
python3 tests/limit_load.py --server-cpu 9 --client-cpus 14 11 \
  --baseline "$base" --rounds 8 --output build/limit-load.json
```
