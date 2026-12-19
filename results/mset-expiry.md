# MSET and the empty deadline index

## Did the previous regression reproduce?

[The SET GET controls](set-get.md) found that four-core disjoint MSET
used 8.1% more main-thread user cycles per command. The new build
lost all six comparisons with the preceding version. Two repeats
with the **same binaries** reversed that result. Their SHA-256
digests match the [original samples](set-get-parser.json).

| Run | Median host busy | Before | After | Change | Lower cycles |
|---|---:|---:|---:|---:|---:|
| Original | 99.3% | 587.9 | 635.5 | +8.1% | 0/6 |
| [Repeat A](mset-repeat-a.json) | 98.9% | 616.1 | 600.5 | −2.5% | 5/8 |
| [Repeat B](mset-repeat-b.json) | 74.1% | 471.7 | 454.5 | −3.7% | 5/8 |

Changes here compare separate medians. Before is `97ef1c7` and after
is `f031855`. In the two repeats, median main-thread instruction
counts differed by at most 0.2%. The x86-64 disassemblies of MSET,
`kv::put` and `Store::persist` matched after ignoring addresses and
RIP-relative displacements. Other code, including command dispatch,
did change. CPU placement, scheduling and code layout remain possible
contributors. The original cycle increase has no confirmed cause.

## Avoiding an unnecessary call per key

Both builds called `Store::persist` once per key, even when the
deadline map was empty. The compiled function saved registers and
reserved stack space before testing the map. In `52c083e`,
[Store::persist](../src/expiry.rt) keeps just the empty check and
calls a separate helper to remove a deadline from both indexes.
The compiler now branches around that call inside the MSET loop.
The [Redis tests](../tests/check.py) check duplicate keys, mixed
deadlines, malformed commands, failed MSETNX and repeated PERSIST.

The [four-stage replay](expiry-replay.json) on CPU 2 runs 1,048,576
commands per trial, subtracting a 64-command setup run. The first
three stages cover parsing, lookup and overwrite. Their median user
instruction counts stayed at 527.9, 998.7 and 1,111.7 respectively.
The full handler dropped from 1,401.5 to 1,337.5 in the comparison
of medians. It used fewer instructions in all 16 pairs. The median
paired cycle change was −3.7%, with 10 wins.

## Network counters

The remaining comparisons use `f031855` as the previous build and
`52c083e` as the candidate. The table covers the main thread on
four-core disjoint MSET. Percentages compare the medians of the
two builds or the median of within-round ratios as labeled.

| Run | Instructions before → after | Fewer instructions | Cycles by medians | Cycles paired | Fewer cycles |
|---|---:|---:|---:|---:|---:|
| [A](expiry-cost-a.json) | 1,406.8 → 1,343.5 | 8/8 | +0.7% | −4.1% | 5/8 |
| [B](expiry-cost-b.json) | 1,410.3 → 1,349.5 | 8/8 | +1.8% | −3.7% | 5/8 |
| [B with one deadline](expiry-populated.json) | 1,887.5 → 1,898.7 | 0/8 | +1.9% | +3.2% | 2/8 |

The last run seeds a separate key with an absolute deadline and
checks it after each sample. The measured keys have no deadlines.
Just one unrelated timer in the same store disables the shortcut.
The new build then uses 0.6% more instructions on disjoint MSET.
This is a tradeoff for workloads that use expiration.

In the [plain controls](expiry-parser.json), single-thread SET used
3.9% fewer instructions at depth 16. GET was flat at depth 16 and
rose 1.0% at depth 1. In the [option checks](expiry-options.json),
GETSET, SET GET and SET XX GET saved about 12 instructions each.
SET NX GET on existing keys skipped the write in both versions.
SET KEEPTTL rose by about two instructions.

## Throughput against Redis 7.2.4

Four loopback generators each run 16 clients at pipeline depth 16.
Each MSET writes four 16-byte keys with 64-byte values. The shared
case uses the same keys across generators. The disjoint case uses
16 distinct keys. Each generator writes its own byte pattern. The
[runner](../tests/shard_writes.py) resets the keys after warmup and
checks all final values. The one-CPU tests use single-thread servers.
On four CPUs, RattleKV uses one owner and three I/O threads with two
buffers. Redis uses four I/O threads including its main thread, with
threaded reads enabled. Persistence is disabled.

The [A](expiry-timing-a.json) and [B](expiry-timing-b.json) runs
use 640,000 commands per sample after 10% warmup. The table shows
median paired throughput ratios. The candidate beat Redis in all
six rounds for every row on both CPU groups.

| MSET | CPUs | A vs previous | A vs Redis | B vs previous | B vs Redis |
|---|---:|---:|---:|---:|---:|
| Shared | 1 | 1.034× | 3.119× | 1.007× | 3.392× |
| Disjoint | 1 | 1.009× | 3.407× | 1.054× | 3.480× |
| Shared | 4 | 1.083× | 7.741× | 1.013× | 4.709× |
| Disjoint | 4 | 1.157× | 7.465× | 0.786× | 4.695× |

Median host utilization reached 44.4% on A and 90.3% on B.
In the four slower disjoint pairs on B, the candidate took an extra
52.9 ns per command on average. The main thread used 7.2 ns more CPU
and spent 30.4 ns longer waiting to run. The remaining 15.3 ns
includes time asleep and client startup. On A, the four faster pairs
saved 47.6 ns, including 21.4 ns less runnable wait. These are
elapsed-time components. Waiting off CPU does not directly add
user cycles to the perf count.

## Decision after longer trials

The two short tests disagreed on the throughput of four-core disjoint
MSET. Increasing the sample size fivefold to 3.2 million commands gave
the following results for the same workload. Each comparison rotates
the previous build, the candidate and Redis IO4 for nine rounds.

