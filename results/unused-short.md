# Does the unused string variant slow MSET?

Adding the unused `Short` variant reproduced the increase in CPU
cycles on a large working set. **Switching the payload from 24 bytes
to three 64-bit words restored the original tag load without
restoring performance.** All three builds used vectors throughout.
The result narrows the [previous regression](short-replay.md) to
something that can occur even without packing, decoding or checking
the length of a short value. We kept the original server.

## Fixed-input replay

Each cell reports median user cycles per four-key MSET. Changes are
medians of same-round ratios against the retained build. Smaller is
better. The CPU links contain raw counters and binary hashes.

| CPU | Keys | Retained | Byte | Word | Byte change | Word change |
|---|---:|---:|---:|---:|---:|---:|
| [10](tag-replay-10.json) | 64 | 422 | 424 | 420 | +0.2% | −0.2% |
| 10 | 262,144 | 6,117 | 6,365 | 6,287 | +5.7% | +6.6% |
| [2](tag-replay-2.json) | 64 | 424 | 428 | 418 | +1.6% | −0.4% |
| 2 | 262,144 | 6,852 | 6,995 | 7,295 | +3.0% | +6.3% |

On the large set, each variant used more cycles than retained in
9/12 pairs. Comparing byte directly with word gave +1.4% on CPU 10
and −4.1% on CPU 2. The sign changed across CPUs. Both variants and
retained executed about 1,396 user instructions per command. The
isolated overwrite stage also varied in direction across CPUs.

