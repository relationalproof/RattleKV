# Two-stage polling for a single client

**Keep Fixed as the default.** With continuous requests, Stage saved
8.8% and 9.4% of server CPU per command compared with Burst. Throughput
fell by 4.2% and 8.3%. Stage had lower p99.9 in five of ten paired
comparisons against Burst in the trials that included Redis. The two
additional controls also favored Burst on throughput and gave Stage
only two p99.9 wins in ten comparisons.

Stage reached 21.8–29.4% higher throughput than Redis 7.2.4 in the two
continuous trials while using 16.2–21.3% less server CPU per command.
It had lower p99 in all ten pairs and lower p99.9 in seven. Relative to
Fixed it gained 4.1–11.5% throughput at an 11.4–21.4% CPU premium.
These are depth-one loopback measurements on a busy shared machine.

## Redis comparisons

Each percentage compares Stage with the named policy in the same trial.
CPU is main-thread execution time per command. A win compares the same
command within the trial. Each row covers all five commands.

| Trial | Host busy | Stage req/s | CPU µs/op | vs Burst req/s | vs Burst CPU/op | vs Fixed req/s | vs Redis req/s | p99.9 wins vs Burst |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| [Continuous A](stage-continuous.json) | 86.1% | 97,825 | 4.539 | -4.22% | -8.81% | +11.50% | +29.40% | 2/5 |
| [Continuous B](stage-continuous-repeat.json) | 99.7% | 83,904 | 5.111 | -8.25% | -9.43% | +4.10% | +21.82% | 3/5 |
| [Paced A](stage-paced.json) | 99.1% | 7,618 | 8.205 | -2.13% | +3.75% | -1.85% | +3.27% | 0/5 |
| [Paced B](stage-paced-repeat.json) | 99.7% | 7,758 | 7.809 | -0.36% | -0.40% | -0.95% | +3.42% | 2/5 |

With 50 µs of requested client think time the loop generally slept after
each request. All policies recorded about 1,000 voluntary switches per
thousand commands. Both paced trials favored Fixed over Stage on
throughput and CPU cost.

## Which window mattered?

The four-policy controls ran without Redis to fit the same balanced
rotation. Host utilization was 93.9% in A and 99.5% in B.

* Restoring the initial sample and batch budgets to 96 checks while
  retaining the 64–80 follow-up window changed throughput by −1.33%
  in A and +1.38% in B. The comparison is Stage64 against Rate64.
* Moving from Stage64 to Stage raised the follow-up window to 80–88
  checks. Throughput rose by 4.88% and 3.86%. CPU per command rose
  by 10.33% and 8.64%.
* Stage still recorded 661 and 720 voluntary switches per thousand
  commands. Burst recorded 430 and 382. A short follow-up can miss
  the next request and put the loop back into the cold state for up
  to 32 blocking wakes.

The longer follow-up window gave a more consistent throughput gain than
changing the initial sample alone. Increasing the check limit has no
effect on a wait that already finds work before reaching the old limit.

## SINTERCARD LIMIT 10

The tenth match occurs at traversal position 21 on every server. The
driver verifies traversal order and intersection contents after timing.
The four policy columns show requests per second. Stage led Redis on
continuous throughput in both runs. Their p99.9 ordering reversed.

| Trial | Fixed | Stage | Burst | Redis | Stage vs Redis | Stage / Burst / Redis p99.9 µs |
|---|---:|---:|---:|---:|---:|---:|
| Continuous A | 79,881 | 86,326 | 93,582 | 69,213 | +24.7% | 734.3 / 703.4 / 756.7 |
| Continuous B | 79,400 | 84,442 | 90,894 | 67,973 | +24.2% | 632.2 / 645.2 / 602.4 |
| Paced A | 8,187 | 8,009 | 8,002 | 7,874 | +1.7% | 1019.3 / 997.9 / 996.8 |
| Paced B | 7,917 | 7,662 | 7,827 | 7,405 | +3.5% | 1647.1 / 1075.6 / 1389.6 |

## Policy

The [first-ready histograms](poll-rate.md) suggested that sampling
and maintaining a burst need different budgets. A sampling window
often found no work until after the 64th nonblocking epoll check.
In windows triggered by a hit or a batch, 93.8–95.3% found work
within the first 80 checks in those diagnostics.

