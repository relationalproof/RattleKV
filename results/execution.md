# Reducing the cost of INCR and MSET

**INCR showed the clearest gain.** On one CPU, the new build beat the
previous build in all six longer rounds, used 36% less server CPU per
command and reduced the worst generator's p99 by 17%. MSET used less
CPU too, but the single-threaded throughput difference was inconsistent.

[All timing tables](execution-tables.md) · [Raw single CPU data](execution-single.json)
· [Four CPU pairs](execution-hot.json) · [All six modes](execution.json)

## Same CPU as Redis

Each server used CPU 9. Each sample ran 1,280,000 commands at pipeline
depth 16. Rates are median commands per second. The last column counts
rounds where the new build beat the previous build.

| Workload | Redis 7.2.4 | Before | After | After / Redis | Change | Wins |
|---|---:|---:|---:|---:|---:|---:|
| INCR one counter | 2,256,177 | 2,915,458 | 3,870,611 | 1.72× | +32.8% | 6/6 |
| MSET four shared keys | 809,413 | 2,630,256 | 2,696,466 | 3.33× | +2.5% | 2/6 |
| SINTERCARD LIMIT 10 | 605,343 | 1,371,125 | 1,491,191 | 2.46× | +8.8% | 4/6 |

The new build beat Redis in all 18 matched samples. The MSET median
hides four losses to the previous build and a p99 increase from 1.735
to 1.943 ms. The SINTERCARD case controls where the scan stops. No
intersection code changed. These data do not establish a general 10×
speedup or predict results for other key distributions.

## Which changes helped

Each row adds one change to the previous build. The [five-round run](execution-steps.json)
measured median user-space instructions per command in
[Double](double.md), with one store owner and three I/O threads.
The total takes the median of per-sample sums.

| Revision | Change | INCR owner | INCR total | MSET owner | MSET total |
|---|---|---:|---:|---:|---:|
| `3fdb694` | Before | 1,813.9 | 1,854.0 | 2,038.0 | 2,117.1 |
| `0307bb5` | Encode signed digits once for storage and RESP | 1,389.5 | 1,431.1 | 2,040.5 | 2,123.2 |
| `bcfb94a` | Match INCR, DECR and MSET early | 928.5 | 969.7 | 1,781.0 | 1,861.9 |
| `7eeac8d` | Reuse the counter lookup for writes | 798.9 | 842.6 | 1,780.3 | 1,862.3 |
| `2791a5d` | Parse up to 18 nonnegative digits in one pass | 699.7 | 745.2 | 1,778.8 | 1,854.4 |

The server total fell **59.8% for INCR and 12.4% for MSET**. Early
command matching and decimal formatting account for most of the INCR
reduction. The [counter](../src/integer.rt) now checks the borrowed
value and overwrites it only after validation and checked addition.

For [ordinary MSET](../src/main.rt), each existing key already takes
one lookup in the [value map](../src/kv.rt). The extra existence check
in MSETNX preserves all-or-nothing writes. Almost all the measured
MSET savings came from dispatch.

## Four CPU timing

In 12 longer rounds of 1,920,000 commands per sample at depth 16,
the two Double builds alternated order. The median INCR rate rose
from 7.17M to 8.41M/s (+17.2%, 11 wins) and MSET rose from 5.56M to
6.21M/s (+11.7%, seven wins). Total CPU per command fell by 11.7%
and 8.9% respectively. This run compared only the two RattleKV builds.

In the shorter six-mode run, Double reached 2.79M INCR/s and 3.81M
shared-key MSET/s at depth 16. Redis with four I/O threads reached
0.66M and 0.49M/s. Single-threaded Redis was faster than Redis with
four I/O threads in this run. At depth 1, Double lost 14.3% on INCR
and 5.1% on MSET against the previous Double build.

## Regressions and scheduling

The shorter run also showed large losses at depth 16. The wait
columns show the median fraction of wall time the main thread was
runnable and waiting for a CPU. The final column comes from a separate
[six-round instruction count](execution-controls.json) in Double.
It measures the four-thread server only.

