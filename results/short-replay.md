# Where 64-byte MSET slows down

The [short-string experiment](short-values.md) lost throughput on
64-byte values, even though those values still use vectors. Fixed
input replay reproduced a cost in the full MSET handler on both
CPUs with 262,144 keys. **Bypassing the length check saved about
10 instructions per command but did not recover the lost cycles.**
The retained server remains the default.

## Full handler

The table gives median user cycles per four-key MSET and the median
of within-round percentage changes against the retained build. Lower
is better. Each build has six samples per cell. The CPU links lead
to raw counts and binary hashes.

| CPU | Keys | Retained | Packed | Direct | Packed change | Direct change |
|---|---:|---:|---:|---:|---:|---:|
| [10](short-replay.json) | 64 | 424 | 424 | 432 | +0.8% | +1.1% |
| 10 | 262,144 | 5,873 | 6,291 | 6,359 | +5.9% | +8.4% |
| [2](short-replay-cpu2.json) | 64 | 434 | 428 | 424 | −0.7% | −1.5% |
| 2 | 262,144 | 5,818 | 6,240 | 6,249 | +3.3% | +7.7% |

Packed used more cycles than retained in 10 of 12 large-set pairs.
Direct used more in 9 of 12. Comparing packed directly with direct,
the paired cycle changes were −0.9% on CPU 10 and −2.6% on CPU 2.
Packed recorded 0.041 and 0.032 fewer branch misses per command
respectively at the paired median. A consistent penalty from branch
misprediction would have pointed in the other direction.

## Separating the stages

The first three stages share a test handler. Only full runs the
production MSET loop. These are paired changes in user cycles for
262,144 keys relative to the same stage in the retained build.

| Stage | Packed CPU 10 | Packed CPU 2 | Direct CPU 10 | Direct CPU 2 |
|---|---:|---:|---:|---:|
| Parse | +25.3% | −0.4% | +0.9% | +2.8% |
| Lookup | −3.5% | −1.3% | −2.1% | +1.3% |
| Overwrite | −1.3% | +0.3% | −1.0% | +3.7% |
| Full | +5.9% | +3.3% | +8.4% | +7.7% |

The lookup and overwrite tests show no consistent slowdown. All
builds executed about 529, 994 and 1,107 user instructions per
command in the first three stages. In full dispatch, packed used
1,406 instructions and the other builds used 1,396. The repeatable
increase in cycles occurs when the real handler runs on a large
working set.

The parse-only anomaly on CPU 10 did not repeat on CPU 2. These
measurements came from a busy shared host. Among large-set full
samples, median runnable delay as a share of CPU time plus runnable
delay was 23.8% on CPU 10 and 11.1% on CPU 2. The two runs support
a direction for the full handler. They provide limited precision
for the size of the effect. The deterministic sweep also differs
from the random draws with replacement in the Redis comparison.

## Generated code

The compiler inlined the length check in the packed MSET loop.
A 64-byte write takes the branch above 23 directly to the argument
setup for `kv::put`. It skips construction of the short array.
The compiled MSET function grew from 1,216 to 1,540 bytes. Direct
restored the 1,216-byte function size. This comparison includes
cold paths outside the measured loop.

The normalized disassembly of the map's `get_mut` and
`kv::overwrite` matched across all three probes. Packed and direct
also share the same `kv::put` instructions. The latter function
loads the value tag with a byte load and zero extension in both
prototype builds, versus a 64-bit load in retained. That
difference and code placement remain possible factors. The
experiment cannot assign the extra cycles to either one. A follow-up
[unused variant test](unused-short.md) reproduced the cycle increase
with both load widths while keeping the original string write path.

## Method

The [replay driver](../tests/short_replay.py) pins one process at
a time to CPU 10 and repeats the series on CPU 2. All three
binaries use the same [probe](../tests/mset-probe.patch).
They run without client processes, sockets, I/O workers or Redis.

* **Retained** uses the server at `38fa4a1`.
* **Packed** adds the [short-value prototype](../tests/short-values.patch).
* **Direct** keeps the prototype and restores the original call to
  `kv::put` in `Store::put`. MSET therefore skips the length check.

Each process seeds 64 or 262,144 resident keys in ascending order.
It replays prebuilt pipelines of 16 four-key MSETs. Keys are 16
bytes and values are 64 bytes. An odd stride of 7,919 modulo the
key count visits every key once per sweep. Each sample warms one
sweep, checks the replies, runs 131,072 measured commands, then
checks every final value. That gives 8,192 measured sweeps of the
small set and two of the large set. The warmup and measurement
write the same bytes. Final checks detect corrupt state but cannot
detect a skipped identical write.