The [experiment](../experiments/polling/stage.patch) keeps the single
cold check. After 32 consecutive blocking wakes with one descriptor
ready, it grants 96 checks. A batch of ready descriptors also grants
96. A nonblocking hit with one descriptor ready selects the shorter
follow-up window. A timer with no events resets the score and the miss
counter. Pending collector work bypasses the policy.

The score ranges from 0 to 32. It moves an eighth of the way toward
32 on a hit and toward zero on a blocking wake, rounding toward the
new observation. The table gives the maximum number of checks before
blocking again. A hit ends the current window immediately.

| Policy | Sample | Batch | Single hit |
|---|---:|---:|---|
| Rate64 | 64 | 64–80 | 64 + floor(score / 2) |
| Stage64 | 96 | 96 | 64 + floor(score / 2) |
| Stage | 96 | 96 | 80 + floor(score / 4) |
| Burst | 96 | 96 | 96 |

The Rate64 sample starts at 64 because the 32 preceding misses bring
the score to zero. The four-policy control compares Stage64 to Rate64
to test the longer sampling and batch windows, then Stage to Stage64
to isolate the follow-up change. At depth one, traffic normally arrives
on a single descriptor.

## Method

One client sends the next request after checking the previous reply
over a persistent IPv4 loopback connection. Every trial includes PING,
LINDEX, LRANGE, RPOP 16 and SINTERCARD LIMIT 10 with the
[same data and response checks](burst.md) as the earlier experiments.
RattleKV runs on base pages. All RattleKV modes use the same experimental
binary, including Fixed with the release polling policy. Redis 7.2.4
runs without persistence. Only one server receives requests at a time.

After 256 warmups for each command and mode, blocks of 512 rotate
through the four modes in balanced order. Continuous trials and controls
use 64 blocks per command per mode. Paced trials use 32 blocks and
request a 50 µs sleep before each send. Elapsed throughput includes
the pause and reply verification. Reply latency excludes both.
Measured p99.9 is the 33rd slowest of 32,768 continuous replies
or the 17th slowest of 16,384 paced replies. In total the driver
checked 3,276,800 timed replies across six trials.

Server and client ran on separate physical cores, logical CPUs 14
and 13 in A and 4 and 5 in B. The host was shared. Busy is median
aggregate CPU utilization across five command windows. Scheduling
delays can change both client and server timings. Compare policies
within a trial. The controls ran separately from the Redis comparisons.

## Trial details

Percentiles below are medians of five per-command percentiles.
Throughput and CPU per command use pooled totals. Voluntary/1k counts
server voluntary context switches per thousand commands. These counts
approximate sleeping frequency. The final column counts all complete
replies taking at least a millisecond.

