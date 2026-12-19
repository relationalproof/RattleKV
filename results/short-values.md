# Storing short strings in the map

The [prototype](../tests/short-values.patch) saved about 4 MiB for
262,144 resident 16-byte strings. Its throughput gain depended on
the run. At 64 bytes, where both builds use vectors, it lost 16 of
20 paired trials across three series. We kept the layout used by
`faf7d73` (labeled `set-get` in the samples).

## Four-key MSET over random keys

Each rate is the median of six loopback runs in commands per second.
Each ratio is the median of six ratios calculated **within rounds**.
The three servers rotated starting positions. Both RattleKV builds
beat Redis 7.2.4 IO4 in every round at both widths.

| Value | Retained/s | Prototype/s | Redis/s | Retained / Redis | Prototype / Redis | Prototype / retained | Prototype wins vs retained |
|---|---:|---:|---:|---:|---:|---:|---:|
| [16 B](short-redis-16.json) | 1,306,933 | 1,363,968 | 374,821 | 3.503× | 3.483× | 1.000× | 3/6 |
| [64 B](short-redis-64.json) | 1,542,873 | 1,316,891 | 302,176 | 5.340× | 4.459× | 0.836× | 1/6 |

Four pinned generators each ran 16 clients at pipeline depth 16.
RattleKV used one owner and three I/O workers with two buffers.
Redis used four I/O threads including the main thread, threaded
reads and no persistence. Each sample issued 1,966,080 MSETs
after a 10% warmup. Every writer and argument position had a
distinct prefix and 16,384 possible random suffixes. Keys were
16 bytes. All values started as placeholders of the measured
width. After timing, MGET checked every key for its expected
writer and position. See the [workload](../tests/shard_writes.py).

The repeat alternated the same two RattleKV binaries on a second
CPU group for eight rounds. Host utilization fell from 41.7% and
37.0% in the first series to 13.2% and 13.7% respectively. Both
placement and load changed, so these runs cannot isolate either
effect. The p99 columns show the median of each sample's worst
generator p99, in ms, with the retained build first.

| Value | Retained/s | Prototype/s | Prototype / retained | Wins | First series p99 | Repeat p99 |
|---|---:|---:|---:|---:|---:|---:|
| [16 B](short-repeat-16.json) | 3,159,725 | 3,689,995 | 1.134× | 8/8 | 1.995 → 2.115 | 0.623 → 0.515 |
| [64 B](short-repeat-64.json) | 2,540,125 | 2,364,674 | 0.942× | 1/8 | 1.703 → 2.091 | 0.759 → 0.835 |

## Memory and owner CPU

The harness reads `Anonymous` in Linux `/proc/<pid>/smaps_rollup`
before seeding and after verification, outside the timed section.
This includes allocator and server buffers. The table gives median
anonymous resident memory in MiB in the Redis comparison. Growth
subtracts each server's own initial reading before taking the median.

| Value | Retained | Prototype | Redis | Retained growth | Prototype growth | Redis growth |
|---|---:|---:|---:|---:|---:|---:|
| 16 B | 39.25 | 35.26 | 36.54 | 38.86 | 34.88 | 34.76 |
| 64 B | 51.59 | 51.59 | 60.99 | 51.20 | 51.20 | 59.22 |

The paired 16-byte savings were 3.98 MiB in both timing series,
about 16 bytes per resident key. Redis started with a larger
footprint and grew by about the same amount as the prototype.
At 64 bytes the paired difference stayed below 0.03 MiB at the
median in each series.

