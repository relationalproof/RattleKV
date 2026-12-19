# One store owner with three I/O loops

**Use Dispatch for pipelined writes to shared hot keys when throughput
is the priority.** In the [single-store experiment](../docs/internals.md#experimental-single-store-dispatch)
the socket stays on the accepting loop. One owner executes every command
without shard locks. At depth 16 the busiest thread's share of server CPU
fell from 99.4% with Locks to 47.7% for INCR and 45.0% for MSET in the
first run. Independent keys, CPU cost and latency favor other modes.
The default remains a single loop.

For each of the two shared-key workloads, Dispatch beat both Redis
configurations and Locks in all 12 matched depth-16 rounds. The ranges
below compare medians separately for each six-round run.

| Workload | Dispatch commands/s | vs Redis | vs RedisIO4 | vs Locks |
|---|---:|---:|---:|---:|
| One INCR counter | 4.89–4.90M | 1.66–2.28× | 1.66–2.50× | 1.59–1.68× |
| Four shared MSET keys | 3.50–4.34M | 3.35–3.99× | 3.59–3.99× | 1.64–1.74× |

## Seven workloads

The [first run](dispatch.json) has 252 samples. It used 160,000
commands per sample at depth 1 and 640,000 at depth 16.

- Dispatch beat both Redis configurations in all six rounds of both
  depth-16 hot workloads. It also beat Locks in all twelve comparisons.
  Against Balanced, Dispatch won five of six rounds for each workload.
- The throughput gain came at a cost. At depth 16, one shared counter
  used 43.8% more CPU per command than Single. The median worst-generator
  p99 rose from 1.163 to 1.799 ms. At depth 1 the same counter ran
  15.1% slower than Locks and cost 51.3% more CPU per command.
- Balanced had higher throughput for disjoint MSET groups and random
  GET and SET at depth 16. With independent keys, those workers can
  execute multiple commands at once. Dispatch serializes them all.

The host was shared. In the first hot MSET sample at depth 16, the
owner ran for 60.64 ms and spent 99.58 ms runnable in a 172 ms window.
The kernel also distributes connections unevenly across loops. In round
six, one Dispatch I/O thread recorded 0.00 ms of CPU time at the saved
precision for depth-16 INCR. All samples are included.

Host CPU utilization ranged from 15.4% to 99.6% with a median of 57.9%.

### Store owner time in Dispatch

| Workload | Depth | On CPU | Runnable wait |
|---|---:|---:|---:|
| INCR | 1 | 66.9% | 13.5% |
| MSET hot | 1 | 80.3% | 3.7% |
| INCR | 16 | 62.3% | 15.5% |
| MSET hot | 16 | 66.9% | 11.1% |
| MSET split | 16 | 74.4% | 7.6% |
| GET | 16 | 60.0% | 28.3% |
| SET | 16 | 57.6% | 27.7% |

### Commands per second

| Workload | Depth | Redis | RedisIO4 | Single | Balanced | Locks | Dispatch | vs Single | Wins | vs Locks | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| INCR | 1 | 359,472 | 649,450 | 388,784 | 836,041 | 812,569 | 689,583 | +77.4% | 6/6 | -15.1% | 2/6 |
| MSET hot | 1 | 324,106 | 452,836 | 404,279 | 816,613 | 815,438 | 832,455 | +105.9% | 6/6 | +2.1% | 4/6 |
| INCR | 16 | 2,945,014 | 2,956,439 | 4,064,352 | 3,984,428 | 3,092,916 | 4,902,596 | +20.6% | 6/6 | +58.5% | 6/6 |
| MSET hot | 16 | 1,296,455 | 1,207,603 | 3,211,661 | 3,429,668 | 2,485,975 | 4,337,563 | +35.1% | 5/6 | +74.5% | 6/6 |
| MSET split | 16 | 1,135,042 | 1,161,371 | 2,975,764 | 7,438,261 | 7,032,535 | 4,872,782 | +63.7% | 5/6 | -30.7% | 1/6 |
| GET | 16 | 2,098,288 | 1,870,964 | 3,529,450 | 9,850,158 | 8,673,688 | 6,719,106 | +90.4% | 6/6 | -22.5% | 1/6 |
| SET | 16 | 1,740,771 | 1,729,366 | 3,309,667 | 9,296,224 | 10,903,260 | 7,020,091 | +112.1% | 6/6 | -35.6% | 1/6 |

### Busiest thread share of server CPU

| Workload | Depth | Redis | RedisIO4 | Single | Balanced | Locks | Dispatch | vs Single | Wins | vs Locks | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| INCR | 1 | 100.0% | 25.9% | 100.0% | 31.7% | 33.7% | 33.5% | -66.5% | 6/6 | -0.6% | 3/6 |
| MSET hot | 1 | 100.0% | 27.4% | 100.0% | 32.1% | 32.7% | 33.7% | -66.3% | 6/6 | +3.1% | 2/6 |
| INCR | 16 | 100.0% | 27.8% | 100.0% | 27.7% | 99.4% | 47.7% | -52.3% | 6/6 | -52.1% | 6/6 |
| MSET hot | 16 | 100.0% | 26.5% | 100.0% | 27.1% | 99.4% | 45.0% | -55.0% | 6/6 | -54.8% | 6/6 |
| MSET split | 16 | 100.0% | 26.2% | 100.0% | 26.3% | 26.3% | 44.9% | -55.1% | 6/6 | +71.2% | 0/6 |
| GET | 16 | 100.0% | 28.1% | 100.0% | 32.0% | 30.8% | 35.4% | -64.6% | 6/6 | +14.8% | 0/6 |
| SET | 16 | 100.0% | 25.8% | 100.0% | 30.1% | 30.7% | 37.3% | -62.7% | 6/6 | +21.4% | 2/6 |

### Server CPU in microseconds per command

| Workload | Depth | Redis | RedisIO4 | Single | Balanced | Locks | Dispatch | vs Single | Wins | vs Locks | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| INCR | 1 | 1.577 | 4.496 | 1.274 | 1.786 | 1.921 | 2.906 | +128.0% | 0/6 | +51.3% | 0/6 |
| MSET hot | 1 | 1.864 | 6.876 | 1.299 | 1.927 | 1.820 | 2.749 | +111.6% | 0/6 | +51.0% | 0/6 |
| INCR | 16 | 0.257 | 1.105 | 0.163 | 0.374 | 0.227 | 0.235 | +43.8% | 0/6 | +3.5% | 1/6 |
| MSET hot | 16 | 0.658 | 3.015 | 0.209 | 0.527 | 0.250 | 0.279 | +33.6% | 0/6 | +11.7% | 3/6 |
| MSET split | 16 | 0.732 | 3.132 | 0.236 | 0.304 | 0.314 | 0.278 | +17.6% | 0/6 | -11.5% | 4/6 |
| GET | 16 | 0.326 | 1.859 | 0.191 | 0.169 | 0.220 | 0.218 | +14.1% | 2/6 | -1.1% | 1/6 |
| SET | 16 | 0.477 | 1.933 | 0.158 | 0.199 | 0.172 | 0.208 | +31.4% | 0/6 | +20.9% | 0/6 |

### Worst generator p99 in milliseconds

| Workload | Depth | Redis | RedisIO4 | Single | Balanced | Locks | Dispatch | vs Single | Wins | vs Locks | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| INCR | 1 | 1.119 | 0.919 | 1.067 | 0.359 | 0.463 | 0.891 | -16.5% | 5/6 | +92.4% | 2/6 |
| MSET hot | 1 | 1.263 | 1.199 | 1.087 | 0.555 | 0.543 | 0.235 | -78.4% | 6/6 | -56.7% | 4/6 |
| INCR | 16 | 1.319 | 1.583 | 1.163 | 2.159 | 1.259 | 1.799 | +54.7% | 0/6 | +42.9% | 2/6 |
| MSET hot | 16 | 2.311 | 3.819 | 1.355 | 1.735 | 1.519 | 1.703 | +25.7% | 3/6 | +12.1% | 2/6 |
| MSET split | 16 | 2.771 | 3.799 | 1.435 | 0.995 | 1.235 | 1.519 | +5.9% | 3/6 | +23.0% | 2/6 |
| GET | 16 | 2.419 | 5.991 | 1.535 | 0.887 | 0.895 | 1.699 | +10.7% | 2/6 | +89.8% | 2/6 |
| SET | 16 | 2.787 | 3.795 | 2.443 | 0.839 | 0.583 | 1.991 | -18.5% | 4/6 | +241.5% | 1/6 |

## Longer hot pipelines

The [second run](dispatch-hot.json) kept all six modes and tripled
the two depth-16 hot workloads to 1,920,000 commands per sample.
It adds 72 samples. This reduces the influence of any one scheduling
delay on a short run. CPU availability still varied between samples.

Dispatch led all five controls for both workloads in each of the six
rounds. Median INCR rose 64.8% over Single and hot MSET rose 19.4%.
The median worst-generator p99 was 39.8% and 46.3% higher than Single
respectively. The host was busier during the repeat, so compare modes
within each run.

Host CPU utilization ranged from 33.3% to 99.9% with a median of 92.3%.

### Store owner time in Dispatch

| Workload | Depth | On CPU | Runnable wait |
|---|---:|---:|---:|
| INCR | 16 | 76.6% | 10.3% |
| MSET hot | 16 | 60.1% | 20.7% |

### Commands per second

| Workload | Depth | Redis | RedisIO4 | Single | Balanced | Locks | Dispatch | vs Single | Wins | vs Locks | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| INCR | 16 | 2,142,625 | 1,958,641 | 2,966,014 | 2,527,374 | 2,903,437 | 4,887,326 | +64.8% | 6/6 | +68.3% | 6/6 |
| MSET hot | 16 | 876,948 | 878,328 | 2,933,344 | 2,029,908 | 2,142,302 | 3,503,085 | +19.4% | 6/6 | +63.5% | 6/6 |

### Busiest thread share of server CPU

| Workload | Depth | Redis | RedisIO4 | Single | Balanced | Locks | Dispatch | vs Single | Wins | vs Locks | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| INCR | 16 | 100.0% | 26.1% | 100.0% | 29.4% | 99.7% | 47.8% | -52.2% | 6/6 | -52.1% | 6/6 |
| MSET hot | 16 | 100.0% | 26.0% | 100.0% | 29.4% | 99.8% | 45.2% | -54.8% | 6/6 | -54.7% | 6/6 |

### Server CPU in microseconds per command

| Workload | Depth | Redis | RedisIO4 | Single | Balanced | Locks | Dispatch | vs Single | Wins | vs Locks | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| INCR | 16 | 0.381 | 1.794 | 0.230 | 0.499 | 0.261 | 0.320 | +39.4% | 0/6 | +22.6% | 0/6 |
| MSET hot | 16 | 0.931 | 4.070 | 0.237 | 0.586 | 0.342 | 0.372 | +56.5% | 0/6 | +8.7% | 1/6 |

### Worst generator p99 in milliseconds

| Workload | Depth | Redis | RedisIO4 | Single | Balanced | Locks | Dispatch | vs Single | Wins | vs Locks | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| INCR | 16 | 1.463 | 3.699 | 1.287 | 3.439 | 1.395 | 1.799 | +39.8% | 2/6 | +29.0% | 3/6 |
| MSET hot | 16 | 3.815 | 4.811 | 1.487 | 3.691 | 1.931 | 2.175 | +46.3% | 1/6 | +12.6% | 2/6 |

## How to read the measurements

The [driver](../tests/owner_bench.py) rotates six modes for six rounds,
reversing workload order on alternate rounds. Each mode runs first
once per workload. Each sample uses a fresh loopback server with
persistence disabled, a 10% warmup and four redis-benchmark processes
with 16 connections each. Throughput divides the total command count
by wall time from starting the generators until the last exits, including
connection setup. A four-key MSET counts once.

- **Redis** runs Redis OSS 7.2.4 on CPU 8. **RedisIO4** has four I/O
  threads including the main thread and enables threaded reads.
- **Single** runs the default RattleKV loop on CPU 8. **Balanced** and
  **Locks** use four hybrid loops with socket-count and lock-aware
  routing respectively. **Dispatch** uses the same binary with a single
  store on CPU 8 and three I/O loops.
- All four-thread configurations pin request threads individually to
  CPUs 8–11. The generators run on CPUs 12–15. Pinning does not reserve
  these cores on this shared Ryzen AI Max+ 395 host.
- The [write generator](../tests/shard_writes.py) resets one shared
  counter to zero and checks the exact INCR total after each warmup and
  timed run. All clients write the same four keys in **MSET hot**.
  **MSET split** uses four disjoint groups. Two generators reverse the
  key order. A final MGET checks that every group contains values from
  a single eligible writer. Random GET and SET use 10,000 keys. GET,
  SET and MSET use 64-byte values.

Tables show medians. Percent changes compare Dispatch with the named
baseline using the ratio of medians. Wins count matched rounds with
higher throughput or a lower value for the other metrics. A lower
busiest-thread share shows that CPU time was more evenly distributed.
Worst p99 takes the largest of the four generator p99s in each sample.
It measures the slowest generator's tail, with no pooling across clients.

The owner table divides the main thread's execution and runnable wait
times from Linux schedstat by elapsed time. Runnable wait means the
owner wanted CPU time but was waiting for the scheduler. Time asleep
on a channel does not count toward either figure. Server CPU sums
execution across threads. The raw files include thread times, per-generator
latencies, host utilization and the SHA-256 of the tested binary.

## Reproduce

Use eight available physical cores on Linux. The longer comparison
retains both Redis modes and all RattleKV controls.

```sh
./build.sh
./build-redis.sh
python3 tests/check.py --dispatch 4
python3 tests/dispatch.py
python3 tests/test_routing_bench.py
python3 tests/owner_bench.py --dispatch --server-cpus 8 9 10 11 \
  --client-cpus 12 13 14 15 --rounds 6 --output build/dispatch.json
python3 tests/owner_bench.py --dispatch-hot --server-cpus 8 9 10 11 \
  --client-cpus 12 13 14 15 --rounds 6 --output build/dispatch-hot.json
python3 tests/balance_report.py build/dispatch.json
python3 tests/balance_report.py build/dispatch-hot.json
```