The four stages each start a fresh process. Parse decodes the stream
and writes replies. Lookup also obtains four mutable string references.
Overwrite adds the four copies. Full uses the actual command handler.
The first three stages use a test handler with compiler barriers.
Their totals can reveal changes outside the full handler. Subtracting
them cannot establish an exact cost for a production function.

Each combination of stage and size gets all six permutations of the
three builds. The starting stage rotates and the order of sizes
alternates. Linux perf counts user instructions, cycles, branch
misses and [data cache events](mset-cache.md#owner-counters) between
the two probe barriers. The script rejects unavailable counters and
samples scheduled for less than 99% of enabled time. Linux schedstat
records CPU time and runnable delay separately. User cycles exclude
time off CPU but can still vary with competing work on the same core,
memory traffic and cache eviction.

## Reproduction

Use Bash, the [build prerequisites](../README.md#run-locally), Linux
perf permissions and the AMD events above. Run from the repository
root and choose a CPU available to the process.

```sh
set -euo pipefail
mkdir -p build
rattle=$(realpath "${RATTLE_DIR:-../../rattle/rattle}")
bazel=${BAZEL:-"$rattle/build/bazel"}
if [[ ! -x "$bazel" ]]; then bazel=bazel; fi
pkg=$(mktemp -d build/short_replay_XXXXXXXX)
git archive 38fa4a1 BUILD.bazel src proofs | tar -x -C "$pkg"
git apply --directory "$pkg" tests/mset-probe.patch
for name in retained packed direct
do
    if [[ $name == packed ]]; then git show efad22b:tests/short-values.patch | git apply --directory "$pkg"; fi
    if [[ $name == direct ]]; then git show 38fa4a1:src/expiry.rt >"$pkg/src/expiry.rt"; fi
    "$bazel" build --override_module="rattle=$rattle" "//$pkg:rattlekv"
    cp "bazel-bin/$pkg/rattlekv" "$pkg/$name"
done
python3 tests/short_replay.py --probes "$pkg" --cpu 10 --commands 131072 \
    --output "$pkg/short-replay.json"
python3 tests/short_replay.py --probes "$pkg" --cpu 2 --commands 131072 \
    --output "$pkg/short-replay-cpu2.json"
```

Validate the saved samples and regenerate the comparisons without perf.

```sh
python3 tests/short_replay.py --output results/short-replay.json
python3 tests/short_replay.py --output results/short-replay-cpu2.json
```

To check the machine code comparison with GNU objdump, keep the
same shell and build directory. The hash suffix on the monomorphized
map lookup comes from this Rattle toolchain. The filter removes
instruction addresses, numeric jump targets and RIP displacements
while preserving symbolic targets and offsets.

```sh
set -euo pipefail
get_mut='std::collections::hash_map::map::impl-HashMap-K-V-S-2::get_mut#570bf9ce5899566b'
for sym in "$get_mut" rattlekv::kv::overwrite rattlekv::kv::put
do
    for name in retained packed direct
    do
        out="$pkg/$name-${sym##*:}.asm"
        objdump -Cd --no-show-raw-insn --disassemble="$sym" "$pkg/$name" |
            sed -En '/^[[:space:]]+[0-9a-f]+:/ {
                s/^[[:space:]]+[0-9a-f]+:[[:space:]]*//
                s/[0-9a-f]+ </</
                s/-?0x[0-9a-f]+\(%rip\)/(%rip)/
                p
            }' >"$out"
    done
    test -s "$pkg/packed-${sym##*:}.asm"
    cmp "$pkg/packed-${sym##*:}.asm" "$pkg/direct-${sym##*:}.asm"
    if [[ $sym == "$get_mut" || $sym == rattlekv::kv::overwrite ]]; then
        cmp "$pkg/retained-${sym##*:}.asm" "$pkg/packed-${sym##*:}.asm"
    fi
done
mset='rattlekv::mset#750334f77170cb7b'
for name in retained packed direct
do
    nm -SC "$pkg/$name" | grep -F "$mset"
    objdump -Cd --no-show-raw-insn --disassemble="$mset" "$pkg/$name" |
        grep -E 'cmp.*[$]0x17,|call.*(persist>|kv::put>)|[+]0x55f>'
done
```
