# Spacing epoll checks with PAUSE

**Keep Fixed as the default.** Gap cut the number of epoll calls per
ready return by 45–59% compared with [Burst](burst.md) in separate
PING and SINTERCARD diagnostics. On the same machine, Gap used
0.98–1.86% more server CPU per command in all four continuous timing
trials. It won ten of twenty p99.9 comparisons against Burst.

The [previous experiment](stage.md) shortened polling windows and lost
throughput. Here the aim was to cover a similar amount of time with
fewer system calls. Four x86 PAUSE instructions between checks recovered
much of the throughput lost by simply cutting the check count in half.
The CPU time spent in those gaps offset the savings from fewer calls.

## Depth-one timing

In the main continuous trials Gap delivered 29.75–32.55% higher throughput
than Redis 7.2.4 and used 8.5–15.0% less server CPU per command. It had
lower p99 in ten of ten comparisons against Redis and lower p99.9 in
eight. Against Fixed it gained 11.8–13.3% throughput but used
18.0–29.0% more CPU and had lower p99.9 in only two of ten pairs.

Each percentage compares Gap with the named policy in the same trial.
A win compares the same command in that trial. Controls swap Fixed for
Short and otherwise use the same workload. The host was shared and
busy. Small throughput differences varied between trials.

| Trial | Host busy | Gap req/s | CPU µs/op | Throughput vs Burst | CPU/op vs Burst | Throughput vs Redis | CPU/op vs Redis | p99.9 wins vs Burst |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| [Continuous A](gap-continuous.json) | 99.4% | 78,938 | 6.026 | +2.96% | +1.52% | +32.55% | -15.02% | 2/5 |
| [Continuous B](gap-continuous-repeat.json) | 89.4% | 90,408 | 5.173 | -0.67% | +1.86% | +29.75% | -8.51% | 3/5 |
| [Control A](gap-control.json) | 99.8% | 77,984 | 6.071 | +1.41% | +0.98% | +25.88% | -14.09% | 3/5 |
| [Control B](gap-control-repeat.json) | 96.4% | 92,180 | 5.425 | +3.85% | +0.99% | +31.98% | -10.45% | 2/5 |
| [Paced A](gap-paced.json) | 99.8% | 7,818 | 8.059 | +0.47% | +1.40% | +3.31% | -28.07% | 2/5 |
| [Paced B](gap-paced-repeat.json) | 94.7% | 7,237 | 8.473 | +0.59% | -5.89% | +3.79% | -30.24% | 4/5 |

## What changed

The [experimental server](../experiments/polling/gap.patch) uses one
binary for the RattleKV modes. Fixed uses the default budget. Burst,
Short and Gap check once after a single blocking wake and grant a longer
window every 32 such wakes, on a batch or after a nonblocking hit.

| Policy | Maximum checks in a long window | PAUSE instructions between checks |
|---|---:|---:|
| Burst | 96 | 0 |
| Short | 48 | 0 |
| Gap | 48 | 4 |

Gap checks immediately, then pauses only after an empty check when
another nonblocking check remains. It adds no delay before a blocking
wait, after a hit or on the zero-timeout path for pending collector work.
Interrupted waits retry without consuming a check. Disassembly of the
tested x86-64 binary confirmed four consecutive PAUSE instructions
in the event loop.

In the unpaced controls Gap raised throughput over Short by 10.9% and
14.4% while using 16.2% and 26.8% more CPU per request. Short recorded
nearly one voluntary context switch per request. Gap recorded 393 and
361 per thousand. Short's low call count mainly reflects frequent
blocking. PAUSE keeps the thread runnable.

## Direct epoll counts

A [separate counter build](../experiments/polling/gap-counts.patch)
counts every epoll_wait call, including retries. Each cell shows calls
divided by nonempty returns. There is one outstanding request per
connection. This ratio approximates calls per request for the two
small replies. The counters themselves measure event-loop activity.

| CPU pair | Command | Fixed | Short | Gap | Burst | Fewer calls vs Burst |
|---|---|---:|---:|---:|---:|---:|
| [A](epoll-calls.json) | PING | 2.00 | 4.47 | 22.68 | 55.44 | 59.1% |
| [A](epoll-calls.json) | SINTERCARD LIMIT 10 | 2.00 | 3.79 | 23.29 | 45.40 | 48.7% |
| [B](epoll-calls-repeat.json) | PING | 2.00 | 3.70 | 24.93 | 45.32 | 45.0% |
| [B](epoll-calls-repeat.json) | SINTERCARD LIMIT 10 | 2.00 | 4.02 | 24.17 | 45.03 | 46.3% |