| Trial | Policy | Requests/s | CPU µs/op | Voluntary/1k | p50 µs | p99 µs | p99.9 µs | ≥1 ms |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| [Continuous A](stage-continuous.json) | Fixed | 87,735 | 3.738 | 999.1 | 8.70 | 25.7 | 752.2 | 85 |
| [Continuous A](stage-continuous.json) | Stage | 97,825 | 4.539 | 572.5 | 7.51 | 22.7 | 734.3 | 88 |
| [Continuous A](stage-continuous.json) | Burst | 102,135 | 4.978 | 373.0 | 7.30 | 22.8 | 648.7 | 89 |
| [Continuous A](stage-continuous.json) | Redis | 75,597 | 5.419 | 998.6 | 9.84 | 33.5 | 756.7 | 99 |
| [Continuous B](stage-continuous-repeat.json) | Fixed | 80,599 | 4.588 | 999.6 | 9.89 | 23.7 | 737.5 | 86 |
| [Continuous B](stage-continuous-repeat.json) | Stage | 83,904 | 5.111 | 731.7 | 9.76 | 26.1 | 751.4 | 98 |
| [Continuous B](stage-continuous-repeat.json) | Burst | 91,448 | 5.643 | 386.0 | 7.75 | 21.3 | 645.2 | 97 |
| [Continuous B](stage-continuous-repeat.json) | Redis | 68,873 | 6.494 | 998.8 | 11.63 | 34.5 | 649.3 | 104 |
| [Paced A](stage-paced.json) | Fixed | 7,761 | 7.664 | 1000.0 | 15.04 | 212.0 | 1194.8 | 106 |
| [Paced A](stage-paced.json) | Stage | 7,618 | 8.205 | 999.9 | 15.61 | 291.0 | 1386.2 | 132 |
| [Paced A](stage-paced.json) | Burst | 7,784 | 7.909 | 999.9 | 15.05 | 160.3 | 1178.1 | 116 |
| [Paced A](stage-paced.json) | Redis | 7,376 | 10.732 | 1000.0 | 18.16 | 322.9 | 1390.1 | 165 |
| [Paced B](stage-paced-repeat.json) | Fixed | 7,832 | 7.771 | 999.9 | 15.11 | 224.2 | 1023.5 | 92 |
| [Paced B](stage-paced-repeat.json) | Stage | 7,758 | 7.809 | 999.8 | 14.78 | 154.4 | 1157.8 | 124 |
| [Paced B](stage-paced-repeat.json) | Burst | 7,786 | 7.840 | 999.9 | 14.98 | 117.3 | 1028.6 | 114 |
| [Paced B](stage-paced-repeat.json) | Redis | 7,501 | 10.786 | 1000.0 | 17.24 | 257.8 | 1552.1 | 158 |
| [Control A](stage-control.json) | Rate64 | 78,404 | 4.232 | 969.8 | 10.07 | 36.8 | 946.8 | 126 |
| [Control A](stage-control.json) | Stage64 | 77,364 | 4.319 | 928.3 | 9.85 | 37.4 | 911.8 | 156 |
| [Control A](stage-control.json) | Stage | 81,143 | 4.765 | 660.9 | 9.12 | 34.8 | 1018.4 | 166 |
| [Control A](stage-control.json) | Burst | 87,901 | 5.255 | 430.0 | 8.27 | 31.1 | 852.6 | 111 |
| [Control B](stage-control-repeat.json) | Rate64 | 78,466 | 4.581 | 996.5 | 10.02 | 20.9 | 893.9 | 130 |
| [Control B](stage-control-repeat.json) | Stage64 | 79,550 | 4.640 | 956.2 | 9.98 | 18.5 | 830.0 | 128 |
| [Control B](stage-control-repeat.json) | Stage | 82,620 | 5.041 | 720.5 | 9.92 | 17.8 | 872.8 | 143 |
| [Control B](stage-control-repeat.json) | Burst | 88,592 | 5.656 | 381.8 | 7.78 | 16.4 | 821.6 | 127 |

## Reproduce

Check all six archives with Python 3.10 or newer.

```sh
python3 -m unittest discover -s tests
python3 tests/burst_report.py results/stage-*.json
```

Build the experimental binary with the repository's Linux setup. Both
Stage and Stage64 matched 46,976 RESP2 replies against Redis and passed
the sleep and wakeup check. AnTT verifies the score update, timer
reset and budget rules in the helper. The mutation tests change the
sample, batch handling and both follow-up calculations separately.

```sh
set -euo pipefail
./build-redis.sh
./experiments/polling/build.sh --stage
for mode in stage stage64; do
    RATTLEKV_POLL_BUDGET="$mode" python3 tests/check.py --baseline build/rattlekv-stage
done
python3 tests/proofs.py --stage
```

Select CPUs on separate physical cores. These commands follow the
measurement order, reversing the order of the three trials on pair B.

```sh
set -euo pipefail
unset RATTLEKV_POLL_BUDGET
a=(--server-cpu 14 --client-cpu 13)
b=(--server-cpu 4 --client-cpu 5)
bench=(python3 tests/burst_bench.py)
"${bench[@]}" --stage "${a[@]}" --blocks 64 --output build/stage-continuous.json
"${bench[@]}" --stage-control "${a[@]}" --blocks 64 --output build/stage-control.json
"${bench[@]}" --stage "${a[@]}" --idle-us 50 --output build/stage-paced.json
"${bench[@]}" --stage "${b[@]}" --idle-us 50 --output build/stage-paced-repeat.json
"${bench[@]}" --stage-control "${b[@]}" --blocks 64 --output build/stage-control-repeat.json
"${bench[@]}" --stage "${b[@]}" --blocks 64 --output build/stage-continuous-repeat.json
python3 tests/burst_report.py build/stage-*.json
```
