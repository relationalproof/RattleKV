# Hybrid sharding under mixed locality

**Use Hybrid as an experiment for pipelines that alternate between random
access and repeated groups of keys.** These tests isolate each pattern
on fresh servers. The effect of switching between patterns on a live
connection still needs measurement.

The [implementation](../src/hybrid.rt) keeps 64 shared stores. It moves
a connection on the eighth qualifying write to a stable shard mask, or
as early as the fourth after a failed lock probe. The preferred loop can
reuse write locks across up to 16 commands. See the [routing rules and
tests](../docs/internals.md#experimental-hybrid-sharding).

## Four-loop routing comparison

In [eight rounds](hybrid.json), Shared keeps each connection on its
accepting loop. Burst uses the [previous owner policy](owners.md) with
four stores and a four-command threshold. Hybrid and Shared both have
64 stores. All three use four CPUs. Default Redis OSS 7.2.4 uses one.
The second experiment below pairs equivalent CPU allocations.

At pipeline depth 16 the key layout determines which tradeoff matters.

- **Random SET** reached 9.76M commands/s on Hybrid versus 4.08M on
  Burst. Hybrid won all eight rounds and used 23.7% less CPU per command.
  Shared still had a 10.91M median and won four rounds against Hybrid.
  This comparison changes lock granularity and handoff policy together.
- **Split MSET** lets each generator use a different group of four keys
  whose shards share one preferred loop. Hybrid beat Shared in six rounds
  with 55.2% higher median throughput and 32.7% less CPU per command.
  Burst led Hybrid by throughput in five rounds.
- **Hot MSET** sends every client to the same four keys on one preferred
  loop. Hybrid used 63.6% less CPU per command than Shared but delivered
  14.3% fewer commands/s. The busiest thread accounted for a median 99.4%
  of Hybrid execution time, versus 26.0% for split MSET. Both owner
  policies concentrate the socket work. Hybrid also retains four separate
  locks and resolves a store for each key. It spent 20.9% more CPU per
  command than Burst and trailed Burst in every round.
- **Cross MSET** uses the same four keys across all four preferred loops.
  Every write takes the shared path. Hybrid trailed Shared by 3.3% on
  throughput and used 42.5% more CPU per command. The measurements do
  not separate routing overhead from contention and host scheduling.

Values are medians. Percentages compare Hybrid to the named mode using
the ratio of medians. Each wins column counts rounds where Hybrid had
higher throughput or lower cost than that mode. Host CPU utilization
ranged from 6.0% to 98.9%, with a median of 38.0%. Small differences
and tail latency varied substantially across rounds.

### Commands per second

| Workload | Depth | Redis | Shared | Burst | Hybrid | vs Shared | Wins | vs Burst | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| MSET hot | 1 | 361,638 | 1,253,738 | 1,281,304 | 1,256,834 | +0.2% | 4/8 | -1.9% | 2/8 |
| MSET split | 1 | 350,993 | 1,259,528 | 1,203,083 | 1,212,014 | -3.8% | 3/8 | +0.7% | 4/8 |
| MSET cross | 1 | 339,048 | 1,119,696 | 1,137,673 | 1,129,274 | +0.9% | 2/8 | -0.7% | 3/8 |
| GET | 1 | 353,260 | 1,041,269 | 1,096,087 | 1,019,624 | -2.1% | 5/8 | -7.0% | 3/8 |
| SET | 1 | 348,716 | 1,057,267 | 1,008,000 | 1,078,615 | +2.0% | 5/8 | +7.0% | 2/8 |
| MSET hot | 16 | 1,329,531 | 2,774,974 | 2,716,990 | 2,378,444 | -14.3% | 2/8 | -12.5% | 0/8 |
| MSET split | 16 | 1,352,005 | 4,892,934 | 8,094,370 | 7,594,766 | +55.2% | 6/8 | -6.2% | 3/8 |
| MSET cross | 16 | 1,353,513 | 2,893,024 | 2,726,990 | 2,797,454 | -3.3% | 2/8 | +2.6% | 3/8 |
| GET | 16 | 2,606,944 | 10,468,056 | 10,448,781 | 11,026,866 | +5.3% | 5/8 | +5.5% | 4/8 |
| SET | 16 | 1,849,490 | 10,913,087 | 4,080,209 | 9,760,029 | -10.6% | 4/8 | +139.2% | 8/8 |

### Server CPU in microseconds per command

| Workload | Depth | Redis | Shared | Burst | Hybrid | vs Shared | Wins | vs Burst | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| MSET hot | 1 | 1.736 | 1.482 | 1.403 | 1.453 | -2.0% | 6/8 | +3.5% | 1/8 |
| MSET split | 1 | 1.745 | 1.491 | 1.477 | 1.574 | +5.6% | 4/8 | +6.6% | 3/8 |
| MSET cross | 1 | 1.745 | 1.686 | 1.508 | 1.595 | -5.4% | 4/8 | +5.8% | 2/8 |
| GET | 1 | 1.673 | 1.548 | 1.562 | 1.602 | +3.5% | 5/8 | +2.6% | 4/8 |
| SET | 1 | 1.819 | 1.561 | 1.567 | 1.539 | -1.4% | 5/8 | -1.8% | 6/8 |
| MSET hot | 16 | 0.649 | 0.809 | 0.244 | 0.295 | -63.6% | 8/8 | +20.9% | 0/8 |
| MSET split | 16 | 0.599 | 0.420 | 0.269 | 0.283 | -32.7% | 8/8 | +5.2% | 1/8 |
| MSET cross | 16 | 0.559 | 0.582 | 0.659 | 0.829 | +42.5% | 2/8 | +25.9% | 2/8 |
| GET | 16 | 0.320 | 0.149 | 0.167 | 0.159 | +6.7% | 3/8 | -4.5% | 6/8 |
| SET | 16 | 0.363 | 0.178 | 0.269 | 0.205 | +14.8% | 3/8 | -23.7% | 8/8 |

### Worst generator p99 in milliseconds

| Workload | Depth | Redis | Shared | Burst | Hybrid | vs Shared | Wins | vs Burst | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| MSET hot | 1 | 0.327 | 0.291 | 0.103 | 0.171 | -41.2% | 5/8 | +66.0% | 3/8 |
| MSET split | 1 | 0.399 | 0.099 | 0.215 | 0.255 | +157.6% | 4/8 | +18.6% | 5/8 |
| MSET cross | 1 | 0.763 | 0.075 | 0.115 | 0.163 | +117.3% | 2/8 | +41.7% | 3/8 |
| GET | 1 | 0.451 | 0.183 | 0.147 | 0.147 | -19.7% | 4/8 | +0.0% | 2/8 |
| SET | 1 | 0.571 | 0.107 | 0.143 | 0.123 | +15.0% | 5/8 | -14.0% | 4/8 |
| MSET hot | 16 | 2.211 | 2.499 | 1.255 | 1.523 | -39.1% | 5/8 | +21.4% | 3/8 |
| MSET split | 16 | 2.927 | 1.091 | 0.487 | 0.439 | -59.8% | 5/8 | -9.9% | 4/8 |
| MSET cross | 16 | 4.451 | 2.683 | 2.219 | 1.671 | -37.7% | 6/8 | -24.7% | 5/8 |
| GET | 16 | 0.971 | 0.607 | 0.435 | 0.159 | -73.8% | 4/8 | -63.4% | 5/8 |
| SET | 16 | 1.687 | 0.207 | 3.851 | 0.183 | -11.6% | 4/8 | -95.2% | 8/8 |

## Matched CPU allocations

In a [separate four-round run](hybrid-control.json), Hybrid1 and default
Redis share the same one-CPU budget in successive runs. Hybrid1 has 64
stores and one loop, so all shards are local. Hybrid and RedisIO4 each
get four CPUs. RedisIO4 uses `--io-threads 4 --io-threads-do-reads yes`.
Redis parallelizes socket I/O while RattleKV can also execute independent
commands on different loops. The last two columns give each Hybrid
configuration's percentage change against Redis with the same CPU budget.

Hybrid led in median throughput for each workload at both CPU counts.
It won 46 of 48 one-CPU comparisons and all 48 four-CPU comparisons.
There are important qualifications.

- With one CPU at depth 16, GET throughput improved 15.7% while the
  median worst-generator p99 rose from 0.803 to 5.387 ms. SET also had
  a higher p99. A latency-sensitive workload needs a separate trial.
- For SINTERCARD LIMIT 10 at depth 16, Hybrid reached 5.51M queries/s
  against 0.77M for RedisIO4 and 0.94M for default Redis. The 7.13× ratio
  uses the slower Redis configuration. Single-CPU Hybrid achieved 2.35×
  default Redis throughput. These reads always follow the shared path,
  so this result measures the server as a whole, including the existing
  intersection implementation.
- Host utilization ranged from 6.1% to 90.3% and had a median of 27.4%.
  Split MSET at depth 16 reached 3.50M commands/s on Hybrid in this run,
  well below the first run's 7.59M. The CPUs were pinned but shared.
  Compare configurations within each run and avoid extrapolating these
  short loopback measurements to deployed applications.

### Commands per second

| Workload | Depth | Redis | Hybrid1 | RedisIO4 | Hybrid | 1 CPU | 4 CPUs |
|---|---:|---:|---:|---:|---:|---:|---:|
| MSET hot | 1 | 323,229 | 362,421 | 544,159 | 923,544 | +12.1% | +69.7% |
| MSET split | 1 | 354,446 | 400,840 | 573,261 | 1,163,623 | +13.1% | +103.0% |
| MSET cross | 1 | 352,733 | 402,214 | 562,957 | 995,963 | +14.0% | +76.9% |
| GET | 1 | 374,217 | 400,783 | 696,123 | 1,074,210 | +7.1% | +54.3% |
| SET | 1 | 315,792 | 400,034 | 540,929 | 992,578 | +26.7% | +83.5% |
| MSET hot | 16 | 1,430,206 | 2,994,615 | 1,511,383 | 2,819,187 | +109.4% | +86.5% |
| MSET split | 16 | 1,438,597 | 2,573,424 | 1,299,082 | 3,498,781 | +78.9% | +169.3% |
| MSET cross | 16 | 1,481,896 | 2,778,837 | 1,381,069 | 2,977,710 | +87.5% | +115.6% |
| GET | 16 | 2,558,150 | 2,960,705 | 3,659,946 | 12,797,759 | +15.7% | +249.7% |
| SET | 16 | 2,585,842 | 4,129,647 | 3,208,159 | 11,143,122 | +59.7% | +247.3% |
| SINTERCARD | 1 | 304,015 | 371,365 | 519,343 | 1,038,750 | +22.2% | +100.0% |
| SINTERCARD | 16 | 943,062 | 2,218,925 | 772,962 | 5,513,117 | +135.3% | +613.2% |

### Server CPU in microseconds per command

| Workload | Depth | Redis | Hybrid1 | RedisIO4 | Hybrid | 1 CPU | 4 CPUs |
|---|---:|---:|---:|---:|---:|---:|---:|
| MSET hot | 1 | 1.850 | 1.455 | 5.956 | 1.814 | -21.3% | -69.5% |
| MSET split | 1 | 1.773 | 1.378 | 5.639 | 1.671 | -22.3% | -70.4% |
| MSET cross | 1 | 1.795 | 1.358 | 5.716 | 1.750 | -24.4% | -69.4% |
| GET | 1 | 1.601 | 1.410 | 4.563 | 1.493 | -11.9% | -67.3% |
| SET | 1 | 2.068 | 1.452 | 5.854 | 1.715 | -29.8% | -70.7% |
| MSET hot | 16 | 0.579 | 0.223 | 2.418 | 0.223 | -61.5% | -90.8% |
| MSET split | 16 | 0.549 | 0.224 | 2.786 | 0.226 | -59.1% | -91.9% |
| MSET cross | 16 | 0.549 | 0.223 | 2.606 | 0.739 | -59.3% | -71.6% |
| GET | 16 | 0.315 | 0.134 | 0.980 | 0.146 | -57.3% | -85.1% |
| SET | 16 | 0.324 | 0.139 | 1.149 | 0.160 | -57.1% | -86.1% |
| SINTERCARD | 1 | 2.038 | 1.514 | 6.541 | 1.616 | -25.7% | -75.3% |
| SINTERCARD | 16 | 0.873 | 0.354 | 4.690 | 0.433 | -59.5% | -90.8% |

### Worst generator p99 in milliseconds

| Workload | Depth | Redis | Hybrid1 | RedisIO4 | Hybrid | 1 CPU | 4 CPUs |
|---|---:|---:|---:|---:|---:|---:|---:|
| MSET hot | 1 | 0.647 | 0.927 | 0.415 | 0.379 | +43.3% | -8.7% |
| MSET split | 1 | 0.475 | 0.447 | 0.315 | 0.191 | -5.9% | -39.4% |
| MSET cross | 1 | 0.479 | 0.431 | 0.391 | 0.199 | -10.0% | -49.1% |
| GET | 1 | 0.411 | 0.495 | 0.279 | 0.115 | +20.4% | -58.8% |
| SET | 1 | 0.515 | 0.359 | 0.875 | 0.347 | -30.3% | -60.3% |
| MSET hot | 16 | 3.011 | 2.207 | 5.763 | 3.115 | -26.7% | -45.9% |
| MSET split | 16 | 3.959 | 3.195 | 8.203 | 4.759 | -19.3% | -42.0% |
| MSET cross | 16 | 2.687 | 1.931 | 6.371 | 2.823 | -28.1% | -55.7% |
| GET | 16 | 0.803 | 5.387 | 1.291 | 0.215 | +570.9% | -83.3% |
| SET | 16 | 0.739 | 1.583 | 0.703 | 0.283 | +114.2% | -59.7% |
| SINTERCARD | 1 | 0.387 | 0.303 | 0.579 | 0.227 | -21.7% | -60.8% |
| SINTERCARD | 16 | 5.267 | 1.075 | 8.387 | 0.803 | -79.6% | -90.4% |

## Measurement and reproduction

The [benchmark](../tests/owner_bench.py) uses four redis-benchmark
processes with 16 connections each on loopback. Each workload gets a
fresh server per mode and a 10% warmup. Within each round the four
modes run consecutively for the same workload. Each round rotates the
starting mode and reverses the workload order. Request threads use
CPUs 8–11 or CPU 8 alone. Generators use CPUs 12–15. The Ryzen AI Max+
395 host also runs other workloads.

- MSET uses 160,000 commands at depth 1 and 480,000 at depth 16.
  Hot keys occupy shards 0, 16, 32 and 48. Split groups shift those
  indices by the generator number from 0 to 3. Cross uses 0, 1, 2 and 3.
  Half the generators reverse key order. The harness verifies all four
  final values came from a single writer.
- GET and SET use 320,000 requests over 10,000 random keys with 64-byte
  values. The harness resets data after SET warmup and checks all keys.
- SINTERCARD uses 320,000 requests against sets of 10,000 and 1,000
  members with 500 matches. The harness adjusts the larger set to
  place match ten at position 21 in the smaller set's iteration order.
  It verifies order, intersection and count before and after each run.
- Throughput includes generator startup and ends when the last process
  exits. CPU sums per-thread execution time from Linux schedstat. The
  latency statistic takes the largest of the four generators' p99 values
  per sample before taking the median across rounds.

Use the [build instructions](../README.md#run-locally) and adjust CPU
lists for your machine. The raw files include binary hashes, server
options, per-thread time and the four generator reports for every sample.

```sh
./build.sh
./build-redis.sh
python3 tests/check.py --hybrid 4
python3 tests/hybrid.py
python3 tests/owner_bench.py --server-cpus 8 9 10 11 --client-cpus 12 13 14 15 \
    --hybrid --rounds 8 --output build/hybrid.json
python3 tests/owner_bench.py --server-cpus 8 9 10 11 --client-cpus 12 13 14 15 \
    --equal-cpus --rounds 4 --output build/hybrid-control.json
```
