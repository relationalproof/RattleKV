# Reusing string lookups

A GETEX hit previously searched the store three times. The revised
[handler](../src/strings.rt) borrows the string once, validates any
duration, then copies the reply before changing its deadline. It
retains Redis's error order. A missing key or wrong type takes
precedence over a malformed numeric argument to GETEX. SET validates
the duration before checking the old value.

GETSET and SET with GET now share one mutable lookup for a resident
string. They serialize the old bytes before calling `kv::overwrite`.
A failed NX condition returns the old value and leaves its TTL intact.
A missing key on an allowed write still goes through `kv::put`.
Unconditional SET with KEEPTTL or an expiry skips the preliminary
membership check. Plain GET and MSET already use a single lookup
per existing key.

## Where a lookup spends instructions

The [extended probe](../tests/map-probe.patch) adds two loops that
select a pair of equal byte slices from separate allocations. One
passes the pair through a compiler barrier. The other compares the
slices and passes the result through a barrier. The remaining loops
hash a query with the map's own builder, test membership, or return
a shared or mutable reference. All queries hit.

Each [sample](map-detail.json) ran 1,048,576 operations on CPU 2.
Six rounds rotated the starting loop and reversed case order on
alternate rounds. The table shows median user instructions per
operation including amortized process startup.

| Keys | Key bytes | Pair | Compare | Hash | Contains | Get | Get mutable |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 4 | 8 | 25.1 | 43.1 | 39.1 | 98.1 | 105.1 | 100.1 |
| 4 | 16 | 25.1 | 52.1 | 39.1 | 107.1 | 114.1 | 109.1 |
| 4 | 64 | 25.1 | 106.1 | 72.1 | 194.1 | 201.1 | 196.1 |
| 4 | 256 | 25.1 | 206.1 | 192.1 | 433.1 | 435.1 | 435.1 |
| 16 | 16 | 25.1 | 52.1 | 39.1 | 107.1 | 114.1 | 109.1 |
| 256 | 16 | 25.5 | 52.5 | 39.4 | 107.7 | 114.7 | 109.7 |

At 16 keys of 16 bytes, the slice comparison adds about 27 instructions
over selecting the pair. Membership adds 68 over hashing. Subtracting
27 leaves about 41 for finding a slot and other overhead. Returning
a shared reference adds about seven over membership. Each loop has
its own code generation and compiler barrier. These differences are
estimates. The pair loop and the hash loop use different inputs.
Small resident maps also say little about cache misses in a large
database. The result suggested removing whole searches before
changing the map or its hash builder.

## Server results

The baseline `bb17081` already contains LINDEX. The revised build is
`b022a1f`. Both use one pinned request thread at pipeline depth 16.
The [counter run](options-cost.json) measured Linux user-space
instructions and cycles separately from the [timing run](options-timing.json).
Median host CPU utilization was 99.7% and 98.1% respectively.

Instruction changes compare separate medians. The six affected
commands used fewer instructions in every matched round. Throughput
ratios are medians of within-round ratios. The last two columns
compare the revised server with Redis OSS 7.2.4.

| Command | Instructions before → after | Change | Rate vs baseline | Wins | Rate vs Redis | Wins |
|---|---:|---:|---:|---:|---:|---:|
| GET | 406.2 → 406.2 | 0.0% | 0.964× | 3/6 | 2.254× | 6/6 |
| GETEX | 1,014.4 → 769.2 | −24.2% | 1.304× | 5/6 | 2.251× | 6/6 |
| GETSET | 931.3 → 814.2 | −12.6% | 1.021× | 3/6 | 2.772× | 6/6 |
| SET GET | 1,112.1 → 884.9 | −20.4% | 1.086× | 5/6 | 2.719× | 6/6 |
| SET NX GET | 1,047.0 → 950.9 | −9.2% | 1.066× | 4/6 | 2.661× | 6/6 |
| SET XX GET | 1,277.1 → 1,047.9 | −18.0% | 1.047× | 5/6 | 3.020× | 6/6 |
| SET KEEPTTL | 951.9 → 841.8 | −11.6% | 1.006× | 3/6 | 2.871× | 6/6 |

GETEX's median worst-generator p99 fell from 2.319 to 1.887 ms.
Plain GET rose from 1.811 to 2.291 ms. GETSET and SET XX GET also
had higher median p99 than the baseline. The small win counts and
host contention limit conclusions about throughput and latency.

## Why KEEPTTL needed another change