| CPU group | Host busy | Candidate vs previous | Wins | Candidate vs Redis IO4 | Wins |
|---|---:|---:|---:|---:|---:|
| [A](expiry-long-a.json) | 34.7% | 0.927× | 3/9 | 8.443× | 9/9 |
| [B](expiry-long.json) | 29.0% | 0.924× | 3/9 | 6.246× | 9/9 |

In the six slower pairs on B, only 0.3 ns of the 10.8 ns average
increase came from runnable wait. Main-thread CPU time increased by
8.1 ns. A separate [four-round control](expiry-parser.json) also saw
a 20.0% increase in median owner cycles on disjoint MSET, with four
losses. We reverted the candidate in `bc213f7` because the longer
runs both lost throughput and populated deadline indexes required
more work. The default server retains the implementation in `f031855`.

## Long tests of the retained server

We repeated the comparison between `97ef1c7` and the retained
`f031855` with 3.2 million disjoint commands per sample. The counter
runs have eight rounds each and the Redis comparisons have six.
Each ratio below is the median of within-round ratios. Cycle wins
mean lower main-thread user cycles. Throughput wins mean a higher rate.

| CPU group | Cycles vs 97ef1c7 | Wins | Rate vs 97ef1c7 | Wins | Rate vs Redis IO4 | Wins |
|---|---:|---:|---:|---:|---:|---:|
| A | [+1.4%](mset-original-cycles-a.json) | 4/8 | 1.125× | 5/6 | [5.472×](mset-original-redis-a.json) | 6/6 |
| B | [+1.0%](mset-original-cycles-b.json) | 4/8 | 1.004× | 3/6 | [6.450×](mset-original-redis-b.json) | 6/6 |

By separate medians the cycle changes were +2.8% and +1.5%.
The retained build handled 8.58 and 11.02 million commands per
second at the median. Host utilization during the timing runs was
71.0% and 42.7% respectively. The lead over Redis applies to this
four-key workload with resident keys, pipelining and threaded I/O.
The measurements provide little evidence for a consistent throughput
change between the two RattleKV builds.

## Reproduction

Use Bash, the [build prerequisites](../README.md#run-locally), user
perf counters and eight distinct physical cores. Adjust CPU numbers
for the local topology. The commands use the original build names.
Builds run in a disposable Bazel package. Paths can affect binary
hashes. Each JSON file records the binaries used for its run.

```sh
set -euo pipefail
./build-redis.sh
mkdir -p build
rattle=$(realpath "${RATTLE_DIR:-../../rattle/rattle}")
bazel=${BAZEL:-"$rattle/build/bazel"}
if [[ ! -x "$bazel" ]]; then bazel=bazel; fi
pkg=$(mktemp -d build/mset_expiry_XXXXXXXX)
for rev in 97ef1c7 f031855 52c083e
do
    case "$rev" in
        97ef1c7) name=direct-keep ;;
        f031855) name=set-get ;;
        52c083e) name=expiry-inline ;;
    esac
    git archive "$rev" BUILD.bazel src proofs | tar -x -C "$pkg"
    "$bazel" build --override_module="rattle=$rattle" "//$pkg:rattlekv"
    cp "bazel-bin/$pkg/rattlekv" "$pkg/$name"
    if [[ "$rev" != 97ef1c7 ]]; then
        git apply --directory "$pkg" tests/mset-probe.patch
        "$bazel" build --override_module="rattle=$rattle" "//$pkg:rattlekv"
        cp "bazel-bin/$pkg/rattlekv" "$pkg/$rev"
    fi
done
python3 tests/mset_probe.py --cpu 2 --rounds 16 \
    --builds "$pkg/f031855" "$pkg/52c083e" --output "$pkg/replay.json"
original=(--builds "$pkg/direct-keep" "$pkg/set-get")
trial=(--builds "$pkg/set-get" "$pkg/expiry-inline")
for group in a b
do
    cpus=(--server-cpus 10 11 8 9 --client-cpus 12 13 14 15)
    if [[ "$group" == b ]]; then cpus=(--server-cpus 2 3 0 1 --client-cpus 4 5 6 7); fi
    run=(python3 tests/recheck.py "${cpus[@]}")
    "${run[@]}" "${original[@]}" --mset --cycles --rounds 8 --output "$pkg/repeat-$group.json"
    "${run[@]}" "${original[@]}" --long-split --cycles --rounds 8 --output "$pkg/original-cost-$group.json"
    "${run[@]}" "${original[@]}" --long-split --redis --rounds 6 --output "$pkg/original-timing-$group.json"
    "${run[@]}" "${trial[@]}" --mset --cycles --rounds 8 --output "$pkg/cost-$group.json"
    "${run[@]}" "${trial[@]}" --mset --redis --rounds 6 --output "$pkg/timing-$group.json"
    "${run[@]}" "${trial[@]}" --long-split --redis --rounds 9 --output "$pkg/long-$group.json"
done
"${run[@]}" "${trial[@]}" --mset --background-ttl --cycles --rounds 8 --output "$pkg/populated.json"
for workload in parser options
do
    "${run[@]}" "${trial[@]}" --"$workload" --cycles --rounds 4 --output "$pkg/$workload.json"
done
```

Verify all samples and print the tables from the archived reports.

```sh
python3 tests/mset_probe.py --output results/expiry-replay.json
for file in results/mset-repeat-{a,b}.json results/mset-original-{cycles,redis}-{a,b}.json \
    results/expiry-{cost-a,cost-b,timing-a,timing-b,populated,options,parser,long,long-a}.json
do
    python3 tests/recheck_report.py --matched "$file"
done
```