The [diagnostic client](../tests/poll_calls.py) verifies complete replies
without timing individual requests. It starts a fresh server for each
policy and command. The first 16,384 nonempty waits include setup and
are discarded. Four more intervals contribute 65,536 nonempty waits per
cell. None returned multiple descriptors or reported an interrupted
call. The second CPU pair reverses policy order. The counters can change
timing, so the throughput trials use the binary without counters.

## Empty-window calibration

The [Linux x86-64 calibration](../experiments/polling/calibrate.c)
measures thread CPU time for a complete window on an empty epoll
instance. It rotates the three policies, discards three warmup rounds
and reports totals for 2,000 windows per batch. The table uses the
median of 30 batches, converted to µs per window. The processor was
an AMD Ryzen AI Max+ 395.

| Server CPU | Burst | Short | Gap | Gap vs Burst |
|---|---:|---:|---:|---:|
| [14](gap-cpu-14.csv) | 4.735 | 2.551 | 5.140 | +8.6% |
| [4](gap-cpu-4.csv) | 4.964 | 2.532 | 5.048 | +1.7% |

Gap adds at most 188 PAUSE instructions. Full empty windows took
roughly the same CPU time as Burst. The calibration does not measure
wall-clock duration under preemption or the live cost of an early hit.
Instruction timing is machine dependent.

## SINTERCARD LIMIT 10

The tenth match occurs at position 21 of each server's traversal.
The driver verifies the intersection and traversal order after timing.
The policy columns show requests per second. In both main continuous
trials Gap had lower p99.9 than Redis. In both continuous controls
Redis had lower p99.9.

| Trial | Gap | Burst | Redis | Gap vs Redis | Gap / Burst / Redis p99.9 µs |
|---|---:|---:|---:|---:|---:|
| Continuous A | 80,135 | 76,216 | 57,486 | +39.4% | 1009.4 / 1038.2 / 1067.8 |
| Continuous B | 91,854 | 93,595 | 71,341 | +28.8% | 771.6 / 888.4 / 858.1 |
| Control A | 73,684 | 75,309 | 60,070 | +22.7% | 1121.7 / 1117.8 / 897.8 |
| Control B | 86,990 | 77,406 | 67,783 | +28.3% | 904.4 / 896.8 / 768.2 |
| Paced A | 7,700 | 7,687 | 7,258 | +6.1% | 992.6 / 1460.3 / 1462.3 |
| Paced B | 7,175 | 7,233 | 6,922 | +3.7% | 1463.2 / 1693.2 / 1443.7 |

## Trial details

The [timing harness](../tests/burst_bench.py) uses the same five
commands as the [two-stage study](stage.md). It rotates four modes in
balanced blocks of 512 requests, after 256 warmups per mode and command.
Each of the four continuous trials measured 32,768 replies per command
and mode. The two paced trials measured 16,384 each, for 3,276,800 total.
Pacing requests a 50 µs pause before each send. Throughput includes the
pause and verification. Latency covers send through complete receipt.

The server and client used logical CPUs 14 and 13 in A and 4 and 5 in B,
on separate physical cores. RattleKV used base pages, and Redis ran with
persistence disabled. Host busy is the median across five command
windows. CPU per command uses main-thread runtime. Each percentile
below is the median of five per-command percentiles. Rates and costs
use pooled totals. Voluntary/1k counts server voluntary context switches
per thousand commands. The last column counts replies taking at least
one millisecond.

