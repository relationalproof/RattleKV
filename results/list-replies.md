# Separating list command matching from reply encoding

**Joined remains opt-in.** Combining array separators and bulk
headers reduced main-thread CPU time on every tested array workload
in both final series compared with the original hybrid build. Uniform
LRANGE throughput still varied by CPU placement. The largest
instruction saving on LINDEX came from command recognition.

## What we tested

The [previous experiment](list-access.md) changed two things together.
It recognized LINDEX before trying the push commands and wrote short
list replies directly to the output buffer. LRANGE retired fewer
instructions but lost throughput in both series. This test separates
the two changes and tries a new encoder for arrays.

All five builds use the same [hybrid list](hybrid-lists.md). The
[build script](../experiments/blocks/build.sh) applies patches to a
temporary server package. The release still uses a single deque.

| Build | LINDEX recognition | Scalar LINDEX and pop | LRANGE and counted pop |
|---|---|---|---|
| Hybrid | Original | Original | Original |
| Match | [Fixed length](../tests/list-match.patch) | Original | Original |
| Scalar | Fixed length | [Direct](../tests/list-access.patch) | [Original](../experiments/blocks/list-arrays.patch) |
| Access | Fixed length | Direct | Direct |
| Joined | Fixed length | Direct | [Joined headers](../experiments/blocks/list-joined.patch) |

The original encoder stages a short value and its header in a temporary
frame, then appends the frame. Direct encoding appends the header, the
payload and the final CRLF separately for lengths below 100 bytes. It
uses the original encoder for larger values. Joined leaves a CRLF
pending after the array length and each value. Each bulk header starts
with that CRLF. One final CRLF completes the reply, including a zero
count. A short element now needs two appends. No existing output bytes
are overwritten. Binary payloads pass through unchanged.

### Controlled comparison

The [first rotation](replies-split.json) used CPU 10 with four pinned
generators. The table gives retired user instructions per request in
the RattleKV server loop. Each column changes one part of the path
relative to the column to its left. The compiler can also change
inlining and code placement between builds.

| Command | Hybrid | Match | Scalar | Access |
|---|---:|---:|---:|---:|
| LINDEX | 785.5 | 693.5 | 676.7 | 676.5 |
| RPOP | 627.6 | 630.9 | 613.6 | 613.8 |
| LRANGE | 3,283.4 | 3,209.5 | 3,209.4 | 2,937.6 |
| LRANGE mixed | 3,378.0 | 3,304.3 | 3,303.9 | 3,208.1 |
| RPOP 16 | 3,992.3 | 3,995.4 | 3,995.1 | 3,723.3 |

The matcher accounts for about 84% of the LINDEX instruction saving
from Hybrid to Access. For RPOP the saving came from scalar encoding.
Switching from Scalar to Access saved about 272 instructions on both
16-element uniform arrays. With a mixture of lengths the LRANGE
saving was only 96 instructions.

The CPU counters and throughput tell different stories. For uniform
LRANGE, Access averaged 1,043 user cycles versus 1,086 for Scalar.
Yet Access delivered 758,227 requests/s versus 861,128 for Scalar.
Main-thread CPU time fell from 528 to 489 ns per request, while
runnable queue wait rose from 363 to 453 ns. Median host utilization
was 99.4%. This comparison cannot attribute the throughput loss to
extra output appends.

## Joining array headers

On [CPU 10](replies-joined.json) the first Joined encoder reduced
uniform LRANGE to 2,588 instructions. Mixed LRANGE rose to 3,523,
9.8% above Access in that run. Four of the 16 mixed values had
three-digit lengths. Only that case used general formatting for
individual elements. We replaced it with a backward decimal loop
and kept the short path unchanged.

The following table gives instructions per request. The first Joined
column uses the earlier run. The remaining columns use the
[direct decimal run](replies-decimal.json) on the same cores. Both
percentages compare the final version with its concurrent controls.

| Command | Hybrid | Access | First Joined | Final Joined | vs Access | vs Hybrid |
|---|---:|---:|---:|---:|---:|---:|
| RPOP | 627.8 | 613.7 | 613.7 | 613.5 | <0.1% | -2.3% |
| LINDEX | 785.5 | 676.6 | 676.9 | 676.3 | <0.1% | -13.9% |
| LRANGE | 3,283.3 | 2,937.5 | 2,587.8 | 2,587.5 | -11.9% | -21.2% |
| LRANGE mixed | 3,378.0 | 3,208.1 | 3,522.9 | 2,790.9 | -13.0% | -17.4% |
| RPOP 16 | 3,992.3 | 3,723.5 | 3,379.6 | 3,379.6 | -9.2% | -15.3% |

