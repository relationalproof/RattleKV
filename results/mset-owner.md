# Inside the MSET store owner

The [batching study](batch-dispatch.md) found that the store owner
accounted for about 95% of user instructions on pipelined MSET.
Decoding two-digit bulk lengths in the argument loop cut that thread's
instructions per four-key MSET by **10.4%** on disjoint keys. A second
counter run measured **10.9%**. The end-to-end rate varied with load
and the choice of dispatch policy. There is no consistent throughput
gain across these runs.

## Isolating the work

The [single-threaded probe](../tests/mset-probe.patch) builds four
groups of four resident 16-byte keys and writes 64-byte values at
pipeline depth 16. It uses the server's frame parser and checks every
pipeline's consumed length and reply size. It checks the final values
once after the loop. It avoids
sockets, client threads and the dispatch queues.

The [eight-round run](mset-stages.json) rotates the starting stage
and alternates build order. Each sample runs 1,048,576 commands.
A 64-command run of that stage estimates startup cost. Subtracting
the two counts and dividing by the difference in command counts gives
the figures below. Each column contains medians of user counters.

| Work included | Instructions before | After | Cycles before | After |
|---|---:|---:|---:|---:|
| Parse arguments, validate the verb and append OK | 670.9 | 526.9 | 153.7 | 143.9 |
| Also look up four existing strings | 1,141.7 | 997.7 | 305.5 | 283.8 |
| Also overwrite four values | 1,254.7 | 1,110.7 | 336.4 | 313.8 |
| Full server command handler | 1,564.4 | 1,397.5 | 445.4 | 420.1 |

Before the change the four lookups added about 471 instructions
and the overwrites about 113. The first stage includes argument
validation, the reply and loop overhead. The full handler uses the
real store, including type changes, insertion and TTL handling where
applicable. It has a different compiler specialization from the probe
stages, so subtracting those stages gives estimates. The median
same-round change for the full handler was −10.7% in instructions
and −5.7% in cycles. Both fell in all eight rounds.

## The change

[The parser](../src/resp.rt) handles two-digit bulk lengths directly
while filling the argument array. A canonical bulk with a 10–99 byte
payload occupies 17–106 bytes on the wire. This path checks that the
frame has room for 106 bytes under the 1 MiB limit, then validates
both CRLF pairs and the actual payload length. Incomplete, invalid
and near-limit cases fall back to the general decoder. The short
two-argument GET path and the optional I/O indexer are unchanged.

[The numeric contract](../src/bounds.rt) proves the accepted digit
ranges and the value returned by `two_digits`. The proof rejected a
mutation that accepted a leading zero. [Protocol tests](../tests/check.py)
cover all 90 valid lengths, opaque binary payloads, malformed lengths
and terminators, an invalid final value after a valid pair, fragmented
commands, and frames of 1 MiB and 1 MiB plus one byte.

## Server counters and timing

[Server counters](mset-parse-cost.json) compare `73e01ac` and
`5d325fa` on the same workloads as the timing run. Main thread
instructions fell in every paired SET and MSET trial. With Double,
the disjoint MSET owner went from 1,577.3 to 1,413.1 instructions.
Its median user cycles barely changed, from 593.9 to 593.7.
A [second counter run](mset-parse-controls.json) recorded 1,581.0
to 1,409.4 instructions and 642.0 to 583.3 cycles. SINTERCARD LIMIT 10
owner instructions fell 0.2% and single-thread GET rose 0.2% in that
control. The two counter runs had median host CPU usage of 97.9%
and 99.8%.

The [timing run](mset-parse-timing.json) used CPUs 8–15 at 71.3%
median host utilization. The [repeat](mset-parse-repeat.json) used
CPUs 0–7 at 99.9%. Ratios are medians of rates divided within each
round. A win means higher throughput in that round. The Redis column
compares the new server with Redis in the first run.

| Workload | CPUs | Depth | New / old | Wins | Repeat | Wins | New / Redis |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 1 | 0.971× | 2/6 | 0.946× | 2/6 | 1.293× |
| SET | 1 | 1 | 1.012× | 4/6 | 1.014× | 5/6 | 1.228× |
| Shared MSET | 1 | 1 | 1.017× | 4/6 | 1.070× | 5/6 | 1.311× |
| GET | 1 | 16 | 1.007× | 3/6 | 1.047× | 3/6 | 2.544× |
| SET | 1 | 16 | 0.967× | 1/6 | 1.060× | 4/6 | 2.702× |
| Shared MSET | 1 | 16 | 1.006× | 4/6 | 0.761× | 2/6 | 3.333× |
| Shared MSET | 4 | 16 | 0.973× | 2/6 | 1.022× | 4/6 | 4.468× |
| Disjoint MSET | 4 | 16 | 1.078× | 4/6 | 0.860× | 2/6 | 6.393× |

