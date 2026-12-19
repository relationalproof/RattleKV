# Tail latency for list replies

**Keep the single deque as the release default.** Joined has a
repeatable CPU advantage for reading ranges in the
[earlier throughput trials](list-replies.md). Here its complete-reply
tail latency varied with the workload and background contention.
In the paced run, Joined had lower p99.9 than Redis 7.2.4 in 17 of
20 paired comparisons, but beat Flat in only 9 of 20. The pairs
compare the same command and round. They are sequential measurements
on a shared machine.

A separate 180-second preflight found no window with the host at
or below 30% busy and two physical cores with every hardware thread
at or below 15% busy. These are experimental starting conditions.
There is no quiet-host result in this report. The decision to keep
Joined opt-in should be revisited on a machine with spare cores.

## Low request rate

The [paced run](list-tail-paced.json) used depth one and requested
a 50 µs pause before each timed request. The client waits for the
previous reply before pausing. Across the five equally weighted
workloads, throughput ranged from 7,009 to 7,539 commands/s depending
on the server. The server thread consumed a median 5.0% of one CPU.
The host was 85.2% busy at the median, with individual case windows
from 32.8% to 99.2%. This is a lightly loaded server on a busy host.
The measured latency excludes the pause.

**p99 / p99.9 in µs per reply**, median of four rounds of 16,000
samples each.

| Case | Flat | Hybrid | Joined | Redis |
|---|---:|---:|---:|---:|
| LINDEX | 177.5 / 1331.1 | 260.6 / 1433.7 | 313.5 / 1113.3 | 392.6 / 1533.7 |
| LRANGE | 247.8 / 1396.2 | 251.9 / 1283.7 | 339.7 / 1319.5 | 326.9 / 1438.5 |
| LRANGE mixed | 346.9 / 1397.4 | 353.6 / 1549.8 | 392.3 / 1497.6 | 453.8 / 1601.3 |
| RPOP | 319.9 / 1233.3 | 285.0 / 1625.1 | 330.0 / 1297.3 | 564.9 / 1654.9 |
| RPOP 16 | 373.0 / 1423.2 | 323.8 / 1401.4 | 265.1 / 1340.2 | 533.1 / 1628.5 |

Joined had lower p99 than Flat in 11 of 20 pairs. For the uniform
range its median p99 was higher, while p99.9 was lower. For mixed
ranges both percentiles were higher. The main-thread runnable wait
averaged 7.3 µs per Joined request, and the client averaged another
8.0 µs ready but waiting to run. These averages show exposure to
scheduling delays. They cannot attribute a particular outlier to the
kernel or the encoder.

## Continuous requests

With [one outstanding command](list-tail-one.json) the client sent
the next request as soon as it verified the previous reply. The host
was 66.5% busy at the median. Joined had lower p99.9 than Flat in 16
of 20 pairs. It also ran in quieter windows. Median host utilization
during Joined samples was 48.3%, compared with 67.0% for Flat and
68.0% for Redis. Joined's four uniform LRANGE p99.9 estimates ranged
from 44 to 569 µs. The four-round median alone hides that spread.

**p99 / p99.9 in µs per reply**, 32,000 samples per round.

| Case | Flat | Hybrid | Joined | Redis |
|---|---:|---:|---:|---:|
| LINDEX | 22.5 / 395.9 | 19.2 / 157.5 | 12.4 / 73.3 | 22.7 / 367.5 |
| LRANGE | 22.6 / 216.0 | 23.4 / 206.9 | 13.8 / 61.7 | 28.0 / 473.8 |
| LRANGE mixed | 20.5 / 224.6 | 22.0 / 220.1 | 13.9 / 172.9 | 23.5 / 431.0 |
| RPOP | 19.9 / 169.3 | 20.8 / 363.5 | 11.7 / 62.1 | 22.0 / 612.5 |
| RPOP 16 | 21.7 / 234.2 | 25.0 / 355.6 | 13.5 / 99.2 | 25.0 / 219.9 |

With a [pipeline of 16](list-tail-sixteen.json) the host was 73.3%
busy at the median. Joined had lower batch p99.9 than Flat in 11
of 20 pairs and lower batch p99.9 than Redis in 14 of 20. Counted
RPOP had a higher median p99.9 than Hybrid. This case returns 256
values across 16 commands per batch.

**p99 / p99.9 in µs per complete batch**, 16,000 batches per round.

| Case | Flat | Hybrid | Joined | Redis |
|---|---:|---:|---:|---:|
| LINDEX | 21.6 / 871.6 | 19.4 / 890.9 | 20.5 / 691.0 | 234.5 / 1188.6 |
| LRANGE | 42.9 / 1119.9 | 36.4 / 1099.4 | 37.7 / 960.0 | 706.3 / 1212.0 |
| LRANGE mixed | 73.0 / 1188.6 | 49.7 / 1189.9 | 31.6 / 870.8 | 749.9 / 1220.0 |
| RPOP | 19.1 / 982.1 | 23.2 / 1136.5 | 20.6 / 925.6 | 146.4 / 1174.8 |
| RPOP 16 | 160.1 / 1181.1 | 156.9 / 899.8 | 163.9 / 1147.3 | 591.5 / 1171.6 |