| Trial | Policy | Requests/s | CPU µs/op | Voluntary/1k | p50 µs | p99 µs | p99.9 µs | ≥1 ms |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Continuous A | Fixed | 70,602 | 5.108 | 999.5 | 10.72 | 29.6 | 906.0 | 138 |
| Continuous A | Gap | 78,938 | 6.026 | 393.2 | 8.15 | 36.9 | 895.5 | 150 |
| Continuous A | Burst | 76,665 | 5.936 | 451.3 | 8.38 | 32.2 | 1038.2 | 167 |
| Continuous A | Redis | 59,552 | 7.091 | 998.6 | 12.54 | 54.1 | 977.7 | 173 |
| Continuous B | Fixed | 79,822 | 4.010 | 999.3 | 8.98 | 38.6 | 828.8 | 123 |
| Continuous B | Gap | 90,408 | 5.173 | 386.1 | 7.60 | 33.6 | 950.3 | 133 |
| Continuous B | Burst | 91,023 | 5.079 | 410.2 | 7.50 | 39.2 | 888.4 | 130 |
| Continuous B | Redis | 69,679 | 5.655 | 998.6 | 10.45 | 67.8 | 906.8 | 145 |
| Control A | Short | 70,322 | 5.226 | 999.7 | 11.06 | 26.0 | 999.6 | 154 |
| Control A | Gap | 77,984 | 6.071 | 393.2 | 8.23 | 27.2 | 1107.1 | 188 |
| Control A | Burst | 76,898 | 6.012 | 418.1 | 8.31 | 29.5 | 1117.8 | 203 |
| Control A | Redis | 61,951 | 7.067 | 999.0 | 12.88 | 46.0 | 1045.6 | 173 |
| Control B | Short | 80,557 | 4.277 | 998.7 | 9.80 | 28.0 | 833.5 | 110 |
| Control B | Gap | 92,180 | 5.425 | 360.5 | 7.75 | 24.1 | 853.4 | 103 |
| Control B | Burst | 88,763 | 5.372 | 393.1 | 7.73 | 29.9 | 780.1 | 108 |
| Control B | Redis | 69,845 | 6.058 | 998.5 | 11.58 | 43.1 | 768.2 | 104 |
| Paced A | Fixed | 7,730 | 8.026 | 1000.0 | 16.81 | 79.5 | 1195.4 | 116 |
| Paced A | Gap | 7,818 | 8.059 | 999.9 | 16.60 | 90.7 | 1312.8 | 119 |
| Paced A | Burst | 7,781 | 7.948 | 999.9 | 16.77 | 81.8 | 1460.3 | 125 |
| Paced A | Redis | 7,567 | 11.204 | 1000.0 | 19.97 | 98.6 | 1331.4 | 127 |
| Paced B | Fixed | 7,266 | 8.451 | 999.9 | 17.17 | 336.1 | 1425.4 | 171 |
| Paced B | Gap | 7,237 | 8.473 | 999.9 | 17.07 | 349.6 | 1243.0 | 153 |
| Paced B | Burst | 7,194 | 9.003 | 999.8 | 17.78 | 362.8 | 1452.2 | 178 |
| Paced B | Redis | 6,972 | 12.145 | 1000.0 | 21.01 | 388.5 | 1443.7 | 205 |

## Reproduce

Check the committed data with Python 3.10 or later.

```sh
set -euo pipefail
python3 -m unittest discover -s tests
python3 tests/burst_report.py results/gap-*.json
PYTHONPATH=tests python3 - <<'PY'
import csv
import json
from pathlib import Path
from statistics import median
from poll_calls import summarize
for path in sorted(Path("results").glob("epoll-calls*.json")):
    print(path)
    summarize(json.loads(path.read_text()))
for path in sorted(Path("results").glob("gap-cpu-*.csv")):
    with path.open() as data:
        rows = list(csv.DictReader(data))
    print(path, [median(int(r[k]) / int(r["windows"]) / 1000 for r in rows)
                 for k in ("burst_ns", "short_ns", "gap_ns")])
PY
```

Use the repository's Linux build setup. Gap and Short each matched
46,976 RESP2 replies against Redis. AnTT checks the budget calculation
and counter transition. Three mutations test the cold branch, long
window cap and preservation of the miss counter.

```sh
set -euo pipefail
./build-redis.sh
./experiments/polling/build.sh --gap
./experiments/polling/build.sh --gap-counts
for mode in short gap; do
    RATTLEKV_POLL_BUDGET="$mode" python3 tests/check.py --baseline build/rattlekv-gap
done
python3 tests/proofs.py --gap
```

Select logical CPUs on separate physical cores. The commands follow
the recorded trial order. Collect new data under build/.

```sh
set -euo pipefail
unset RATTLEKV_POLL_BUDGET
a=(--server-cpu 14 --client-cpu 13)
b=(--server-cpu 4 --client-cpu 5)
bench=(python3 tests/burst_bench.py)
"${bench[@]}" --gap "${a[@]}" --blocks 64 --output build/gap-continuous.json
"${bench[@]}" --gap-control "${a[@]}" --blocks 64 --output build/gap-control.json
"${bench[@]}" --gap "${a[@]}" --idle-us 50 --output build/gap-paced.json
"${bench[@]}" --gap "${b[@]}" --idle-us 50 --output build/gap-paced-repeat.json
"${bench[@]}" --gap-control "${b[@]}" --blocks 64 --output build/gap-control-repeat.json
"${bench[@]}" --gap "${b[@]}" --blocks 64 --output build/gap-continuous-repeat.json
python3 tests/poll_calls.py "${a[@]}" --output build/epoll-calls.json
python3 tests/poll_calls.py "${b[@]}" --reverse --output build/epoll-calls-repeat.json
gcc -O3 -Wall -Wextra -Werror experiments/polling/calibrate.c -o build/calibrate
for cpu in 14 4; do
    taskset -c "$cpu" build/calibrate > "build/gap-cpu-$cpu.csv"
done
```
