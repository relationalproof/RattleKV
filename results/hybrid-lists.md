# Hybrid list storage

**Keep the single deque as the default.** The hybrid recovers the
release's memory footprint for one-element lists to within 4 KiB over
65,536 keys. It saves 47.2 MiB on a 1,280,000-element list. The
largest median CPU time across the three growth windows falls from
about 8 ms to 39–44 µs for 16 pushes. Redis still uses less memory
on both workloads.

Hybrid throughput exceeded Redis 7.2.4 in all 32 paired comparisons
across four commands, four rounds and two CPU placements. Against
the release, results were mixed. The shared host was 99.8% busy
at the median on [CPU 10](hybrid-lists-10.json) and 99.0% on
[CPU 2](hybrid-lists-2.json). These numbers describe this workload
under contention.

## What changes at 513 elements

The [server patch](../tests/hybrid-lists.patch) places the representation
tag inside the map value. A new list uses one boxed deque with capacity
for the first command's arguments. When pushing to a full 512-element
deque, [Hybrid](../experiments/blocks/src/lib.rt) moves that deque into
the middle of a segmented list. The incoming element goes into the
appropriate end. No existing payloads need to be copied. Promotion is
one-way, even if most elements are later removed. The server drops the
list when the final element is popped.

Both variants have the same logical sequence. The Rattle contracts check
that promotion preserves it and that push and pop update it in order.
For an in-bounds index, `chunk` returns a deque and a valid offset.
The suffix from that offset fits in the logical list and every element
of the suffix equals the corresponding list element. LRANGE uses that
result once per touched block. The Rust-dialect handler clips the run to
the requested range, then serializes up to two physical slices per run.

We added 188 Redis differential cases for wraparound, pushes from
either end at lengths 511 through 513, expiry preservation, partial
drains and regrowth. The hybrid passed all 46,100 differential replies
and the integration suite in each of the five configurations below.
The library's negative tests require a proof failure on the named
operation, including mutations that lose the original deque or select
the wrong offset.

## Workload

The [driver](../tests/block_bench.py) rotates four servers through four
positions on each CPU. Flat is the release. Verified is the always
segmented server rebuilt with this revision's shared block lookup.
It still indexes each element of a range separately. Hybrid uses
promotion and reads runs. All three use the base-page launcher.
Redis 7.2.4 runs without persistence. The comparison measures complete
implementations, so it cannot isolate the effect of the compiler's
inlining decisions.

Each trial pushes 1,280,000 copies of a 64-byte value, drains them
with RPOP and loads 4,096 distinct 64-byte values. It times 640,000
LINDEX requests at index 2048 and 1,280,000 LRANGE requests for
indexes 2040 through 2055. The latter returns eight values from
each of two adjacent blocks. The driver checks the exact read
responses before and after each timed run. Four redis-benchmark
processes use 16 clients each at pipeline depth 16 over loopback.
Throughput divides total requests by total elapsed seconds.

## Throughput

| CPU | Command | Flat/s | Verified/s | Hybrid/s | Redis/s | Hybrid vs flat | Hybrid / Redis |
|---|---|---:|---:|---:|---:|---:|---:|
| 10 | LPUSH | 1,970,675 | 2,260,882 | 2,145,527 | 936,811 | +8.9% | 2.29× |
| 10 | RPOP | 2,584,947 | 2,603,715 | 2,576,711 | 619,578 | -0.3% | 4.16× |
| 10 | LINDEX | 2,585,900 | 2,434,153 | 2,480,685 | 877,852 | -4.1% | 2.83× |
| 10 | LRANGE | 787,484 | 899,347 | 953,794 | 347,711 | +21.1% | 2.74× |
| 2 | LPUSH | 2,666,678 | 2,256,716 | 2,150,503 | 1,106,447 | -19.4% | 1.94× |
| 2 | RPOP | 2,772,681 | 2,667,405 | 2,368,903 | 828,867 | -14.6% | 2.86× |
| 2 | LINDEX | 2,742,545 | 2,324,672 | 2,108,844 | 828,033 | -23.1% | 2.55× |
| 2 | LRANGE | 935,125 | 798,785 | 745,191 | 312,829 | -20.3% | 2.38× |

The next table shows main-thread CPU time and runnable queue wait in
nanoseconds per command from Linux schedstat. Waiting for a client
while sleeping in epoll counts toward neither column.

