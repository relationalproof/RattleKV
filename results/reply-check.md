# What does the adaptive reply check cost?

Skipping the early reply check won **37 of 54** long split MSET pairs
at pipeline depth 16. The median of matched throughput ratios was
1.047× and server CPU per command fell 2.5% by the same method. That
difference is much smaller than the [earlier 25.5% regression against
Double](adaptive-dispatch.md#repeating-the-policy-comparison-after-the-control).
The tests also show substantial variation in how long the store owner
waited for CPU time.

Keep the two new policies in the [experiment](../tests/reply-policy.patch).
The shorter GET and SINTERCARD tests give mixed results. The shipping
server and its defaults are unchanged.

## Three policies in one executable

The test builds a temporary copy of the server from `77f37dc`. All
three policies use [Adaptive's size thresholds](../docs/internals.md#adaptive-dispatch).
Small batches drain. A batch with four or more clients or at least
512 buffered bytes on one client can overlap the next poll. If both
buffers are out, the frontend collects the oldest reply first.

| Policy | Check the remaining reply | When a reply is ready |
|---|---|---|
| Threshold | Skip | Poll once with zero timeout before collecting it |
| Deferred | Call `try_recv()` once | Hold the reply locally across the poll and deliver it at the same point as Threshold |
| Adaptive | Call `try_recv()` once | Deliver immediately and return to a blocking poll with both buffers free |

A held reply still occupies one of the two buffer slots. All three
policies preserve FIFO order. Deferred versus Threshold measures the
effect of checking and moving a ready batch out of the channel. It
includes the cost of holding the batch. Adaptive versus Deferred
also changes when the socket becomes available again.

Each long run used 18 rounds, covering all six policy orders three
times. A round starts a fresh server per policy. Each trial warms up
with 384,000 commands, measures 3,840,000 and checks the final data.
Four generators each send four-key MSETs on 16 connections. The key
groups are disjoint across generators and values are 64 bytes.
All entries below are medians of same-round ratios. The wins column
counts higher Adaptive rates than Threshold.

| Run | Host busy | Deferred / Threshold | Adaptive / Deferred | Adaptive / Threshold | Wins | Adaptive / Threshold p99 |
|---|---:|---:|---:|---:|---:|---:|
| [Shared, CPUs 8–15](reply-focus.json) | 48.2% | 0.987× | 1.001× | 0.961× | 6/18 | 1.000× |
| [Shared, CPUs 0–7](reply-repeat.json) | 62.5% | 0.935× | 0.976× | 0.963× | 5/18 | 1.066× |
| [Balanced, CPUs 8–15](reply-balanced.json) | 93.5% | 0.922× | 0.855× | 0.927× | 6/18 | 1.009× |

The p99 calculation takes the largest generator p99 per trial, then
forms the ratio within a round. Lower is better. Moving new connections
to the least populated loop preserved the direction of the result.
The different host loads prevent a clean comparison of placement
policies. The medians of the two component ratios need not multiply
to the median end-to-end ratio.

## Channel timing and overlap

The [timed build](reply-timings.json) runs separately for six rounds.
It samples every 31st frontend turn and drops the first and last records
in each measurement. The [additional patch](../tests/probes/after-reply-policy.patch)
takes timestamps around the channel check and logs after the decision.
The elapsed times include clock overhead and can include descheduling.
These figures pool the samples across rounds.

| Policy | Entries per batch | Ready checks | Empty check median | Ready check median | Productive polls per 100 entries | Unproductive polls per 100 entries |
|---|---:|---:|---:|---:|---:|---:|
| Threshold | 3.67 | — | — | — | 16.95 | 10.02 |
| Deferred | 3.69 | 34.7% | 41 ns | 70 ns | 16.73 | 10.19 |
| Adaptive | 3.91 | 33.5% | 40 ns | 61 ns | 4.31 | 9.70 |

An entry is a client read and may carry several commands. A productive
poll is a zero-timeout poll that submits new input. Adaptive eliminated
many such polls while the number of empty or unproductive polls per
100 entries changed little. It also put more entries in each batch.
The sampled checks took 12.5 ns per entry in aggregate for Adaptive.
That is elapsed time on a frontend, so it cannot be subtracted directly
from server CPU per command. The policy changes how much work overlaps
the owner's execution as well as spending time on the channel check.

## Revisiting the slow MSET run

In the [original eight rounds](dispatch-adaptive-third.json), the
median fraction of elapsed time the owner spent runnable but waiting
for a CPU was 18.0% for Adaptive, 8.0% for Double and 7.3% for Rolling.
Adaptive lost to Double in all six rounds with higher owner wait and
lost to Rolling in all five such rounds. The median server CPU cost
per command was 310.2, 291.3 and 295.6 ns respectively.

Across the [three original policy runs](adaptive-dispatch.md), Adaptive
beat Double in 7 of 9 pairs with lower owner wait and 2 of 15 with
higher wait. In the new long tests, Threshold beat Adaptive in 26 of
28 pairs with lower wait, 9 of 23 with higher wait and 2 of 3 ties.
The samples include all rounds. Scheduling delay and policy can
influence each other. These observations cannot assign the earlier
slowdown to one cause.

## Redis comparison

The [six-round control](reply-control.json) rotated Redis OSS 7.2.4,
Double, Rolling and the three policies on the same four server CPUs.
Redis used four I/O threads with threaded reads and persistence disabled.
Median host utilization was 62.4% and ranged from 15.9% to 99.9%.
The [same six workloads](adaptive-dispatch.md#reproduction) use
96,000 commands at depth 1 and 640,000 at depth 16. Adaptive won
all 36 throughput comparisons against Redis IO4 in this run.

| Workload | Depth | Adaptive / Redis IO4 | Adaptive / Threshold | Adaptive wins vs Threshold |
|---|---:|---:|---:|---:|
| GET | 1 | 1.802× | 1.042× | 3/6 |
| Split MSET | 1 | 1.542× | 1.002× | 3/6 |
| SINTERCARD LIMIT 10 | 1 | 1.700× | 1.074× | 4/6 |
| GET | 16 | 2.980× | 1.032× | 3/6 |
| Split MSET | 16 | 3.635× | 0.949× | 2/6 |
| SINTERCARD LIMIT 10 | 16 | 4.111× | 0.957× | 3/6 |

## Reproduction

Use the [build instructions](../README.md) first. The driver applies
the patches only inside a disposable build directory. All untimed
policy checks cover both owner parsing with shared acceptance and
I/O parsing with balanced acceptance. Choose eight distinct physical
cores per run. Each JSON file records the executable hash and CPU lists.

```sh
python3 tests/reply_bench.py --check
python3 tests/reply_bench.py --focus --server-cpus 10 11 8 9 --client-cpus 12 13 14 15 --output build/reply-focus.json
python3 tests/reply_bench.py --focus --server-cpus 2 3 0 1 --client-cpus 4 5 6 7 --output build/reply-repeat.json
python3 tests/reply_bench.py --focus --balanced --server-cpus 10 11 8 9 --client-cpus 12 13 14 15 --output build/reply-balanced.json
python3 tests/reply_bench.py --server-cpus 10 11 8 9 --client-cpus 12 13 14 15 --output build/reply-control.json
python3 tests/reply_bench.py --probe --server-cpus 10 11 8 9 --client-cpus 12 13 14 15 --output build/reply-timings.json
for run in focus repeat balanced control timings
do
  python3 tests/reply_bench.py --report "results/reply-$run.json"
done
python3 tests/reply_bench.py --owner-wait results/dispatch-adaptive-third.json
python3 tests/reply_bench.py --owner-wait results/dispatch-adaptive.json \
  results/dispatch-adaptive-repeat.json results/dispatch-adaptive-third.json \
  results/reply-focus.json results/reply-repeat.json results/reply-balanced.json
```
