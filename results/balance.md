# Hybrid handoff under uneven load

**Keep the limit opt-in.** Counting open sockets spreads work across
loops. Whether throughput improves depends on which locks the writers
need. The [routing code](../src/hybrid.rt) limits incoming handoffs and
batches the remaining writes on the source loop when a move is declined.
It does not track key popularity or time spent waiting for locks.

## Four CPUs per server

The [four-round comparison](balance.json) isolates two layouts where all
64 clients prefer loop zero. Both use four-key MSET at pipeline depth 16.

- **Different keys and disjoint locks** (colocated). The busiest thread's
  share of server CPU fell from 99.3% to 29.6%. Median throughput rose
  49.2% from 2.01M to 3.00M commands/s. Shared still won every round
  against Balanced, with a median of 4.35M commands/s.
- **The same four keys** (hot). The busiest share fell from 99.4% to
  27.7%. Throughput fell 11.9% and CPU per command rose 84.6%. The
  worst-generator p99 rose from 1.683 to 3.115 ms. All four loops still
  need exclusive access to the same stores. Splitting up socket handling
  also introduces competition for those locks.

The tables show medians. Changes compare Balanced with Hybrid using the
ratio of medians, including relative changes in CPU share. Wins count
rounds with higher throughput or a lower value of the other metric. A
lower busiest share only indicates a more even distribution of CPU time.

Host CPU utilization ranged from 37.9% to 99.8% with a median of 95.4%.

### Commands per second

| Workload | Depth | RedisIO4 | Shared | Hybrid | Balanced | vs Hybrid | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| MSET hot | 1 | 318,344 | 720,706 | 757,176 | 747,202 | -1.3% | 1/4 |
| MSET hot | 16 | 798,903 | 2,028,952 | 2,386,987 | 2,101,961 | -11.9% | 1/4 |
| MSET skew | 16 | 774,201 | 2,250,090 | 2,576,398 | 2,106,463 | -18.2% | 1/4 |
| MSET colocated | 16 | 604,495 | 4,347,499 | 2,011,682 | 3,002,117 | +49.2% | 3/4 |
| MSET split | 16 | 935,956 | 3,593,605 | 5,193,564 | 5,153,839 | -0.8% | 2/4 |
| MSET cross | 16 | 771,313 | 1,842,317 | 1,950,849 | 1,867,376 | -4.3% | 1/4 |
| GET | 16 | 686,814 | 6,111,659 | 4,558,359 | 4,141,378 | -9.1% | 1/4 |
| SET | 16 | 514,715 | 4,376,365 | 6,044,904 | 5,478,000 | -9.4% | 2/4 |

### Busiest thread share of server CPU

| Workload | Depth | RedisIO4 | Shared | Hybrid | Balanced | vs Hybrid | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| MSET hot | 1 | 26.8% | 32.1% | 31.9% | 32.5% | +2.0% | 2/4 |
| MSET hot | 16 | 25.7% | 26.2% | 99.4% | 27.7% | -72.1% | 4/4 |
| MSET skew | 16 | 25.6% | 29.6% | 73.3% | 30.7% | -58.1% | 4/4 |
| MSET colocated | 16 | 26.4% | 32.6% | 99.3% | 29.6% | -70.2% | 4/4 |
| MSET split | 16 | 25.6% | 29.8% | 25.5% | 25.8% | +1.2% | 2/4 |
| MSET cross | 16 | 26.7% | 27.4% | 31.2% | 31.3% | +0.2% | 2/4 |
| GET | 16 | 26.8% | 29.4% | 33.4% | 31.8% | -4.8% | 2/4 |
| SET | 16 | 27.9% | 33.0% | 33.9% | 29.4% | -13.2% | 3/4 |

### Server CPU in microseconds per command

| Workload | Depth | RedisIO4 | Shared | Hybrid | Balanced | vs Hybrid | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| MSET hot | 1 | 9.947 | 2.226 | 2.089 | 2.087 | -0.1% | 1/4 |
| MSET hot | 16 | 4.571 | 0.890 | 0.320 | 0.590 | +84.6% | 0/4 |
| MSET skew | 16 | 4.457 | 0.599 | 0.350 | 0.542 | +55.0% | 0/4 |
| MSET colocated | 16 | 5.115 | 0.487 | 0.357 | 0.442 | +23.8% | 0/4 |
| MSET split | 16 | 3.856 | 0.519 | 0.365 | 0.370 | +1.4% | 2/4 |
| MSET cross | 16 | 4.601 | 0.801 | 0.811 | 0.837 | +3.2% | 3/4 |
| GET | 16 | 4.632 | 0.272 | 0.286 | 0.312 | +9.0% | 0/4 |
| SET | 16 | 6.198 | 0.343 | 0.300 | 0.280 | -6.7% | 3/4 |

### Worst generator p99 in milliseconds

