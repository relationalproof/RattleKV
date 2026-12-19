# GET framing and equal-length writes

**The combined changes lowered single-threaded GET CPU cost in both
final runs.** At depth 16 it fell 4.5% and 8.4% against the previous
build. Worst-generator p99 rose 9.4% and 6.6%. Four-thread MSET
throughput was less consistent, especially on disjoint keys.

[Timing and counter tables](pair-tables.md) · [Storage probe](#isolating-storage-work)
· [Reproduction](#method-and-reproduction)

## Final server against Redis

The [eight-round run](pair-copy-redis.json) used one server CPU for
GET and four for split MSET and SINTERCARD LIMIT 10. These are median
commands per second at depth 16. Change and wins compare the combined
changes with the previous server at `a25c7b3`.

| Workload | Redis 7.2.4 | Previous | Final | Final / Redis | Change | Wins |
|---|---:|---:|---:|---:|---:|---:|
| Random GET | 1,141,137 | 2,579,940 | 2,604,843 | 2.28× | +1.0% | 6/8 |
| MSET split | 663,675 | 5,333,246 | 5,319,056 | 8.01× | −0.3% | 4/8 |
| SINTERCARD LIMIT 10 | 548,422 | 2,180,110 | 2,174,575 | 3.97× | −0.3% | 5/8 |

The final server beat Redis in every matched round here. The host was
99.7% busy at the median. The large split MSET ratio mostly reflects
the lead that RattleKV already had and the low RedisIO4 rate under
contention. It does not establish a general 8× or 10× speedup.

The [six-round run](pair-final-redis.json) had 99.4% median host
utilization. At depth 16, GET rose 7.6% against the previous server and
reached 2.47× Redis. Single-threaded shared-key MSET gained 6.6%, while
SET lost 3.2%. Four-thread shared-key MSET lost 4.5% and split MSET
lost 16.4%. The split MSET main thread spent 34.9% of elapsed time
waiting for CPU, up from 24.7%. Server CPU per command fell 1.6%
and worst-generator p99 rose 18.9%. Scheduling is a plausible contributor.
The regression remains unresolved. At depth 1 the single-threaded
medians were 1.25×, 1.30× and 1.41× Redis on GET, SET and MSET.

In a [separate six-round counter run](pair-copy-cycles.json), GET
fell from 496.9 to 424.2 user instructions per request and used 10.0%
fewer user cycles. Split MSET fell from 1,696.3 to 1,654.1 instructions
on all threads combined, while its main thread cycles rose 2.5%.
SINTERCARD instructions rose 0.2% and main thread cycles fell 0.8%.
The changes did not modify the intersection algorithm.

## Two ways to parse a pair

The [previous decoder](parser.md) reduced work for wide requests but
added cost to GET. The new [prefix check](../src/resp.rt) matches both
fixed headers of a two-argument request with a three-byte verb, then
checks the verb terminator. The [caller](../src/main.rt) uses the
existing bulk decoder for the key and the normal command handler for
both slices. DEL and TTL take the same path. No command or reply is
cached.

We also tested a [count-first variant](../tests/pair-narrow.patch).
It parses the array count first and only checks the verb header on
two-argument requests. In the [first counter run](pair-narrow-first.json)
and the [repeat](pair-narrow.json), GET took about 497 instructions
on the previous build, 466 with the count-first variant and 424 with
the combined prefix. The difference between the two variants on the
MSET owner was under 1%. For some samples one dispatch loop reported
all zero user counters. Both runs are included. The validator accepts
an all-zero group for a secondary worker only, and rejects missing
events and zero owner cycles.

On the [eight-round check](pair-choice.json), the count-first variant
led the prefix version by 1% on GET and 15% on split MSET. The host
was 99.5% busy at the median. In a [twelve-round repeat](pair-confirm.json),
the prefix version led by 2% on GET and trailed by 1.6% on split MSET.
We kept the combined prefix for its consistent instruction savings
on GET. The count-first variant remains a disposable patch.

### Isolating the parser change

Before the storage change, the [eight-round comparison](pair-redis.json)
put the prefix version at 5.77M GET/s. The previous build reached
5.36M/s and the build before short header decoding reached 4.92M/s.
The prefix version beat the previous build in seven rounds. Server
CPU fell from 124.1 to 113.8 ns per GET. The [separate cycle run](pair-cycles.json)
had a conflicting result. Its median user cycles per GET rose 13.7%
against the previous build despite six wins in nine matched rounds.

The [two-depth check](pair-parser.json) found a 2.8% throughput increase
on pipelined GET and a 1.6% loss at depth 1. The largest loss was
26.2% on split MSET. That same comparison saw a 6.7% increase in
server CPU per split MSET and the worst generator's p99 rose from
0.451 to 0.883 ms. The other eight-round comparison showed a smaller
2.3% loss on that workload.

## Isolating storage work

An ordinary MSET hit already performs a single lookup per key. A
[temporary Rattle program](../tests/map-probe.patch) measured the
existing functions with resident keys and 64-byte values. It rotated
read, write and direct-copy loops across six rounds, each with 1,048,576
operations. The direct copy knows the slot in advance. Its cost includes
loop and indexing work. Subtracting it from a write gives an approximate
budget for lookup and value handling. It cannot isolate hashing alone.

Median user instructions per operation follow. The [original](map-probe.json)
and [revised](map-copy.json) builds ran separately. The read control
had nearly identical instruction counts but its cycle cost varied.
Use the instruction counts for this comparison.

| Keys | Key bytes | Read | Write before | Write after | Copy before | Copy after |
|---:|---:|---:|---:|---:|---:|---:|
| 4 | 8 | 100.1 | 170.1 | 154.1 | 73.1 | 52.1 |
| 4 | 16 | 109.1 | 180.1 | 164.1 | 73.1 | 52.1 |
| 4 | 64 | 196.1 | 269.1 | 253.1 | 73.1 | 52.1 |
| 4 | 256 | 435.1 | 508.1 | 492.1 | 73.1 | 52.1 |
| 16 | 16 | 109.1 | 180.1 | 164.1 | 73.1 | 52.1 |
| 256 | 16 | 109.7 | 180.7 | 164.7 | 73.4 | 52.4 |

For four 16-byte keys, the direct copy fell 28.7% and an existing-key
write fell 8.9%. At 256 bytes per key the write saving narrowed to 3.1%.
These small, hot maps say little about cache misses in large datasets.

The [overwrite function](../src/kv.rt) still releases buffers when
capacity divided by four exceeds the new length. When lengths match it
now copies the bytes into the existing slice. Other sizes retain the
resizable copy. The contract still requires that the new contents equal
the supplied bytes. The key type, hash builder and map are unchanged.

## Method and reproduction

The [runner](../tests/recheck.py) pinned the main thread to CPU 10
and the other request threads to 11, 8 and 9 for four-CPU modes.
It pinned four redis-benchmark generators to CPUs 12–15, with 16
loopback clients per generator. Modes rotate each round and workloads
reverse every other round. Each sample starts a fresh server and warms
up with 10% of the measured count. See the [parser method](parser.md#method)
for key sizes, counts and verification. Redis comparisons used OSS 7.2.4
as the reference, with persistence disabled. Four-CPU comparisons
use threaded reads in Redis and [Double](double.md) in RattleKV.

The [tables](pair-tables.md) use these binary labels.

| Label | Source |
|---|---|
| `base-2ed8e1f` | Before short header decoding |
| `args-lazy` | Previous server at `a25c7b3` |
| `get-prefix` | Combined header check at `8738a6d` |
| `get-narrow` | Count-first patch applied to `8738a6d` |
| `get-copy` | Combined header check and direct overwrite at `dd4e5e7` |

Run the following with Bash and the [build prerequisites](../README.md#run-locally).
Set RATTLE_DIR to the bootstrapped compiler directory and adjust CPU
IDs to your host. The counter tests require Linux perf with access
to user-space hardware counters. The storage probe counts startup,
initialization and verification once per process, amortized over the
loop. Neither probe patch is linked into the normal server.

```sh
set -euo pipefail
./build.sh
./build-redis.sh
python3 tests/check.py
python3 tests/test_routing_bench.py
python3 tests/test_map_probe.py
rattle=$(realpath "$RATTLE_DIR")
bazel=${BAZEL:-"$rattle/build/bazel"}
if [[ ! -x "$bazel" ]]; then bazel=bazel; fi
pkg=$(mktemp -d build/pair_XXXXXXXX)
for rev in 2ed8e1f a25c7b3 8738a6d trial dd4e5e7; do
    case "$rev" in
        2ed8e1f) name=base-2ed8e1f ;;
        a25c7b3) name=args-lazy ;;
        8738a6d) name=get-prefix ;;
        trial) name=get-narrow ;;
        dd4e5e7) name=get-copy ;;
    esac
    if [[ "$rev" == trial ]]; then
        git show 5318201:tests/pair-narrow.patch | git apply --directory "$pkg"
    else
        git archive "$rev" BUILD.bazel src proofs | tar -x -C "$pkg"
    fi
    "$bazel" build --override_module="rattle=$rattle" "//$pkg:rattlekv"
    cp "bazel-bin/$pkg/rattlekv" "$pkg/$name"
done
cpus=(--server-cpus 10 11 8 9 --client-cpus 12 13 14 15)
run_pair_check() {
    local output="build/pair-$1.json"
    shift
    python3 tests/recheck.py "${cpus[@]}" --output "$output" "$@"
    python3 tests/recheck_report.py "$output"
}
previous="$pkg/args-lazy"
prefix="$pkg/get-prefix"
final="$pkg/get-copy"
both=("$previous" "$prefix")
early=("$pkg/base-2ed8e1f" "${both[@]}")
variants=("${both[@]}" "$pkg/get-narrow")
run_pair_check cycles --cycles --rounds 9 --builds "${early[@]}"
run_pair_check redis --redis --rounds 8 --builds "${early[@]}"
run_pair_check parser --parser --redis --builds "${both[@]}"
run_pair_check narrow-first --cycles --builds "${variants[@]}"
run_pair_check narrow --cycles --builds "${variants[@]}"
run_pair_check choice --redis --rounds 8 --builds "${variants[@]}"
run_pair_check confirm --rounds 12 --builds "${variants[@]}"
run_pair_check copy-cycles --cycles --builds "${both[@]}" "$final"
run_pair_check copy-redis --redis --rounds 8 --builds "${both[@]}" "$final"
run_pair_check final-redis --parser --redis --builds "$previous" "$final"
python3 tests/map_probe.py --cpu 10 --output build/map-copy.json
```

To reproduce the earlier storage measurement, run the last command
at revision `df859a3` with `--output build/map-probe.json`.
