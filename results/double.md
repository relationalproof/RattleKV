# Two dispatch buffers per I/O loop

**Double buffering improved throughput most consistently on short runs
of pipelined four-key writes.** It won 14 of 16 rounds against the
original Dispatch on shared keys at depth 16. Longer samples showed a
smaller gain in the repeat, with higher p99. This remains an
[opt-in experiment](../docs/internals.md#double-buffered-dispatch).

Both modes run the same binary on four CPUs. Three threads handle sockets
and one owns the store. Double can start sending replies for one half of
a ready list while the owner executes the other half. The default
Dispatch sends the entire list together. Neither mode changes the default
single-loop server.

## Redis comparison

Median commands per second at depth 16 with 64 connections follow.
Each row covers eight rounds. The last two columns compare Double
with the corresponding Redis configuration in that run.

| Main CPU | Workload | Redis | RedisIO4 | Dispatch | Double | vs Redis | vs RedisIO4 |
|---:|---|---:|---:|---:|---:|---:|---:|
| 8 | INCR | 2.06M | 2.33M | 4.58M | 5.22M | 2.53× | 2.24× |
| 8 | MSET hot | 1.11M | 1.37M | 4.42M | 7.43M | 6.72× | 5.41× |
| 9 | INCR | 3.48M | 4.73M | 11.40M | 12.83M | 3.68× | 2.71× |
| 9 | MSET hot | 1.65M | 1.90M | 10.56M | 12.20M | 7.37× | 6.43× |

Double beat both Redis configurations in every matched round of these
two workloads. The **incremental gain from the second buffer** was
13.8% and 12.5% on INCR and 68.3% and 15.5% on MSET hot. Most of the
advantage over Redis was already present with [one buffer](dispatch.md).

Other results were less consistent. For random GET, Double trailed
Dispatch by 26.0% on the first run and led by 1.0% on the repeat.
It won four of eight rounds in each. At depth 1 in the repeat, both hot
workloads were within 1% of the original Dispatch throughput.

## Longer runs and latency

We alternated just the two RattleKV modes for 12 more rounds per CPU
placement, increasing the request count from 640,000 to 1,920,000 per
sample. Percent changes compare the medians for Double and Dispatch.
The p99 column uses the slowest of the four load generators per sample.

| Main CPU | Workload | Throughput change | Throughput wins | CPU per command change | p99 change |
|---:|---|---:|---:|---:|---:|
| 8 | INCR | −9.9% | 6/12 | −1.6% | −3.1% |
| 8 | MSET hot | +19.9% | 8/12 | −1.3% | −60.0% |
| 9 | INCR | +15.0% | 9/12 | −2.4% | −22.1% |
| 9 | MSET hot | +1.4% | 6/12 | +4.2% | +13.6% |

Scheduling matters. In the longer INCR comparison on CPU 8, Double's
owner spent a median 32.8% of elapsed time runnable and waiting for CPU,
compared with 15.1% for Dispatch. On CPU 9 both stayed below 1%.
The machine was shared and background load changed between runs.
Changing the main CPU and the timing of the run together prevents
attributing the difference to CPU placement alone.

## Where execution overlaps

A [separate build](../tests/dispatch_probe.py) timed every seventeenth
nonempty turn on each I/O loop. In six alternating rounds per workload,
most overlap occurred while **flushing the first batch of replies**.
The owner usually started executing the first batch after the frontend
had already read the second. These are wall-clock intervals. They can
include time waiting for CPU.

| Workload | Sampled two-batch turns | Read second during first execution | Flush first during second execution | Dispatch wait per read | Double wait per read |
|---|---:|---:|---:|---:|---:|
| INCR | 2,480 | 368 (14.8%) | 2,440 (98.4%) | 1.96 µs | 1.61 µs |
| MSET hot | 2,547 | 444 (17.4%) | 2,442 (95.9%) | 2.18 µs | 1.56 µs |

The [timing patch](../tests/dispatch-timers.patch) records execution
from the first client through the last client in each batch. Read time
starts after submitting the first batch and ends before submitting
the second. Flush time starts on receipt of the first batch and ends
after its socket writes. The two overlap columns count any positive
intersection, pooled across rounds. The same turn can contribute to both.

Wait per read divides total sampled reply-channel receive time by
the number of client entries submitted, including pipeline resumptions,
then takes the median across rounds. It fell 18.0% for INCR and 28.6%
for MSET. This measures how long the frontend waits for returned batches.
End-to-end latency also depends on queueing and socket delivery.
The [probe data](dispatch-probe.json) are separate from all throughput
figures and include one-buffer controls with zero splits.

## Method and raw measurements

The [driver](../tests/owner_bench.py) rotates mode order and reverses
workload order on alternating rounds. Each sample uses a fresh server
and a 10% warmup. Four pinned redis-benchmark processes each open 16
connections on loopback. Timings include connection setup and end when
the last generator exits. Redis OSS 7.2.4 runs without persistence.
RedisIO4 enables threaded reads and four I/O threads including the main
thread. Redis uses only the main CPU for commands. RattleKV uses the
standalone epoll server. Server threads are pinned individually on CPUs
8–11 of a shared Ryzen AI Max+ 395. Load generators use CPUs 12–15.

INCR targets one counter verified after every warmup and measurement.
MSET uses four keys per command and reverses key order on two generators.
Hot shares one group across all writers. Split assigns disjoint groups.
The harness verifies that the final values in each group belong to
a single eligible writer. Random GET and SET use 10,000 keys. All
workloads except INCR use 64-byte values. Depth 1 uses 160,000 commands.

The [full tables](double-tables.md) cover 544 samples and 409,600,000
measured commands. Raw files include the binary digest, host utilization,
per-thread execution and scheduling delay, and all four generator results.

| Main CPU | Four-mode run | Longer two-mode run |
|---:|---|---|
| 8 | [224 samples](double.json) | [48 samples](double-hot.json) |
| 9 | [224 samples](double-repeat.json) | [48 samples](double-hot-repeat.json) |

## Reproduce

```sh
./build.sh
./build-redis.sh
python3 tests/check.py --dispatch 4 --buffers 2
python3 tests/dispatch.py
python3 tests/test_routing_bench.py
for suffix in '' '-repeat'; do
    cpus=(8 9 10 11)
    if [[ -n "$suffix" ]]; then cpus=(9 10 11 8); fi
    for mode in double double-hot; do
        rounds=8
        if [[ "$mode" == double-hot ]]; then rounds=12; fi
        output="build/$mode$suffix.json"
        python3 tests/owner_bench.py --"$mode" --server-cpus "${cpus[@]}" \
          --client-cpus 12 13 14 15 --rounds "$rounds" --output "$output"
        python3 tests/balance_report.py "$output"
    done
done
python3 tests/dispatch_probe.py --server-cpus 9 10 11 8 --client-cpus 12 13 14 15 --rounds 6
```
