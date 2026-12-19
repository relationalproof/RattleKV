# Rechecking GET after the MSET parser change

The earlier single-thread GET loss at depth 1 did not repeat reliably.
CPU scheduling accounted for much of one run's loss. A revised decoder
(`8debb94`) saves about 19 user instructions per GET in isolation.
It beat Redis in 8 of 9 depth 1 trials and 9 of 9 depth 16 trials.
Against the preceding RattleKV build it won only 5 of 9 at each depth.

## Investigating the earlier losses

The [MSET study](mset-owner.md) recorded two drops in single-thread
GET throughput at pipeline depth 1. The two binaries were `73e01ac`
and `5318201` (same server sources as `5d325fa`). Both used the same
short-pair decoder for GET. The MSET optimization applied only to
the general argument loop.

We compared successive builds within each round, rotating server
order. The rate ratio is the median of these paired throughput ratios.
The [longer recheck](get-owner-timing.json) increased each depth 1
sample from 64,000 to 320,000 requests and each depth 16 sample from
640,000 to 1,920,000. Only the repeat used the other CPU group.

| Run | Median host CPU | Depth 1 | Wins | Depth 16 | Wins |
|---|---:|---:|---:|---:|---:|
| [Original](mset-parse-timing.json) | 71.3% | 0.971× | 2/6 | 1.007× | 3/6 |
| [Repeat](mset-parse-repeat.json) | 99.9% | 0.946× | 2/6 | 1.047× | 3/6 |
| [Longer](get-owner-timing.json) | 42.5% | 1.023× | 8/12 | 0.946× | 5/12 |

For each pair we split elapsed time per command into the main
thread's execution time, time runnable but waiting for a CPU, and
the remainder. Linux `schedstat` supplies the first two. The remainder
includes time asleep, generator startup and clock sampling differences.
Below are **mean changes in ns per command** grouped by outcome for
depth 1. Positive numbers cost more time. This describes aggregate
throughput, not the latency of an individual request.

| Run | Outcome | Rounds | Elapsed | CPU | Runnable wait | Other |
|---|---|---:|---:|---:|---:|---:|
| Original | Slower | 4 | +195.2 | +100.5 | +12.3 | +82.4 |
| Original | Faster | 2 | −390.7 | −181.8 | −69.1 | −139.8 |
| Repeat | Slower | 4 | +527.2 | +61.8 | +364.8 | +100.6 |
| Repeat | Faster | 2 | −393.5 | +43.3 | −530.6 | +93.9 |
| Longer | Slower | 4 | +339.2 | +162.9 | +95.5 | +80.9 |
| Longer | Faster | 8 | −200.5 | −105.8 | −35.4 | −59.4 |

Runnable wait accounted for 69% of the extra time in the four losses
on the saturated repeat and just 6% in the original losses. The earlier
depth 1 decline did not consistently reproduce. [Separate counters](get-owner-cost.json)
did find a small increase in user instructions in all eight rounds.
The medians rose from 618.8 to 619.2 at depth 1 and from 424.1 to 425.0
at depth 16. The evidence leaves the original CPU time difference
unexplained.

## Two ways to share the decoder

An [experimental implementation](../tests/pair-offsets.patch)
returned frame-relative start and end positions to both callers.
It saved about 19 instructions per GET in the [long counter run](pair-bulk-cost.json).
The [write controls](pair-bulk-control.json) exposed a regression
in every round. At depth 16, SET executed 14.3% more instructions
and the store owner executed 9.3% more on disjoint MSET. This
variant also lost 6/9 rounds at both depths in the [GET comparison](pair-bulk-timing.json).
Its [Rolling comparison](pair-bulk-rolling.json) is included for reference.

The revised [decoder](../src/resp.rt) returns the end of the payload
relative to the current bulk. The argument loop borrows from that
slice directly. The short pair starts at a fixed offset of 13 and
can use the same helper without a per-item frame limit test. A
two-digit bulk occupies at most 106 bytes. Both paths check the
marker, both delimiters and the available payload. Fragments and
other lengths go through the original decoder.