Separate six-round runs measured median user events per command
on the owner. See [counter definitions and hardware](mset-cache.md#owner-counters).

| Value | Build | Instructions | Cycles | L1 misses | L2 accesses | L2 misses |
|---|---|---:|---:|---:|---:|---:|
| [16 B](short-cache-16.json) | Retained | 1,400.6 | 3,264.9 | 21.734 | 24.270 | 17.344 |
| 16 B | Prototype | 1,529.7 | 2,920.5 | 21.515 | 23.927 | 16.629 |
| [64 B](short-cache-64.json) | Retained | 1,400.7 | 2,439.1 | 27.677 | 29.568 | 19.858 |
| 64 B | Prototype | 1,410.6 | 2,738.1 | 27.716 | 29.617 | 19.931 |

At 16 bytes the prototype executed more instructions but used fewer
cycles in all six pairs. At 64 bytes the median cycle count grew
12.3% while L2 misses changed by only 0.4%. In the seven slower
64-byte repeat pairs the mean increase of 27.8 ns per command
matched the increase in owner CPU time to the displayed precision.
The generated MSET loop inlines the length comparison against 23
and skips the packing code for longer values before calling `kv::put`.
The measurements do not establish how much of the slowdown comes
from this branch, the extra enum variant or the changed code layout.

## Bypassing the length check

The [control run](short-direct-64.json) rotated three binaries on the
second CPU group. The third build (`direct-put`) keeps the new variant
and restores one call in `Store::put`. Plain SET and MSET go straight
to `kv::put` there. All three binaries therefore store the 64-byte
values as vectors. The control passed the two-buffer dispatch suite.

The prototype achieved 0.951× retained throughput and won 2/6 pairs.
Direct calls reached 1.052× retained and 1.081× prototype throughput,
winning just 3/6 pairs against each. Median host utilization was
48.6%. A [fixed-input replay](short-replay.md) later reproduced the
extra cycles in full dispatch on two CPUs. Skipping the comparison
alone did not resolve the regression.

## Representation and checks

Plain SET and MSET can store up to 23 payload bytes in a 24-byte
array with the final byte holding the length. Reads borrow the
payload directly. Keys and hash fields retain their original
representation. SETEX and PSETEX still use vectors. Existing short
strings expand into vectors for swaps, range updates, appends and
integer changes. Even a rejected SET NX GET or invalid integer
update can change the representation while preserving bytes and
expiry. This limits savings on mixed workloads.

The AnTT contract for `put_short` covers storing the supplied array
and preserving other keys. The original `put` contract covers the
transition back to a vector. Three negative tests check a corrupt
replacement, a missing insertion and a skipped conversion. Packing
and decoding in the Rust dialect are outside these contracts.

The prototype passed 44,773 differential replies against Redis plus
the [binary and boundary checks](../tests/check.py) in five modes.
These covered single-threaded, two-buffer dispatch, rolling buffers,
balanced I/O parsing with adaptive buffers and four sharded workers.

## Reproduction

Run from revision `efad22b` with Bash and the
[build prerequisites](../README.md#run-locally) to reproduce the
original write path. The timing comparisons need Linux with access
to the server's smaps. The cache runs additionally need perf
permissions and the AMD events described above. Adjust CPU IDs to
use separate physical cores on the local host.

```sh
set -euo pipefail
./build-redis.sh
./build.sh
mkdir -p build
pkg=$(mktemp -d build/short_XXXXXXXX)
cp bazel-bin/rattlekv "$pkg/set-get"
git archive faf7d73 BUILD.bazel src proofs | tar -x -C "$pkg"
git apply --directory "$pkg" tests/short-values.patch
rattle=$(realpath "${RATTLE_DIR:-../../rattle/rattle}")
bazel=${BAZEL:-"$rattle/build/bazel"}
if [[ ! -x "$bazel" ]]; then bazel=bazel; fi
"$bazel" build --override_module="rattle=$rattle" "//$pkg:rattlekv"
cp "bazel-bin/$pkg/rattlekv" "$pkg/short-values"
python3 tests/proofs.py --short-values
check=(python3 tests/check.py --baseline "$pkg/short-values")
"${check[@]}" --dispatch 4 --buffers 2
"${check[@]}"
"${check[@]}" --dispatch 4 --buffers rolling
"${check[@]}" --dispatch 4 --parse io --accept balanced --buffers adaptive
"${check[@]}" --workers 4
run=(python3 tests/recheck.py --builds "$pkg/set-get" "$pkg/short-values" --spread)
for metric in redis cache
do
    for width in 16 64
    do
        "${run[@]}" --server-cpus 2 3 0 1 --client-cpus 4 5 6 7 --rounds 6 \
            --"$metric" --value-bytes "$width" --output "$pkg/$metric-$width.json"
    done
done
for width in 64 16
do
    "${run[@]}" --server-cpus 10 11 8 9 --client-cpus 12 13 14 15 --rounds 8 \
        --value-bytes "$width" --output "$pkg/repeat-$width.json"
done
control=$(mktemp -d build/direct_XXXXXXXX)
git archive faf7d73 BUILD.bazel src proofs | tar -x -C "$control"
git apply --directory "$control" tests/short-values.patch
git show faf7d73:src/expiry.rt >"$control/src/expiry.rt"
"$bazel" build --override_module="rattle=$rattle" "//$control:rattlekv"
cp "bazel-bin/$control/rattlekv" "$pkg/direct-put"
python3 tests/check.py --baseline "$pkg/direct-put" --dispatch 4 --buffers 2
python3 tests/recheck.py --builds "$pkg/set-get" "$pkg/short-values" "$pkg/direct-put" \
    --spread --value-bytes 64 --server-cpus 10 11 8 9 --client-cpus 12 13 14 15 \
    --rounds 6 --output "$pkg/direct-64.json"
```

Validate the saved measurements without starting a server.

```sh
for file in results/short-{redis,cache,repeat}-{16,64}.json results/short-direct-64.json
do
    python3 tests/recheck_report.py --matched "$file"
done
```
