# LPUSH latency on a shared Linux host

The [previous comparison](collection-counts.md) showed a 7.85 ms p99
for RattleKV and 4.82 ms for Redis. That gap did not consistently
recur. We found a repeatable stall at list growth boundaries and a
separate source of variability associated with transparent huge pages
(THP). Both the storage layout and the default launch policy remain
unchanged. The [optional launcher](../run-base-pages.py) disables
THP for a single RattleKV process and its threads.

## Single-core comparison against Redis 7.2.4

The same release binary ran with its usual Linux policy and with
THP disabled. The block prototype also ran with THP disabled.
Each row includes eight rounds. Rates divide all completed requests
by total elapsed time. For each round we took the highest p99 and
maximum reported by the four generators. Each latency column gives
the median of those eight observations. These are per-generator
statistics. Redis benchmark records latency at the first read event
of a pipeline and assigns it to its replies.

| CPU | Server | Commands/s | p99 ms | Max ms | Final anonymous KiB |
|---|---|---:|---:|---:|---:|
| [10](lpush-redis-10.json) | Release | 1,999,429 | 2.819 | 11.151 | 160,340 |
| 10 | Release, base pages | 2,702,528 | 2.507 | 8.623 | 159,656 |
| 10 | Blocks, base pages | 2,916,539 | 2.407 | 4.711 | 111,304 |
| 10 | Redis | 1,034,877 | 3.947 | 12.443 | 91,540 |
| [2](lpush-redis-2.json) | Release | 2,418,673 | 2.895 | 10.955 | 160,340 |
| 2 | Release, base pages | 2,868,794 | 2.699 | 10.139 | 159,656 |
| 2 | Blocks, base pages | 2,778,941 | 2.747 | 7.555 | 111,304 |
| 2 | Redis | 1,054,748 | 4.115 | 8.963 | 91,348 |

**The release with base pages beat Redis on throughput and p99 in
16 of 16 pairs.** Its aggregate rate was 2.61× and 2.72× Redis.
Against the release with the default policy, aggregate throughput
rose 35.2% and 18.6%. The base-page run won only 10 of 16 throughput
pairs and 9 of 16 p99 pairs against the default. Several slow rounds
account for much of the difference. On CPU 2 the median maximum
latency remained above Redis.

Median host utilization was 99.4% on the CPU 10 run and 99.7% on
the CPU 2 run. The effect of scheduling is visible even with THP
disabled. In round eight on CPU 10 the release with base pages spent
432 ms runnable but waiting for CPU during a 857 ms sample. Its
p99 was 5.94 ms. No rounds were discarded.

## Isolating list growth

Rattle's [deque growth code](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/third_party/rust/std/src/collections/vec_deque/capacity.rt)
allocates a larger ring and moves the occupied slots. A 1,048,576-item
list moves 24 MiB of vector descriptors at its next push. Each 64-byte
payload stays in its original allocation.

A single connection filled the list in 16-value commands to 16
elements short of each threshold. We measured three consecutive
pipelines of 16 single-value pushes. The first ended at capacity,
the second forced the release to grow, and the third used the new
space. The driver verified every length reply and all final values.
The table shows median server process CPU time over four rotations.
This includes Redis background threads and excludes runnable wait.
The raw files also contain elapsed time, main-thread runnable wait
and minor faults for each pipeline.

| CPU | Elements | Before µs | Crossing µs | After µs | Crossing minor faults |
|---|---:|---:|---:|---:|---:|
| [10](lpush-boundary-10.json) | 32,768 | 13.5 | 230 | 9.4 | 195 |
| 10 | 131,072 | 9.1 | 1,082 | 13.7 | 771 |
| 10 | 524,288 | 13.8 | 3,962 | 14.7 | 3,075 |
| 10 | 1,048,576 | 9.6 | 7,593 | 18.7 | 6,147 |
| [2](lpush-boundary-2.json) | 1,048,576 | 13.7 | 7,160 | 23.9 | 6,147 |

The [reserved control](../tests/list-reserved.patch) allocates space for
1,280,000 elements at list creation. It still allocates the payload
of every push. The last crossing fell to 14.4 and 9.8 µs with one
minor fault on each CPU. Redis took 16.5 and 19.5 µs. Reserving the
whole benchmark length for every new list would waste memory.

The [block prototype](../tests/list-blocks.patch) stores deques of up
to 512 elements in an outer deque. Only the two end blocks can be
partial. At the last crossing the outer deque moves 2,048 block
descriptors. Median crossing time fell to 223 and 96 µs. One crossing
on CPU 10 used 45.62 ms of CPU and had 5.63 ms of runnable wait.
Its 20 minor faults matched the other three block samples. The cause
of this outlier remains unresolved.

## Allocation and scheduling

We also compared all three layouts with the default Linux policy.
Under concurrent load on [CPU 10](lpush-layouts-10.json) and
[CPU 2](lpush-layouts-2.json), the block prototype reduced median p99
from 3.17 to 2.38 ms and from 4.72 to 3.56 ms. Aggregate throughput
changed by +9.3% and −11.6%. Even the reserved control reached 28.35 ms
p99 in one round on CPU 2. Removing the large copy did not eliminate
all stalls.

