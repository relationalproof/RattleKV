# When should dispatch poll again?

**Keep [Adaptive](../docs/internals.md#adaptive-dispatch) opt-in.**

Across four eight-round comparisons it beat Redis IO4 in 186 of 192
throughput pairs, including all 64 SINTERCARD LIMIT 10 pairs at depths
1 and 16. Three runs also included the two fixed policies on the same
RattleKV binary. Adaptive won 77 of 144 pairs against Double and 77 of
144 against Rolling. Split MSET at depth 16 regressed against both in
the last run. All measurements used a shared machine.

## Why try a size threshold?

A [six-round control](rolling-control.json) on the earlier binary
at `7c462a7` repeated the [Rolling experiment](rolling.md) with median
host CPU utilization of 41.1%. At depth 1, Rolling's median GET rate
rose 23.3% over Double but it won only three rounds. Split MSET lost
15.4% and its worst-generator p99 rose 62.2%. SINTERCARD gained 6.5%.
Waiting for a reply before checking other sockets can help when clients
are waiting to send their next command.

Adaptive drains the replies for a small batch. Four clients or 512
buffered bytes on any one client qualify a batch for overlap. In that
case the frontend delivers a ready reply immediately or checks for
other ready sockets once. These thresholds are heuristics.

## Comparing the same binary on four CPUs

Each ratio below is the median of eight **same-round throughput ratios**.
A win means strictly more completed commands per second in that round.
All RattleKV policies use the server at `3e26bc5`, shared connection
placement, three I/O threads and one store owner that parses and
executes commands. Double drains each ready list. Rolling can carry
one pending batch into the next poll.

The [first run](dispatch-adaptive.json) used server CPUs 10, 11, 8, 9
and generator CPUs 12–15. Median host CPU utilization was 98.5%.

| Workload | Depth | Adaptive vs RedisIO4 | Wins | Adaptive vs Double | Wins | Adaptive vs Rolling | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 2.069× | 7/8 | 1.014× | 4/8 | 0.940× | 3/8 |
| MSET split | 1 | 1.674× | 8/8 | 1.134× | 5/8 | 1.019× | 4/8 |
| SINTERCARD | 1 | 2.179× | 8/8 | 0.997× | 4/8 | 1.056× | 4/8 |
| GET | 16 | 4.092× | 8/8 | 0.873× | 3/8 | 1.078× | 5/8 |
| MSET split | 16 | 6.438× | 8/8 | 0.955× | 4/8 | 0.999× | 4/8 |
| SINTERCARD | 16 | 5.196× | 8/8 | 0.964× | 4/8 | 1.023× | 5/8 |

The [repeat](dispatch-adaptive-repeat.json) moved to the other L3 cache,
with server CPUs 2, 3, 0, 1 and generator CPUs 4–7. Median utilization
was 98.1%.

| Workload | Depth | Adaptive vs RedisIO4 | Wins | Adaptive vs Double | Wins | Adaptive vs Rolling | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 1.313× | 5/8 | 0.911× | 3/8 | 0.849× | 2/8 |
| MSET split | 1 | 2.167× | 7/8 | 0.996× | 4/8 | 1.132× | 6/8 |
| SINTERCARD | 1 | 2.209× | 8/8 | 1.055× | 5/8 | 1.011× | 4/8 |
| GET | 16 | 5.001× | 8/8 | 1.152× | 7/8 | 0.997× | 4/8 |
| MSET split | 16 | 4.331× | 8/8 | 0.946× | 4/8 | 0.941× | 3/8 |
| SINTERCARD | 16 | 5.729× | 8/8 | 0.988× | 4/8 | 0.982× | 4/8 |

Both runs had substantial scheduling delays. In each run at least one
Redis thread spent over half the measurement interval runnable but off
CPU in 8 of 48 samples. The corresponding counts for Adaptive were
9 and 3. The ratios describe this shared host under contention.

Comparing separate medians can change the conclusion. At depth 16 the
first run measured 2,339,282 SINTERCARD/s for Adaptive and 1,957,541
for Double, a 19.5% increase. The median matched ratio was 0.964×,
with four wins. In the repeat the two rates were 1,937,717 and
1,966,630, again with four wins for Adaptive.

### Tail latency

For each trial take the largest of four generators' p99 values, then
the median across eight rounds. Values below are in milliseconds.
The percentage columns compare Adaptive with each fixed policy using
the separate medians. A win here means a lower p99 in the same round.

**First run**

| Workload | Depth | RedisIO4 | Double | Rolling | Adaptive | vs Double | Wins | vs Rolling | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 4.335 | 1.571 | 1.435 | 1.975 | +25.7% | 3/8 | +37.6% | 5/8 |
| MSET split | 1 | 2.415 | 2.183 | 2.015 | 1.999 | -8.4% | 4/8 | -0.8% | 4/8 |
| SINTERCARD | 1 | 4.623 | 2.023 | 2.291 | 2.019 | -0.2% | 4/8 | -11.9% | 4/8 |
| GET | 16 | 6.403 | 2.747 | 2.295 | 2.839 | +3.3% | 5/8 | +23.7% | 5/8 |
| MSET split | 16 | 8.887 | 2.783 | 2.379 | 2.199 | -21.0% | 4/8 | -7.6% | 3/8 |
| SINTERCARD | 16 | 11.159 | 3.223 | 2.579 | 2.559 | -20.6% | 4/8 | -0.8% | 4/8 |

**Repeat**

| Workload | Depth | RedisIO4 | Double | Rolling | Adaptive | vs Double | Wins | vs Rolling | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 3.671 | 2.275 | 2.523 | 2.383 | +4.7% | 3/8 | -5.5% | 3/8 |
| MSET split | 1 | 3.603 | 2.291 | 2.179 | 2.435 | +6.3% | 4/8 | +11.7% | 3/8 |
| SINTERCARD | 1 | 4.567 | 2.491 | 2.599 | 2.295 | -7.9% | 5/8 | -11.7% | 5/8 |
| GET | 16 | 9.051 | 2.579 | 2.439 | 2.647 | +2.6% | 6/8 | +8.5% | 3/8 |
| MSET split | 16 | 6.479 | 3.095 | 2.319 | 2.467 | -20.3% | 3/8 | +6.4% | 2/8 |
| SINTERCARD | 16 | 15.655 | 3.175 | 2.707 | 2.971 | -6.4% | 4/8 | +9.8% | 3/8 |

At depth 1 GET p99 rose relative to Double on both CPU groups.
At depth 16 split MSET p99 fell around 20% relative to Double in both,
but Adaptive won only seven of the sixteen rounds. The two runs disagree
on whether Adaptive reduced SINTERCARD p99 relative to Rolling at depth 16.

## Checking the default servers

The [eight-round control](dispatch-adaptive-control.json) on the first
CPU group added Redis and RattleKV in their default single-threaded
request modes, pinned to the same CPU in separate trials. The other two
modes each used four server CPUs. Median host utilization was lower at
57.2% and ranged from 16.4% to 99.7%. Each RattleKV configuration won
all 48 throughput pairs against Redis at the same CPU budget.

| Workload | Depth | Single vs Redis | Wins | Adaptive vs RedisIO4 | Wins |
|---|---:|---:|---:|---:|---:|
| GET | 1 | 1.177× | 8/8 | 1.426× | 8/8 |
| MSET split | 1 | 1.254× | 8/8 | 1.586× | 8/8 |
| SINTERCARD | 1 | 1.262× | 8/8 | 1.714× | 8/8 |
| GET | 16 | 2.537× | 8/8 | 3.603× | 8/8 |
| MSET split | 16 | 3.082× | 8/8 | 5.913× | 8/8 |
| SINTERCARD | 16 | 2.513× | 8/8 | 3.578× | 8/8 |

Median commands per second follow. Percentage changes in this table
compare the separate medians. The last comparison shows the effect
of moving from one RattleKV server CPU to four.

| Workload | Depth | Redis | Single | RedisIO4 | Adaptive | vs RedisIO4 | Wins | vs Single | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 339,695 | 401,725 | 635,616 | 783,196 | +23.2% | 8/8 | +95.0% | 7/8 |
| MSET split | 1 | 337,209 | 421,800 | 586,503 | 838,495 | +43.0% | 8/8 | +98.8% | 8/8 |
| SINTERCARD | 1 | 288,030 | 399,751 | 443,101 | 742,033 | +67.5% | 8/8 | +85.6% | 7/8 |
| GET | 16 | 2,092,593 | 5,375,838 | 3,066,056 | 9,621,504 | +213.8% | 8/8 | +79.0% | 8/8 |
| MSET split | 16 | 1,450,492 | 4,438,257 | 1,559,090 | 9,702,368 | +522.3% | 8/8 | +118.6% | 8/8 |
| SINTERCARD | 16 | 835,508 | 2,019,670 | 937,129 | 3,011,306 | +221.3% | 8/8 | +49.1% | 8/8 |

For SINTERCARD at depth 16, Adaptive also reduced worst-generator p99
in all eight rounds against Redis IO4. The median fell from 2.163 to
1.419 ms. At depth 1 it fell from 0.623 to 0.463 ms with six wins.
The smaller SINTERCARD ratios against Redis IO4 in this control show
why the larger ratios from a saturated machine need qualification.
The single-threaded comparison also shows an advantage without dispatch.

## Repeating the policy comparison after the control

The [third policy run](dispatch-adaptive-third.json) used the first
CPU group again. Host utilization rose to a median of 88.1%.
Adaptive won 17 of 24 depth 1 pairs against Double. For split MSET
at depth 16 it won only one of eight. Worst-generator p99 for that
workload rose from 1.499 ms with Double to 1.987 ms with Adaptive.
The median matched SINTERCARD rate at depth 16 trailed Double in all
three policy runs, even though Adaptive always beat Redis IO4 on it.

| Workload | Depth | Adaptive vs RedisIO4 | Wins | Adaptive vs Double | Wins | Adaptive vs Rolling | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 1.428× | 8/8 | 1.135× | 6/8 | 1.138× | 5/8 |
| MSET split | 1 | 1.405× | 7/8 | 1.072× | 5/8 | 1.050× | 7/8 |
| SINTERCARD | 1 | 1.654× | 8/8 | 1.224× | 6/8 | 0.969× | 3/8 |
| GET | 16 | 4.266× | 8/8 | 1.029× | 5/8 | 1.086× | 4/8 |
| MSET split | 16 | 4.205× | 8/8 | 0.745× | 1/8 | 0.790× | 3/8 |
| SINTERCARD | 16 | 3.615× | 8/8 | 0.959× | 3/8 | 1.024× | 7/8 |

## What the frontend did

A [separate instrumented build](adaptive-probe.json) rotated the three
policies for three rounds on the repeat's CPUs. Median host utilization
was 77.2%. Each frontend sampled every 31st submission. The first half
of a split list can produce a timing sample without a scheduling decision.
The decision columns pool all sampled final batches across rounds.
Drain means the batch was small. Ready means the outstanding reply
was already available. Poll means the frontend could check for more work.

| Command | Depth | Decisions | Drain | Ready | Poll | Double wait | Rolling wait | Adaptive wait |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 3,104 | 82.2% | 7.4% | 10.3% | 837 | 468 | 763 |
| MSET split | 1 | 3,227 | 82.5% | 8.7% | 8.8% | 456 | 684 | 1,052 |
| SINTERCARD | 1 | 2,688 | 74.4% | 13.4% | 12.2% | 2,055 | 1,297 | 1,886 |
| GET | 16 | 1,267 | 0.0% | 19.6% | 80.4% | 5,676 | 5,533 | 5,038 |
| MSET split | 16 | 742 | 0.1% | 34.8% | 65.1% | 3,355 | 4,631 | 2,724 |
| SINTERCARD | 16 | 524 | 0.2% | 17.0% | 82.8% | 13,290 | 8,560 | 9,836 |

Wait is the median across rounds of nanoseconds spent receiving a reply
per submitted client entry. One entry can contain several commands.
The timer includes a successful nonblocking receive. After an empty
check the timer starts at the subsequent receive. The first and last
timing records in each measurement are dropped.

The thresholds distinguished the depths, but waiting still mattered.
For SINTERCARD at depth 16, Adaptive and Rolling saw 59.1% and 58.4%
of queue plus execution time elapse before receiving. Adaptive spent
1,933 ns per entry waiting after execution versus Rolling's 1,205 ns.
Descheduling can contribute to both intervals. This probe cannot isolate
the cost of the extra channel check. A useful next control would hold the
size thresholds fixed and vary only whether the frontend checks the
reply channel before polling.

## Reproduction

Use the [build instructions](../README.md) and choose eight distinct
physical cores per run. Redis OSS 7.2.4 runs without persistence.
Redis IO4 uses `--io-threads 4 --io-threads-do-reads yes`. The harness
pins each request thread separately. Four generators each run 16
clients on loopback. Each case starts a fresh server per mode and
warms up with 10% of the measured request count. Depth 1 uses 96,000
commands and depth 16 uses 640,000. Each round rotates the first mode
and reverses the previous round's workload order.

GET reads random keys from 10,000 entries. Each MSET writes four keys
from a disjoint group per generator. Both use 64-byte values.
SINTERCARD LIMIT 10 uses sets of 1,000 and 10,000 members with 500
in common and the tenth match at position 21. The harness checks the
data after timing. The probe builds its own disposable server.

```sh
python3 tests/owner_bench.py --adaptive --rounds 8 --server-cpus 10 11 8 9 \
  --client-cpus 12 13 14 15 --output build/dispatch-adaptive.json
python3 tests/owner_bench.py --adaptive --rounds 8 --server-cpus 2 3 0 1 \
  --client-cpus 4 5 6 7 --output build/dispatch-adaptive-repeat.json
python3 tests/owner_bench.py --adaptive-control --rounds 8 --server-cpus 10 11 8 9 \
  --client-cpus 12 13 14 15 --output build/dispatch-adaptive-control.json
python3 tests/owner_bench.py --adaptive --rounds 8 --server-cpus 10 11 8 9 \
  --client-cpus 12 13 14 15 --output build/dispatch-adaptive-third.json
python3 tests/handoff_probe.py --adaptive --rounds 3 --server-cpus 2 3 0 1 \
  --client-cpus 4 5 6 7 --output build/adaptive-probe.json
for run in rolling-control dispatch-adaptive dispatch-adaptive-repeat dispatch-adaptive-control dispatch-adaptive-third
do
  python3 tests/balance_report.py "results/$run.json"
done
python3 tests/handoff_probe.py --report results/adaptive-probe.json
```
