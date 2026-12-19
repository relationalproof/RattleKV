# Four-key MSET and the data cache

The retained server (`238a5fd`, labeled `set-get`) beat Redis 7.2.4
with threaded reads in all 12 matched trials. Its advantage held
when the working set grew to 262,144 keys, but absolute throughput
fell substantially. The [inline experiment](../tests/inline-put.patch)
saved about 31 instructions per request without reducing the large
working set's cache misses enough to show a throughput gain.
We kept the server unchanged.

## Loopback results

Four generators each ran 16 clients at pipeline depth 16. Each MSET
wrote four 16-byte keys with 64-byte values. All keys were resident.
RattleKV used one store owner and three I/O workers with two buffers.
Redis ran with four I/O threads including the main thread, threaded
reads enabled and persistence disabled. Each workload had six rounds.
The three servers rotated their starting positions.

| Keys | Commands per sample | RattleKV/s | Redis IO4/s | RattleKV vs Redis IO4 | Inline vs RattleKV |
|---|---:|---:|---:|---:|---:|
| [16 fixed](mset-cache-small.json) | 3,200,000 | 3,809,682 | 617,107 | 6.782× | 0.955× |
| [262,144 random](mset-cache-spread.json) | 1,966,080 | 891,068 | 156,772 | 6.208× | 0.991× |

Rates are medians. Ratios are medians of within-round ratios.
The candidate won 3/6 pairs against the retained server on each
workload. Its median worst-generator p99 rose from 2.227 to 2.415 ms
on fixed keys and from 3.215 to 3.415 ms on random keys. Median
host utilization was 95.4% and 87.0% respectively. Scheduling and
other activity on this shared host limit conclusions about small
performance differences.