## Isolated GET

The [replay](../tests/get-probe.patch) feeds one or sixteen GETs at
a time to the server's dispatch loop. Each key is 16 bytes and each
value contains the key in its first 16 of 64 bytes. A stride of 7,919
visits all 10,000 keys in a fixed order. Setup checks the full replies.
The measured loop verifies frame consumption and output length. Each
sample subtracts the counters of a separate setup-only process from
a run with one million additional commands. There are no sockets.

The [four-build run](get-replay.json) rotated all builds on CPU 2.
The [repeat](get-replay-repeat.json) alternated the baseline and
revised builds on CPU 0. Below are median counters per GET. The
change column compares cycles within each round against `5318201`.

| CPU | Depth | Instructions before → after | Cycles before → after | Paired cycle change | Fewer cycles |
|---:|---:|---:|---:|---:|---:|
| 2 | 1 | 479.1 → 460.1 | 208.0 → 237.0 | +0.2% | 6/12 |
| 2 | 16 | 415.4 → 396.4 | 190.1 → 212.9 | −3.2% | 7/12 |
| 0 | 1 | 479.1 → 460.1 | 200.1 → 191.3 | −4.3% | 27/48 |
| 0 | 16 | 415.4 → 396.4 | 178.2 → 168.1 | −5.7% | 35/48 |

Instructions fell in every pair. Cycle results varied enough that
the ratio of separate medians changed direction at depth 16 on CPU 2.
The extended AMD counters also show a tradeoff. At depth 16 on CPU 0,
the paired median of dispatch slots empty due to the front end fell
9.5%, while op cache misses rose 13.8%. These captures cannot isolate
the cause of a cycle change.

## Network and write controls

The [server counters](get-shared-control.json) ran on a host at
98.9% median CPU usage. These are changes in separate medians across
six rounds against `5318201`. Counts cover the main thread, which
owns storage in the four-CPU Double configuration.

| Workload | CPUs | Depth | Instructions before → after | Change | Cycle change |
|---|---:|---:|---:|---:|---:|
| GET | 1 | 1 | 625.4 → 607.4 | −2.9% | −0.5% |
| GET | 1 | 16 | 425.2 → 406.2 | −4.5% | −3.1% |
| SET | 1 | 16 | 475.2 → 476.2 | +0.2% | −1.1% |
| Shared MSET | 1 | 16 | 1,401.3 → 1,402.3 | +0.1% | +2.8% |
| Disjoint MSET | 4 | 16 | 1,412.4 → 1,415.2 | +0.2% | +4.3% |

The [MSET replay](mset-pair-replay.json) uses the same four stages as
the [owner study](mset-owner.md) with 16 rounds on CPU 2. The full
handler now takes one extra instruction, from 1,397.5 to 1,398.5.
The paired median cycle change was −0.2%, with lower cycles in
10/16 rounds. The increase seen over the network did not reproduce
in this test.

The [nine-round GET run](get-shared-timing.json) used one server
CPU at 88.4% median host utilization. The [Rolling run](get-shared-rolling.json)
used four server CPUs at 65.5% median host utilization. Rolling
used disjoint keys for MSET and a tenth match at rank 21 for
SINTERCARD LIMIT 10. Rates below are medians of within-round ratios.
The reference uses one Redis request thread for the single-thread
cases and Redis IO4 for Rolling.

| Workload | CPUs | Depth | Revised / baseline | Wins | Revised / Redis | Wins |
|---|---:|---:|---:|---:|---:|---:|
| GET | 1 | 1 | 1.031× | 5/9 | 1.199× | 8/9 |
| GET | 1 | 16 | 1.131× | 5/9 | 2.672× | 9/9 |
| GET | 4 | 16 | 0.931× | 2/6 | 2.702× | 6/6 |
| Disjoint MSET | 4 | 16 | 1.152× | 4/6 | 4.959× | 6/6 |
| SINTERCARD LIMIT 10 | 4 | 16 | 1.126× | 5/6 | 3.266× | 6/6 |