SET KEEPTTL had lower instruction counts but used 12.3% more user
cycles when comparing the separate medians. It lost all six pairs.
A [repeat](options-repeat.json) at 95.5% median host utilization found
a 21.2% increase with five losses. Branch misses were about 0.23 per
command in both versions in the repeat.

The [in-process replay](../tests/options-probe.patch) removes the
sockets and runs the parser, storage and reply code on CPU 2.
It visits all 10,000 keys with a stride of 7,919, checks initial
replies and final values, and subtracts a separate setup-only
process from each 500,000-command sample. The [16-round run](options-replay.json)
showed the same instruction savings. These cycle changes are medians
of **paired** ratios, with wins for fewer cycles.

| Command | Paired cycle change | Wins |
|---|---:|---:|
| GET | −4.3% | 9/16 |
| GETEX | −24.3% | 16/16 |
| GETSET | −16.8% | 12/16 |
| SET GET | −18.1% | 10/16 |
| SET NX GET | +7.1% | 7/16 |
| SET XX GET | −9.3% | 10/16 |
| SET KEEPTTL | −12.6% | 12/16 |

For KEEPTTL, the separate replay medians increased by 3.1% even
though the revised build won 12 pairs. The isolated measurements
do not fully explain the network cycle increase.

## Standalone KEEPTTL

The final build `96789a3` also handles a four-argument SET with
KEEPTTL in the main command handler. The key has already passed
the expiry check. The command can call `kv::put` without clearing
the timer or scanning an option list. Longer lists and tokens with
embedded NULs still use the general parser.

The [final counters](direct-keep-cost.json) measure this build
against the same baseline. At 99.7% median host utilization,
KEEPTTL dropped from 952.0 to 652.8 instructions and from
1,373.4 to 1,134.0 cycles per command. The latter improved in
4/6 rounds. GETSET's median cycle count rose despite its smaller
instruction count. The [final timing run](direct-keep-timing.json)
used the same workload rotation at 94.1% median host utilization.

| Command | Instructions | User cycles | Rate vs baseline | Wins | Rate vs Redis | Wins |
|---|---:|---:|---:|---:|---:|---:|
| GET | 0.0% | +2.7% | 0.974× | 3/6 | 2.460× | 6/6 |
| GETEX | −24.2% | −26.2% | 1.167× | 5/6 | 1.944× | 6/6 |
| GETSET | −12.6% | +6.6% | 1.172× | 4/6 | 2.649× | 6/6 |
| SET GET | −18.3% | −8.2% | 0.930× | 2/6 | 2.450× | 6/6 |
| SET NX GET | −8.9% | −3.6% | 0.949× | 2/6 | 2.482× | 6/6 |
| SET XX GET | −17.7% | −10.1% | 1.086× | 5/6 | 2.709× | 6/6 |
| SET KEEPTTL | −31.4% | −17.4% | 1.218× | 6/6 | 3.326× | 6/6 |

In this last comparison GETEX, GETSET, SET XX GET and SET KEEPTTL
gained throughput over the baseline. SET GET lost 7.0% and SET NX GET
lost 5.1%. Both had led the baseline in the earlier timing run. The
new check for the standalone option also raised the instruction count
for SET GET from 884.9 to 908.9 compared with the intermediate build.
That tradeoff matters for workloads that frequently return old values.

In the [plain GET, SET and MSET controls](direct-keep-controls.json),
all main-thread instruction changes were within 0.5% of the baseline
at depths 1 and 16. Four-core disjoint MSET at depth 16 rose from
565.2 to 588.5 user cycles per command (+4.1%) and won only 1/6
rounds. Four-core shared MSET fell 5.5% in the same test. Median host
utilization reached 96.9%. The disjoint result warrants a repeat
under less contention.

## Four-core controls

The [Rolling comparison](options-rolling.json) and its [repeat on
other CPUs](options-rolling-repeat.json) use the lookup change
`b022a1f` and the same baseline. Both servers have a four-CPU budget.
The Redis reference uses four I/O threads with threaded reads enabled.
SINTERCARD LIMIT 10 finds its tenth match at position 21. MSET writes
four disjoint groups of four keys. None of these controls uses the
modified option handlers.

| Depth 16 | vs Redis IO4 | Repeat vs Redis IO4 | vs baseline | Repeat vs baseline |
|---|---:|---:|---:|---:|
| GET | 6.805× | 3.664× | 1.101× | 0.929× |
| Disjoint MSET | 10.335× | 5.307× | 1.053× | 0.842× |
| SINTERCARD LIMIT 10 | 8.197× | 4.678× | 1.150× | 1.059× |