Depth 1 GET lost throughput in both runs. Disjoint MSET changed
direction. Its median worst-generator p99 fell from 1.079 to 0.823 ms
in the first run and rose from 3.951 to 5.195 ms in the repeat.
Server CPU per command on that workload rose 9.1% in both comparisons
of separate medians. The single-CPU SET rate at depth 16 fell 13.2%
by separate medians in the first run, then rose 5.1% in the repeat.
The smaller instruction count alone cannot predict latency or CPU time.

## Rolling dispatch

The [six-round run](mset-parse-rolling.json) used four server CPUs
and pipeline depth 16. The tenth SINTERCARD match was at rank 21.
The table uses the same paired ratios as above.

| Workload | New / old | Wins | New / Redis IO4 | Wins |
|---|---:|---:|---:|---:|
| GET | 1.212× | 3/6 | 4.646× | 6/6 |
| Disjoint MSET | 1.037× | 4/6 | 6.012× | 6/6 |
| SINTERCARD LIMIT 10 | 1.090× | 3/6 | 5.235× | 6/6 |

Median host CPU usage reached 98.3%. For disjoint MSET, dividing
the two separate throughput medians gives a 34.1% gain, while
comparing within rounds gives only 3.7%. The lead over Redis IO4
includes differences in the whole server. The parser change alone
does not explain that lead.

## Reproduction

Use Bash with the [build prerequisites](../README.md#run-locally),
eight separate physical cores and perf access to user instructions
and cycles. The [parser benchmark method](parser.md#method) gives
request counts, data sizes and CPU budgets. All network comparisons
use four loopback generators with 16 clients each. The four-CPU
reference runs Redis OSS 7.2.4 with threaded reads and persistence
disabled. The single-CPU reference uses default request handling.

```sh
set -euo pipefail
./build-redis.sh
mkdir -p build
rattle=$(realpath "${RATTLE_DIR:-../../rattle/rattle}")
bazel=${BAZEL:-"$rattle/build/bazel"}
if [[ ! -x "$bazel" ]]; then bazel=bazel; fi
pkg=$(mktemp -d build/mset_XXXXXXXX)
for rev in 73e01ac 5d325fa
do
    if [[ "$rev" == 73e01ac ]]; then name=before-mset-owner; else name=mset-fast; fi
    git archive "$rev" BUILD.bazel src proofs | tar -x -C "$pkg"
    "$bazel" build --override_module="rattle=$rattle" "//$pkg:rattlekv"
    cp "bazel-bin/$pkg/rattlekv" "$pkg/$name"
    git apply --directory "$pkg" tests/mset-probe.patch
    "$bazel" build --override_module="rattle=$rattle" "//$pkg:rattlekv"
    cp "bazel-bin/$pkg/rattlekv" "$pkg/probe-$name"
done
python3 tests/mset_probe.py --cpu 10 --builds "$pkg/probe-before-mset-owner" "$pkg/probe-mset-fast" --output "$pkg/stages.json"
builds=(--builds "$pkg/before-mset-owner" "$pkg/mset-fast")
cpus=(--server-cpus 10 11 8 9 --client-cpus 12 13 14 15)
python3 tests/recheck.py "${cpus[@]}" "${builds[@]}" --parser --redis --output "$pkg/timing.json"
python3 tests/recheck.py --server-cpus 2 3 0 1 --client-cpus 4 5 6 7 "${builds[@]}" --parser --output "$pkg/repeat.json"
python3 tests/recheck.py "${cpus[@]}" "${builds[@]}" --parser --cycles --output "$pkg/cost.json"
python3 tests/recheck.py "${cpus[@]}" "${builds[@]}" --cycles --output "$pkg/controls.json"
python3 tests/recheck.py "${cpus[@]}" "${builds[@]}" --rolling --redis --output "$pkg/rolling.json"
python3 tests/mset_probe.py --output results/mset-stages.json
for run in timing repeat cost controls rolling
do
    python3 tests/recheck_report.py --matched "results/mset-parse-$run.json"
done
```