Four-core GET lost 6.9% to the baseline and the median worst-generator
p99 rose from 1.871 to 2.423 ms. A [twelve-round repeat](get-shared-repeat.json)
without Redis at 86.7% median host utilization reversed all three
directions. GET reached 1.186× the baseline (6/12 wins), disjoint
MSET 0.900× (3/12) and SINTERCARD 0.928× (3/12). The GET p99
medians were 1.819 ms before and 1.187 ms after. Scheduling varied
substantially across runs. The more reproducible benefit was fewer
instructions on the GET path.

For single-thread GET, the median of the worst generator p99 in
each trial was 1.463 ms at depth 1, above Redis at 1.263 ms. At
depth 16 it was 1.919 ms against 4.159 ms for Redis. Even when
throughput leads, latency merits a separate check. The four slower
depth 1 trials against the baseline averaged 219 ns more elapsed
time per command, including 155 ns more runnable wait. These results
do not establish a consistent end-to-end gain from the decoder.

## How much does hashing cost?

The [map probe](../tests/map-probe.patch) selects a borrowed byte slice,
hashes it using the map's own builder, or looks up an existing key via
`kv::get`. Each loop includes key selection and a compiler barrier.
Each [sample](lookup-stages.json) uses 1,048,576 operations on CPU 10.
Six rounds rotate the three modes and reverse case order. These are
median user instructions per operation, including process setup.

| Resident keys | Key bytes | Select | Select and hash | Full lookup |
|---:|---:|---:|---:|---:|
| 4 | 8 | 19.1 | 37.1 | 100.1 |
| 4 | 16 | 19.1 | 37.1 | 109.1 |
| 4 | 64 | 19.1 | 70.1 | 196.1 |
| 4 | 256 | 19.1 | 190.1 | 435.1 |
| 16 | 16 | 19.1 | 37.1 | 109.1 |
| 256 | 16 | 19.4 | 37.4 | 109.7 |

For 16 resident 16-byte keys, hashing adds roughly 18 instructions.
The remaining 72 include locating the slot, matching the key and
returning the value. Subtraction is approximate because the compiler
can optimize each loop differently. This read probe does not measure
the four mutable lookups inside MSET directly. It suggests limited
room for a faster hash alone on short keys. The 256-byte results
show why that estimate should stay specific to key length.

## Reproduction