Direct decimal emission reduced mixed LRANGE by about 732 instructions
per request, or 20.8% relative to the first Joined build. Uniform LRANGE
varied by less than one instruction. Both Joined versions retain the
Access scalar path. Each LINDEX and scalar RPOP was within one
instruction of Access in the final measured run.

## Final throughput

| Server CPU | Command | Hybrid/s | Access/s | Joined/s | Redis/s | vs Hybrid | vs Access | Joined / Redis |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| 10 | LPUSH | 2,868,234 | 2,277,013 | 2,788,833 | 1,003,419 | -2.8% | +22.5% | 2.78× |
| 10 | RPOP | 2,724,415 | 2,405,393 | 2,989,623 | 902,126 | +9.7% | +24.3% | 3.31× |
| 10 | LINDEX | 2,772,790 | 2,408,520 | 2,493,323 | 827,940 | -10.1% | +3.5% | 3.01× |
| 10 | LRANGE | 1,014,856 | 1,113,994 | 1,102,979 | 350,199 | +8.7% | -1.0% | 3.15× |
| 10 | LRANGE mixed | 870,773 | 990,199 | 1,093,860 | 395,057 | +25.6% | +10.5% | 2.77× |
| 10 | RPOP 16 | 533,352 | 575,642 | 609,762 | 299,866 | +14.3% | +5.9% | 2.03× |
| 2 | LPUSH | 2,251,305 | 2,320,944 | 2,417,999 | 957,913 | +7.4% | +4.2% | 2.52× |
| 2 | RPOP | 2,727,160 | 2,709,705 | 2,576,135 | 921,528 | -5.5% | -4.9% | 2.80× |
| 2 | LINDEX | 2,467,434 | 2,724,774 | 2,468,630 | 849,608 | +0.0% | -9.4% | 2.91× |
| 2 | LRANGE | 928,771 | 832,166 | 917,758 | 356,985 | -1.2% | +10.3% | 2.57× |
| 2 | LRANGE mixed | 882,232 | 711,818 | 862,417 | 314,794 | -2.2% | +21.2% | 2.74× |
| 2 | RPOP 16 | 426,197 | 475,148 | 552,175 | 269,693 | +29.6% | +16.2% | 2.05× |

### Main-thread time

All columns are nanoseconds per request. CPU time counts execution
in user and kernel space. Runnable wait counts time ready to run
while another task occupies the CPU. Neither includes time asleep
waiting for clients.

| Server CPU | Command | Hybrid CPU | Access CPU | Joined CPU | Hybrid wait | Access wait | Joined wait |
|---|---|---:|---:|---:|---:|---:|---:|
| 10 | LPUSH | 192.8 | 206.6 | 196.2 | 53.9 | 114.2 | 61.3 |
| 10 | RPOP | 186.0 | 189.6 | 189.7 | 61.8 | 118.9 | 45.9 |
| 10 | LINDEX | 168.4 | 170.8 | 165.4 | 67.4 | 115.2 | 123.6 |
| 10 | LRANGE | 495.8 | 440.2 | 414.6 | 223.2 | 203.1 | 284.9 |
| 10 | LRANGE mixed | 515.6 | 481.5 | 421.6 | 355.6 | 228.5 | 297.8 |
| 10 | RPOP 16 | 685.4 | 664.7 | 654.8 | 655.7 | 434.8 | 404.2 |
| 2 | LPUSH | 204.6 | 204.6 | 200.6 | 124.2 | 94.5 | 101.2 |
| 2 | RPOP | 187.2 | 185.3 | 186.3 | 68.3 | 67.1 | 89.0 |
| 2 | LINDEX | 176.0 | 162.8 | 167.8 | 90.6 | 83.1 | 99.9 |
| 2 | LRANGE | 492.1 | 476.7 | 414.1 | 287.6 | 397.4 | 341.5 |
| 2 | LRANGE mixed | 504.7 | 509.5 | 449.1 | 360.8 | 544.2 | 396.0 |
| 2 | RPOP 16 | 718.8 | 686.5 | 624.0 | 1,226.2 | 699.4 | 367.0 |

The final [CPU 10 run](replies-decimal.json) and [CPU 2 repeat](replies-final.json)
both had median host utilization of 99.9%. Joined beat Redis 7.2.4 on
throughput in all 48 paired trials across six workloads. Only the two
final series count toward those 48 pairs. The CPU 2 repeat ran without
perf. Host contention, CPU placement and instrumentation all varied,
so the experiment cannot isolate their individual effects.