In the slowest block run on CPU 2, the main thread spent 1.20 s
in the kernel and 0.54 s waiting to run. Later rounds needed only
0.16–0.18 s in the kernel. The slow round ended with 18 MiB of
anonymous huge pages, compared with 78 MiB in the last five. Rattle's
[heap](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/local.rt)
selects 2 MiB mappings after its initial segments, and its
[runtime](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/compiler/backend/runtime/src/pages.rt)
requests huge pages for those mappings. Linux used `madvise` for
both THP enablement and defragmentation on this machine.

A separate [eight-round comparison on CPU 2](lpush-pages-2.json)
rotated both layouts with THP allowed and disabled. The launcher
sets `PR_SET_THP_DISABLE` before exec. The driver checks the child's
policy. The benchmark leaves the host configuration and client
processes alone.

| Layout | Page policy | Kernel time range, s | Aggregate/s | p99 ms | Max ms |
|---|---|---:|---:|---:|---:|
| Release | Default | 0.17–0.92 | 1,771,582 | 3.367 | 40.131 |
| Release | Base pages | 0.18–0.21 | 2,247,646 | 3.619 | 13.323 |
| Blocks | Default | 0.16–0.89 | 1,344,760 | 6.227 | 75.935 |
| Blocks | Base pages | 0.17–0.21 | 2,588,814 | 3.103 | 7.291 |

Disabling THP reduced variation in kernel time. The release p99
increased in this series. These samples do not identify a particular
kernel function or prove the cause of the earlier p99 gap. The
policy remains opt-in. The block prototype saved roughly 47 MiB of
anonymous resident memory with base pages in the Redis comparisons.
Its throughput relative to the base-page release changed by +7.9%
and −3.1%. It remains experimental. Existing push and pop proofs
apply to individual blocks. Ordering across blocks, end selection
and indexing rely on tests.

## Method and reproduction

Each timed run used a new single-loop server on one CPU, loopback
TCP, four pinned redis-benchmark generators with 16 clients each,
pipeline depth 16 and 64-byte values. Redis persistence was disabled.
After 128,000 warmup pushes, the driver drained the list and measured
1,280,000 LPUSH calls including generator launch and exit. It verified
the resulting length, type and every value outside timing. Each
four-round rotation balances positions and ordered neighbors. The
CPU 10 runs used generators on 12–15, the CPU 2 runs on 4–7.

The first layout run sampled memory after verification. Later runs
sampled it immediately after timing and recorded main-thread CPU
ticks and page faults. The first THP tests set the inherited policy
in the launcher before spawning the child and restored it before
starting clients. The final CPU 2 comparison used the standalone
launcher below. Both methods verified the server's disabled policy.

The [differential tests](../tests/lists.py) include 272 additional
requests across block boundaries, partial ends, refills, binary
values, counted pops, expiry and deletion. All 45,912 comparisons
and the integration checks passed on the release, the launcher and
both prototypes. The block build also passed with four workers and
four-thread two-buffer dispatch.

Use Bash and the [build prerequisites](../README.md#run-locally)
on Linux. Choose five distinct physical cores per comparison.

```sh
set -euo pipefail
./build-redis.sh
./build.sh
mkdir -p build
pkg=$(mktemp -d build/push_XXXXXXXX)
rattle=$(realpath "${RATTLE_DIR:-../../rattle/rattle}")
bazel=${BAZEL:-"$rattle/build/bazel"}
if [[ ! -x "$bazel" ]]; then bazel=bazel; fi
for layout in reserved blocks
do
    dir="$pkg/$layout"
    mkdir "$dir"
    git archive e7ddacf BUILD.bazel src proofs | tar -x -C "$dir"
    git apply --directory "$dir" "tests/list-$layout.patch"
    "$bazel" build --override_module="rattle=$rattle" "//$dir:rattlekv"
    cp "bazel-bin/$dir/rattlekv" "$pkg/$layout-bin"
    python3 tests/check.py --baseline "$pkg/$layout-bin"
done
python3 tests/check.py --baseline ./run-base-pages.py
python3 -m unittest discover -s tests
run=(python3 tests/lpush_bench.py --blocks "$pkg/blocks-bin")
for cpu in 10 2
do
    clients=(12 13 14 15)
    if [[ $cpu == 2 ]]; then clients=(4 5 6 7); fi
    affinity=(--server-cpu "$cpu" --client-cpus "${clients[@]}")
    "${run[@]}" "${affinity[@]}" --reserved "$pkg/reserved-bin" --boundaries \
        --output "$pkg/boundary-$cpu.json"
    "${run[@]}" "${affinity[@]}" --reserved "$pkg/reserved-bin" --rounds 8 \
        --output "$pkg/layouts-$cpu.json"
    "${run[@]}" "${affinity[@]}" --compare --rounds 8 --output "$pkg/redis-$cpu.json"
done
"${run[@]}" --server-cpu 2 --client-cpus 4 5 6 7 --pages --rounds 8 --output "$pkg/pages-2.json"
```

Replay the saved summaries without launching servers.

```sh
PYTHONPATH=tests python3 - <<'PY'
import json
from pathlib import Path
from lpush_bench import summarize
for path in sorted(Path("results").glob("lpush-*.json")):
    print(path)
    summarize(json.loads(path.read_text()))
PY
```