All six paired rounds of each workload favored RattleKV over Redis
in both runs. Median host utilization was 98.3% and 91.4%.
For MSET, the median RattleKV rate rose from 2.72 to 4.87 million
commands per second in the repeat. The Redis median rose from 0.28
to 0.90 million. The 10× comparison depends heavily on the reference
performance and did not reproduce on the second CPU group.

## Method

Four loopback generators ran 16 clients each. Each timed sample
sent 640,000 requests after a 10% warmup. All 10,000 random keys
were resident with 64-byte values. The option cases reset the values
after warmup. The runner checks every key after measurement. NX must
leave the initial values unchanged. Allowed writes must replace all
values. GETEX runs without time options and KEEPTTL uses keys with
no existing timers. Tests cover actual expiration separately.

[Redis differential tests](../tests/check.py) cover binary strings,
empty values, missing keys, other types, exact deadlines, invalid
durations and rejected writes. A 12-client test reconstructs the order
of concurrent GETSET and SET XX GET KEEPTTL operations by walking from
the final value back through every old-value reply.

## Reproduction

Start with the [build prerequisites](../README.md#run-locally),
Linux perf access to user counters and separate physical cores.
These host measurements include contention from other processes.
The two final comparisons overlapped on separate CPU groups.
Commands below use the original CPU numbers and Bash.

```sh
set -euo pipefail
./build-redis.sh
mkdir -p build
rattle=$(realpath "${RATTLE_DIR:-../../rattle/rattle}")
bazel=${BAZEL:-"$rattle/build/bazel"}
if [[ ! -x "$bazel" ]]; then bazel=bazel; fi
pkg=$(mktemp -d build/lookup_XXXXXXXX)
for rev in bb17081 b022a1f 96789a3
do
    case "$rev" in
        bb17081) name=list-index ;;
        b022a1f) name=lookup-reuse ;;
        96789a3) name=direct-keep ;;
    esac
    git archive "$rev" BUILD.bazel src proofs | tar -x -C "$pkg"
    "$bazel" build --override_module="rattle=$rattle" "//$pkg:rattlekv"
    cp "bazel-bin/$pkg/rattlekv" "$pkg/$name"
    if [[ "$rev" != 96789a3 ]]; then
        git apply --directory "$pkg" tests/options-probe.patch
        "$bazel" build --override_module="rattle=$rattle" "//$pkg:rattlekv"
        cp "bazel-bin/$pkg/rattlekv" "$pkg/$rev"
    fi
done
python3 tests/map_probe.py --detail --cpu 2 --output "$pkg/map.json"
python3 tests/card_probe.py --options --cpu 2 --rounds 16 \
    --builds "$pkg/bb17081" "$pkg/b022a1f" --output "$pkg/replay.json"
cpus=(--server-cpus 10 11 8 9 --client-cpus 12 13 14 15)
for name in lookup-reuse direct-keep
do
    builds=(--builds "$pkg/list-index" "$pkg/$name")
    python3 tests/recheck.py "${cpus[@]}" "${builds[@]}" --options --cycles --output "$pkg/$name-cost.json"
    python3 tests/recheck.py "${cpus[@]}" "${builds[@]}" --options --redis --output "$pkg/$name-timing.json"
done
python3 tests/recheck.py --server-cpus 2 3 0 1 --client-cpus 4 5 6 7 \
    --builds "$pkg/list-index" "$pkg/direct-keep" --parser --cycles --output "$pkg/control.json"
builds=(--builds "$pkg/list-index" "$pkg/lookup-reuse")
python3 tests/recheck.py "${cpus[@]}" "${builds[@]}" --options --cycles --output "$pkg/repeat.json"
python3 tests/recheck.py "${cpus[@]}" "${builds[@]}" --rolling --redis --output "$pkg/rolling.json"
python3 tests/recheck.py --server-cpus 2 3 0 1 --client-cpus 4 5 6 7 \
    "${builds[@]}" --rolling --redis --output "$pkg/rolling-repeat.json"
```

To verify the saved samples and print tables without starting servers,
run the following commands.

```sh
PYTHONPATH=tests python3 -c 'import json, map_probe; map_probe.summarize(json.load(open("results/map-detail.json")))'
python3 tests/card_probe.py --output results/options-replay.json
for file in results/options-{cost,repeat,timing,rolling,rolling-repeat}.json results/direct-keep-{cost,timing,controls}.json
do
    python3 tests/recheck_report.py --matched "$file"
done
```
