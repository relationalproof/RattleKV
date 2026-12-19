# Overlapping dispatch across ready lists

**Keep rolling buffers opt-in.** At pipeline depth 16 the same binary
served 23.3% more SINTERCARD LIMIT 10 commands per second in the first
comparison and 15.0% more in a repeat. Worst-generator p99 fell in both.
GET also improved at depth 16. The MSET results reversed and at depth 1
GET tail latency increased in both runs.

[Rolling dispatch](../docs/internals.md#rolling-dispatch) lets an I/O
loop check for other ready sockets while one batch is still with the
store owner. Each loop can have at most two batches outstanding. Double
uses the same limit but collects all the replies from one ready list
before polling again. Both modes execute all commands on one store owner.

## Four-CPU comparison

The [eight-round run](rolling.json) used four server CPUs for each mode.
Redis OSS 7.2.4 used threaded reads with persistence disabled. OldDouble
is the previous build at `0a014c9`. Double and Rolling use the same
executable at `a49795d`. All three RattleKV configurations use shared
connection placement and parse on the store owner. The default dispatch
policy still uses one buffer.

Median commands per second follow. Change and wins compare Rolling
with Double within the same build. Each win is a higher rate in the
same round. A percentage compares medians across all rounds.

| Workload | Depth | Redis | OldDouble | Double | Rolling | Change | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 159,137 | 380,254 | 349,358 | 350,740 | +0.4% | 4/8 |
| MSET split | 1 | 114,980 | 302,235 | 289,523 | 341,174 | +17.8% | 5/8 |
| SINTERCARD | 1 | 126,603 | 353,113 | 340,754 | 368,423 | +8.1% | 6/8 |
| GET | 16 | 889,954 | 4,245,211 | 3,659,510 | 4,624,779 | +26.4% | 5/8 |
| MSET split | 16 | 728,888 | 3,387,289 | 2,772,955 | 4,281,342 | +54.4% | 5/8 |
| SINTERCARD | 16 | 406,412 | 1,937,468 | 1,723,190 | 2,125,061 | +23.3% | 6/8 |

Rolling beat Redis in all 48 pairs. At depth 16 its median rate was
5.20× Redis on GET, 5.87× on MSET and 5.23× on SINTERCARD. Host CPU
utilization ranged from 55.7% to 100% with a 91.4% median. These ratios
depend on contention. The [earlier count scan on a lighter host](card.md#repeat-with-less-cpu-contention)
reached 4.29M SINTERCARD/s on four CPUs with Double. Redis also ran
faster there at 1.12M/s.

Double trailed OldDouble across the three depth-16 medians, so switching
from the earlier executable to Rolling gave smaller gains of 8.9% on
GET, 26.4% on MSET and 9.7% on SINTERCARD. At depth 1 Rolling trailed
OldDouble on GET by 7.8%. The trials cannot isolate changes in background
load from changes in generated code between builds.

## Alternating two modes

A [ten-round repeat](rolling-repeat.json) alternated which policy ran
first on the same binary. Median host CPU utilization rose to 99.5%.
Each p99 is the median across trials of the slowest generator's p99.
The changes below compare Rolling to Double.

| Workload | Depth | Throughput | Wins | CPU per command | Double p99 ms | Rolling p99 ms | p99 change |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | −7.4% | 6/10 | −4.6% | 2.839 | 3.007 | +5.9% |
| MSET split | 1 | −10.3% | 4/10 | +5.5% | 3.039 | 3.091 | +1.7% |
| SINTERCARD | 1 | −0.5% | 7/10 | +1.0% | 3.227 | 2.903 | −10.0% |
| GET | 16 | +12.9% | 7/10 | −7.3% | 4.495 | 3.459 | −23.0% |
| MSET split | 16 | −7.9% | 6/10 | −4.4% | 3.227 | 3.883 | +20.3% |
| SINTERCARD | 16 | +15.0% | 8/10 | −4.6% | 4.371 | 3.491 | −20.1% |

At depth 16 SINTERCARD p99 also fell in the first run, from 3.647 to
2.395 ms. The owner spent less time runnable and waiting for CPU in
both comparisons, from 23.1% to 18.6% of elapsed time and from 38.0%
to 31.2%. This makes it hard to attribute the gains to overlap alone.

## Where the time goes

In the [initial four-round probe](handoff-probe.json), Double spent a
median 11.48 µs in reply receives per submitted client entry for
SINTERCARD at depth 16. The largest component was waiting for the owner
to begin the batch, at 6.72 µs. This motivated trying a second poll while
the owner was busy.

The [six-round timing comparison](rolling-probe.json) sampled every
31st nonempty batch per I/O loop in a disposable build. The [timer patch](../tests/handoff-timers.patch)
records submission, start and end of execution, and the interval inside
the frontend's blocking receive. We divide that receive into three
non-overlapping intervals for each sample.

- Queue wait ends when the owner starts the batch.
- Execution wait covers the portion of command processing inside the receive.
- Reply wait starts when the owner finishes, or at the beginning of the
  receive if execution already ended.

The time columns are medians of trial totals divided by sampled client
entries, including pipeline resumptions. They use microseconds per entry.
Medians need not add up. The last column measures the share of time from
submission through execution that elapsed before the receive started.
That interval can include other socket work and descheduling.

| Depth 16 | Mode | Queue | Execution | Reply | Total wait | Before receive |
|---|---|---:|---:|---:|---:|---:|
| GET | Double | 10.87 | 3.61 | 4.41 | 20.89 | 42.1% |
| GET | Rolling | 11.71 | 4.71 | 2.81 | 23.10 | 46.7% |
| MSET split | Double | 6.89 | 1.13 | 7.59 | 16.20 | 31.6% |
| MSET split | Rolling | 8.25 | 0.94 | 3.03 | 13.00 | 33.2% |
| SINTERCARD | Double | 10.73 | 5.09 | 5.32 | 21.15 | 35.8% |
| SINTERCARD | Rolling | 11.11 | 4.31 | 3.19 | 21.11 | 50.8% |

The SINTERCARD interval from submission through execution grew from
28.02 to 33.12 µs per entry. More time elapsed before receipt, but
total receive wait was almost unchanged. At depth 1 MSET receive wait
increased from 3.36 to 5.35 µs and lost all six pairs. The timing run
had 99.9% median host utilization. Instrumentation adds clock reads and
sampled log writes. All throughput numbers come from uninstrumented builds.

## Method and reproduction

Each workload starts a fresh server pinned to CPUs 10, 11, 8 and 9
on a Ryzen AI MAX+ 395. Four redis-benchmark processes on CPUs 12–15
each open 16 loopback clients. Each sample uses a 10% warmup followed
by 96,000 commands at depth 1 or 640,000 at depth 16. GET uses 10,000
random keys. Each MSET writes four keys and the four generators use
disjoint groups. The harness checks the stored values. SINTERCARD uses
two sets of 10,000 and 1,000 members with 500 in common and a verified
tenth match at position 21. Values and members have 64 bytes.

The driver rotates server order within each workload and reverses the
workload order each round. The separate repeat alternates the order of
the two policies. The initial diagnostic used the probe at `fe09eea`
with one and two buffers. For a fresh comparison on the current build
use the following commands with Bash and the
[build prerequisites](../README.md#run-locally). Adjust CPU numbers for
your host.

```sh
set -euo pipefail
./build.sh
./build-redis.sh
mkdir -p build
pkg=$(mktemp -d build/old_dispatch_XXXXXXXX)
git archive 0a014c9 BUILD.bazel src proofs | tar -x -C "$pkg"
rattle=$(realpath "${RATTLE_DIR:-../../rattle/rattle}")
bazel=${BAZEL:-"$rattle/build/bazel"}
if [[ ! -x "$bazel" ]]; then bazel=bazel; fi
"$bazel" build --override_module="rattle=$rattle" "//$pkg:rattlekv"
cp "bazel-bin/$pkg/rattlekv" build/old-double
cpus=(--server-cpus 10 11 8 9 --client-cpus 12 13 14 15)
python3 tests/owner_bench.py "${cpus[@]}" --rolling-baseline build/old-double \
  --rounds 8 --output build/rolling.json
python3 tests/owner_bench.py "${cpus[@]}" --rolling-pair \
  --rounds 10 --output build/rolling-repeat.json
python3 tests/balance_report.py build/rolling.json
python3 tests/balance_report.py build/rolling-repeat.json
python3 tests/handoff_probe.py "${cpus[@]}" --rounds 4 --output build/handoff-probe.json
python3 tests/handoff_probe.py "${cpus[@]}" --rolling --rounds 6 --output build/rolling-probe.json
python3 tests/handoff_probe.py --report results/rolling-probe.json
```
