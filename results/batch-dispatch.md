# Can larger dispatch batches speed up MSET?

Gather reduced the number of batches sent to the store owner by **20.4%**
at pipeline depth 16. Across 24 paired trials it delivered **6.2% less
throughput** than Rolling and used 2.6% more server CPU per command.
Whole avoided the extra poll but also failed to deliver a repeatable
speedup. Both variants stay in the [test build](../tests/batch-policy.patch).

## What changed

The [reply check experiment](reply-check.md) found that polling for
new work while the owner processes a batch can be useful. Here all
three policies can carry one outstanding batch into the next turn,
use two buffers per frontend and preserve the same FIFO reply order.

- [Rolling](../docs/internals.md#rolling-dispatch) can split a list
  of eight or more ready events in half when both buffers are free.
- Whole submits a ready list as one batch, giving up the opportunity
  to execute the first half while reading the second.
- Gather starts with Whole. If one to seven clients supplied input,
  it polls once more with zero timeout before submitting. It can add
  up to 120 events, keeping the total within the 128-client limit.
  Clients already in a batch are absent from the frontend slots.

The driver patches a temporary copy of the server at `cfe992a`.
All three policies use the same executable. The release server
and its defaults are unchanged.

## Handoffs and extra polls

A [separate build](../tests/probes/after-batch-policy.patch) counted
[completed batches](batch-counts.json) across six rounds. A handoff
here means one batch submitted to the owner. A client entry can
supply a partial command or a pipeline. The owner counts five-byte
OK replies in this isolated MSET workload and records totals every
128 batches. The report drops the first and last windows of each
measurement and pools the remaining counts. Host utilization had
a median of 93.8%.

| Depth | Policy | Commands per batch | Entries per batch | Handoffs per 1,000 commands | Extra polls per 1,000 commands | Extra polls adding input |
|---:|---|---:|---:|---:|---:|---:|
| 1 | Rolling | 1.71 | 1.71 | 585.01 | 0 | — |
| 1 | Whole | 1.77 | 1.77 | 565.89 | 0 | — |
| 1 | Gather | 1.80 | 1.80 | 555.86 | 544.61 | 10.6% |
| 16 | Rolling | 30.03 | 1.88 | 33.30 | 0 | — |
| 16 | Whole | 31.40 | 1.96 | 31.84 | 0 | — |
| 16 | Gather | 37.71 | 2.36 | 26.52 | 25.27 | 14.2% |

At depth 16, Gather made about 25 extra polls for every 6.8 handoffs
saved per 1,000 commands. The second pass supplied 6.7% of all client
entries. Polling also delays submission of the first reads. The test
does not isolate the time attributable to each effect.

## Throughput and tail latency

Each generator writes its own four-key group with 64-byte values.
Four generators use 16 connections each on loopback. Three frontend
threads handle sockets and one owner parses and executes commands.
Each trial starts a fresh server, warms up for 10% of the command
count and verifies the final values. Depth 1 measures 192,000 MSETs
and depth 16 measures 1,920,000. Each run rotates all six orders twice.

The [first run](batch-focus.json) used CPUs 8–15 and had median host
utilization of 82.2%. The [repeat](batch-repeat.json) used CPUs 0–7
and reached 99.6%. Each number is the median of same-round ratios
against Rolling. A win means higher throughput. The p99 ratio uses
the largest of four generator p99 values in each trial.

| Depth | Policy | Rate, first | Rate, repeat | Rate, pooled | Wins | CPU per command | p99 |
|---:|---|---:|---:|---:|---:|---:|---:|
| 1 | Whole | 0.961× | 1.256× | 1.165× | 13/24 | 0.977× | 0.964× |
| 1 | Gather | 0.982× | 1.027× | 1.009× | 12/24 | 0.987× | 1.074× |
| 16 | Whole | 1.029× | 0.922× | 0.961× | 9/24 | 1.005× | 0.958× |
| 16 | Gather | 0.910× | 1.062× | 0.938× | 11/24 | 1.026× | 1.035× |

The depth 16 outcome tracked scheduler delays. Gather beat Rolling
in 10 of 12 pairs where its owner spent a smaller fraction of elapsed
time runnable but waiting for CPU. It won only 1 of 12 when that
fraction was higher. This association and the reversals between runs
limit what the throughput figures can establish.

## Where the instructions went

A [six-round perf run](batch-hardware.json) measured the same
uninstrumented executable separately. Each column reports the median
per command for that group of threads. The component medians can
differ from the total. User counters exclude kernel work such as
the extra epoll calls. The counters also cover the four seed writes
and four verification reads per trial. Median host utilization was
85.1%.

| Depth | Policy | Owner instructions | Frontend instructions | Total instructions | User cycles |
|---:|---|---:|---:|---:|---:|
| 1 | Rolling | 2,281.1 | 610.7 | 2,889.6 | 7,430.1 |
| 1 | Whole | 2,186.4 | 548.8 | 2,734.0 | 6,334.8 |
| 1 | Gather | 2,165.4 | 574.6 | 2,734.5 | 6,481.6 |
| 16 | Rolling | 1,577.3 | 82.5 | 1,659.4 | 824.0 |
| 16 | Whole | 1,580.6 | 87.5 | 1,668.9 | 930.6 |
| 16 | Gather | 1,580.5 | 84.4 | 1,664.9 | 878.5 |

At depth 16 the owner accounted for about 95% of user instructions
in all three policies. The next measurement should separate parsing,
key lookup and value replacement on that thread.

## Redis comparison

The [control](batch-control.json) rotated Redis OSS 7.2.4, Double,
Adaptive, Rolling, Whole and Gather over six rounds. The four server
CPUs and four generator CPUs were pinned separately. Redis used
threaded reads with four I/O threads and persistence disabled.
Host utilization ranged from 71.1% to 100% with a 97.2% median.
The table shows median matched throughput relative to Redis IO4 on
the [short workloads](adaptive-dispatch.md#reproduction).

| Command | Depth | Rolling | Whole | Gather |
|---|---:|---:|---:|---:|
| GET | 1 | 3.058× | 3.301× | 2.522× |
| Split MSET | 1 | 1.739× | 1.638× | 2.221× |
| SINTERCARD LIMIT 10 | 1 | 1.742× | 2.061× | 1.930× |
| GET | 16 | 3.725× | 3.526× | 3.100× |
| Split MSET | 16 | 4.901× | 4.857× | 3.655× |
| SINTERCARD LIMIT 10 | 16 | 3.787× | 4.115× | 4.142× |

Whole and Gather each won 35 of 36 pairs against Redis IO4. The
ratios reflect heavy contention on this host. The long matched
MSET runs above provide the direct comparison with Rolling.

## Reproduction

Follow the [build instructions](../README.md) and choose eight
distinct physical cores. The hardware run requires access to user
instruction and cycle counters. The compatibility check covers both
parser placements, half-closed pipelines and a burst with 121 closed
connections followed by 128 active clients.

```sh
python3 tests/batch_bench.py --check
python3 tests/batch_bench.py --focus --server-cpus 10 11 8 9 --client-cpus 12 13 14 15 --output build/batch-focus.json
python3 tests/batch_bench.py --focus --server-cpus 2 3 0 1 --client-cpus 4 5 6 7 --output build/batch-repeat.json
python3 tests/batch_bench.py --server-cpus 10 11 8 9 --client-cpus 12 13 14 15 --output build/batch-control.json
python3 tests/batch_bench.py --probe --server-cpus 10 11 8 9 --client-cpus 12 13 14 15 --output build/batch-counts.json
python3 tests/batch_bench.py --hardware --server-cpus 10 11 8 9 --client-cpus 12 13 14 15 --output build/batch-hardware.json
for run in focus repeat control counts hardware
do
  python3 tests/batch_bench.py --report "results/batch-$run.json"
done
python3 tests/batch_bench.py --report results/batch-focus.json results/batch-repeat.json
```
