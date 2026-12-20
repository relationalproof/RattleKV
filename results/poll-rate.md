# Can a shorter adaptive epoll window save CPU?

**Keep the release policy unchanged.** Two policies based on recent
nonblocking hits saved 17.1–21.7% of server CPU per command versus
[Burst](burst.md) in four continuous trials. Throughput fell by 10.2–14.8%
in three of them. Each policy beat Burst on p99.9 in only four of ten
paired continuous comparisons. Both remained faster than Redis 7.2.4
on overall throughput in these trials.

## Why the short window can get stuck

Burst tries 96 nonblocking checks after 32 consecutive single-descriptor
blocking wakes. A hit or a batch also grants a full window. Both new
policies retain those triggers and the single cold check. They change
how many checks a long window permits.

Each event loop keeps a score from 0 to 32. On a nonblocking hit it
moves one eighth of the remaining distance towards 32, rounding up.
On a blocking wake it moves one eighth of the way towards zero, rounding
down the resulting score. A timer with no ready descriptors clears it.
The existing pending-collector path bypasses the update.

* [Rate](../experiments/polling/rate.patch) allows 40 plus the updated
  score, up to 72 checks.
* [Rate64](../experiments/polling/rate64.patch) allows 64 plus half the
  updated score rounded down, up to 80. We tried this second range after
  observing nearly one voluntary context switch per request with Rate.

After 32 blocking wakes the score has fallen to zero. The first long
window therefore gets exactly 40 or 64 checks. If that window misses,
the loop can wait another 32 wakes before getting a chance to raise its
score. In continuous trials Rate recorded 998.7 and 999.0 voluntary
switches per thousand requests, compared with 373.2 and 460.3 for
Burst. Rate64 recorded 949.0 and 972.8 versus 463.4 and 727.0 for its
own Burst controls.

## Five-command comparisons

Each percentage compares the candidate to the named control within
one trial. CPU means main-thread time per command. Throughput uses
total requests divided by total elapsed time. A p99.9 win compares
the same command in the same trial. The host was shared. Compare
each policy to its own controls because load changed across trials.

| Policy | Trial | Busy | CPU vs Burst | Throughput vs Burst | Throughput vs Fixed | Throughput vs Redis | p99.9 wins vs Burst |
|---|---|---:|---:|---:|---:|---:|---:|
| Rate | [Continuous](rate-continuous.json) | 94.6% | -21.68% | -14.76% | +0.20% | +19.39% | 3/5 |
| Rate | [Repeat](rate-continuous-repeat.json) | 97.7% | -18.22% | -10.16% | +0.76% | +16.99% | 1/5 |
| Rate | [Paced](rate-paced.json) | 99.4% | -2.40% | -1.26% | -1.26% | +2.33% | 1/5 |
| Rate | [Paced repeat](rate-paced-repeat.json) | 99.2% | -0.84% | +0.12% | +0.32% | +4.48% | 2/5 |
| Rate64 | [Continuous](rate64-continuous.json) | 89.8% | -17.06% | -14.28% | -5.59% | +16.69% | 0/5 |
| Rate64 | [Repeat](rate64-continuous-repeat.json) | 64.4% | -18.34% | +0.53% | -1.94% | +5.50% | 4/5 |
| Rate64 | [Paced](rate64-paced.json) | 93.8% | -2.68% | +1.17% | +0.68% | +3.93% | 2/5 |
| Rate64 | [Paced repeat](rate64-paced-repeat.json) | 88.8% | +0.83% | +0.56% | -0.40% | +2.46% | 3/5 |

With a requested 50 µs pause, the two policies stayed within 1.3%
of Burst on throughput. The pause is outside measured reply latency
and inside elapsed throughput time. In these paced trials all modes
recorded close to one voluntary context switch per command.

## SINTERCARD LIMIT 10

The tenth match occurs at traversal position 21 on every server.
The driver verifies the iteration order and the intersection after
each measurement. Throughput below is in requests per second for
continuous requests.

| Policy | Trial | Fixed | Burst | Candidate | Redis | Candidate vs Redis | p99.9 µs, candidate / Burst |
|---|---|---:|---:|---:|---:|---:|---:|
| Rate | Continuous | 76,538 | 90,522 | 78,832 | 64,246 | +22.7% | 717.1 / 762.2 |
| Rate | Repeat | 67,479 | 69,170 | 67,615 | 59,502 | +13.6% | 1159.7 / 1100.3 |
| Rate64 | Continuous | 57,899 | 60,967 | 53,267 | 44,269 | +20.3% | 1352.8 / 1293.7 |
| Rate64 | Repeat | 47,847 | 46,143 | 47,752 | 46,407 | +2.9% | 1082.4 / 1090.8 |