| Workload | Depth | RedisIO4 | Shared | Hybrid | Balanced | vs Hybrid | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| MSET hot | 1 | 2.483 | 0.751 | 0.715 | 0.659 | -7.8% | 1/4 |
| MSET hot | 16 | 5.703 | 3.219 | 1.683 | 3.115 | +85.1% | 1/4 |
| MSET skew | 16 | 6.391 | 3.551 | 2.523 | 4.039 | +60.1% | 0/4 |
| MSET colocated | 16 | 8.143 | 1.671 | 2.019 | 2.883 | +42.8% | 0/4 |
| MSET split | 16 | 4.871 | 2.187 | 1.659 | 1.619 | -2.4% | 2/4 |
| MSET cross | 16 | 7.551 | 3.747 | 3.683 | 3.895 | +5.8% | 2/4 |
| GET | 16 | 8.279 | 1.655 | 2.139 | 2.999 | +40.2% | 0/4 |
| SET | 16 | 11.707 | 2.587 | 1.647 | 1.943 | +18.0% | 2/4 |

## Repeat with single-CPU controls

The [repeat](balance-control.json) keeps Hybrid and Balanced on four
CPUs. Default Redis OSS 7.2.4 and Hybrid1 each run on CPU 8. Hybrid1
has all 64 stores on one loop, so a socket can never migrate.

- Balanced won all four colocated comparisons here. Across both runs
  it won seven of eight against Hybrid. Higher throughput came with
  higher CPU per command and worse p99 in all eight.
- With the same hot keys, the median throughput change reversed to
  +6.7%. Balanced won only three of eight rounds across the two runs.
  Its CPU cost rose in all eight, even as the busiest thread's share
  consistently fell below 35%. Keep ordinary Hybrid for this workload
  if CPU cost matters.
- The first run's 10.64× SET ratio compares Balanced with RedisIO4 on
  a heavily loaded host. Ordinary Hybrid was faster than Balanced on
  median SET throughput in both runs. In the repeat, Hybrid1 reached
  3.33M SET/s against 1.50M for default Redis on one CPU each. These
  results give no evidence of a general tenfold gain from handoff limits.
- Host load varied even between adjacent runs. GET and cross-loop MSET
  never trigger a handoff. Differences there illustrate how much results
  can vary even on the shared path. The trials do not isolate scheduler
  delay from lock contention.

Host CPU utilization ranged from 27.9% to 98.4% with a median of 76.3%.

### Commands per second

| Workload | Depth | Redis | Hybrid1 | Hybrid | Balanced | vs Hybrid | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| MSET hot | 1 | 261,652 | 327,936 | 612,539 | 548,870 | -10.4% | 2/4 |
| MSET hot | 16 | 1,226,315 | 2,624,412 | 2,502,220 | 2,670,307 | +6.7% | 2/4 |
| MSET skew | 16 | 1,309,193 | 2,528,338 | 3,383,493 | 4,301,130 | +27.1% | 3/4 |
| MSET colocated | 16 | 1,206,958 | 2,335,332 | 2,161,875 | 3,883,203 | +79.6% | 4/4 |
| MSET split | 16 | 1,024,074 | 2,120,398 | 5,197,155 | 7,118,469 | +37.0% | 4/4 |
| MSET cross | 16 | 1,143,314 | 2,612,929 | 2,651,020 | 2,460,839 | -7.2% | 1/4 |
| GET | 16 | 1,972,299 | 3,009,174 | 7,997,533 | 7,973,275 | -0.3% | 2/4 |
| SET | 16 | 1,504,471 | 3,325,584 | 10,174,933 | 9,789,561 | -3.8% | 2/4 |

### Busiest thread share of server CPU

| Workload | Depth | Redis | Hybrid1 | Hybrid | Balanced | vs Hybrid | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| MSET hot | 1 | 100.0% | 100.0% | 31.4% | 32.7% | +4.2% | 1/4 |
| MSET hot | 16 | 100.0% | 100.0% | 99.4% | 27.9% | -71.9% | 4/4 |
| MSET skew | 16 | 100.0% | 100.0% | 73.7% | 27.9% | -62.2% | 4/4 |
| MSET colocated | 16 | 100.0% | 100.0% | 99.5% | 28.1% | -71.7% | 4/4 |
| MSET split | 16 | 100.0% | 100.0% | 25.8% | 26.0% | +0.5% | 2/4 |
| MSET cross | 16 | 100.0% | 100.0% | 28.0% | 30.9% | +10.2% | 2/4 |
| GET | 16 | 100.0% | 100.0% | 33.9% | 31.1% | -8.3% | 3/4 |
| SET | 16 | 100.0% | 100.0% | 27.7% | 31.6% | +14.0% | 1/4 |

### Server CPU in microseconds per command

