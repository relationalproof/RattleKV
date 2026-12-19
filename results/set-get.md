# SET GET on resident strings

The [previous run](lookup-reuse.md) found that SET GET and SET NX GET
lost 7.0% and 5.1% of throughput against the pre-lookup baseline even
though both executed fewer instructions. That comparison left two
questions open. How much work does option handling add? Does reducing
that work improve throughput on the shared machine?

## What changed

The [command handler](../src/main.rt) recognizes SET with just GET.
For two options, [conditional_get](../src/strings.rt) requires GET
and exactly one of NX and XX in either order. These forms reuse
GETSET's swap and clear the deadline only after a successful write.
This avoids splitting each option at NUL, scanning the list for
conflicts and preparing an optional expiry. The change also affects
code layout, so the measurements cover the whole change.

Exact lengths and case-insensitive comparisons keep NUL suffixes,
duplicates, expiry arguments and malformed lists on the general path.
The [Redis checks](../tests/check.py) compare 20 forms against missing
keys, strings with binary data and sets. They check the reply, stored
value, set membership and absolute expiry. Some of these forms must
return errors without changing the key.

## In-process replay

The [replay](set-get-replay.json) compares the previous server
`97ef1c7` with `2345fd5`. Both use the same [probe](../tests/options-probe.patch)
on CPU 2. Each trial runs 500,000 commands in batches of 16 over 10,000
keys after checking the initial replies. The probe checks every final
value and subtracts a setup-only run for each trial. The table shows
median user instructions per command and median same-round changes
in user cycles. A win means fewer cycles.

| Command | Previous instructions | New instructions | Paired cycles | Wins |
|---|---:|---:|---:|---:|
| GET | 396.3 | 396.3 | −1.7% | 10/16 |
| GETEX | 759.3 | 759.3 | +0.8% | 7/16 |
| GETSET | 804.3 | 806.3 | +0.8% | 7/16 |
| SET GET | 899.0 | 678.0 | −25.2% | 15/16 |
| SET NX GET | 944.0 | 711.0 | −23.6% | 15/16 |
| SET XX GET | 1,041.0 | 762.0 | −29.7% | 15/16 |
| SET KEEPTTL | 643.0 | 645.0 | +0.1% | 8/16 |

Each targeted command used fewer instructions in all 16 pairs.
The small increase for GETSET and SET KEEPTTL was two instructions
per command.

## Loopback throughput

The [timing run](set-get-timing.json) rotates four servers for
each workload. The original build is `bb17081`, the previous build
is `97ef1c7`, the new build is `2345fd5` and the reference is Redis
7.2.4. The server runs on CPU 10. Generators on CPUs 28, 8, 15 and
9 run 16 clients each at pipeline depth 16. Each sample sends
640,000 requests after a 10% warmup. Each command uses random
keys from a set of 10,000 resident strings with 64-byte values.
NX always rejects the write and XX always allows it. The runner
checks all stored values after each sample.

The ratios below are medians of same-round throughput ratios.
Wins count rounds where the new build completed more commands
per second than the indicated server.

| Command | vs previous | Wins | vs original | Wins | vs Redis | Wins |
|---|---:|---:|---:|---:|---:|---:|
| GET | 0.848× | 3/8 | 0.858× | 1/8 | 2.060× | 8/8 |
| GETEX | 0.978× | 3/8 | 1.335× | 7/8 | 2.376× | 8/8 |
| GETSET | 1.130× | 5/8 | 1.061× | 5/8 | 2.639× | 8/8 |
| SET GET | 1.072× | 5/8 | 1.160× | 8/8 | 2.801× | 8/8 |
| SET NX GET | 1.001× | 4/8 | 1.057× | 7/8 | 2.548× | 8/8 |
| SET XX GET | 1.081× | 5/8 | 0.999× | 4/8 | 2.824× | 8/8 |
| SET KEEPTTL | 1.066× | 5/8 | 1.148× | 6/8 | 3.105× | 8/8 |

Against the previous build, SET GET and SET XX GET improved in
five of eight pairs. SET NX GET was effectively tied. In its four
losses, SET NX GET averaged 63.2 ns more elapsed time per command,
including 61.1 ns more runnable wait and 2.6 ns less server CPU time.

The median of each sample's worst generator p99 fell from 3.083 to
2.919 ms for SET GET and from 3.063 to 2.799 ms for SET NX GET.
It rose from 2.755 to 2.911 ms for SET XX GET and from 2.731 to
3.099 ms for GET. These figures describe individual generators.
A pooled latency distribution would require the underlying histograms.

## Checking interference

The [Linux CPU selector](../tests/quiet.py) samples one second of
per-CPU ticks. It chooses five distinct physical cores sharing L3
and minimizes the busiest logical CPU across those cores, including
SMT siblings. The least busy core hosts the server. The selection
stays fixed for every build and round. The highest initial utilization
on the selected cores was 90%. Adding `--require-quiet` rejects a
placement above 10% before starting any server.

During each measurement the runner records the busiest unused SMT
sibling across the five cores. The [report](../tests/recheck_report.py)
validates complete rotations and prints all trials first. Its second
comparison admits a workload round only if every build spent at most
2% of elapsed time runnable but waiting on the main thread and the
busiest sibling used at most 10%. This screen cannot rule out
frequency changes, client scheduling delays or competition for cache.