The [random workload](../tests/shard_writes.py) assigns each of the
four writers and each of its four argument positions a separate
prefix. Redis benchmark fills a 12-digit suffix from 16,384 choices
per prefix. All keys start with a placeholder value that the 10%
warmup preserves. Each position writes a distinct pattern during
measurement. An MGET sweep verifies every key afterward. This also
catches missed keys and writes to the wrong prefix. The fixed and
random runs differ in key generation, access pattern and duration.
The [in-process replay](#in-process-replay) removes the client and
network to examine costs separately.

## Owner counters

Separate six-round runs used Linux perf on the server threads.
The table shows median user events per command on the store owner.

| Workload | Build | Instructions | Cycles | L1 misses | L2 accesses | L2 misses |
|---|---|---:|---:|---:|---:|---:|
| [Fixed](mset-cache-small-cost.json) | Retained | 1,418.6 | 612.0 | 7.846 | 7.379 | 1.898 |
| Fixed | Inline | 1,388.2 | 611.5 | 7.807 | 7.456 | 1.904 |
| [Random](mset-cache-spread-cost.json) | Retained | 1,401.0 | 5,001.1 | 28.555 | 31.773 | 24.115 |
| Random | Inline | 1,370.1 | 4,714.1 | 28.533 | 31.221 | 24.093 |

The retained build executed slightly fewer instructions on random
keys, yet used 8.2× the cycles and recorded 12.7× the L2 misses.
Inlining reduced median cycles on random keys by 5.7% and won 4/6
cycle pairs. L2 misses barely moved. The trial binaries use the
same map, hash function and overwrite logic.

These counters are specific to the AMD Ryzen AI Max+ 395 host.
L1 uses the perf event `L1-dcache-load-misses`. L2 misses are
`l2_cache_req_stat.dc_access_in_l2` minus
`l2_cache_req_stat.dc_hit_in_l2` within each sample. The two levels
count different events. An L2 miss can still hit another cache.
These measurements cannot directly quantify time waiting for DRAM.

## In-process replay

The [probe](../tests/mset-probe.patch) builds 16-command pipelines
with four 16-byte keys and four 64-byte values per command. One
sweep visits every key exactly once with stride 7,919 modulo the
key count. Both map and frame buffers grow with the key count.
The parse-only stage reads the same stream without accessing the
map. Lookup also obtains four mutable string references. Overwrite
adds the copies. Full dispatch uses the actual command handler.
The first three stages use a separate implementation with compiler
barriers, so differences between stages are estimates.

Each sample warms one sweep, checks the initial replies, then
blocks while perf attaches. It runs 262,144 commands on CPU 2,
blocks for counter removal, then checks every final value. The
[eight-round run](mset-cache-replay.json) rotates the starting stage
and reverses size order on alternate rounds. The table shows median
user cycles per command and the full handler's L2 misses.

| Keys | Parse | Lookup | Overwrite | Full | Full L2 misses |
|---:|---:|---:|---:|---:|---:|
| 64 | 146 | 279 | 320 | 421 | 0.042 |
| 1,024 | 149 | 310 | 359 | 461 | 0.176 |
| 16,384 | 165 | 742 | 2,194 | 3,672 | 17.766 |
| 262,144 | 470 | 4,371 | 5,412 | 6,294 | 27.172 |

At the largest size the parser alone recorded 1.609 L2 misses,
lookup recorded 17.818 and overwrite recorded 25.146. This makes
the map and string access patterns worth investigating. Full
dispatch used roughly 1,396 instructions at every size.

The [paired replay](mset-cache-inline.json) compared the two full
handlers on the same CPU. Inlining saved 31 instructions per command
at every size. At 262,144 keys the median paired cycle change was
−4.1% with 5/8 wins, though the separate cycle medians rose from
5,800 to 5,913. The median paired change in L2 misses was −0.4%.

## Changing only the access order

In a [single-binary comparison](mset-cache-order.json), the probe
inserted keys in increasing numeric order and then wrote the same
set of key/value pairs in one of two orders. The first visits keys
with stride 7,919. The second visits them in insertion order. Both
use the full handler. The number of commands, frame sizes, warmup,
key coverage and final contents are the same. Order alternates
within each pair across eight rounds.

| Keys | Paired cycle change | Fewer cycles | Paired L2 miss change | Fewer L2 misses |
|---:|---:|---:|---:|---:|
| 64 | +0.9% | 4/8 | −33.6% | 7/8 |
| 1,024 | −2.2% | 6/8 | −24.4% | 5/8 |
| 16,384 | −52.7% | 7/8 | −47.2% | 8/8 |
| 262,144 | −29.9% | 8/8 | −39.5% | 8/8 |

At 64 keys the absolute L2 counts were tiny, 0.034 and 0.022
misses per command. At 262,144 keys the two medians were 27.540
and 16.446. Both orders executed about 1,396 instructions per
command. This points to locality as a useful target for storage
experiments. The test changes the input sequence and cannot
identify the individual allocations responsible. The server still
processes commands and duplicate keys in their original order.

## Reproduction

Use the [build prerequisites](../README.md#run-locally), Bash, Linux
perf permissions and the AMD events above. The network runs pin
server threads to CPUs 2, 3, 0 and 1, and generators to 4–7. Adjust
these IDs for separate physical cores on the local machine. Timing
runs can be repeated without hardware counters.

```sh
set -euo pipefail
./build-redis.sh
./build.sh
mkdir -p build
pkg=$(mktemp -d build/mset_cache_XXXXXXXX)
cp bazel-bin/rattlekv "$pkg/set-get"
rattle=$(realpath "${RATTLE_DIR:-../../rattle/rattle}")
bazel=${BAZEL:-"$rattle/build/bazel"}
if [[ ! -x "$bazel" ]]; then bazel=bazel; fi
for name in cache-probe inline-put cache-inline cache-order
do
    git archive 238a5fd BUILD.bazel src proofs | tar -x -C "$pkg"
    if [[ $name == inline-put || $name == cache-inline ]]; then
        git apply --directory "$pkg" tests/inline-put.patch
    fi
    if [[ $name == cache-order ]]; then
        git apply --directory "$pkg" tests/mset-probe.patch
    elif [[ $name != inline-put ]]; then
        git show ccf970b:tests/mset-probe.patch | git apply --directory "$pkg"
    fi
    "$bazel" build --override_module="rattle=$rattle" "//$pkg:rattlekv"
    cp "bazel-bin/$pkg/rattlekv" "$pkg/$name"
done
python3 tests/mset_cache.py --cpu 2 --binary "$pkg/cache-probe" --output "$pkg/stages.json"
python3 tests/mset_cache.py --cpu 2 --compare "$pkg/cache-probe" "$pkg/cache-inline" --output "$pkg/pair.json"
python3 tests/mset_cache.py --cpu 2 --locality "$pkg/cache-order" --output "$pkg/order.json"
run=(python3 tests/recheck.py --server-cpus 2 3 0 1 --client-cpus 4 5 6 7
     --builds "$pkg/set-get" "$pkg/inline-put" --rounds 6)
for metric in redis cache
do
    "${run[@]}" --"$metric" --long-split --output "$pkg/small-$metric.json"
    "${run[@]}" --"$metric" --spread --output "$pkg/spread-$metric.json"
done
```

Verify and summarize the saved samples without running servers.

```sh
for file in results/mset-cache-{replay,inline,order}.json
do
    python3 tests/mset_cache.py --output "$file"
done
for file in results/mset-cache-{small,spread}{,-cost}.json
do
    python3 tests/recheck_report.py --matched "$file"
done
```
