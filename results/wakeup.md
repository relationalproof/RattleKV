# Short requests and event loop wakeups

For SINTERCARD LIMIT 10 with one load generator and no pipeline,
**Auto** led Redis 7.2.4 by 3.0% in the first run and 1.4% in a repeat.
It won five of eight rounds each time. It also had the lowest median
p99 for this query in both runs. The extra CPU cost over the default
was 20.7% and 14.0% per query. Keep the default for CPU efficiency.
Try `RATTLEKV_POLL_BUDGET=auto` for this latency-sensitive workload.

The new **Credit** mode offers a smaller polling budget. On this query
it reduced voluntary switches by 28% and 30% relative to the default
while increasing server CPU cost by 7.2% and 3.6%. It won five of eight
rounds against the default each time. Its throughput advantage over
Redis did not repeat. The mode remains opt-in.

## One generator, 16 connections

In the [first eight rounds](wakeup.json), the default server reached
316,570 SINTERCARD LIMIT 10 requests/s versus 320,040 for Redis, a 1.1%
gap. The adaptive mode reached 329,490/s and won five of eight rounds.
Its median p99 was 43 µs versus 47 µs for the default and 63 µs for Redis.
It used 20.7% more server CPU per request than the default and 3.9% less
than Redis.

The experimental mode reduced voluntary switches per thousand LIMIT
requests from 354 to 254. It beat the default in five rounds, yet its
median rate was 2.5% lower. The median of the eight paired changes was
+3.7%. The two summaries differ because the fastest and slowest runs
occurred in different rounds. The table uses medians of each server's
individual results. Wins always compare the same round.

| Command | Server | Requests/s | p99 µs | CPU µs/op | Run queue µs/op | Voluntary switches/1k |
|---|---|---:|---:|---:|---:|---:|
| LIMIT | Redis | 320,040 | 63 | 2.146 | 0.003 | 7.1 |
| LIMIT | Fixed | 316,570 | 47 | 1.709 | 0.020 | 353.7 |
| LIMIT | Credit | 308,654 | 47 | 1.832 | 0.030 | 253.7 |
| LIMIT | Auto | 329,490 | 43 | 2.063 | 0.004 | 14.1 |
| GET | Redis | 306,538 | 51 | 2.105 | 0.006 | 108.1 |
| GET | Fixed | 302,291 | 47 | 1.673 | 0.022 | 472.8 |
| GET | Credit | 316,459 | 47 | 1.732 | 0.016 | 366.9 |
| GET | Auto | 314,665 | 47 | 2.057 | 0.008 | 85.6 |
| LPUSH | Redis | 322,069 | 47 | 1.947 | 0.006 | 142.4 |
| LPUSH | Fixed | 315,957 | 39 | 1.534 | 0.006 | 520.1 |
| LPUSH | Credit | 323,628 | 39 | 1.649 | 0.006 | 407.6 |
| LPUSH | Auto | 323,292 | 47 | 1.976 | 0.016 | 128.4 |
| RPOP | Redis | 314,718 | 47 | 1.979 | 0.011 | 154.1 |
| RPOP | Fixed | 303,692 | 47 | 1.588 | 0.012 | 489.7 |
| RPOP | Credit | 312,019 | 47 | 1.694 | 0.023 | 392.6 |
| RPOP | Auto | 314,251 | 47 | 1.991 | 0.010 | 155.5 |

## Pipeline depth 16

The default beat Redis in every round for all four commands. With LIMIT
it served 150.2% more requests per second. All three RattleKV modes
recorded about 0.1 voluntary switches per thousand LIMIT requests.
Polling policy made little difference once there was enough work in a
batch.

| Command | Server | Requests/s | p99 µs | CPU µs/op | Run queue µs/op | Voluntary switches/1k |
|---|---|---:|---:|---:|---:|---:|
| LIMIT | Redis | 1,070,426 | 383 | 0.877 | 0.000 | 0.1 |
| LIMIT | Fixed | 2,677,871 | 203 | 0.308 | 0.000 | 0.1 |
| LIMIT | Credit | 2,689,076 | 195 | 0.309 | 0.000 | 0.1 |
| LIMIT | Auto | 2,644,809 | 219 | 0.310 | 0.001 | 0.1 |
| GET | Redis | 3,006,352 | 139 | 0.272 | 0.000 | 0.1 |
| GET | Fixed | 4,210,526 | 47 | 0.130 | 0.001 | 33.8 |
| GET | Credit | 4,155,844 | 55 | 0.141 | 0.001 | 25.2 |
| GET | Auto | 4,324,324 | 47 | 0.160 | 0.000 | 9.8 |
| LPUSH | Redis | 2,549,841 | 211 | 0.332 | 0.000 | 0.1 |
| LPUSH | Fixed | 4,266,666 | 67 | 0.146 | 0.000 | 19.2 |
| LPUSH | Credit | 4,266,666 | 63 | 0.150 | 0.001 | 13.8 |
| LPUSH | Auto | 4,353,943 | 55 | 0.163 | 0.000 | 1.3 |
| RPOP | Redis | 2,452,143 | 183 | 0.350 | 0.000 | 0.1 |
| RPOP | Fixed | 4,475,743 | 55 | 0.130 | 0.000 | 26.2 |
| RPOP | Credit | 4,539,235 | 47 | 0.136 | 0.000 | 20.5 |
| RPOP | Auto | 4,637,682 | 47 | 0.152 | 0.000 | 4.4 |