| Workload | Depth | Redis | Hybrid1 | Hybrid | Balanced | vs Hybrid | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| MSET hot | 1 | 2.464 | 1.786 | 2.397 | 2.500 | +4.3% | 1/4 |
| MSET hot | 16 | 0.729 | 0.288 | 0.309 | 0.580 | +87.8% | 0/4 |
| MSET skew | 16 | 0.659 | 0.300 | 0.295 | 0.432 | +46.4% | 0/4 |
| MSET colocated | 16 | 0.733 | 0.326 | 0.352 | 0.423 | +20.1% | 0/4 |
| MSET split | 16 | 0.867 | 0.353 | 0.366 | 0.336 | -8.2% | 3/4 |
| MSET cross | 16 | 0.777 | 0.295 | 0.940 | 0.844 | -10.2% | 2/4 |
| GET | 16 | 0.439 | 0.255 | 0.232 | 0.219 | -5.4% | 3/4 |
| SET | 16 | 0.590 | 0.228 | 0.215 | 0.198 | -7.7% | 3/4 |

### Worst generator p99 in milliseconds

| Workload | Depth | Redis | Hybrid1 | Hybrid | Balanced | vs Hybrid | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| MSET hot | 1 | 1.291 | 1.095 | 1.239 | 1.271 | +2.6% | 2/4 |
| MSET hot | 16 | 2.091 | 1.347 | 1.555 | 2.351 | +51.2% | 1/4 |
| MSET skew | 16 | 2.439 | 1.495 | 0.971 | 1.619 | +66.7% | 0/4 |
| MSET colocated | 16 | 2.327 | 1.555 | 1.535 | 2.399 | +56.3% | 0/4 |
| MSET split | 16 | 2.439 | 1.779 | 1.847 | 0.859 | -53.5% | 4/4 |
| MSET cross | 16 | 2.215 | 1.399 | 1.851 | 2.395 | +29.4% | 1/4 |
| GET | 16 | 1.483 | 1.171 | 0.847 | 0.811 | -4.3% | 2/4 |
| SET | 16 | 1.831 | 1.147 | 0.371 | 0.643 | +73.3% | 2/4 |

## Setup

Each round starts a fresh server per mode and workload.
The [harness](../tests/owner_bench.py) rotates the starting mode, runs
all four modes consecutively per case, and reverses case order between
rounds. Each mode leads once. Request threads use CPUs 8–11 or CPU 8 alone and the four redis-benchmark generators use CPUs 12–15. Each
generator opens 16 loopback connections. These CPUs on a Ryzen AI Max+
395 are shared with other workloads.

- RedisIO4 runs Redis OSS 7.2.4 with four I/O threads, threaded reads
  enabled and persistence disabled. Redis runs commands on its main
  thread. Shared, Hybrid and Balanced use the same RattleKV binary,
  four epoll loops and 64 stores. Shared keeps the accepting loop.
  Hybrid uses the [original thresholds](hybrid.md). Balanced adds
  [load-aware handoff](../docs/internals.md#load-aware-handoff).
- Each measurement has a separate 10% warmup, then 160,000 commands at
  depth 1 or 640,000 at depth 16. Values are 64 bytes. GET and SET draw
  from 10,000 keys. The harness checks all keys after each run and
  resets them after SET warmup. MSET uses four keys per command, in
  reverse order on two generators. Each group's final values must all
  come from one of the generators writing that group.
- Throughput divides commands by elapsed wall time including generator
  startup. CPU uses Linux schedstat execution time across server threads.
  The busiest share divides the largest thread time by their sum.
  Latency takes the largest p99 reported by the four generators in each
  run. The raw samples include per-thread runnable wait time.

### MSET layouts

| Layout | Shards by generator | What it tests |
|---|---|---|
| hot | All use 0, 16, 32, 48 | Same four keys and one preferred loop |
| skew | Three use the hot keys, one shifts each index by 1 | Partial overlap and two preferred loops |
| colocated | Generator i adds 4 × i to each hot index | Disjoint keys and locks, all preferring loop 0 |
| split | Generator i adds i to each hot index | Disjoint keys and locks, one preferred loop per generator |
| cross | All use 0, 1, 2, 3 | Each write takes the shared path across four loops |

## Reproduce

Follow the [build instructions](../README.md#run-locally) and choose
eight distinct CPUs available on your host.

```sh
./build.sh
./build-redis.sh
python3 tests/check.py --hybrid 4 --balance
python3 tests/balance.py
python3 tests/owner_bench.py --balance --server-cpus 8 9 10 11 --client-cpus 12 13 14 15 \
    --rounds 4 --output build/balance.json
python3 tests/owner_bench.py --balance-control --server-cpus 8 9 10 11 --client-cpus 12 13 14 15 \
    --rounds 4 --output build/balance-control.json
python3 tests/balance_report.py build/balance.json
python3 tests/balance_report.py build/balance-control.json
```