| CPU | Command | Flat CPU | Verified CPU | Hybrid CPU | Redis CPU | Flat wait | Hybrid wait |
|---|---|---:|---:|---:|---:|---:|---:|
| 10 | LPUSH | 210.6 | 193.0 | 203.5 | 644.4 | 154.0 | 160.8 |
| 10 | RPOP | 181.7 | 185.9 | 190.8 | 775.3 | 104.6 | 85.5 |
| 10 | LINDEX | 170.0 | 177.1 | 178.0 | 799.1 | 103.6 | 101.5 |
| 10 | LRANGE | 513.0 | 498.7 | 477.7 | 1738.0 | 451.8 | 304.4 |
| 2 | LPUSH | 193.7 | 200.6 | 206.2 | 592.9 | 50.2 | 113.0 |
| 2 | RPOP | 179.0 | 182.0 | 192.4 | 697.4 | 66.7 | 101.9 |
| 2 | LINDEX | 163.6 | 171.2 | 179.0 | 799.7 | 60.4 | 114.4 |
| 2 | LRANGE | 493.1 | 516.1 | 482.8 | 1725.6 | 200.8 | 399.8 |

Cross-block LRANGE used 4.2% and 6.5% less main-thread CPU time than
the always segmented build, and 6.9% and 2.1% less than the release.
The throughput change against the release switched from +21.1% to
−20.3%. On CPU 2 the hybrid spent an extra 199 ns per command waiting
to run, far larger than its 10 ns CPU saving. Client scheduling and
socket waits also affect elapsed time.

RPOP and LINDEX consumed more CPU per command than the release in
both series. LINDEX lost seven of eight paired throughput comparisons
against the release. The next experiment should isolate the cost of
returning a deque and offset for a single lookup and test a direct
accessor. The range results alone do not establish an overall win.

## Growth and memory

Each growth column gives median CPU microseconds for a pipeline of 16
single-element LPUSH commands beginning at the named length. The first
crosses the promotion threshold. The next two cover the release deque
growth and the segmented layouts' middle deque growth. The benchmark
checks all replies and the final contents. These are isolated windows,
not a latency distribution.

Memory columns give median KiB of anonymous memory. The small workload
measures the increase over a fresh process for 65,536 separate
one-element lists. The large workload reports the whole process after
1,280,000 pushes to a single key. Each value is 64 bytes.

| CPU | Server | 512 | 1,048,576 | 1,049,088 | Small delta | Large process |
|---|---|---:|---:|---:|---:|---:|
| 10 | Flat | 13.4 | 7,996.6 | 4.2 | 17,260 | 159,656 |
| 10 | Verified | 5.9 | 6.8 | 41.4 | 26,496 | 111,308 |
| 10 | Hybrid | 9.9 | 7.6 | 43.9 | 17,256 | 111,310 |
| 10 | Redis | 18.6 | 13.0 | 11.0 | 9,892 | 91,412 |
| 2 | Flat | 13.5 | 7,990.3 | 4.1 | 17,260 | 159,656 |
| 2 | Verified | 6.3 | 7.5 | 37.7 | 26,496 | 111,308 |
| 2 | Hybrid | 11.0 | 7.4 | 39.1 | 17,256 | 111,308 |
| 2 | Redis | 31.8 | 13.6 | 12.0 | 9,890 | 91,082 |

## Reproduction

Run from the repository root on Linux with the listed cores available.
The default block build and the hybrid build also build the release.

```sh
set -euo pipefail
./build-redis.sh
./experiments/blocks/build.sh
./experiments/blocks/build.sh --hybrid
python3 tests/proofs.py --blocks
python3 -m unittest discover -s tests
check=(python3 tests/check.py --baseline build/rattlekv-hybrid-lists)
"${check[@]}"
"${check[@]}" --dispatch 4 --buffers 2
"${check[@]}" --dispatch 4 --buffers rolling
"${check[@]}" --dispatch 4 --parse io --accept balanced --buffers adaptive
"${check[@]}" --workers 4
run=(python3 tests/block_bench.py --hybrid build/rattlekv-hybrid-lists --verified build/rattlekv-blocks --long-range)
"${run[@]}" --server-cpu 10 --client-cpus 12 13 14 15 --output build/hybrid-lists-10.json
"${run[@]}" --server-cpu 2 --client-cpus 4 5 6 7 --output build/hybrid-lists-2.json
```

Validate the archived rotations and summarize the raw samples.

```sh
PYTHONPATH=tests python3 - <<'PY'
import json
from pathlib import Path
import block_bench
for cpu in (10, 2):
    block_bench.summarize(json.loads(Path(f"results/hybrid-lists-{cpu}.json").read_text()))
PY
```