Median host utilization reached 98.3%. Even the lowest peak sibling
utilization in the 224 samples was 92%. **No round passed the screen.**
The throughput table describes a busy machine. The replay provides
stronger evidence about the cost of the code change.

## Server counters

The [six-round counter run](set-get-options.json) uses the regular
server binaries and Linux perf on CPU 10. It records user instructions
and cycles during network traffic, with a median host utilization of
99.8%. Each targeted command saved almost exactly the same number of
instructions as in replay. Cycle savings were smaller and less
consistent. The cycle column compares separate medians and the wins
count uses paired trials.

| Workload | Previous instructions | New instructions | Cycles | Cycle wins |
|---|---:|---:|---:|---:|
| GET | 406.2 | 406.2 | +3.3% | 4/6 |
| GETEX | 769.2 | 769.2 | −2.0% | 3/6 |
| GETSET | 814.2 | 816.2 | −11.1% | 5/6 |
| SET GET | 908.9 | 687.9 | −10.4% | 5/6 |
| SET NX GET | 953.9 | 720.9 | −2.7% | 3/6 |
| SET XX GET | 1,050.9 | 771.9 | −4.0% | 3/6 |
| SET KEEPTTL | 652.8 | 654.8 | −3.9% | 2/6 |

In the [GET, SET and MSET controls](set-get-parser.json),
main-thread instruction changes ranged from −0.5% to +0.3% after
rounding. Median host utilization reached 99.3%. At depth 16,
single-thread GET and SET used 6.7% and 11.7% more user cycles.
Four-core disjoint MSET used 8.1% more main-thread cycles and lost
all six pairs. These paths bypass the option handlers. The controls
leave a possible regression in disjoint MSET to investigate on a
quieter host.

## GET follow-up

Plain GET lost 15.2% against the previous build. In the five slower
pairs the new build averaged 126.5 ns more elapsed time per request.
Of that, 64.1 ns was additional CPU time and 50.5 ns was additional
runnable wait. Scheduling alone does not explain the gap.

A [six-round repeat](set-get-reads.json) on CPU 2 with generators
on CPUs 4–7 used 320,000 commands at depth 1 and 1,920,000 at depth
16. Median host utilization was 91.7%. At depth 16 the paired
change against the previous build was +3.0% with four wins. Comparing
the two separate medians gives −11.3%. The direction depends on
the estimator and the run. The median worst-generator p99 rose
from 1.711 to 1.995 ms. At depth 1, paired throughput fell 3.8%
with one win. The new build reached 1.184× Redis at depth 1
and 2.024× at depth 16 by paired throughput.

## Reproduction

Start with the [build prerequisites](../README.md#run-locally), Linux
perf access to user counters and five physical cores sharing L3.
Use Bash and adapt the explicit CPU numbers to the machine. The
timing run selects its own CPU numbers.

```sh
set -euo pipefail
./build-redis.sh
mkdir -p build
rattle=$(realpath "${RATTLE_DIR:-../../rattle/rattle}")
bazel=${BAZEL:-"$rattle/build/bazel"}
if [[ ! -x "$bazel" ]]; then bazel=bazel; fi
pkg=$(mktemp -d build/set_get_XXXXXXXX)
for rev in bb17081 97ef1c7 2345fd5
do
    case "$rev" in
        bb17081) name=list-index ;;
        97ef1c7) name=direct-keep ;;
        2345fd5) name=set-get ;;
    esac
    git archive "$rev" BUILD.bazel src proofs | tar -x -C "$pkg"
    "$bazel" build --override_module="rattle=$rattle" "//$pkg:rattlekv"
    cp "bazel-bin/$pkg/rattlekv" "$pkg/$name"
    if [[ "$rev" != bb17081 ]]; then
        git apply --directory "$pkg" tests/options-probe.patch
        "$bazel" build --override_module="rattle=$rattle" "//$pkg:rattlekv"
        cp "bazel-bin/$pkg/rattlekv" "$pkg/$rev"
    fi
done
python3 tests/card_probe.py --options --cpu 2 --rounds 16 \
    --builds "$pkg/97ef1c7" "$pkg/2345fd5" --output "$pkg/replay.json"
python3 tests/recheck.py --options --auto-cpus --redis --rounds 8 \
    --builds "$pkg/list-index" "$pkg/direct-keep" "$pkg/set-get" --output "$pkg/timing.json"
python3 tests/recheck_report.py --matched "$pkg/timing.json"
for workload in options parser
do
    python3 tests/recheck.py --server-cpus 10 11 8 9 --client-cpus 12 13 14 15 \
        --builds "$pkg/direct-keep" "$pkg/set-get" --"$workload" --cycles --rounds 6 \
        --output "$pkg/$workload.json"
done
python3 tests/recheck.py --get --server-cpus 2 3 0 1 --client-cpus 4 5 6 7 \
    --builds "$pkg/direct-keep" "$pkg/set-get" --redis --rounds 6 --output "$pkg/reads.json"
```

Check the archived samples without starting any servers.

```sh
python3 tests/card_probe.py --output results/set-get-replay.json
for file in results/set-get-{timing,options,parser,reads}.json
do
    python3 tests/recheck_report.py --matched "$file"
done
```