## When does the next request arrive?

A [diagnostic build](../experiments/polling/probes.patch) counts the
first successful nonblocking check in each 96-check Burst window.
A miss means the server exhausted the window and used a blocking wait.
The sample group consists of windows granted after 32 blocking wakes.
The other group consists of windows granted after a hit or a batch.
The following percentages use all long windows in that group as the
denominator, including misses.

| Run | Window trigger | Windows | Hit by 40 | By 64 | By 72 | By 80 | By 96 |
|---|---|---:|---:|---:|---:|---:|---:|
| During proof checks | Sample | 2,529 | 0.4% | 15.4% | 41.5% | 70.4% | 88.2% |
| During proof checks | Hit or batch | 180,199 | 4.3% | 69.5% | 82.8% | 93.8% | 98.7% |
| After proof checks | Sample | 2,704 | 0.2% | 18.3% | 52.2% | 71.9% | 81.6% |
| After proof checks | Hit or batch | 175,010 | 0.7% | 35.8% | 77.9% | 95.3% | 98.7% |

The initial sample often needed more than 64 checks in both runs.
A future test should preserve the 96-check sample and shorten only
subsequent windows. These counters describe observed Burst windows.
Changing the policy can alter the timing and the population of later
windows. The table cannot predict the exact speedup from such a change.

The [diagnostic client](../tests/poll_probes.py) sends continuous PING
and controlled LIMIT requests in separate server processes. It checks
each reply without timing individual requests. Each server reports every
16,384 nonempty waits on the normal sleep path. The driver discards the
first interval covering setup and warmup and keeps four full intervals.
The diagnostic runs used [14/13](probes.json) and [4/5](probes-repeat.json)
during unrelated proof checks and [14/13](probes-after.json) and
[4/5](probes-after-repeat.json) after they finished. The host remained
shared. The timing trials above ran separately from the diagnostic.

## Reproduce

The eight timing archives use the [Burst workload](burst.md) with one
outstanding request. Each policy has its own executable which also runs
its Fixed and Burst controls. The Redis reference uses the same CPU as
the other servers. Each trial rotates through the four modes in blocks
of 512, with 16,384 requests per mode per command. The 2,621,440 timed
requests exclude warmups and probe diagnostics. Each p99.9 is the
17th slowest reply in one row. Busy is the median aggregate CPU usage
across five command windows. The repeats change both CPU pair and time.

Validate the timing archives and inspect the six probe bins.

```sh
python3 -m unittest discover -s tests
python3 tests/burst_report.py results/{rate,rate64}-*.json
PYTHONPATH=tests python3 - <<'PY'
import json
from pathlib import Path
from poll_probes import summarize
for path in sorted(Path("results").glob("probes*.json")):
    print(path)
    summarize(json.loads(path.read_text()))
PY
```

Use the Linux build setup from the README. Both policies matched
46,976 RESP2 replies against Redis 7.2.4. AnTT checks the score
equations, window bounds, cold probe and timer reset. The mutation
tests require the checker to reject incorrect rounding, missing decay
and two incorrect window calculations.

```sh
set -euo pipefail
unset RATTLEKV_POLL_BUDGET
./build-redis.sh
for policy in rate rate64; do
    ./experiments/polling/build.sh "--$policy"
    RATTLEKV_POLL_BUDGET="$policy" python3 tests/check.py --baseline "build/rattlekv-$policy"
    python3 tests/proofs.py "--$policy"
done
./experiments/polling/build.sh --probes
```

Choose logical CPUs on different physical cores. The diagnostic commands
collect a single pair of archives without a concurrent build.

```sh
set -euo pipefail
unset RATTLEKV_POLL_BUDGET
a=(--server-cpu 14 --client-cpu 13)
b=(--server-cpu 4 --client-cpu 5)
for policy in rate rate64; do
    bench=(python3 tests/burst_bench.py "--$policy")
    "${bench[@]}" "${a[@]}" --output "build/$policy-continuous.json"
    "${bench[@]}" "${a[@]}" --idle-us 50 --output "build/$policy-paced.json"
    "${bench[@]}" "${b[@]}" --idle-us 50 --output "build/$policy-paced-repeat.json"
    "${bench[@]}" "${b[@]}" --output "build/$policy-continuous-repeat.json"
done
python3 tests/poll_probes.py "${a[@]}" --output build/probes-after.json
python3 tests/poll_probes.py "${b[@]}" --output build/probes-after-repeat.json
```