| Workload | Timing mode | Throughput change | Wait before | Wait after | Double instructions per command |
|---|---|---:|---:|---:|---:|
| Random GET | Single | −27.0% | 4.0% | 15.5% | 548.8 → 542.2 |
| Random SET | Single | +2.7% | 12.3% | 13.8% | 600.0 → 602.2 |
| MSET disjoint groups | Double | −30.5% | 17.5% | 32.4% | 2,123.8 → 1,868.6 |
| SINTERCARD LIMIT 10 | Double | −18.1% | 13.3% | 23.0% | 5,948.4 → 5,777.3 |

The additional waiting and lower instruction counts on split MSET
and SINTERCARD suggest scheduling contributed to the losses. Instruction
counts cannot rule out cache misses, kernel overhead or a regression
in Single. Repeat on isolated CPUs before drawing a stronger conclusion.
Median host CPU utilization was 97.5% during the six-mode run, 95.8%
during the longer single-CPU comparison and 69.0% during the Double
pairs. Compare rates within each run. All rounds are included.

## Method

Four redis-benchmark generators used CPUs 12–15 with 16 connections
each on loopback. Servers ran on CPU 9 or CPUs 9, 10, 11 and 8 on an
AMD Ryzen AI Max+ 395. Redis OSS 7.2.4 had persistence disabled.
RedisIO4 enabled threaded reads. Single is the default epoll loop.
Double uses two dispatch buffers per I/O thread and owner parsing.
OldSingle and OldDouble used revision `3fdb694`.

The [runner](../tests/owner_bench.py) starts a fresh server per sample,
rotates mode order and reverses workload order on alternate rounds.
Each sample gets a 10% warmup. The shorter run uses 160,000 commands
at depth 1, 320,000 for SINTERCARD and 640,000 for other depth 16
workloads. Random GET and SET use 10,000 keys. MSET writes four
64-byte values per command, with shared keys or a disjoint group per
generator. The [intersection setup](../tests/limit_bench.py) uses
10,000 and 1,000 members, 500 in common and the tenth match at
position 21. The runner verifies state outside the timed interval.

The [instruction runs](../tests/execution_steps.py) used Linux
`perf stat` with `instructions:u` per server thread. They exclude
warmup, kernel and client work. For INCR and MSET the counters include
a small number of seed and verification requests around each measured
batch. The five-build run uses 1,920,000 commands per sample and the
controls use 1,280,000. Both use depth 16.

## Reproduce

Use Bash in this revision of the repository. Follow the
[build prerequisites](../README.md#run-locally), set RATTLE_DIR and
choose eight available CPUs. The final two commands need access to
user-space perf counters.

```sh
set -euo pipefail
./build.sh
./build-redis.sh
python3 tests/check.py
python3 tests/test_routing_bench.py
rattle=$(realpath "$RATTLE_DIR")
bazel=${BAZEL:-"$rattle/build/bazel"}
if [[ ! -x "$bazel" ]]; then bazel=bazel; fi
pkg=$(mktemp -d build/execution_XXXXXXXX)
for rev in 3fdb694 0307bb5 bcfb94a 7eeac8d; do
    git archive "$rev" BUILD.bazel src proofs | tar -x -C "$pkg"
    "$bazel" build --override_module="rattle=$rattle" "//$pkg:rattlekv"
    cp "bazel-bin/$pkg/rattlekv" "build/$rev"
done
cpus=(--server-cpus 9 10 11 8 --client-cpus 12 13 14 15)
for name in execution execution-hot execution-single; do
    python3 tests/owner_bench.py "--$name-baseline" build/3fdb694 "${cpus[@]}" --output "build/$name.json"
    python3 tests/balance_report.py "build/$name.json"
done
python3 tests/execution_steps.py "${cpus[@]}" --builds build/{3fdb694,0307bb5,bcfb94a,7eeac8d} bazel-bin/rattlekv
python3 tests/execution_steps.py "${cpus[@]}" --controls build/3fdb694 bazel-bin/rattlekv --rounds 6 --output build/execution-controls.json
```
