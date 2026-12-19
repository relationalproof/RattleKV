# Faster string overwrites in four-key MSET

The [store](../src/kv.rt) now checks for `Value::Bytes` once after a
successful lookup. An existing vector still goes through `overwrite`,
which reuses capacity when appropriate. Every other resident type
gets a new byte vector. Missing keys follow the original insertion
path. The AnTT postconditions for the written value and every other
key are unchanged.

The [two release comparisons](#servers-built-without-the-replay-probe)
showed 5.7% and 6.3% higher aggregate throughput than the previous
server. The new build beat Redis IO4 in all nine rounds on this
workload. We adopted the simpler branch for the normal vector layout
and kept the short-string layout experimental.

## Fixed-input MSET replay

The [driver](../tests/short_replay.py) compares the original and new
write paths in two layouts. **Retained** and **first** use the normal
vector layout. **Packed** and **packed-first** use the experimental
[short-string layout](short-values.md). At the tested width of 64
bytes all four store vectors. The prototype's 23-byte cutoff has no
effect on the stored payload in this experiment.

Each CPU ran eight rounds of full dispatch with each build in each
position twice. Every ordered pair of builds also occurred twice as
neighbors within a round at each size. Each sample replayed 131,072
four-key MSETs at pipeline depth 16 on a single thread. A full warmup
sweep preceded measurement and a final sweep checked all values.
The [replay method](short-replay.md#method) describes the fixed key
order, barriers and limitations of repeated identical writes.

The table shows median user cycles per command. Change is the median
of within-round changes for the new path relative to its own layout's
original path. Wins count samples with fewer cycles.

| CPU | Keys | Layout | Original | New | Change | Wins |
|---|---:|---|---:|---:|---:|---:|
| [10](bytes-first-10.json) | 64 | Vector | 427 | 391 | −8.9% | 8/8 |
| 10 | 262,144 | Vector | 6,173 | 5,653 | −9.3% | 7/8 |
| 10 | 64 | Packed | 427 | 436 | +3.0% | 2/8 |
| 10 | 262,144 | Packed | 6,454 | 5,853 | −2.0% | 6/8 |
| [2](bytes-first-2.json) | 64 | Vector | 427 | 394 | −6.4% | 7/8 |
| 2 | 262,144 | Vector | 6,181 | 5,795 | −6.5% | 7/8 |
| 2 | 64 | Packed | 428 | 438 | +2.8% | 2/8 |
| 2 | 262,144 | Packed | 6,262 | 5,992 | −3.5% | 6/8 |

The vector build used fewer cycles in 29 of 32 pairs. The packed
layout improved on the large set but regressed on the small set.
It remains a separate experiment. Among large-set samples the
median share of runnable delay in execution plus queue time was
11.9% on CPU 10 and 7.4% on CPU 2. User cycle counters exclude
runnable delay but still reflect contention on a shared host.

## What the compiler changed

The previous `kv::put` checked an existing vector's tag with two
comparisons and two conditional jumps. The new function compares
the tag directly with zero and uses one conditional jump. The
optimizer also inlined the new function into MSET in the vector
build. The packed build still calls it. The table refers to the
measured replay executables.

| Build | MSET code bytes | Calls kv::put from MSET | User instructions per large-set command |
|---|---:|---|---:|
| Retained | 1,216 | Yes | 1,396 |
| First | 1,627 | No | 1,350 |
| Packed | 1,540 | Yes | 1,406 |
| Packed-first | 1,540 | Yes | 1,394 |

That amounts to 46 fewer instructions per command in the normal
layout and 12 fewer in the prototype. The change affects branch
count, inlining and code placement together. The comparison that
crossed a 16-byte boundary in the [unused variant experiment](unused-short.md)
is gone. These measurements cannot tell us how much each individual
change contributed.

## Random MSET against Redis

The [loopback comparison](bytes-first-redis.json) ran the same four
binaries in ordinary server mode alongside Redis 7.2.4. The replay
entry point remained linked and inactive. Five rounds rotated each
server through every position once. Each had four CPUs. RattleKV
used one owner and three I/O workers with two buffers. Redis used
four I/O threads with threaded reads enabled and persistence off.

Four generators each ran 16 clients at pipeline depth 16. Every
sample overwrote 262,144 resident keys using 1,966,080 MSETs with
four 16-byte keys and 64-byte values per command. The
[random workload](short-values.md#four-key-mset-over-random-keys)
checks every key after the timed interval.

| Build | Commands/s | Paired vs Redis | Paired vs own original | Worst generator p99 |
|---|---:|---:|---:|---:|
| Retained | 431,132 | 6.615× | — | 8.375 ms |
| First | 498,687 | 8.272× | 1.139× | 7.383 ms |
| Packed | 568,547 | 8.135× | — | 6.119 ms |
| Packed-first | 635,000 | 7.893× | 1.064× | 5.743 ms |
| Redis IO4 | 70,683 | — | — | 53.183 ms |

Each rate and p99 is a median. Ratios use within-round pairs and
can rank the builds differently from their separate median rates.
All four RattleKV builds beat Redis in all five rounds. First beat
retained in four pairs and packed-first beat packed in three.

**Median host utilization was 98.8%.** In the four wins for first,
mean wall time fell by 412.9 ns per command. Owner execution fell
by 111.8 ns and runnable wait fell by 287.9 ns. In the loss, owner
execution still fell by 37.6 ns but runnable wait rose by 356.5 ns.
The owner used 7.0% less CPU time at the paired median. The magnitude
of the measured throughput gain depends on scheduling.

## Servers built without the replay probe

The production build also inlined the new `kv::put` into MSET.
A [six-round counter run](bytes-first-release.json) alternated the
old and new builds on the random loopback workload. The table
compares owner metrics per command. The change column uses the
median of paired ratios. Wins count lower measurements.

| Owner metric | Old median | New median | Paired change | Wins |
|---|---:|---:|---:|---:|
| User instructions | 1,401.2 | 1,355.2 | −3.3% | 6/6 |
| User cycles | 4,675.9 | 4,660.4 | −1.9% | 3/6 |
| CPU time in ns | 1,020.0 | 1,017.0 | −3.2% | 4/6 |

The instruction saving carried over. The cycle advantage was less
consistent than in the fixed-input replay. Single-round cycle changes
ranged from −16.5% to +32.9%. Median host utilization was 81.4%.

We repeated the same random workload without counters against
Redis IO4. The [three-round run](bytes-first-release-redis.json)
used CPUs 2, 3, 0 and 1 with clients on 4–7. Host utilization had
fallen to 20.0%. The new server won all three throughput pairs.
The paired median was +6.7% against the previous server and
5.459× Redis. Median rates were 1,973,464, 2,004,557 and 368,798
commands/s for old, new and Redis. The ratio of separate medians
is +1.6%. Owner CPU time fell by 6.3% at the paired median.
Worst-generator p99 improved in only one of the three pairs.

A [six-round repeat](bytes-first-repeat.json) on CPUs 10, 11, 8
and 9 with generators on 12–15 saw 21.9% host utilization. The
new build beat the previous one in five rounds. Paired throughput
rose by 18.3% and reached 5.646× Redis. The first round was a large
loss at 1.41 million commands/s against 2.19 million for the old
server. Owner execution accounted for 249.8 ns of the 251.7 ns
increase per command. We kept this sample. The cause is unresolved.

The table uses **total completed commands divided by total timed
seconds** per server in each series. This includes every slow round
at its full duration. It gives a more conservative estimate than the
paired median in the six-round repeat.

| Rounds | Old/s | New/s | Redis IO4/s | New vs old | New / Redis |
|---:|---:|---:|---:|---:|---:|
| 3 | 1,910,535 | 2,031,789 | 368,553 | +6.3% | 5.51× |
| 6 | 2,077,811 | 2,196,020 | 414,233 | +5.7% | 5.30× |

## Verification and reproduction

The default server and four additional configurations passed all
44,773 seeded RESP2 comparisons with Redis 7.2.4 and the separate
boundary and integration tests. The additional modes were two-buffer
dispatch, rolling dispatch, balanced I/O parsing with adaptive
buffers and four sharded workers.

The [differential suite](../tests/check.py) covers replacements
of hashes, sets, lists and short and long strings with binary payloads
of 0, 23, 24, 64 and 256 bytes. It checks rejected NX writes,
KEEPTTL, expiry removal by MSET, same-length rewrites and unrelated
keys. The [proof checks](../tests/proofs.py) deliberately clear a
resident vector or skip replacement of a hash or a packed string.
Each case requires a failed proof for `kv.put` specifically.

Use the [build prerequisites](../README.md#run-locally), Bash,
Linux and the [AMD perf events](mset-cache.md#owner-counters).
Adjust CPU numbers to use separate physical cores. The two original
replay binaries were reused from the [earlier experiment](short-replay.md).
Their sources, proofs, build definition and probe patches had not
changed at `efad22b`. The retained executable without a probe is
labeled `set-get` in the release comparison.

```sh
set -euo pipefail
./build-redis.sh
./build.sh
mkdir -p build
pkg=$(mktemp -d build/bytes_XXXXXXXX)
rattle=$(realpath "${RATTLE_DIR:-../../rattle/rattle}")
bazel=${BAZEL:-"$rattle/build/bazel"}
if [[ ! -x "$bazel" ]]; then bazel=bazel; fi
cp bazel-bin/rattlekv "$pkg/bytes-first"
for name in set-get retained first packed packed-first
do
    rev=efad22b
    if [[ $name == first || $name == packed-first ]]; then rev=3899dc8; fi
    git archive "$rev" BUILD.bazel src proofs | tar -x -C "$pkg"
    if [[ $name != set-get ]]; then
        git apply --directory "$pkg" tests/mset-probe.patch
    fi
    if [[ $name == packed* ]]; then
        git show "$rev:tests/short-values.patch" | git apply --directory "$pkg"
    fi
    "$bazel" build --override_module="rattle=$rattle" "//$pkg:rattlekv"
    cp "bazel-bin/$pkg/rattlekv" "$pkg/$name"
    python3 tests/check.py --baseline "$pkg/$name" --dispatch 4 --buffers 2
done
python3 tests/proofs.py --put-only
python3 tests/proofs.py --short-values --put-only
for cpu in 10 2
do
    python3 tests/short_replay.py --comparison writes --probes "$pkg" --cpu "$cpu" \
        --commands 131072 --rounds 8 --output "$pkg/bytes-first-$cpu.json"
done
run=(python3 tests/recheck.py --server-cpus 10 11 8 9 --client-cpus 12 13 14 15
     --spread --value-bytes 64)
"${run[@]}" --builds "$pkg/retained" "$pkg/first" "$pkg/packed" "$pkg/packed-first" \
    --redis --rounds 5 --output "$pkg/bytes-first-redis.json"
"${run[@]}" --builds "$pkg/set-get" "$pkg/bytes-first" \
    --cache --rounds 6 --output "$pkg/bytes-first-release.json"
python3 tests/recheck.py --server-cpus 2 3 0 1 --client-cpus 4 5 6 7 \
    --builds "$pkg/set-get" "$pkg/bytes-first" --spread --value-bytes 64 \
    --redis --rounds 3 --output "$pkg/bytes-first-release-redis.json"
"${run[@]}" --builds "$pkg/set-get" "$pkg/bytes-first" \
    --redis --rounds 6 --output "$pkg/bytes-first-repeat.json"
```

Inspect the call sites in the same shell with GNU binutils.

```sh
for name in retained first packed packed-first set-get bytes-first
do
    echo "$name"
    bin="$pkg/$name"
    mset=$(nm -C "$bin" | awk '/ T rattlekv::mset#/ {print $3}')
    test -n "$mset"
    nm -SC "$bin" | grep -F "$mset"
    objdump -Cd --no-show-raw-insn --disassemble="$mset" "$bin" |
        grep -E 'call.*(kv::put|kv::overwrite|get_mut#)'
    objdump -Cd --no-show-raw-insn --disassemble=rattlekv::kv::put "$bin" |
        grep -E 'cmp.*(%r9|\(%rax\))|call.*kv::overwrite'
done
```

Validate and summarize the saved runs without starting any servers.

```sh
for cpu in 10 2
do
    python3 tests/short_replay.py --comparison writes --output "results/bytes-first-$cpu.json"
done
for file in results/bytes-first-{redis,release,release-redis,repeat}.json
do
    python3 tests/recheck_report.py --matched "$file"
done
```
