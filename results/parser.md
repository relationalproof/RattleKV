# RESP header decoding and argument reuse

**Pipelined MSET used fewer CPU cycles. GET lost ground.** With four
disjoint groups of keys at pipeline depth 16, the new parser reduced
main thread cycles by 8.7% across six rounds. Random GET used 4.1%
more cycles. Throughput varied with host load and CPU placement.

[All tables](parser-tables.md) · [First timing run](parser-timing.json)
· [Repeat](parser-repeat.json) · [Four-way recheck](parser-recheck.json)

## Rechecking earlier losses

An [earlier comparison](execution.md#regressions-and-scheduling) showed
large throughput losses on random GET, split MSET and SINTERCARD LIMIT 10.
In a [direct repeat](recheck.json) on CPU 9 the same two binaries traded
places. Across eight rounds, `2ed8e1f` led `3fdb694` on median throughput
by 14.6%, 36.5% and 6.2% respectively. Split MSET won only four rounds.
Host CPU utilization was 99.9% at the median.

We then ran **all three builds and Redis** in rotation with the main
thread on CPU 10. Host CPU utilization fell to a median of 50.1%.
These are eight-round median commands per second at depth 16. The
change and win columns compare the new parser to its immediate
predecessor, `2ed8e1f`.

| Workload | CPUs | 3fdb694 | 2ed8e1f | New parser | Redis | Change | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 5,077,548 | 5,580,112 | 5,312,425 | 2,231,101 | −4.8% | 3/8 |
| MSET split | 4 | 6,386,256 | 7,045,725 | 7,557,196 | 1,201,353 | +7.3% | 7/8 |
| SINTERCARD LIMIT 10 | 4 | 3,811,706 | 3,872,354 | 3,542,183 | 845,234 | −8.5% | 3/8 |

The new parser beat Redis in every matched round for these three cases.
**SINTERCARD remains a regression against the previous build in this
run.** Server CPU rose from 371.3 to 399.7 ns per command. The
worst generator's p99 fell from 1.763 to 1.335 ms. Main thread
runnable wait grew from 1.4% to 2.1% of elapsed time, too small a
change to explain the full gap by itself.

[Separate counters](parser-controls.json) showed 5,769.1 user-space
instructions per SINTERCARD before and 5,676.3 after, a 1.6% reduction.
The same check found a 0.5% increase on GET and an 8.2% decrease on
split MSET. These counts measure work in user space. They leave the
cost per instruction, kernel work and scheduling effects unresolved.
No set implementation changed.

## Checking the cost in cycles

A [six-round run](parser-cycles.json) with CPU 10 as the main thread
counted instructions, cycles, branches and branch misses together.
Median host utilization was 22.7%. These are user-space cycles per
command on the main thread. Wins count lower cycle costs in matched
rounds against `2ed8e1f`.

| Workload | Before | Short headers | Lazy array | Change | Wins |
|---|---:|---:|---:|---:|---:|
| GET | 175.6 | 183.8 | 182.8 | +4.1% | 2/6 |
| MSET split | 376.7 | 366.9 | 343.8 | −8.7% | 6/6 |
| SINTERCARD LIMIT 10 | 1,111.1 | 1,135.4 | 1,103.1 | −0.7% | 4/6 |

Split MSET also used less main thread CPU time in five rounds.
GET's cycle increase appeared with the short header change. The
lazy array added few instructions on GET and its median cycle count
was close to the header-only build. Isolating the short GET parser
is the next useful test.

For SINTERCARD the earlier increase in main thread CPU time from
245.1 to 267.6 ns per command did not recur. Here it went from
234.0 to 231.9 ns. Branch misses fell from 1.45 to 1.21 per command.
The total instruction count fell 1.7%. An increase in parser work
alone looks unlikely to explain the timing loss. The host did not
expose kernel cycle counters, and the runs used different load
conditions. The precise cause remains open.

## Pipeline depth and placement

The [first timing run](parser-timing.json) pinned the main thread to
CPU 9. The [repeat](parser-repeat.json) used CPU 14 and placed the
generators on a separate last-level cache. Host utilization medians
were 89.7% and 71.4%. Both ran six rounds per workload. Each cell
compares throughput medians within its own run. Redis ratios use the
same number of server CPUs as RattleKV.

| Workload | CPUs | Depth | First vs previous | Repeat vs previous | First vs Redis | Repeat vs Redis |
|---|---:|---:|---:|---:|---:|---:|
| GET | 1 | 1 | −7.3% | −2.6% | 1.15× | 1.02× |
| SET | 1 | 1 | −2.3% | +11.2% | 1.32× | 1.22× |
| MSET shared | 1 | 1 | −11.1% | −6.7% | 1.11× | 1.03× |
| GET | 1 | 16 | −20.0% | −4.2% | 1.94× | 1.42× |
| SET | 1 | 16 | −4.9% | +6.4% | 2.82× | 2.03× |
| MSET shared | 1 | 16 | +6.5% | −7.1% | 3.38× | 1.94× |
| MSET shared | 4 | 16 | +8.5% | +0.2% | 6.49× | 3.21× |
| MSET split | 4 | 16 | −6.9% | −2.1% | 4.41× | 4.97× |

The two depth 1 MSET tests showed lower median throughput against
the previous build. With one command per batch the array cannot be
reused. Even with deep pipelines, fewer instructions did not guarantee
better tail latency. For split MSET in the repeat, the worst generator's
p99 rose from 0.727 to 1.067 ms. Results vary enough across placements
that we cannot infer a general speedup over the previous server.

## What changed

A sampling profile of four-key MSET on `2ed8e1f` attributed about 36%
of the owner's user-space instruction samples to HashMap lookup and 32%
to the multi-argument decoder. Disassembly showed 64 stores to initialize
32 borrowed slices on every wide request. This experiment leaves hashing,
the map and the key distribution unchanged.

1. [Short headers](../src/resp.rt) (`420f368`) use a single availability
   check for one- and two-digit lengths. Longer lengths and short fragments
   go through the original loop. Both decoders use the same checked
   decimal step and payload bounds.
2. A [trial patch](../tests/args-batch.patch) initialized all 32 slots
   once per input batch. This helped deep pipelines but raised instruction
   counts on single-command GET and SET by 7.1% and 4.4%.
3. The [selected implementation](../src/main.rt) (`8cb834a`) initializes
   the wide array only when a command has four or more arguments. Small
   commands still use three slots. Later wide frames reuse the array
   until the batch ends. Only the freshly decoded prefix reaches dispatch.

The [instruction runs](parser-lazy.json) used Linux perf to count
user-space instructions on all server threads, excluding generator
and kernel work. Each entry is the median of three rounds. The first
two builds also ran in the [separate trial](parser-steps.json).

| Workload | CPUs | Depth | Before | Short headers | Lazy array | Change from before |
|---|---:|---:|---:|---:|---:|---:|
| GET | 1 | 1 | 681.3 | 687.2 | 688.9 | +1.1% |
| SET | 1 | 1 | 731.1 | 721.9 | 726.5 | −0.6% |
| MSET shared | 1 | 1 | 1,965.4 | 1,899.7 | 1,918.9 | −2.4% |
| GET | 1 | 16 | 494.5 | 492.1 | 496.9 | +0.5% |
| SET | 1 | 16 | 544.5 | 530.0 | 534.9 | −1.8% |
| MSET shared | 1 | 16 | 1,777.7 | 1,702.9 | 1,620.9 | −8.8% |
| MSET shared | 4 | 16 | 1,871.1 | 1,795.6 | 1,704.4 | −8.9% |
| MSET split | 4 | 16 | 1,871.0 | 1,792.6 | 1,716.1 | −8.3% |

## Method

The [runner](../tests/recheck.py) rotates server order and reverses
workloads on alternate rounds. Each sample starts a fresh server, warms
up with 10% of the measured request count and verifies the data. MSET
instruction counts include the few setup and verification commands around the
measured batch. The throughput timer excludes those commands.

One CPU means the default epoll server or default Redis OSS 7.2.4.
Four CPUs means [Double](double.md) with owner parsing or Redis with
four I/O threads and threaded reads. Redis persistence was disabled.
Four redis-benchmark generators each used 16 loopback connections.
Random GET and SET use 10,000 keys. Each MSET writes four 64-byte values
to keys shared by all generators or a disjoint group per generator.
For SINTERCARD LIMIT 10 the tenth match occurs at position 21 in the
smaller set, with 500 members shared between sets of size 1,000 and
10,000. All depth 16 samples use 640,000 commands. Depth 1 uses 64,000
except for SET, which uses 320,000 to exercise the full key range.

The [protocol checks](../tests/check.py) cover all argument counts from
1 to 32, alternating wide arrays and PING, binary payload lengths from
0 through 101, fragmented pipelines, malformed digits and terminators,
and frames at the 1 MiB boundary. The AnTT contracts for decimal steps
and bulk bounds are unchanged. The new parser branches and array reuse
are covered by tests.

## Reproduce

Use Bash at this revision with the [build prerequisites](../README.md#run-locally)
and RATTLE_DIR set. Choose available CPU IDs for your host. The instruction
runs need perf access to user-space counters.

```sh
set -euo pipefail
./build.sh
./build-redis.sh
python3 tests/check.py
python3 tests/test_routing_bench.py
rattle=$(realpath "$RATTLE_DIR")
bazel=${BAZEL:-"$rattle/build/bazel"}
if [[ ! -x "$bazel" ]]; then bazel=bazel; fi
pkg=$(mktemp -d build/decoder_XXXXXXXX)
for rev in 3fdb694 2ed8e1f 420f368 8cb834a trial; do
    if [[ "$rev" == trial ]]; then
        git show a25c7b3:tests/args-batch.patch | patch -d "$pkg" -p1
        name=args-batch
    else
        git archive "$rev" BUILD.bazel src proofs | tar -x -C "$pkg"
        name=base-$rev
        if [[ "$rev" == 420f368 ]]; then name=header; fi
        if [[ "$rev" == 8cb834a ]]; then name=args-lazy; fi
    fi
    "$bazel" build --override_module="rattle=$rattle" "//$pkg:rattlekv"
    cp "bazel-bin/$pkg/rattlekv" "$pkg/$name"
done
clients=(--client-cpus 12 13 14 15)
cpus=(--server-cpus 9 10 11 8 "${clients[@]}")
old="$pkg/base-2ed8e1f"
new="$pkg/args-lazy"
python3 tests/recheck.py "${cpus[@]}" --builds "$pkg/base-3fdb694" "$old" --rounds 8 --output build/recheck.json
python3 tests/recheck.py "${cpus[@]}" --builds "$old" "$pkg/header" "$pkg/args-batch" \
    --parser --instructions --rounds 3 --output build/parser-steps.json
python3 tests/recheck.py "${cpus[@]}" --builds "$old" "$pkg/header" "$new" \
    --parser --instructions --rounds 3 --output build/parser-lazy.json
python3 tests/recheck.py "${cpus[@]}" --builds "$old" "$new" --parser --redis --output build/parser-timing.json
python3 tests/recheck.py --server-cpus 10 11 8 9 "${clients[@]}" --builds "$pkg/base-3fdb694" "$old" "$new" \
    --redis --rounds 8 --output build/parser-recheck.json
python3 tests/recheck.py --server-cpus 14 15 10 11 --client-cpus 1 3 4 7 --builds "$old" "$new" \
    --parser --redis --output build/parser-repeat.json
python3 tests/recheck.py --server-cpus 10 11 8 9 "${clients[@]}" --builds "$old" "$pkg/header" "$new" \
    --instructions --rounds 3 --output build/parser-controls.json
python3 tests/recheck.py --server-cpus 10 11 8 9 "${clients[@]}" --builds "$old" "$pkg/header" "$new" \
    --cycles --rounds 6 --output build/parser-cycles.json
for name in recheck parser-{steps,lazy,timing,recheck,controls,repeat,cycles}; do
    python3 tests/recheck_report.py "build/$name.json"
done
```