## Repeat without pipelining

We repeated [eight rounds](wakeup-repeat.json) on a different pair of
cores. Host utilization ranged from 10% to nearly 100%, versus 11% to
66% in the first run. Use comparisons within each run. Changes in host
load can affect the client and server differently.

For LIMIT, Credit led Redis by 11.7% when comparing median rates, yet
won only four rounds. The median paired change was −0.2%. Auto led
by 1.4% on median rates and 1.6% on paired changes. For RPOP, even Auto
trailed Redis on median rates in both runs. These measurements do not
establish a consistent throughput lead for short requests.

| Command | Server | Requests/s | p99 µs | CPU µs/op | Run queue µs/op | Voluntary switches/1k |
|---|---|---:|---:|---:|---:|---:|
| LIMIT | Redis | 282,121 | 75 | 2.465 | 0.007 | 54.3 |
| LIMIT | Fixed | 282,088 | 75 | 1.820 | 0.030 | 374.5 |
| LIMIT | Credit | 315,035 | 71 | 1.885 | 0.017 | 263.4 |
| LIMIT | Auto | 285,940 | 63 | 2.075 | 0.026 | 116.0 |
| GET | Redis | 251,447 | 75 | 2.310 | 0.028 | 176.8 |
| GET | Fixed | 256,417 | 55 | 1.929 | 0.033 | 497.8 |
| GET | Credit | 281,529 | 55 | 1.887 | 0.071 | 365.0 |
| GET | Auto | 300,045 | 47 | 2.074 | 0.013 | 168.4 |
| LPUSH | Redis | 261,241 | 67 | 2.210 | 0.039 | 201.4 |
| LPUSH | Fixed | 288,876 | 51 | 1.620 | 0.030 | 511.9 |
| LPUSH | Credit | 303,100 | 47 | 1.741 | 0.006 | 375.3 |
| LPUSH | Auto | 281,976 | 51 | 1.964 | 0.026 | 229.2 |
| RPOP | Redis | 322,584 | 63 | 1.982 | 0.010 | 137.6 |
| RPOP | Fixed | 319,698 | 47 | 1.594 | 0.013 | 489.1 |
| RPOP | Credit | 312,805 | 43 | 1.678 | 0.020 | 394.9 |
| RPOP | Auto | 315,714 | 43 | 1.955 | 0.011 | 104.4 |

## What we measured

The [harness](../tests/wakeup_bench.py) tests the same optimized RattleKV
executable with three settings. Fixed uses the default four probes during
bursts. Auto doubles the previous window on a hit, up to 128. Credit
starts with one probe, spends one per nonblocking call and replenishes
six for each ready socket, capped at 32. A blocking call spends no credit.
An expiry timeout with no events resets the window to one. When the
collector requests a zero timeout the server bypasses all retries.

Each round starts fresh servers on one core. Only one server receives
benchmark traffic at a time. The harness rotates their order each round
and reverses direction after four rounds. One redis-benchmark process on
a separate physical core uses 16 persistent loopback connections. The
first run uses CPUs 9 and 14 and the repeat uses 10 and 12. The host is
a shared AMD Ryzen AI Max+ 395. Both runs use Redis OSS 7.2.4 with jemalloc
and persistence off. All rates are requests per second.

Each pass measures 100,000 requests at depth 1 or 320,000 at depth 16
after a 20% warmup. LIMIT counts ten matches in sets of 1,000 and 10,000
members with 500 in common. The [controlled setup](limit.md) puts the
tenth match at position 21 on every server and checks iteration order,
the full intersection and the limited count. GET reads 10,000 preloaded
keys at random. The list passes warm up together, then LPUSH fills an
empty list and RPOP drains it. Values and set members are 64 bytes. We
verify the GET dataset, pushed contents and final key deletion outside
timing.

CPU and run queue columns use the main server thread's Linux
`/proc/PID/schedstat` counters around each client invocation, including
startup and teardown. Run queue time measures how long the runnable
thread waited for a CPU. Voluntary switches from `/proc/PID/status`
include sleeps for any reason. Neither counter directly measures time
blocked in epoll. The raw data also records client CPU time and host
utilization. At depth 16 the client measures latency until the first
readable event in a batch. More replies may still be outstanding.

## Reproduce

Follow the [build instructions](../README.md) and select logical CPUs
on distinct physical cores. Run from the repository root.

```sh
unset RATTLEKV_POLL_BUDGET
./build.sh
./build-redis.sh
python3 tests/wakeup_bench.py --server-cpu 9 --client-cpu 14 --rounds 8 \
  --output build/wakeup.json
python3 tests/wakeup_bench.py --server-cpu 10 --client-cpu 12 --rounds 8 \
  --pipelines 1 --output build/wakeup-repeat.json
```