### Throughput and CPU at depth 16

Each cell gives **commands/s / server CPU ns per command**. Counts,
elapsed time and CPU time are summed over the four rounds for each
case. The rate includes client-side byte verification. With one
outstanding batch, this measures the performance of the complete
client and server path.

| Case | Flat | Hybrid | Joined | Redis |
|---|---:|---:|---:|---:|
| LINDEX | 1,280,613 / 252 | 1,292,383 / 257 | 1,298,096 / 254 | 636,208 / 699 |
| LRANGE | 892,043 / 444 | 899,409 / 442 | 969,473 / 377 | 368,580 / 1,243 |
| LRANGE mixed | 766,665 / 477 | 765,202 / 485 | 960,372 / 399 | 372,318 / 1,266 |
| RPOP | 1,265,346 / 253 | 1,218,827 / 264 | 1,262,943 / 264 | 620,044 / 666 |
| RPOP 16 | 685,372 / 585 | 757,794 / 602 | 721,192 / 621 | 355,913 / 1,460 |

## How to read the numbers

The [client](../tests/list_tail.py) pins one persistent TCP connection
and one server request loop to different physical cores on Linux. Flat
is the release, Hybrid stores long lists in blocks, and Joined uses
[combined array headers](list-replies.md) on the same block layout.
All RattleKV binaries use base pages. Redis 7.2.4 runs without
persistence. The client verifies each complete response against the
expected bytes, checks a trailing PONG after each case and checks
deletion after draining a list. Four rounds rotate each server through
every position. The JSON files include binary hashes, timings,
utilization and per-round percentiles.

The timer starts just before sending and stops after receiving the last
expected byte. It includes socket and client scheduling delays. Response
comparison and the optional pause are outside this timer, but count
toward elapsed throughput. This is a closed-loop measurement. The
client issues no new requests during a stall. These results describe
one outstanding batch and cannot predict the queue under a fixed
arrival rate. In particular, the depth-16 times are for the entire
batch. Dividing by 16 would not give individual request latency.

Redis 7.2.4's redis-benchmark records latency at the first read event
in `src/redis-benchmark.c`. Its CSV includes p99 and the maximum.
The client here computes p99.9 from the observed complete replies.
It does not interpolate CSV percentiles. Rates from this Python client
are not directly comparable with the previous 64-client saturation
runs.

The read cases use 4,096 values. LINDEX looks up index 2048. LRANGE
reads indexes 2040 through 2055 across two adjacent blocks. Both
uniform and mixed ranges return 1,024 payload bytes. The RESP replies
occupy 1,141 and 1,142 bytes respectively. The pop cases drain lists
of 64-byte elements using scalar RPOP or RPOP with count 16. Their
initial lengths include the warmup and depend on the batch depth and
sample count. Each case warms up for 1,024 batches.

Each latency cell gives **p99 / p99.9 in microseconds per batch**.
For each percentile we take the observation at the nearest rank
(ceiling of sample count times probability), then the median of those
four per-round estimates. A round of 16,000 batches leaves only 16
observations above the p99.9 rank. Read small differences cautiously.
Linux schedstat gives main-thread CPU execution and runnable wait.
Neither includes time asleep waiting for a socket. Host busy percentage
is the median across timed case windows, including the benchmark.

## Reproduce

Use the repository's Linux build setup. Pick two logical CPUs on
separate physical cores. All three archived runs used server CPU 14
and client CPU 13, with SMT siblings 30 and 29 respectively. The two
experimental builds also build the release. At depth 16 the largest
prefill is 4,358,144 elements per server for the counted pop test.
Prefill and warmup time do not enter the measured rates.

```sh
set -euo pipefail
./build-redis.sh
./experiments/blocks/build.sh --hybrid
./experiments/blocks/build.sh --joined
python3 -m unittest discover -s tests
run=(python3 tests/list_tail.py --server-cpu 14 --client-cpu 13)
"${run[@]}" --output build/list-tail-one.json
"${run[@]}" --depth 16 --samples 16000 --output build/list-tail-sixteen.json
"${run[@]}" --idle-us 50 --samples 16000 --output build/list-tail-paced.json
```

The optional quiet mode checks a one-second window before each round.
The host must be at most 30% busy, and each logical CPU on two physical
cores must be at most 15% busy. It ranks the physical cores by their
busiest sibling and pins the four successive servers in that round to
the same CPU. This selects a starting window. It cannot reserve a core
or guarantee continuing quiet. The timeout is per round. If it expires,
the command exits without producing a new report.

```sh
python3 tests/list_tail.py --quiet 180 --samples 16000 --output build/list-tail-quiet.json
```

Validate the original rotations, batch sizes, percentile ordering and
sampling plans, then print per-command medians, rates and scheduler costs.

```sh
PYTHONPATH=tests python3 - <<'PY'
import json
from pathlib import Path
from list_tail import summarize
for name in ("one", "sixteen", "paced"):
    print(name)
    summarize(json.loads(Path(f"results/list-tail-{name}.json").read_text()))
PY
```