Use the [build prerequisites](../README.md#run-locally), Bash, Linux perf
and distinct physical cores. The extended replay counters require an
AMD processor supporting the events in [card_probe.py](../tests/card_probe.py).
Omit `--frontend` for just user instructions and cycles.

The network runs use four loopback generators with 16 clients each,
10,000 preloaded keys with 64-byte values for random GET, and a
10% warmup. Single-thread budgets use CPU 10. Four-core runs add
CPUs 11, 8 and 9. The Redis reference is OSS 7.2.4 with persistence
disabled, using threaded reads in the four-core comparison. The
[parser method](parser.md#method) describes the write controls.
Timing and perf samples come from separate processes. These are
shared-host measurements. Other processes, including builds during
some runs, competed for CPU.

The following commands build the original, baseline, experimental
and revised servers with their corresponding replay binaries. Run
from the checkout containing this report.

```sh
set -euo pipefail
./build-redis.sh
mkdir -p build
rattle=$(realpath "${RATTLE_DIR:-../../rattle/rattle}")
bazel=${BAZEL:-"$rattle/build/bazel"}
if [[ ! -x "$bazel" ]]; then bazel=bazel; fi
pkg=$(mktemp -d build/replay_XXXXXXXX)
for label in 73e01ac 5318201 offsets shared
do
    case "$label" in
        73e01ac) rev=$label; server=before-mset-owner ;;
        5318201) rev=$label; server=mset-fast ;;
        offsets) rev=8debb94; server=pair-bulk ;;
        shared) rev=8debb94; server=get-shared ;;
    esac
    git archive "$rev" BUILD.bazel src proofs | tar -x -C "$pkg"
    if [[ "$label" == offsets ]]; then
        git apply --directory "$pkg" tests/pair-offsets.patch
    fi
    "$bazel" build --override_module="rattle=$rattle" "//$pkg:rattlekv"
    cp "bazel-bin/$pkg/rattlekv" "$pkg/$server"
    git apply --directory "$pkg" tests/get-probe.patch
    "$bazel" build --override_module="rattle=$rattle" "//$pkg:rattlekv"
    cp "bazel-bin/$pkg/rattlekv" "$pkg/$label"
done
python3 tests/card_probe.py --get --frontend --cpu 2 --rounds 12 \
    --builds "$pkg/73e01ac" "$pkg/5318201" "$pkg/offsets" "$pkg/shared" --output "$pkg/replay.json"
python3 tests/card_probe.py --get --frontend --cpu 0 --rounds 48 \
    --builds "$pkg/5318201" "$pkg/shared" --output "$pkg/replay-repeat.json"
for rev in 5318201 8debb94
do
    git archive "$rev" BUILD.bazel src proofs | tar -x -C "$pkg"
    git apply --directory "$pkg" tests/mset-probe.patch
    "$bazel" build --override_module="rattle=$rattle" "//$pkg:rattlekv"
    cp "bazel-bin/$pkg/rattlekv" "$pkg/mset-$rev"
done
python3 tests/mset_probe.py --cpu 2 --rounds 16 --builds "$pkg/mset-5318201" "$pkg/mset-8debb94" \
    --output "$pkg/mset.json"
python3 tests/map_probe.py --cpu 10 --lookup --output "$pkg/lookup.json"
cpus=(--server-cpus 10 11 8 9 --client-cpus 12 13 14 15)
initial=(--builds "$pkg/before-mset-owner" "$pkg/mset-fast")
python3 tests/recheck.py "${cpus[@]}" "${initial[@]}" --get --redis --rounds 12 --output "$pkg/original.json"
python3 tests/recheck.py "${cpus[@]}" "${initial[@]}" --get --cycles --rounds 8 --output "$pkg/original-cost.json"
for trial in pair-bulk get-shared
do
    options=("${cpus[@]}" --builds "$pkg/mset-fast" "$pkg/$trial")
    python3 tests/recheck.py "${options[@]}" --get --redis --rounds 9 --output "$pkg/$trial-timing.json"
    python3 tests/recheck.py "${options[@]}" --parser --cycles --output "$pkg/$trial-control.json"
    python3 tests/recheck.py "${options[@]}" --rolling --redis --output "$pkg/$trial-rolling.json"
done
python3 tests/recheck.py "${cpus[@]}" --builds "$pkg/mset-fast" "$pkg/get-shared" \
    --rolling --rounds 12 --output "$pkg/get-shared-repeat.json"
python3 tests/recheck.py "${cpus[@]}" --builds "$pkg/mset-fast" "$pkg/pair-bulk" \
    --get --cycles --output "$pkg/pair-bulk-cost.json"
```

To check the saved samples and print tables without rerunning servers,
use the following commands.

```sh
python3 tests/card_probe.py --output results/get-replay.json
python3 tests/card_probe.py --output results/get-replay-repeat.json
python3 tests/mset_probe.py --output results/mset-pair-replay.json
PYTHONPATH=tests python3 -c 'import json, map_probe; map_probe.summarize(json.load(open("results/lookup-stages.json")))'
for file in results/{mset-parse-timing,mset-parse-repeat,get-owner-*,pair-bulk-*,get-shared-*}.json
do
    python3 tests/recheck_report.py --matched "$file"
done
```