Pooling equal request counts across both series, Joined cut server
CPU time relative to Hybrid by 16.1% for uniform LRANGE, 14.7% for
mixed LRANGE and 8.9% for RPOP 16. It won only four, five and five
of the eight corresponding throughput comparisons. For uniform LRANGE
on CPU 2, the CPU saving of 78 ns came with 54 ns of additional runnable
wait. Time in clients, sockets and sleeping server threads also affects
the measured rate.

The clearest repeatable difference in rates against Access was on the
two array workloads with mixed lengths or counted removal. Mixed
LRANGE improved by 10.5% and 21.2%, and RPOP 16 by 5.9% and 16.2%.
Uniform LRANGE moved by −1.0% and +10.3%. The benefit for scalar
lookups was less clear. Against Hybrid, LINDEX used 3.3% less CPU
overall but lost 5.0% of throughput. The next comparison should use
quiet physical cores and track tail latency before changing defaults.

## Checks and workload

The [integration test](../tests/check.py) compares complete pipelined
streams through a final PONG. It varies element lengths, array counts
across decimal boundaries, and the direction of removal. Redis 7.2.4,
the release and all five experimental builds passed the exact stream
check. Joined also passed all 46,976 Redis differential comparisons
and integration checks under each of the five server configurations
below. The new code is in Rust-dialect command handlers. The existing
storage proofs do not cover wire encoding.

The [benchmark](../tests/block_bench.py) rotates four servers through
all four positions and all ordered pairs of adjacent servers. Each
server runs one request loop. RattleKV uses base pages. Redis has
persistence disabled. Four redis-benchmark processes each run 16
clients at pipeline depth 16 over loopback TCP. Rates are total
requests divided by total elapsed seconds, including client startup.
The counted runs use Linux perf on the RattleKV server thread for the
timed reads and pops. LPUSH and Redis do not use perf. CPU and runnable
queue time come from Linux schedstat.

Each sample pushes 1,280,000 64-byte values, checks the list and
drains it with scalar RPOP. It then loads 4,096 distinct 64-byte
values for 640,000 LINDEX requests at index 2048 and 1,280,000 LRANGE
requests at indexes 2040–2055. These ranges cross a block boundary.
Another 320,000 ranges use the same positions and 1,024 total payload
bytes, with lengths 0, 1, 9, 10, 11, 23, 32, 63, 64, 65, 98, 99, 100,
128, 129 and 192. Bulk header lengths vary, so the wire sizes differ.
The driver checks exact read replies before and after timing. Finally
it checks a reverse mixed pop and drains a fresh 1,280,000-element list
using 80,000 requests for 16 values each. It verifies deletion after
each drain.

## Reproduction

The first Joined runs on [CPU 10](replies-joined.json) and
[CPU 2](replies-repeat.json) used commit `f16bd08` with generic
formatting for lengths of 100 or more. To reproduce those runs, use
that revision in a separate checkout and the same commands below.
The current version writes the digits into a 25-byte stack buffer
large enough for two delimiters, a dollar sign and 20 decimal digits.

Run from the repository root on Linux with the listed CPU placements
available. The counter runs require permission to attach perf to a
child process.

```sh
set -euo pipefail
./build-redis.sh
for mode in hybrid match scalar access joined; do
    ./experiments/blocks/build.sh "--$mode"
done
python3 -m unittest discover -s tests
for mode in match scalar; do
    python3 tests/check.py --baseline "build/rattlekv-$mode"
done
check=(python3 tests/check.py --baseline build/rattlekv-joined)
"${check[@]}"
"${check[@]}" --workers 4
"${check[@]}" --dispatch 4 --buffers 2
"${check[@]}" --dispatch 4 --buffers rolling
"${check[@]}" --dispatch 4 --parse io --accept balanced --buffers adaptive
run=(python3 tests/block_bench.py --long-range)
"${run[@]}" --study split --server-cpu 10 --client-cpus 12 13 14 15 --counters --output build/replies-split.json
"${run[@]}" --study joined --server-cpu 10 --client-cpus 12 13 14 15 --counters --output build/replies-decimal.json
"${run[@]}" --study joined --server-cpu 2 --client-cpus 4 5 6 7 --output build/replies-final.json
```

Validate and summarize the archived samples.

```sh
PYTHONPATH=tests python3 - <<'PY'
import json
from pathlib import Path
import block_bench
for run in ("split", "joined", "repeat", "decimal", "final"):
    block_bench.summarize(json.loads(Path(f"results/replies-{run}.json").read_text()))
PY
```
