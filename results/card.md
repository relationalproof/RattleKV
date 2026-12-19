# Isolating the cost of SINTERCARD LIMIT 10

**The new scan cuts work per call.** When the tenth match occurred at
position 21, the isolated command used 9.4% fewer instructions and 14.0%
fewer user cycles than the previous build. The server used 7.5% fewer
instructions on four CPUs at pipeline depth 16. Throughput at that
setting still fell 5.6% in the Redis comparison.

The [previous investigation](placement.md#checking-the-default-against-earlier-builds)
found a 21.8% throughput drop between the first two builds below.
The store owner also used 3.4% more cycles despite a nearly identical
instruction count. We tested three revisions to separate the cost of
counting from the cost of scheduling.

| Revision | Server label | Probe label | Change |
|---|---|---|---|
| `de187ec` | get-copy | card-old | Before the dispatch placement option |
| `fce09b5` | accept-default | card-shared | Previous build with shared placement |
| `5a41957` | count | card-count | Dedicated intersection count |

## What changed

Previously, SINTERCARD used the same loop as SINTER and SDIFF. It
already stopped at the limit and skipped copying matches, but it still
built a vector of source references, carried an empty result map and
checked the base index inside the loop.

The [new implementation](../src/sets.rt) separates counting from result
construction. It keeps the smallest input outside the membership checks.
Two keys fit on the stack. A single key repeated any number of times
can use its length. Missing sources still allow a later wrong type to
produce an error. Tests exercise repeated and binary keys, changes of
smallest input, missing keys, wrong types and limits including zero.

## Isolated command

The [probe](../tests/card-probe.patch) calls the real cardinality handler
directly, including argument checks, key lookup and integer reply encoding.
It verifies every reply. There are no sockets, worker handoffs, RESP
parsing or expiry scans. A separate zero-call process constructs, verifies
and drops the same sets. We subtract its counters before dividing by the
number of calls. Both processes run on CPU 10. This controls startup
cost approximately and leaves the loop and assertion in the measurement.

The [nine-round run](card-probe.json) rotates the three builds. Each
uses 64-byte members and two sets of 10,000 and 1,000 members. The
probe selects hits by iteration order and checks the exact stopping
position. Overlap is 1,000, 500 and 100 respectively.

| Tenth hit | Previous instructions | New instructions | Old cycles | Previous cycles | New cycles | Change vs previous | Fewer cycles |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 10 | 3,216 | 2,925 | 948.3 | 982.2 | 885.5 | −9.8% | 8/9 |
| 21 | 4,744 | 4,298 | 1,347.0 | 1,443.9 | 1,242.1 | −14.0% | 9/9 |
| 100 | 15,327 | 13,782 | 4,411.9 | 4,493.1 | 4,063.7 | −9.6% | 8/9 |

### Why did the earlier build slow down?

At position 21 the first two probes executed 4,744 instructions per call
each. The previous build used 7.2% more cycles than the old build and
lost all nine pairs, even without the dispatch threads. Comparing
`objdump -dC` output showed the same instructions in the shared
intersection loop and membership lookup after accounting for relocated
addresses. The functions started at different addresses.

A [second nine-round run](card-frontend.json) measured six user-space
events together on the Ryzen AI MAX+ 395. These are medians per call
at position 21 after subtracting setup.

| Event | Old | Previous | New |
|---|---:|---:|---:|
| Cycles | 1,414.0 | 1,508.8 | 1,290.4 |
| Dispatch slots left empty by the CPU front end | 2,582.9 | 3,057.7 | 2,572.8 |
| Branch misses | 1.08 | 1.03 | 1.06 |
| Op cache misses | 54.8 | 56.3 | 61.0 |
| L1 data load misses | 7.40 | 6.13 | 2.21 |

The previous build had 18.4% more empty slots than the old build.
This event counts opportunities to dispatch operations when the CPU
front end supplied none. Multiple slots can be empty in one cycle.
Branch misses and L1 data misses both fell between the first two
builds. Op cache misses increased again in the faster new build.
Instruction supply is a plausible contributor. The probe itself
changes code layout, and other work shared the host, including
compatibility tests during the second run. These measurements cannot
establish an address alignment cause or assign a fraction of server
latency to the CPU front end.

## Redis comparison

The [six-round server run](card-redis.json) used Redis OSS 7.2.4,
four pinned generators with 16 loopback clients each and the tenth
match at position 21. Each row compares equal server CPU budgets.
One CPU runs a single server thread. Four CPUs use Redis threaded reads
or RattleKV with one store owner and three double-buffered I/O loops,
shared placement and parsing on the owner. Change and wins are against
the previous RattleKV build. Rates are median commands per second.

| CPUs | Depth | Previous | New | Redis | New / Redis | Change | Wins |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 1 | 258,456 | 264,669 | 203,339 | 1.30× | +2.4% | 4/6 |
| 4 | 1 | 242,685 | 271,914 | 120,317 | 2.26× | +12.0% | 4/6 |
| 1 | 16 | 1,546,440 | 1,625,467 | 566,990 | 2.87× | +5.1% | 3/6 |
| 4 | 16 | 2,368,544 | 2,235,114 | 437,570 | 5.11× | −5.6% | 2/6 |

The new build beat Redis in all 24 paired trials. Median host CPU
utilization was 97.6%. Redis on one CPU exceeded its four-CPU rate
at both depths. These ratios describe this busy host.

At depth 16 the median worst-generator p99 fell from 2.407 to 2.003 ms
on one CPU and rose from 2.295 to 2.511 ms on four. In the latter
case the owner's runnable wait rose from 8.8% to 15.2% of elapsed time.
Server CPU per command rose 1.3%.

A [separate hardware counter run](card-cycles.json) recorded 99.8%
median host utilization. On four CPUs at depth 16 total user instructions
fell from 5,689 to 5,260. The owner used 1,812.6, 1,763.0 and 1,742.3
cycles per command across the three builds. The earlier increase in
server cycles did not recur here. At depth 1 with four CPUs the new
owner used 6.2% more cycles than the previous one.

### Repeat under contention

In the [ten-round repeat](card-repeat.json) at depth 16 the four-CPU
SINTERCARD median rose from 1.80M to 2.00M commands/s (+11.1%), with
five wins. Worst-generator p99 fell from 3.351 to 2.827 ms. Server CPU
per command fell 1.9%, winning eight pairs. Median host utilization
rounded to 100%. The opposite throughput changes and the large swings
on unrelated controls make a reliable four-CPU speedup hard to establish.
GET throughput rose 19.6% and split MSET rose 2.8% even though neither
command changed. Split MSET used 8.8% more server CPU per command.

### Repeat with less CPU contention

The [lower-load repeat](card-quiet.json) used the same two executables,
CPU assignments, dataset and six-round rotation as the Redis comparison.
Median host utilization was 36.5%. At depth 16 on four CPUs the owner's
median runnable wait was 0.3% of wall time for the previous version
and 0.2% for the dedicated count scan.

| CPUs | Depth | Previous commands/s | New commands/s | Redis commands/s | Change | Wins |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 1 | 405,264 | 399,404 | 344,505 | −1.4% | 4/6 |
| 4 | 1 | 940,707 | 1,017,997 | 443,600 | +8.2% | 2/6 |
| 1 | 16 | 2,609,852 | 2,665,365 | 968,044 | +2.1% | 4/6 |
| 4 | 16 | 3,897,557 | 4,287,044 | 1,121,854 | +10.0% | 5/6 |

At depth 16 the four-CPU median worst-generator p99 fell from 1.027 to
0.659 ms and server CPU per command fell 8.2%. The one-CPU p99 rose
from 0.835 to 1.023 ms. These are measurements of the count scan
before the rolling dispatch experiment.

## Reproduction

Use Bash, Linux perf with user counter access and the
[build prerequisites](../README.md#run-locally). Adjust CPU numbers for
your host. Run `./build-redis.sh` first. The probe patch is applied
only to a temporary copy. The AMD event group requires all six events
to be available together. Skip the `--frontend` command on unsupported CPUs.

```sh
set -euo pipefail
mkdir -p build
pkg=$(mktemp -d build/card_XXXXXXXX)
rattle=$(realpath "${RATTLE_DIR:-../../rattle/rattle}")
bazel=${BAZEL:-"$rattle/build/bazel"}
if [[ ! -x "$bazel" ]]; then bazel=bazel; fi
for rev in de187ec fce09b5 5a41957; do
    case "$rev" in
        de187ec) name=get-copy; probe=card-old ;;
        fce09b5) name=accept-default; probe=card-shared ;;
        5a41957) name=count; probe=card-count ;;
    esac
    git archive "$rev" BUILD.bazel src proofs | tar -x -C "$pkg"
    "$bazel" build --override_module="rattle=$rattle" "//$pkg:rattlekv"
    cp "bazel-bin/$pkg/rattlekv" "$pkg/$name"
    git apply --directory "$pkg" tests/card-probe.patch
    "$bazel" build --override_module="rattle=$rattle" "//$pkg:rattlekv"
    cp "bazel-bin/$pkg/rattlekv" "$pkg/$probe"
done
probes=(--cpu 10 --rounds 9 --builds "$pkg/card-old" "$pkg/card-shared" "$pkg/card-count")
python3 tests/card_probe.py "${probes[@]}" --output build/card-probe.json
python3 tests/card_probe.py "${probes[@]}" --frontend --output build/card-frontend.json
cpus=(--server-cpus 10 11 8 9 --client-cpus 12 13 14 15)
pair=("$pkg/accept-default" "$pkg/count")
python3 tests/recheck.py "${cpus[@]}" --intersection --rounds 6 --redis \
  --builds "${pair[@]}" --output build/card-redis.json
python3 tests/recheck.py "${cpus[@]}" --intersection --rounds 6 --cycles \
  --builds "$pkg/get-copy" "${pair[@]}" --output build/card-cycles.json
python3 tests/recheck.py "${cpus[@]}" --rounds 10 --builds "${pair[@]}" \
  --output build/card-repeat.json
for run in redis cycles repeat; do
    python3 tests/recheck_report.py "build/card-$run.json"
done
```
