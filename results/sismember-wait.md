# Why SISMEMBER changes rank with a second load generator

With one stock redis-benchmark process, RattleKV trailed Redis 7.2.4
by **2.9%** and won 3 of 16 pairs. Splitting the same 16 connections
across two stock processes on separate CPUs put RattleKV **14.4% ahead**
with 15 wins. The servers and their settings stayed fixed.

## Throughput and host load

Each rate is a median across eight rounds. Changes are medians of
same-round rate ratios minus one. Each pair uses the same server CPU,
client CPUs, client count and seeds. The win count uses wall time from
launch through the last client exit, including process startup.

| Server CPU | Generator CPUs | Redis ops/s | RattleKV ops/s | RattleKV vs Redis |
|---|---|---:|---:|---:|
| [14](sismember-wait-14.json) | 13 | 352,057 | 334,258 | −3.6% (1/8) |
| 14 | 13, 12 | 453,190 | 521,787 | +14.7% (7/8) |
| [4](sismember-wait-4.json) | 5 | 342,057 | 338,618 | −2.6% (2/8) |
| 4 | 5, 7 | 436,545 | 491,294 | +13.0% (8/8) |

Median host CPU utilization including the benchmark was 12.0% on the
first placement and 11.4% on the second. Load rose as high as 89.7%
near the end. As a sensitivity check after the run, keeping only pairs
where **both measurements** were at or below 25% host utilization gave
−2.2% (2/11) with one generator and +13.9% (10/10) with two.
All rounds remain in the primary comparison.

## What changed in the scheduler

These are median paired differences in ns per operation, RattleKV
minus Redis. Server residual is elapsed time less CPU time and time
runnable in the scheduler queue. It includes blocking, startup and
measurement overhead. The client runs concurrently. Each column takes
its own median, so the components need not sum to the median elapsed
difference.

| CPU | Generators | Elapsed | Server CPU | Server queue | Server residual | Total client CPU |
|---|---:|---:|---:|---:|---:|---:|
| 14 | 1 | +106 | −371 | +2 | +478 | +23 |
| 14 | 2 | −277 | −304 | 0 | +21 | −7 |
| 4 | 1 | +76 | −368 | 0 | +441 | −4 |
| 4 | 2 | −255 | −296 | 0 | +33 | +10 |

RattleKV used less server CPU in all four comparisons. With one
generator, extra time outside the CPU and run queue outweighed the
savings. With two, the excess fell to 21–33 ns per operation.
Median voluntary server context switches per 1,000 operations fell
from 502 to 7 on CPU 14 and 458 to 13 on CPU 4. Redis went from 113
to 1 and 118 to 3. The second generator has a cost. Mean total client
CPU per RattleKV request rose from 2.18 to 2.51 µs on CPU 14 and from
2.26 to 2.65 µs on CPU 4.

This matches the [GET experiment](get-wait.md). The comparison changes
both the available client CPU and the spacing of arrivals. It cannot
isolate the cost of an individual wakeup or establish a set lookup
bottleneck.

## Separate wait-channel samples

Four more rounds used one generator and sampled both tasks through
Linux `/proc/PID/wchan`. Each share is the median fraction of
observations in `ep_poll`. Short waits can be missed and a zero
channel is ambiguous. The measurements cover a busier period, so they
cannot quantify the time spent asleep in the throughput trial.

| CPU | Host busy | Redis server | RattleKV server | Client against Redis | Client against RattleKV |
|---|---:|---:|---:|---:|---:|
| [14](sismember-epoll-14.json) | 73.3% | 14.3% | 17.2% | 5.5% | 4.0% |
| [4](sismember-epoll-4.json) | 91.4% | 13.3% | 18.2% | 9.2% | 7.7% |

## Can server polling close the gap?

A separate eight-round comparison kept one stock generator. All three
RattleKV configurations use the same executable. The default has a
poll budget of 4. [Auto and Credit](wakeup.md) adjust the number of
nonblocking checks before sleeping. Each configuration occupied every
position twice and followed every other configuration twice. Host
utilization was 78.2% on CPU 14 and 82.3% on CPU 4, measured as medians
across runs on each placement.

| CPU | Mode | vs Redis | vs default | CPU cost vs default | Median p99 µs |
|---|---|---:|---:|---:|---:|
| [14](sismember-poll-14.json) | Redis | — | — | — | 351 |
| 14 | Default | +1.7% (5/8) | — | — | 343 |
| 14 | Auto | +3.4% (5/8) | +12.7% (6/8) | −0.6% | 251 |
| 14 | Credit | +1.2% (4/8) | +9.0% (5/8) | −2.7% | 279 |
| [4](sismember-poll-4.json) | Redis | — | — | — | 507 |
| 4 | Default | +4.2% (5/8) | — | — | 355 |
| 4 | Auto | +5.6% (5/8) | +2.6% (4/8) | +9.6% | 335 |
| 4 | Credit | +6.9% (6/8) | −1.0% (3/8) | +5.9% | 367 |

Across placements, Auto led the default by 6.1% (10/16) and Credit by
1.0% (8/16). Even the unchanged default beat Redis by 2.0% (10/16)
during this window. Compare modes within this trial. The load shift
limits what these results can tell us about the earlier deficit. A
90-second follow-up found no three-second window below 25% utilization
to start a quieter repeat. Keep the current default until the polling
comparison can be repeated under lighter load.

## Reproduction

Use the [project prerequisites](../README.md) and run from the project
root. Each fresh server holds one set with 10,000 distinct 64-byte
members. The harness checks cardinality and every hit before warmup
and after timing. Each run warms up with 40,000 requests, then measures
200,000 hits at pipeline depth 1 over loopback. The first generator
uses seed 1. In split runs each process gets eight connections and
100,000 requests, with seed 2 on the second process. This changes
the random sequence across generator counts. The server order alternates
in the split experiment and both generator counts run in each round.

```sh
set -eu
./build-redis.sh
./build.sh
unset RATTLEKV_POLL_BUDGET
measure_membership() {
    cpu=$1 output=$2
    shift 2
    python3 tests/get_wait.py --command SISMEMBER --requests 200000 \
        --server-cpu "$cpu" --output "build/sismember-$output-$cpu.json" \
        --client-cpus "$@"
}
measure_membership 14 wait 13 12
measure_membership 4 wait 5 7
measure_membership 4 epoll 5 7 --sample-epoll --rounds 4
measure_membership 14 epoll 13 12 --sample-epoll --rounds 4
measure_membership 4 poll 5 7 --compare-poll
measure_membership 14 poll 13 12 --compare-poll
```

Read the archives below or substitute `build` for `results` to inspect
a local run.

```sh
python3 tests/get_wait_report.py results/sismember-*.json
python3 tests/get_wait_report.py --pool results/sismember-wait-*.json
python3 tests/get_wait_report.py --max-busy 0.25 results/sismember-wait-*.json
python3 tests/get_wait_report.py --pool results/sismember-poll-*.json
```