The [driver](../tests/short_replay.py) ran six permutations of three
builds for each of four stages and two working sets on each CPU.
Each of the 288 samples used 131,072 commands, four 16-byte keys per
command, 64-byte values, pipeline depth 16 and stride 7,919. See the
[replay method](short-replay.md#method) for the warmup, counter
boundaries and final value checks. Among large-set full samples,
median runnable delay as a fraction of execution plus runnable
delay was 20.4% on CPU 10 and 23.4% on CPU 2. Perf excludes time
off CPU from the cycle counts. Resource contention on the shared
host still limits precision.

## Loopback comparison with Redis

The [eight-round run](tag-redis.json) rotated all four servers
on the same four cores. RattleKV used one owner and three I/O
workers with two buffers. Redis 7.2.4 used four I/O threads with
threaded reads enabled and persistence disabled. Four generators
each ran 16 clients at pipeline depth 16. Each sample issued
1,966,080 four-key MSETs over 262,144 resident keys with 64-byte
values. The [random workload](short-values.md#four-key-mset-over-random-keys)
checks every key after timing.

| Server | Commands/s | Paired vs Redis | Paired vs retained | Main runnable wait | Worst generator p99 |
|---|---:|---:|---:|---:|---:|
| Retained | 563,406 | 6.720× | — | 22.7% | 6.527 ms |
| Byte | 573,616 | 6.875× | 1.084× | 21.4% | 7.011 ms |
| Word | 487,473 | 5.236× | 0.906× | 29.9% | 7.743 ms |
| Redis IO4 | 93,449 | — | — | 29.7% | 43.311 ms |

Rates, wait shares and latencies are medians. Each ratio is the
median of eight within-round ratios. All three RattleKV binaries
beat Redis in every round. **Median host utilization was 99.8%.**
These ratios describe this workload on a saturated host.

In the five pairs where byte beat retained, the mean elapsed saving
was 253.1 ns per command and the owner's runnable delay fell by
234.8 ns. In the six pairs where word lost, elapsed time rose by
416.5 ns and runnable delay by 306.9 ns. This sensitivity to
scheduling makes the apparent throughput gain for byte unreliable.
The retained build had the lowest median p99 of the three.

## Controls and machine code

The [patch](../tests/unused-short.patch) adds a fifth variant after
`Bytes` and handles it in two exhaustive matches, `kv::put` and TYPE.
No code constructs the new variant. The three [replay](short-replay.md#method)
binaries all write ordinary vectors and use the original `Store::put`.
The same executables also accept normal RESP connections. Each passed
44,773 differential replies against Redis 7.2.4 plus the boundary,
expiry and concurrency checks with four dispatch threads and two
buffers.

| Build | Extra variant | Load of the existing value tag in kv::put | MSET code size | kv::put code size |
|---|---|---|---:|---:|
| Retained | None | 64-bit move | 1,216 B | 338 B |
| Byte | `Short([u8; 24])` | 8-bit load with zero extension | 1,216 B | 348 B |
| Word | `Short([u64; 3])` | 64-bit move | 1,216 B | 348 B |

The compiler generated matching MSET, map lookup and overwrite
instructions across all builds after accounting for addresses.
In particular, map lookup multiplies the bucket index by `0x38`
in all three binaries. The entry stride stays at 56 bytes.
The two variants have equally sized payloads but different alignment
requirements. In `kv::put`, the byte and word builds differ in the
load on a hit, the sentinel comparison after insertion, and a branch
target offset. All measured writes hit resident keys. The byte build
uses the same normalized `kv::put` as the previous short-string
prototype. Both variants also affect code placement and enum handling
elsewhere. These samples compare the resulting binaries and cannot
isolate the latency of one machine instruction.

## Instruction placement

On an existing vector, all three builds take the same two unsigned
branches after reading the tag. The second comparison, `cmp $0x1,%r9`,
encodes as four bytes (`49 83 f9 01`). The table shows its start
address in the measured binaries, verified against the SHA-256
digests in the linked data.

| Series | Original | Byte or packed | Word or direct |
|---|---|---|---|
| [Unused variant replay](tag-replay-10.json) | `0x215c5` | `0x2163f` | `0x2165f` |
| [Previous replay](short-replay.json) | `0x215c5` | `0x1982f` | `0x2176f` |
| [Previous servers](short-direct-64.json) | `0x21785` | `0x232df` | `0x2191f` |

The current byte and word builds place the comparison across a
32-byte boundary. The previous packed and direct replay builds
showed extra cycles without crossing that boundary. All variants
in the table do cross a **16-byte** boundary, starting at offset
15 instead of 5. That also coincides with adding a fifth variant
and changing branch targets. These observations do not establish
a hardware penalty. An independent placement test would need to
shift the comparison while keeping the hot instructions fixed.

## Reproduction

Use the [build prerequisites](../README.md#run-locally), Bash,
Linux perf permissions and the [AMD cache events](mset-cache.md#owner-counters).
Adjust CPU IDs to fit the local topology. The retained binary in the
saved samples came from the [previous run](short-replay.json).
The build definition, source, proofs and replay patch were unchanged
between `38fa4a1` and `014eea5`.

```sh
set -euo pipefail
./build-redis.sh
mkdir -p build
pkg=$(mktemp -d build/tags_XXXXXXXX)
rattle=$(realpath "${RATTLE_DIR:-../../rattle/rattle}")
bazel=${BAZEL:-"$rattle/build/bazel"}
if [[ ! -x "$bazel" ]]; then bazel=bazel; fi
git archive 014eea5 BUILD.bazel src proofs | tar -x -C "$pkg"
git apply --directory "$pkg" tests/mset-probe.patch
for name in retained byte word
do
    if [[ $name == byte ]]; then git show efad22b:tests/unused-short.patch | git apply --directory "$pkg"; fi
    if [[ $name == word ]]; then sed -i 's/Short(\[u8; 24\])/Short([u64; 3])/' "$pkg/src/kv.rt"; fi
    "$bazel" build --override_module="rattle=$rattle" "//$pkg:rattlekv"
    cp "bazel-bin/$pkg/rattlekv" "$pkg/$name"
    python3 tests/check.py --baseline "$pkg/$name" --dispatch 4 --buffers 2
done
for cpu in 10 2
do
    python3 tests/short_replay.py --comparison tags --probes "$pkg" --cpu "$cpu" \
        --commands 131072 --output "$pkg/tag-replay-$cpu.json"
done
python3 tests/recheck.py --server-cpus 10 11 8 9 --client-cpus 12 13 14 15 \
    --builds "$pkg/retained" "$pkg/byte" "$pkg/word" --spread --value-bytes 64 \
    --redis --rounds 8 --output "$pkg/tag-redis.json"
```

Check the saved measurements independently of the build.

```sh
for cpu in 10 2
do
    python3 tests/short_replay.py --comparison tags --output "results/tag-replay-$cpu.json"
done
python3 tests/recheck_report.py --matched results/tag-redis.json
```

Inspect the generated code in the build directory with GNU binutils.
The two hash suffixes below identify the specializations in this
toolchain. The filter strips instruction addresses, absolute branch
targets and RIP displacements while retaining symbolic names and
relative offsets.

```sh
set -euo pipefail
get_mut='std::collections::hash_map::map::impl-HashMap-K-V-S-2::get_mut#570bf9ce5899566b'
mset='rattlekv::mset#750334f77170cb7b'
for sym in "$get_mut" "$mset" rattlekv::kv::overwrite rattlekv::kv::put
do
    for name in retained byte word
    do
        out="$pkg/$name-${sym##*:}.asm"
        objdump -Cd --no-show-raw-insn --disassemble="$sym" "$pkg/$name" |
            sed -En '/^[[:space:]]+[0-9a-f]+:/ {
                s/^[[:space:]]+[0-9a-f]+:[[:space:]]*//
                s/[0-9a-f]+ </</
                s/-?0x[0-9a-f]+\(%rip\)/(%rip)/
                p
            }' >"$out"
        test -s "$out"
        if [[ $sym == "$get_mut" ]]; then grep -F '$0x38,%rax,%rsi' "$out"; fi
        if [[ $sym == rattlekv::kv::put ]]; then
            nm -SC "$pkg/$name" | grep -Fw -e "$mset" -e "$sym"
            grep -F '(%rax),%r9' "$out"
            objdump -Cd --disassemble="$sym" "$pkg/$name" | grep -F '$0x1,%r9'
        else
            cmp "$pkg/retained-${sym##*:}.asm" "$out"
        fi
    done
done
```
